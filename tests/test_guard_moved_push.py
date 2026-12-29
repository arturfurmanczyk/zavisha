"""The merge guard lets one plain `git -C <folder> push <remote> <src>:<dst>` through when no side is main or master."""
from __future__ import annotations

import pytest

from zavisha_core.merge_click import find_touches

SHELLS = pytest.mark.parametrize("powershell", [False, True], ids=["bash", "powershell"])

ALLOWED = [
    "git -C ../other push origin 5e718a2:refs/heads/change/x",
    "git -C C:/a/b push origin change/x:change/x",
    "git -C /c/a push -u origin feat/y:feat/y",
    "git -C ../other push --quiet origin HEAD:feat/y",
    "git -C ../other push origin a:b c:d",
]

STOPPED = [
    "git -C ../other push origin change/x",
    "git -C ../other push origin x:main",
    "git -C ../other push origin main:x",
    "git -C ../other push origin x:refs/heads/master",
    "git -C ../other push origin x:heads/Main",
    "git -C ../other push origin x:HEAD",
    "git -C ../other push origin x:heads/head",
    "git -C ../other push origin :x",
    "git -C ../other push origin x:",
    "git -C ../other push origin :",
    "git -C ../other push origin",
    "git -C ../other push",
    "git -C ../other push origin +x:y",
    "git -C ../other push --force origin x:y",
    "git -C ../other push --all origin",
    "git -C ../other push --mirror origin x:y",
    "git -C ../other push ../main x:y",
    "git -C ../other -c a=b push origin x:y",
    "git -C $D push origin x:y",
    "GIT_DIR=x git -C ../other push origin x:y",
    "git -C ../other push origin x:y; git push origin main",
    "git -C ../other push origin x:y && git -C ../other push",
    "git -C ../other push origin x:a..b",
    "git -C ../other push origin x:a//b",
    "git -C ../other push origin x:a/",
    "git -C ../other push origin x:y:z",
    "git -C ../other push origin x:refs/heads/*",
    "git -C ../other push origin x:y\ngit push origin main",
]


# MP-1
@SHELLS
@pytest.mark.parametrize("command", ALLOWED)
def test_mp_1_plain_push_of_work_branches_is_no_touch(tmp_path, command, powershell):
    assert find_touches(command, tmp_path, powershell) == []


# MP-2
@SHELLS
@pytest.mark.parametrize("command", STOPPED)
def test_mp_2_any_other_moved_push_is_still_a_touch(tmp_path, command, powershell):
    assert find_touches(command, tmp_path, powershell)
