"""The merge guard lets one plain `git -C <folder> push <remote> <src>:<dst>` through when no side is main or master, and
a bare branch name when git in that folder cannot send it to main or master."""
from __future__ import annotations

import os
import subprocess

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


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, stdin=subprocess.DEVNULL)


def _make_repo(tmp_path, monkeypatch, *branches):
    """A repository in `tmp_path / "repo"` on `main`, with a remote `origin`, a branch `work` and the given branches."""
    # the push settings of the person who runs the tests must not decide the result
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "--allow-empty", "-m", "first")
    _git(repo, "remote", "add", "origin", "../remote")
    for branch in ("work", *branches):
        _git(repo, "branch", branch)
    return repo


# BP-1
@SHELLS
@pytest.mark.parametrize("command", [
    "git -C repo push origin work",
    "git -C repo push -u origin work",
    "git -C repo push --quiet origin work feat/x",
    "git -C repo push origin work a:b",
])
def test_bp_1_bare_name_of_a_work_branch_is_no_touch(tmp_path, monkeypatch, command, powershell):
    _make_repo(tmp_path, monkeypatch, "feat/x")
    assert find_touches(command, tmp_path, powershell) == []


# BP-1
@SHELLS
def test_bp_1_written_out_destinations_run_no_git(tmp_path, monkeypatch, powershell):
    def no_git(*args, **kwargs):
        raise AssertionError("git was run")

    monkeypatch.setattr("zavisha_core.merge_click.subprocess.run", no_git)
    assert find_touches("git -C repo push origin a:b c:d", tmp_path, powershell) == []


# BP-2
@SHELLS
@pytest.mark.parametrize("command", [
    "git -C repo push origin HEAD",
    "git -C repo push origin heads/work",
    "git -C repo push origin refs/heads/work",
    "git -C repo push origin missing",
    "git -C repo push origin work missing",
    "git -C repo push origin v1",
    "git -C repo push origin feat",
    "git -C repo push origin alias",
    "git -C missing push origin work",
    "git -C repo push work",
])
def test_bp_2_ref_that_is_no_plain_local_branch_is_a_touch(tmp_path, monkeypatch, command, powershell):
    repo = _make_repo(tmp_path, monkeypatch, "feat/x")
    _git(repo, "tag", "v1")
    _git(repo, "symbolic-ref", "refs/heads/alias", "refs/heads/main")
    assert find_touches(command, tmp_path, powershell)


# BP-2
@SHELLS
def test_bp_2_unknown_hook_folder_is_a_touch(tmp_path, monkeypatch, powershell):
    _make_repo(tmp_path, monkeypatch)
    monkeypatch.chdir(tmp_path)  # the folder of the process must not stand in for the missing one
    assert find_touches("git -C repo push origin work", None, powershell)


# BP-2
@SHELLS
@pytest.mark.parametrize("settings", [
    {"push.default": "upstream", "branch.work.merge": "refs/heads/main"},
    {"remote.origin.push": "refs/heads/work:refs/heads/main"},
    {"remote.origin.mirror": "true"},
    # git takes a hand-written short value too and pushes to main
    {"push.default": "upstream", "branch.work.merge": "main"},
    {"push.default": "upstream", "branch.work.merge": "heads/main"},
], ids=["upstream", "remote-push", "mirror", "upstream-short", "upstream-heads"])
def test_bp_2_config_that_sends_the_push_to_main_is_a_touch(tmp_path, monkeypatch, settings, powershell):
    repo = _make_repo(tmp_path, monkeypatch)
    for key, value in settings.items():
        _git(repo, "config", key, value)
    assert find_touches("git -C repo push origin work", tmp_path, powershell)
