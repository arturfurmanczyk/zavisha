# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""PreToolUse hook: blocks agent reads of raw/. Exit 2 = block; anything else = allow.

Outside a project initialised with /zavisha:init (no .zavisha/config.yml in the project directory, the input cwd
or a parent of either) the hook exits 0 at once and prints nothing."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.project import zavisha_active  # noqa: E402
from zavisha_core.raw_guard import decide_raw  # noqa: E402


def main() -> int:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("hook input is not a JSON object")
    except (ValueError, OSError) as exc:  # includes UnicodeDecodeError and JSONDecodeError
        if not zavisha_active(None):
            return 0
        sys.stderr.write(f"zavisha raw guard: cannot parse hook input ({exc}); allowing\n")
        return 0
    if not zavisha_active(data):
        return 0
    cwd = data.get("cwd")
    env_root = os.environ.get("CLAUDE_PROJECT_DIR")
    root = Path(env_root) if env_root else (Path(cwd) if isinstance(cwd, str) and cwd else Path.cwd())
    try:
        decision = decide_raw(data, root)
    except Exception as exc:  # deliberate, visible fail-open: a broken hook must not stop work
        sys.stderr.write(f"zavisha raw guard: internal error ({exc!r}); allowing\n")
        return 0
    if decision.block:
        sys.stderr.write(decision.reason + "\n")
        return 2
    if decision.reason:
        sys.stderr.write(f"zavisha raw guard: {decision.reason}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
