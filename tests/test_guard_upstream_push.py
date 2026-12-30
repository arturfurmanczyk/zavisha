"""The merge guard stops a push from a work branch that git config would send to main or master."""
from __future__ import annotations

import os
import subprocess

import pytest

from zavisha_core.merge_click import ANY, find_touches

SHELLS = pytest.mark.parametrize("powershell", [False, True], ids=["bash", "powershell"])


def _git(folder, *args):
    subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repository on branch `work` whose upstream is main on origin."""
    # the push settings of the machine that runs the tests must not decide the result
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    folder = tmp_path / "repo"
    folder.mkdir()
    _git(folder, "init", "-q", "-b", "work")
    _git(folder, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x")
    _git(folder, "remote", "add", "origin", "../nowhere.git")
    _git(folder, "config", "branch.work.remote", "origin")
    _git(folder, "config", "branch.work.merge", "refs/heads/main")
    return folder


def _touch(command, folder, powershell):
    return bool(find_touches(command, folder, powershell))


# UP-1
@SHELLS
@pytest.mark.parametrize("default", ["upstream", "tracking"])
@pytest.mark.parametrize("command", [
    "git push", "git push origin", "git push origin work", "git push -u origin work", "git push origin refs/heads/work",
    "git push origin heads/work", "git push --repo=origin", "git push -o x origin",
])
def test_up_1_push_to_the_upstream_main_is_a_touch(repo, command, default, powershell):
    _git(repo, "config", "push.default", default)
    assert _touch(command, repo, powershell)


# UP-1
@SHELLS
@pytest.mark.parametrize("default", ["upstream", "tracking"])
@pytest.mark.parametrize("branch", ["main", "master"])
def test_up_1_the_touch_names_the_upstream_branch(repo, branch, default, powershell):
    _git(repo, "config", "push.default", default)
    _git(repo, "config", "branch.work.merge", f"refs/heads/{branch}")
    (touch,) = find_touches("git push", repo, powershell)
    assert touch.kind == "push" and touch.targets == frozenset({branch})


# UP-1
@SHELLS
def test_up_1_branch_names_keep_their_dots_case_and_letters(repo, powershell):
    name = "Zmiana/v1.merge-ż"
    _git(repo, "switch", "-q", "-c", name)
    _git(repo, "config", "push.default", "upstream")
    _git(repo, "config", f"branch.{name}.merge", "refs/heads/main")
    assert _touch("git push", repo, powershell)
    assert _touch(f"git push origin {name}", repo, powershell)
    assert not _touch("git push origin other", repo, powershell)


# UP-1: the number of a redirect is not a refspec
@SHELLS
@pytest.mark.parametrize("default", ["upstream", "tracking"])
@pytest.mark.parametrize("command", [
    "git push 2>&1", "git push origin 2>&1", "git push -u origin 2>&1", "git push origin 2>/dev/null",
    "git push origin 2> err.txt", "git push origin 2>&1 | tail -3", "git push origin work 2>&1",
    'bash -c "git push origin 2>&1"', 'bash -c "git push origin" 2>&1',
])
def test_up_1_a_redirect_does_not_hide_the_push(repo, command, default, powershell):
    _git(repo, "config", "push.default", default)
    assert [t.targets for t in find_touches(command, repo, powershell)] == [frozenset({"main"})]


# UP-2: `2 >` is a branch named 2 and a redirect of the output, unlike `2>`
@SHELLS
@pytest.mark.parametrize("command", [
    "git push origin HEAD 2>&1", "git push origin work:work 2>&1", "git push --tags 2>&1",
    "git push origin --tags 2>&1", "git push origin 2 > out.txt",
])
def test_up_2_a_redirect_adds_no_touch(repo, command, powershell):
    _git(repo, "config", "push.default", "upstream")
    assert not _touch(command, repo, powershell)


# UP-2
@SHELLS
@pytest.mark.parametrize("command", [
    "git push origin HEAD", "git push origin @", "git push origin +work", "git push origin work:work",
    "git push origin work:feat/x", "git push --tags",
])
def test_up_2_a_push_that_skips_the_upstream_is_no_touch(repo, command, powershell):
    _git(repo, "config", "push.default", "upstream")
    assert not _touch(command, repo, powershell)


# UP-2
@SHELLS
@pytest.mark.parametrize("command", ["git push", "git push origin work"])
def test_up_2_an_upstream_that_is_a_work_branch_is_no_touch(repo, command, powershell):
    _git(repo, "config", "push.default", "upstream")
    _git(repo, "config", "branch.work.merge", "refs/heads/work")
    assert not _touch(command, repo, powershell)


# UP-3
@SHELLS
@pytest.mark.parametrize("default", [None, "simple", "current"])
@pytest.mark.parametrize("command", ["git push", "git push origin", "git push origin work"])
def test_up_3_other_push_defaults_ignore_the_upstream(repo, command, default, powershell):
    if default is not None:
        _git(repo, "config", "push.default", default)
    assert not _touch(command, repo, powershell)


# UP-4
@SHELLS
@pytest.mark.parametrize("key,value,command,expected", [
    ("push", "refs/heads/work:refs/heads/main", "git push", True),
    ("push", "refs/heads/work:refs/heads/main", "git push origin", True),
    ("push", "refs/heads/work:refs/heads/main", "git push origin work", True),
    ("push", "refs/heads/work:refs/heads/main", "git push origin work:x", False),
    ("push", "refs/heads/work:refs/heads/main", "git push origin work:x 2>&1", False),
    ("push", "refs/heads/*:refs/heads/*", "git push", True),
    ("push", "+refs/heads/*:refs/heads/*", "git push", True),
    ("push", "refs/tags/*:refs/tags/*", "git push", False),
    ("push", "+refs/tags/*:refs/tags/*", "git push", False),
    ("mirror", "true", "git push", True),
    ("mirror", "false", "git push", False),
])
def test_up_4_push_settings_of_the_remote(repo, key, value, command, expected, powershell):
    _git(repo, "config", f"remote.origin.{key}", value)
    touches = find_touches(command, repo, powershell)
    assert [t.targets for t in touches] == ([ANY] if expected else [])


# UP-5
@SHELLS
@pytest.mark.parametrize("command,expected", [
    ("git push", True), ("git push origin", True), ("git push origin work", False),
    ("git push origin 2>&1", True), ("git push origin work 2>&1", False),
])
def test_up_5_matching_pushes_every_common_branch(repo, command, expected, powershell):
    _git(repo, "config", "push.default", "matching")
    assert _touch(command, repo, powershell) is expected


# UP-5
@SHELLS
def test_up_5_a_config_that_cannot_be_read_is_a_touch(repo, powershell):
    (repo / ".git" / "config").write_text("[broken", encoding="utf-8")
    assert _touch("git push", repo, powershell)


# UP-5: the broken file above also hides the branch, so here only the config call fails
@SHELLS
@pytest.mark.parametrize("failure", ["exit", "timeout", "os_error"])
def test_up_5_a_failed_config_call_alone_is_a_touch(repo, monkeypatch, failure, powershell):
    real = subprocess.run

    def run(args, **kwargs):
        if "config" not in args:
            return real(args, **kwargs)
        if failure == "timeout":
            raise subprocess.TimeoutExpired(args, 10)
        if failure == "os_error":
            raise OSError("no git")
        return subprocess.CompletedProcess(args, 128, "", "fatal")

    monkeypatch.setattr(subprocess, "run", run)
    assert [t.targets for t in find_touches("git push origin work", repo, powershell)] == [ANY]


# UP-1: a trailing shell comment is not a list of refspecs
@SHELLS
@pytest.mark.parametrize("default", ["upstream", "tracking", "matching"])
@pytest.mark.parametrize("command", [
    "git push # publish", "git push origin # publish the branch", "git push origin #publish a:b",
    "git push -u origin # done", 'bash -c "git push origin # publish"',
])
def test_up_1_a_trailing_comment_does_not_hide_the_push(repo, command, default, powershell):
    _git(repo, "config", "push.default", default)
    assert _touch(command, repo, powershell)


# UP-2
@SHELLS
@pytest.mark.parametrize("command", ["git push --tags # release", "git push origin work:work # keep the name"])
def test_up_2_a_comment_does_not_block_a_harmless_push(repo, command, powershell):
    _git(repo, "config", "push.default", "upstream")
    assert not _touch(command, repo, powershell)


# UP-3: git reads more than `true` as true; an empty value is false
@pytest.mark.parametrize("line, touched", [
    ("\tmirror = yes\n", True), ("\tmirror = on\n", True), ("\tmirror = 1\n", True), ("\tmirror\n", True),
    ("\tmirror = false\n", False), ("\tmirror =\n", False),
])
def test_up_3_every_spelling_of_a_true_mirror(repo, line, touched):
    with (repo / ".git" / "config").open("a", encoding="utf-8") as config:
        config.write('[remote "backup"]\n\turl = ../backup.git\n' + line)
    assert _touch("git push backup", repo, False) is touched


# UP-1: a tag named like the branch makes git report the branch as heads/work
def test_up_1_a_tag_with_the_name_of_the_branch(repo):
    _git(repo, "config", "push.default", "upstream")
    _git(repo, "tag", "work")
    assert _touch("git push", repo, False)
