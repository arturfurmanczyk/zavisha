"""Reading approve.py (grep, cat, head, ...) is not an approval; running it, or anything that could, still is."""
from __future__ import annotations

import pytest

from fakes.project import init_zavisha
from zavisha_core.guard import decide


def _blocked(command: str, root) -> bool:
    init_zavisha(root)
    return decide({"tool_name": "Bash", "tool_input": {"command": command}}, root).block


# GR-1
@pytest.mark.parametrize("command", [
    'grep -rn -i "approved" scripts/approve.py | head -40; sed -n 1,130p skills/approve/SKILL.md',
    'cd /c/x/zavisha/1.16.0 && grep -n "status" scripts/approve.py 2>/dev/null | cut -c1-200',
    "cat plugins/zavisha/scripts/approve.py",
    "sed -n 1,130p scripts/approve.py",
    "sed -n 5p scripts/approve.py 2>&1",
])
def test_gr_1_reading_the_approval_script_is_allowed(tmp_path, command):
    assert _blocked(command, tmp_path) is False


# GR-2
@pytest.mark.parametrize("command", [
    "uv run --script scripts/approve.py x.md --by me",
    "cat scripts/approve.py | python",
    "grep x y; python scripts/approve.py x.md",
    "cat approve.py > other.py",
    "echo $(python approve.py x.md)",
    "sed -n 1e approve.py",
    "sed -i s/a/b/ approve.py",
    "rg --pre python x approve.py",
    "ls | xargs python approve.py",
    "sed -n 1,5p -i approve.py",
    "sed -n 1,5e approve.py",
    "cat approve.py | sed -n 5",  # a line number alone, with nothing after it, is no print script
    "./cat approve.py",
    "X=1 cat approve.py",
    'cat "approve.py',
])
def test_gr_2_running_or_writing_is_still_blocked(tmp_path, command):
    assert _blocked(command, tmp_path) is True
