"""The merge guard lets a command through that only reads and lists branches naming main or master, and still counts one
that does anything else next to the listing."""
from __future__ import annotations

import pytest

from zavisha_core.merge_click import find_touches

both_shells = pytest.mark.parametrize("ps", [False, True], ids=["bash", "powershell"])


@both_shells
@pytest.mark.parametrize("command", [
    "git branch --merged main",
    "git branch -vv --no-merged main",
    "git branch -v --list main claude/a claude/b; git status --short",
    'git worktree list; echo; git log --oneline -8 main; echo "== x"; git branch --contains f19ee6c; '
    "git branch --merged main; git remote -v",
    "git status --short; git diff --stat main...HEAD | tail -50; git branch -vv --no-merged main",
    "cd ../x && git branch -a --merged=main 2>&1 | head -5",
    "git -C ../x branch --list master",
])
def test_bl_1_reading_and_listing_is_no_touch(command, ps, tmp_path):
    assert find_touches(command, tmp_path, ps) == []


@both_shells
@pytest.mark.parametrize("command", [
    "git branch --merged main 2>/dev/null; git status",
    "git branch --merged main\ngit remote",
    'echo ""; git log --format=%h,%s; git branch --merged main | grep "#85"',
])
def test_bl_1_redirects_newlines_commas_and_empty_words_are_read(command, ps, tmp_path):
    assert find_touches(command, tmp_path, ps) == []


@both_shells
@pytest.mark.parametrize("command", [
    "git branch --merged main | xargs git branch -D",
    "git branch --merged main; git branch -D main",
    "for b in $(git branch --merged main); do git branch -D $b; done",
    "git branch --merged main > list.txt",
    "git branch --merged main | sh",
    "git branch --merged main -d",
    "git branch -v main",
    "git branch --sort=refname main",
    "git branch -f main HEAD --list",
    "git branch --merged main && git push origin main",
    "git branch --merged main; git log --output=x main",
    "git -c core.pager=x branch --merged main",
    "git branch --merged main & git branch -D main",
])
def test_bl_2_anything_else_is_a_touch(command, ps, tmp_path):
    assert find_touches(command, tmp_path, ps)


@both_shells
@pytest.mark.parametrize("command", [
    # a quote in a comment, or after the PowerShell stop-parsing token, hides the next line from the word split
    "git branch --merged main # '\ngit push origin main # '",
    "git branch --merged main; echo --% '\ngit push origin main --% '",
    # the word split drops the empty folder and cuts the other one at the comma, so `push` looks like something else
    'git branch --merged main; git -C "" push log main',
    "git branch --merged main; git -C x,status push origin main",
    "git branch --merged main; git log --outpu=x main",
])
def test_bl_2_a_hidden_write_is_a_touch(command, ps, tmp_path):
    assert find_touches(command, tmp_path, ps)
