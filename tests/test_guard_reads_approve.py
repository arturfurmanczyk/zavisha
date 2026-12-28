"""Reading approve.py (grep, cat, head, ...) is not an approval; running it, or anything that could, still is."""
from __future__ import annotations

import pytest

from fakes.project import init_zavisha
from zavisha_core.guard import decide


def _blocked(command: str, root, tool: str = "Bash") -> bool:
    init_zavisha(root)
    return decide({"tool_name": tool, "tool_input": {"command": command}}, root).block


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


# GR-1: a backslash that hides no separator or quote changes nothing
@pytest.mark.parametrize("command", [
    r"Get-Content plugins\zavisha\scripts\approve.py",
    r'Select-String "status\|approved" plugins\zavisha\scripts\approve.py',
])
@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_gr_1_backslashes_in_paths_and_patterns_are_allowed(tmp_path, command, tool):
    assert _blocked(command, tmp_path, tool) is False


# GR-2: one harmless `echo` by the Bash rules, a separate python command in PowerShell
@pytest.mark.parametrize("command", [
    r"echo x\; python scripts/approve.py x.md --by me",
    r"echo x\| python scripts/approve.py x.md --by me",
    r"echo x\& python scripts/approve.py x.md --by me",
    'echo x\\\npython scripts/approve.py x.md --by me',
    r'echo "a\"; python scripts/approve.py x.md --by me # "',
    'echo "a\u201d; python scripts/approve.py x.md --by me; echo \u201cb"',
    "echo @'\nit's\n'@; python scripts/approve.py x.md --by me; echo '",
    "rg --% ' | python scripts/approve.py x.md --by me '",
])
def test_gr_2_text_powershell_reads_as_another_command_is_blocked(tmp_path, command):
    assert _blocked(command, tmp_path, "PowerShell") is True


# GR-2: the shell ends a comment at the line end and knows $'...'; the guard must not see one quoted text there
@pytest.mark.parametrize("command", [
    "cat approve.py # it's\npython scripts/approve.py a.md\n# '",
    "echo $'\\'' ; python scripts/approve.py a.md #'",
])
@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_gr_2_a_hidden_second_command_is_blocked(tmp_path, command, tool):
    assert _blocked(command, tmp_path, tool) is True


@pytest.mark.parametrize("command", [
    "cat 'approve.py'#'\npython scripts/approve.py a.md\n#'",
    "cat,/../scripts/approve.py a.md",
    'rg "x"--pre=python approve.py',
    "rg x \recho --pre python approve.py",
    "sed -n 1p \recho -i approve.py",
    "l\\s approve.py",
    'rg "$$--pre=python" approve.py',
    "sed -n 1p ]-i approve.py",
    "rg ]--pre=python approve.py",
    "rg $x--pre=python y approve.py",
    "sed -n 1p ?i approve.py",
])
@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_gr_2_hidden_words_and_names_are_blocked(tmp_path, command, tool):
    assert _blocked(command, tmp_path, tool) is True


# GR-1: a variable or a pattern can only add an option, and these commands have none that writes or runs a program
@pytest.mark.parametrize("command", [
    'cat "$CLAUDE_PLUGIN_ROOT/scripts/approve.py"',
    "grep -n main $R/scripts/approve.py",
    "Get-Content $env:CLAUDE_PLUGIN_ROOT/scripts/approve.py",
    "grep -n approve.py *.md",
])
def test_gr_1_variables_and_patterns_in_plain_reads_are_allowed(tmp_path, command):
    assert _blocked(command, tmp_path) is False
