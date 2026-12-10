"""PreToolUse hook: blocks agent reads of raw/. Exit 2 = block; anything else = allow.

Outside a project initialised with /zavisha:init (no .zavisha/config.yml in the project directory, the input cwd
or a parent of either) the hook exits 0 at once and prints nothing.

Runs on plain `python` (standard library only), not `uv run`, so a blocked or missing uv-managed interpreter
cannot lock the session out of every tool (uv exits 2 when it cannot start Python, which Claude Code reads as a
block). If the vendored library cannot be loaded (missing, or Python older than 3.11), the hook falls back to a
standard-library check: it stays closed for input naming a raw/ folder and allows everything else with a warning
on stderr that names the fix."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

# A path segment named raw (raw/, raw\, "raw", =raw): the fallback's only reason to block.
FALLBACK_RAW_RE = re.compile(r"""(?:^|[\\/\s"'=:(])raw(?:[\\/"'\s)]|$)""", re.IGNORECASE)
FIX_HINT = ("Fix: make `python` on PATH a Python 3.11+ from python.org, then reinstall the plugin "
            "(see docs: Troubleshooting).")

LIB_ERROR: str | None = None
if sys.version_info < (3, 11):
    LIB_ERROR = f"Python {sys.version_info.major}.{sys.version_info.minor} is older than 3.11"
else:
    try:
        from zavisha_core.project import zavisha_active
        from zavisha_core.raw_guard import decide_raw
    except Exception as exc:  # noqa: BLE001 - any load failure takes the standard-library fallback below
        LIB_ERROR = f"cannot load the vendored library ({exc!r})"


def fallback(raw_bytes: bytes) -> int:
    """Library unavailable: block input that names a raw/ folder (fail closed for raw-data reads); allow anything
    else (fail open, so ordinary work goes on). Never raises."""
    text = raw_bytes.decode("utf-8", errors="replace")
    try:
        data = json.loads(text)
        tool_input = data.get("tool_input") if isinstance(data, dict) else None
        if isinstance(tool_input, dict):
            text = json.dumps(tool_input, ensure_ascii=False)
    except ValueError:
        pass
    if FALLBACK_RAW_RE.search(text):
        sys.stderr.write(f"zavisha raw guard: {LIB_ERROR}; blocking access to raw/ until it is fixed. {FIX_HINT}\n")
        return 2
    sys.stderr.write(f"zavisha raw guard: {LIB_ERROR}; raw guard skipped, allowing. {FIX_HINT}\n")
    return 0


def main() -> int:
    if LIB_ERROR is not None:
        try:
            return fallback(sys.stdin.buffer.read())
        except OSError:
            return 0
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
