"""A PreToolUse hook that runs past its time limit does not block, so no command may make the guard slow: a rule that
needs the square of the length turns a long command into a way around it."""
import time
from pathlib import Path

import pytest

from zavisha_core.guard import decide

LENGTH = 40_000


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
@pytest.mark.parametrize("command", [
    "echo" + " " * LENGTH + "x; git push origin main",
    "\n" * LENGTH + "git push origin main",
    "cat approve.py" + "\n" * LENGTH + "python approve.py a.md",
    "find " * (LENGTH // 5) + "; git push origin main",
    "cat <<'E'\n" + " " * LENGTH + "x\nE\ngit push origin main",
    "git commit" + " " * LENGTH + "<<'E'\nx\nE\ngit push origin main",
    "git -C . push;" * 1200 + "git push origin main",
    "git -C . merge main;" * 800 + "git push origin main",
    "git pull origin;" * 1200 + "git push origin main",
], ids=["spaces", "empty lines", "empty lines before approve.py", "find", "heredoc body", "commit", "many pushes", "many merges", "many pulls"])
def test_a_long_command_is_blocked_in_time(command, tool):
    start = time.monotonic()
    decision = decide({"tool_name": tool, "tool_input": {"command": command}, "cwd": "."}, Path("."))
    assert decision.block
    assert time.monotonic() - start < 25  # the hook has 60 seconds
