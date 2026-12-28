"""A PowerShell variable or string that is not invoked is a value, not a hidden command name; an invoked one still counts."""
from __future__ import annotations

import pytest

from zavisha_core.merge_click import find_touches

VALUES = [
    '$null | codex exec "review main"',
    '$p = 1; "exit=$LASTEXITCODE"; git merge-base main HEAD',
    '$r = "a"; $out = "$r/b"; git log main',
    'git status; "main: $(git rev-parse main)"',
    '$f = "x"; "$f main"; git status',
    'git diff main; "exit $LASTEXITCODE"',
    '"--- $((Get-Date).Year) main"; git status',
]
INVOKED = [
    "& $x push origin main",
    '& "git" push origin main',
    "&$x push origin main",
    '$x="git"; &  $x push origin main',
    '$x="git";\n& $x push origin main',
    "& `\n$x push origin main",
    "& `\r\n$x push origin main",
    "&\n$x push origin main",
    "& ($x) push origin main",
    ". $x push origin main",
    ". `\n$x push origin main",
    "if (1) { & $x push origin main }",
    '$s=[scriptblock]::Create("g"+"it push origin main"); $s.Invoke()',
    '"g" + "it push origin main" | iex',
    '& "gi$(1)t" push origin main',
]
# an assignment glued to a command runs that command
GLUED = [
    "$x=git push origin main",
    "$x=$y=git push origin main",
    "$x= . $y push origin main",
    "${x}=git push origin main",
    "$x= git push origin main",
    "$x= & $y push origin main",
    "$x=1; $y=git push origin main",
    "$x=[string](. $y push origin main)",
    "$x=[int]$y=git push origin main",
    "$x=7z; git log main",
]
# an assignment glued to a plain value runs nothing
GLUED_VALUES = [
    "$x=1; git log main",
    '$x= "a"; git status',
    '$x= "a"; git log main',
    '$x="a"; git log main',
    "$x= 1; git log main",
    "$x=-1.5; git log main",
    "$x=10mb; git log main",
    "$x=[int]1; git log main",
    "$x=$y=1; git log main",
    "$x=$true; git log main",
]


# PV-1
@pytest.mark.parametrize("command", VALUES)
def test_pv_1_a_value_that_is_not_invoked_is_not_stopped(command):
    assert find_touches(command, None, powershell=True) == [], command


# PV-1
@pytest.mark.parametrize("command", GLUED_VALUES)
def test_pv_1_an_assignment_glued_to_a_value_is_not_stopped(command):
    assert find_touches(command, None, powershell=True) == [], command


# PV-2
@pytest.mark.parametrize("command", INVOKED)
def test_pv_2_an_invoked_value_is_still_stopped(command):
    assert find_touches(command, None, powershell=True), repr(command)


# PV-2
@pytest.mark.parametrize("command", GLUED)
def test_pv_2_an_assignment_glued_to_a_command_is_still_stopped(command):
    assert find_touches(command, None, powershell=True), command


# PV-2: Bash runs a variable or a quoted string at a command position
@pytest.mark.parametrize("command", ["$x push origin main", '"$x" push origin main', "git status; $x push origin main"])
def test_pv_2_bash_is_unchanged(command):
    assert find_touches(command, None, powershell=False), command
