"""Reading a background task's output or a saved tool result is allowed although the path names the session; writing
there, or anything that could, is still blocked (a task output can be a link to a transcript with approval clicks)."""
from __future__ import annotations

import pytest

from fakes.project import init_zavisha
from zavisha_core.guard import decide

SID = "0f0e0d0c-1111-4222-8333-444455556666"
TASK = f"C:/Users/x/AppData/Local/Temp/claude/0a1b/{SID}/tasks/b2ydk5dro.output"
RESULT = f"/c/Users/x/.claude/projects/C--x/{SID}/tool-results/bkxtp2e39.txt"


def _decision(command: str, root, tool: str = "Bash"):
    init_zavisha(root)
    transcript = root.parent / "projects" / "C--x" / f"{SID}.jsonl"
    return decide({"tool_name": tool, "session_id": SID, "transcript_path": str(transcript),
                   "tool_input": {"command": command}}, root)


# RO-1
@pytest.mark.parametrize("command", [
    f'cat "{TASK}"',
    f"cat {TASK} | tail -30",
    f"tail -c 200 {TASK} 2>/dev/null; git status --short; git log --oneline -3",
    f"grep -aE 'passed|failed' '{TASK}' | head -5",
    f"sed -n 1,40p {RESULT}",
    f"cat {TASK} && git -C ../other diff --stat",
    f"cat {TASK} {RESULT}",
    f"cat {TASK} 2> /dev/null",
    f"grep -E \"passed|failed$\" {TASK}",
])
def test_ro_1_plain_reads_are_allowed(tmp_path, command):
    assert _decision(command, tmp_path).block is False


# RO-1: backslashes in a quoted Windows path, in both tools
@pytest.mark.parametrize("tool, command", [
    ("PowerShell", "Get-Content '{}'".format(TASK.replace("/", "\\"))),
    ("Bash", "cat '{}'".format(TASK.replace("/", "\\"))),
])
def test_ro_1_windows_paths_are_allowed(tmp_path, tool, command):
    assert _decision(command, tmp_path, tool).block is False


# RO-2: everything that writes, runs another program or hides what it does
@pytest.mark.parametrize("command", [
    f"echo x >> {TASK}",
    f"echo x | tee -a {TASK}",
    f"cat x > {RESULT}",
    f"cp x {TASK}",
    f"ln -s y {TASK}",
    f"rm {TASK}",
    f"sed -i s/a/b/ {TASK}",
    f"cat {TASK}; echo x >> $_",
    f"cat {TASK}; tee -a $_",
    f"grep -l '' {TASK} | xargs tee -a",
    f"python -c \"open('{TASK}','a')\"",
    f"O={TASK}; echo x >> $O",
    f"O={TASK}; cat $O",  # a variable could be used to write later in the command
    f"cat $(echo {TASK})",
    f"cat {TASK} | python",
    f"cat {TASK} | bash",
    f"cat {TASK}; git log --output={TASK}",
    f"cat {TASK}; git diff --outpu {TASK}",
    f"cat {TASK}; git -c alias.log='!tee -a x' log",
    f"cat {TASK}; git commit -m x",
    f"rg --pre python x {TASK}",
    f"cat {TASK} &> {RESULT}",
    f"cat <{TASK}",
    f"cat {TASK} 2>/dev/null>x",
])
def test_ro_2_anything_else_is_still_blocked(tmp_path, command):
    assert _decision(command, tmp_path).block is True


# RO-3: the other session records stay closed to reading too
@pytest.mark.parametrize("path", [
    f"/c/Users/x/.claude/projects/C--x/{SID}.jsonl",
    f"/c/Users/x/.claude/projects/C--x/{SID}/subagents/agent-a1.jsonl",
    f"C:/Users/x/AppData/Local/Temp/claude/0a1b/{SID}/tasks/../../x.jsonl",
    f"{TASK}.jsonl",
    f"{TASK}/../../../x",
    f"C:/t/{SID}/tasks/*",
    f"C:/t/{SID}/tasks",
    f"{RESULT} .zavisha/state/approval-clicks.jsonl",
    f"{TASK} {SID}",
])
def test_ro_3_other_records_are_still_blocked(tmp_path, path):
    assert _decision(f"cat {path}", tmp_path).block is True


# RO-4
def test_ro_4_the_message_says_how_to_read_an_output(tmp_path):
    reason = _decision(f"python x.py {TASK}", tmp_path).reason
    assert "Read tool" in reason and "tasks/<id>.output" in reason


# RO-5: text that the shell cuts into other commands or words than the guard does
@pytest.mark.parametrize("command", [
    f"cat {TASK} # it's\ncp evil {TASK}\n# '",
    f"echo $'\\'' ; rm {TASK} #'",
    f"git diff --no-index $'--output={TASK}' a b",
    f"sed -n 1p $'-i' {TASK}",
    f"rg $'--pre' tool a {TASK}",
    f"echo evil2>&1/../{SID}/tasks/b2.output",
    f"git log $x--output={TASK}",
    f'git log "$x--output={TASK}"',
    f"sed -n 1p $x-i {TASK}",
    f"sed -n 1p ?i {TASK}",
    f'git log "-\\\n-output={TASK}"',
    f"git -C x,log -c alias.z='!tee' z {TASK}",
    f"git -C x,log rm {TASK}",
    f"git -C evil diff --no-index {TASK} x",
    f"rg --hostname-bin=x --hyperlink-format=default a {TASK}",
    f'cat {TASK}""/../../x.jsonl',
    f"cat {TASK} *",
    f"cat {TASK}; git log -[i]",
    f"cat {TASK}; git log {{--output=x,-1}}",
    f"cat {TASK}; git log @x",
    f'cat {TASK}; git log "$x"',
    f"cat {TASK}; git log\f--output=x",
])
def test_ro_5_text_the_shell_reads_differently_is_blocked(tmp_path, command):
    assert _decision(command, tmp_path).block is True


@pytest.mark.parametrize("command", [
    f"Get-Content x 2>/dev/null/../../Users/x/{SID}/tasks/b2.output",
    f"git log HEAD\u00a0--output={TASK}",
    f'Get-Content {RESULT}"/../../subagents"/*',
    f"Get-Content {TASK} # it's\nRemove-Item {TASK}\n# '",
])
def test_ro_5_powershell(tmp_path, command):
    assert _decision(command, tmp_path, "PowerShell").block is True


# RO-6: glued quotes, a lone carriage return, a command name only the guard takes for a read
@pytest.mark.parametrize("command", [
    f'sed -n 1p "x"-i {TASK}',
    f'rg "x"--pre=tool {TASK}',
    f"sed -n 1p \recho -i {TASK}",
    f"rg x \recho --pre tool {TASK}",
    f"cat,/../evil.sh {TASK}",
    f'sed -n 1p {TASK} ."-i"',
    f'sed -n 1p {TASK} .""-i',
    f"l\\s {TASK}",
    f'Get-Content "{RESULT} /../../subagents/*"',
    f'Get-Content "{RESULT};/../../subagents/*"',
])
@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_ro_6_more_hidden_words_are_blocked(tmp_path, command, tool):
    assert _decision(command, tmp_path, tool).block is True


def test_ro_1_an_exit_code_may_be_printed(tmp_path):
    assert _decision(f'cat {TASK}; echo "exit $?"', tmp_path).block is False
