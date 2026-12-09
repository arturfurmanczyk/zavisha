"""PreToolUse hook: tracker writes go only through the publish plan.

Exit 2 = block (reason on stderr). A matching publish write prints permissionDecision "ask" and exits 0.
Anything else allows silently. Outside a Zavisha project it allows everything.

Scope (zavisha_active, an inline copy of zavisha_core.project.zavisha_active): a project is a Zavisha project when
`.zavisha/config.yml` exists in $CLAUDE_PROJECT_DIR or the payload `cwd`, or in a parent of either (the nearest one
counts), or when its git repository's local config sets zavisha.initialised or a branch holds that file. Both
roots are checked and the strictest verdict wins. Outside such a project the hook exits 0 at once, prints nothing
and writes nothing. A current operation is single-use: it is marked as issued (runs/current-op.used) only when the
final verdict is ask. The scope check and the parsing use the standard library only (no PEP 723 dependencies, run
with plain python); zavisha_core is imported lazily, so a failed import inside a Zavisha project still blocks.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
RANK = {"allow": 0, "ask": 1, "block": 2}


def _is_project(root: Path) -> bool:
    return (root / ".zavisha" / "config.yml").is_file()


# Inline copy of zavisha_core.project.zavisha_active (this hook runs with plain python and does not import
# zavisha_core for it); tests/test_hook_scope.py keeps the two equal.
def zavisha_active(hook_input: object) -> bool:
    """True when the project directory or the hook input `cwd` lies in a project initialised with Zavisha.

    The project directory is $CLAUDE_PROJECT_DIR, else the hook input `cwd`. Both are checked, so an agent that
    changes directory out of an initialised project is still guarded. A folder counts when it or a parent holds
    `.zavisha/config.yml`, or when it lies in a git repository whose local git config sets `zavisha.initialised`
    (the lasting marker the hooks write in an initialised project) or where HEAD or a branch (local or
    remote-tracking) holds `.zavisha/config.yml`. Git runs only in a repository without the file (at most three
    calls, 5 s timeout each; a timeout counts as initialised). Other errors count as not initialised.
    """
    try:
        cwd = hook_input.get("cwd") if isinstance(hook_input, dict) else None
        cwd = cwd if isinstance(cwd, str) and cwd else None
        project = os.environ.get("CLAUDE_PROJECT_DIR") or cwd
        repos: list[Path] = []
        for start in dict.fromkeys(s for s in (project, cwd) if s):
            try:
                here = Path(start).resolve()
                nearest = None  # the nearest repository; its branches decide below
                for folder in (here, *here.parents):
                    if (folder / ".zavisha" / "config.yml").is_file():
                        return True
                    if nearest is None and (folder / ".git").exists():
                        nearest = folder
                if nearest is not None and nearest not in repos:
                    repos.append(nearest)
            except (OSError, ValueError, RuntimeError):
                continue
        for repo in repos:
            try:
                mark = subprocess.run(["git", "-C", str(repo), "config", "--local", "--get", "zavisha.initialised"],
                                      capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
                if mark.returncode == 0 and mark.stdout.strip().lower() in ("true", "yes", "on", "1"):
                    return True
                refs = subprocess.run(["git", "-C", str(repo), "for-each-ref", "--format=%(refname)",
                                       "refs/heads", "refs/remotes"], capture_output=True, text=True,
                                      timeout=5, stdin=subprocess.DEVNULL)
                if refs.returncode != 0:
                    continue
                names = ["HEAD"] + [r for r in refs.stdout.split() if r and not r.endswith("/HEAD")]
                batch = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch-check"],
                                       input="".join(f"{r}:.zavisha/config.yml\n" for r in names),
                                       capture_output=True, text=True, timeout=5)
                if any(line.split()[1:2] == ["blob"] for line in batch.stdout.splitlines()):
                    return True
            except subprocess.TimeoutExpired:
                return True
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
    except Exception:
        return False
    return False


def _project_root(start: Path) -> Path | None:
    """`start` when it is a Zavisha project, else its nearest parent that is one, else None (also on errors)."""
    try:
        if _is_project(start):
            return start
        for folder in start.resolve().parents:
            if _is_project(folder):
                return folder
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _roots(data: object) -> list[Path]:
    roots: list[Path] = []
    env_root = os.environ.get("CLAUDE_PROJECT_DIR")
    if env_root:
        roots.append(Path(env_root))
    cwd = data.get("cwd") if isinstance(data, dict) else None
    if isinstance(cwd, str) and cwd:
        roots.append(Path(cwd))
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
    parsed = data if parse_error is None else None
    if not zavisha_active(parsed):
        return 0
    scope: list[Path] = []
    for start in _roots(parsed):
        r = _project_root(start)
        if r is not None and all(_same(r, s) is False for s in scope):
            scope.append(r)
    if not scope:  # initialised through a branch only: config.yml is gone from the working tree
        scope = _roots(parsed)[:1]
    if parse_error is not None:
        sys.stderr.write(f"zavisha tracker guard: cannot parse hook input ({parse_error}); blocking\n")
        return 2
    sys.path.insert(0, str(LIB))
    from zavisha_core.tracker_guard import claim, decide  # lazy: an import failure must block, not fail open

    verdict, reason = "allow", ""
    asked: list[Path] = []
    for root in scope:
        v, r = decide(data, root, claim_op=False, in_scope=True)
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
