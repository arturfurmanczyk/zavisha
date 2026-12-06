# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""PreToolUse hook: tracker writes go only through the publish plan.

Exit 2 = block (reason on stderr). A matching publish write prints permissionDecision "ask" and exits 0.
Anything else allows silently. Outside a Zavisha project it allows everything.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.tracker_guard import decide, is_zavisha_project  # noqa: E402


def _root(data: object) -> Path:
    env_root = os.environ.get("CLAUDE_PROJECT_DIR")
    if env_root:
        return Path(env_root)
    cwd = data.get("cwd") if isinstance(data, dict) else None
    return Path(cwd) if isinstance(cwd, str) and cwd else Path.cwd()


def main() -> int:
    data: object = None
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("hook input is not a JSON object")
        root = _root(data)
        verdict, reason = decide(data, root)
    except Exception as exc:  # fail closed, but only where the guard applies
        root = _root(data)
        if not is_zavisha_project(root):
            return 0
        sys.stderr.write(f"zavisha tracker guard: cannot decide ({exc}); blocking\n")
        return 2
    if verdict == "block":
        sys.stderr.write(reason + "\n")
        return 2
    if verdict == "ask":
        sys.stdout.write(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": reason}}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
