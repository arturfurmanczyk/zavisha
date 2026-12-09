# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""PreToolUse hook: blocks agent routes to approval and writes to the session records.

Exit 2 with the reason on stderr = block. Exit 0 with a PreToolUse JSON on stdout holding
`permissionDecision: "allow"` = an approval call checked against the user's click, let through without
a second permission dialog. Exit 0 with no JSON = no objection (the normal permission flow applies).
Fail closed for approvals, releases and merges into main/master: when the input mentions one and cannot be
parsed, or the check raises, the hook blocks; for any other input those errors allow, so a broken hook does not
stop ordinary work.
Outside a project initialised with /zavisha:init (no .zavisha/config.yml in the project directory, the input cwd
or a parent of either) the hook exits 0 at once, prints nothing and writes nothing."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.guard import FAIL_CLOSED_MARKERS, decide  # noqa: E402
from zavisha_core.merge_click import mentions_merge  # noqa: E402
from zavisha_core.project import zavisha_active  # noqa: E402


def _mentions_marker(raw: bytes) -> bool:
    """Marker check on the raw bytes, case-insensitive, before any parsing (fail-closed basis): an approval or
    release marker, or text that looks like a merge into the default branch (R36b)."""
    text = raw.decode("utf-8", errors="replace").lower()
    return any(m in text for m in FAIL_CLOSED_MARKERS) or mentions_merge(text)


def main() -> int:
    try:
        raw_bytes = sys.stdin.buffer.read()
    except OSError as exc:
        if not zavisha_active(None):
            return 0
        sys.stderr.write(f"zavisha guard: cannot read hook input ({exc}); allowing\n")
        return 0
    approval = _mentions_marker(raw_bytes)
    try:
        data = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("hook input is not a JSON object")
    except ValueError as exc:  # includes UnicodeDecodeError and JSONDecodeError
        if not zavisha_active(None):
            return 0
        if approval:
            sys.stderr.write(f"zavisha guard: cannot parse hook input that mentions approval, release or a merge ({exc}); blocking\n")
            return 2
        sys.stderr.write(f"zavisha guard: cannot parse hook input ({exc}); allowing\n")
        return 0
    if not zavisha_active(data):
        return 0
    cwd = data.get("cwd")
    env_root = os.environ.get("CLAUDE_PROJECT_DIR")
    root = Path(env_root) if env_root else (Path(cwd) if isinstance(cwd, str) and cwd else Path.cwd())
    try:
        decision = decide(data, root)
    except Exception as exc:  # visible fail-open for ordinary commands; approvals fail closed
        if approval:
            sys.stderr.write(f"zavisha guard: internal error ({exc!r}); blocking an approval, release or merge command\n")
            return 2
        sys.stderr.write(f"zavisha guard: internal error ({exc!r}); allowing\n")
        return 0
    if decision.block:
        sys.stderr.write(decision.reason + "\n")
        return 2
    if decision.allow:
        sys.stdout.write(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": " ".join(decision.reason.split()),
        }}) + "\n")
        return 0
    if decision.reason:
        sys.stderr.write(f"zavisha guard: {decision.reason}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
