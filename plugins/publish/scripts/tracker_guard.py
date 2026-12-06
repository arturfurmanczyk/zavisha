"""PreToolUse hook: tracker writes go only through the publish plan.

Exit 2 = block (reason on stderr). A matching publish write prints permissionDecision "ask" and exits 0.
Anything else allows silently. Outside a Zavisha project it allows everything.

Scope: a project is a Zavisha project when `.zavisha/config.yml` exists under $CLAUDE_PROJECT_DIR or under the
payload `cwd`. Both roots are checked and the strictest verdict wins. A current operation is single-use: it is
marked as issued (runs/current-op.used) only when the final verdict is ask. The scope check and the parsing use the
standard library only (no PEP 723 dependencies, run with plain python); zavisha_core is imported lazily, so a failed import inside a Zavisha project still blocks.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
RANK = {"allow": 0, "ask": 1, "block": 2}


def _is_project(root: Path) -> bool:
    return (root / ".zavisha" / "config.yml").is_file()


def _roots(data: object) -> list[Path]:
    roots: list[Path] = []
    env_root = os.environ.get("CLAUDE_PROJECT_DIR")
    if env_root:
        roots.append(Path(env_root))
    cwd = data.get("cwd") if isinstance(data, dict) else None
    if isinstance(cwd, str) and cwd:
        roots.append(Path(cwd))
    if not roots:
        roots.append(Path.cwd())
    return roots


def _same(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return a == b


def _run() -> int:
    data: object = None
    parse_error: Exception | None = None
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("hook input is not a JSON object")
    except Exception as exc:
        parse_error = exc
    scope: list[Path] = []
    for r in _roots(data):
        if _is_project(r) and all(_same(r, s) is False for s in scope):
            scope.append(r)
    if not scope:
        return 0
    if parse_error is not None:
        sys.stderr.write(f"zavisha tracker guard: cannot parse hook input ({parse_error}); blocking\n")
        return 2
    sys.path.insert(0, str(LIB))
    from zavisha_core.tracker_guard import claim, decide  # lazy: an import failure must block, not fail open

    verdict, reason = "allow", ""
    asked: list[Path] = []
    for root in scope:
        v, r = decide(data, root, claim_op=False)
        if v == "ask":
            asked.append(root)
        if RANK[v] > RANK[verdict]:
            verdict, reason = v, r
    if verdict == "ask":
        for root in asked:
            ok, why = claim(root)
            if not ok:
                verdict, reason = "block", why
                break
    if verdict == "block":
        sys.stderr.write(reason + "\n")
        return 2
    if verdict == "ask":
        sys.stdout.write(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": reason}}) + "\n")
    return 0


def main() -> int:
    try:
        return _run()
    except BaseException as exc:  # scope unknown or the guard itself broke: fail closed, do not rely on onFailure
        try:
            sys.stderr.write(f"zavisha tracker guard: cannot decide ({exc!r}); blocking\n")
        except Exception:
            pass
        return 2


if __name__ == "__main__":
    sys.exit(main())
