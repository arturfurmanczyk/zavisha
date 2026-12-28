"""The merge guard reads the body of a simple `$( )` inside a string instead of refusing the command."""
from __future__ import annotations

import pytest

from zavisha_core.merge_click import find_touches

# SS-1
ALLOWED = [
    ('echo "$(date)" && git status', False),
    ('n="$(ls docs | wc -l)"; git log --oneline | head -1', False),
    ('echo "$(git log -1 --format="%h %s" $b)"', False),
    ('echo "$(git rev-list --count $A..main)"', False),
    ('"$(Get-Date)"; git status', True),
    ('"sha=$(git rev-parse HEAD)"', True),
]

# SS-2
STOPPED = [
    ('echo "$(git push origin main)"', False),
    ('x="$(echo a; git push origin main)"', False),
    ('echo "$(git push "$r" main)"', False),
    ('echo "$(git push $R main)"', False),
    ('echo "$(case x in x) git push origin main;; esac)"', False),
    ('echo "$(echo ")"; git push origin main)"', False),
    ('echo "$(echo a # )\ngit push origin main)"', False),
    ('echo "$(echo ${x#)}; git push origin main)"', False),
    ('echo "$(G=git; $G push origin main)"', False),
    ('echo "$(\ngit push origin main\n)"', False),
    ('echo "$(echo \\); git push origin main)"', False),
    ('"$(git push origin main)"', True),
    ('"$(echo \u2018)\u2019; git push origin main)"', True),
    ('"$(echo \u201c)\u201d; git push origin main)"', True),
    ('"$(echo ")"; git push origin main)"', True),
]

# SS-2: bodies whose first `)` is not their end, or whose quotes make the outer text read wrongly after it
STOPPED_NOT_SIMPLE = [
    ('echo "$(echo "${x#"a)"}"; git push origin main)"', False),
    ('echo "$(echo "it\'s")"; git push origin main; echo "$(echo "it\'s")"', False),
    ('Write-Host "$(echo @\'\na\'b)\n\'@; git push origin main)"', True),
    ('Write-Host "$(echo --% )\ngit push origin main)"', True),
    # a quoted string that is only a part of a word: the PowerShell lexer does not join the pieces
    ('Write-Output "$(git fetch origin x:ma\'in\')"', True),
    ('Write-Output "$(git fetch origin \'x:ma\'in)"', True),
    ('Write-Output "$(git switch --force-create=\'main\')"', True),
    ('Write-Output "$(git log --format=\' \'; git push origin main; echo x=\'a b\')"', True),
    ('Write-Output "$(git log a,\' \'; git push origin main; echo b,\'a b\')"', True),
]


@pytest.mark.parametrize("command, powershell", ALLOWED)
def test_ss_1_simple_substitution_is_not_stopped(command, powershell):  # SS-1
    assert find_touches(command, None, powershell) == []


@pytest.mark.parametrize("command, powershell", STOPPED)
def test_ss_2_push_in_or_after_substitution_is_stopped(command, powershell):  # SS-2
    assert find_touches(command, None, powershell)


@pytest.mark.parametrize("command, powershell", STOPPED_NOT_SIMPLE)
def test_ss_2_substitution_that_is_not_simple_is_stopped(command, powershell):  # SS-2
    assert find_touches(command, None, powershell)


# SS-2: on a feature branch, the outer text changes branch or folder and the body names no ref
STOPPED_AFTER_MOVE = [
    ('git switch main; echo "$(git push origin)"', False),
    ('git checkout main && echo "$(git merge feature)"', False),
    ('cd ../main-tree; echo "$(git push origin)"', False),
    ('gh pr checkout 5; echo "$(git push origin)"', False),
    ('for i in 1 2; do echo "$(git push origin)"; git switch main; done', False),
    ('bash -c \'git switch main; echo "$(git push origin)"\'', False),
    ('git switch main; Write-Output "$(git push origin)"', True),
    ('Set-Location ../main-tree; Write-Output "$(git push origin)"', True),
]


@pytest.mark.parametrize("command, powershell", STOPPED_AFTER_MOVE)
def test_ss_2_substitution_after_a_branch_or_folder_change_is_stopped(
        command, powershell, tmp_path, monkeypatch):  # SS-2
    monkeypatch.setattr("zavisha_core.merge_click.current_branch", lambda folder: "feature")
    assert find_touches(command, tmp_path, powershell)


@pytest.mark.parametrize("command", [
    'echo "$(git push origin)"',
    'git switch main; echo "$(git log -1)"',
])
def test_ss_1_harmless_substitution_on_a_feature_branch_is_not_stopped(command, tmp_path, monkeypatch):  # SS-1
    monkeypatch.setattr("zavisha_core.merge_click.current_branch", lambda folder: "feature")
    assert find_touches(command, tmp_path, False) == []
