"""A push or merge blocked because of a `cd` before it: the message suggests the `git -C` form when that form passes."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from zavisha_core import merge_click

GIT = shutil.which("git")
HINT_RE = re.compile(r"The (push|merge) passes without a click when it is its own command: `([^`]+)` "
                     r"\(run the rest separately\)\.( Leave out GIT_SSH_COMMAND\.)?\Z")


def _git(repo: Path, *args: str) -> None:
    subprocess.run([GIT, "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                   capture_output=True)


@pytest.fixture
def repo(tmp_path) -> Path:
    """A real repository on `main`, with branch `work` checked out in "<tmp>/wt" and `side` in "<tmp>/space dir"."""
    if GIT is None:
        pytest.skip("git is not installed")
    r = tmp_path / "repo"
    r.mkdir()
    subprocess.run([GIT, "init", "-q", "-b", "main", str(r)], check=True)
    _git(r, "commit", "-q", "--allow-empty", "-m", "x")
    _git(r, "worktree", "add", "-q", "-b", "work", str(tmp_path / "wt"))
    _git(r, "worktree", "add", "-q", "-b", "side", str(tmp_path / "space dir"))
    (tmp_path / "empty.jsonl").write_text("", encoding="utf-8")
    return r


def run(command: str, repo: Path, tool: str = "Bash"):
    return merge_click.check(command, str(repo.parent / "empty.jsonl"), repo, repo, tool)


def assert_suggests(command: str, repo: Path, expected: str, tool: str = "Bash", dropped: bool = False) -> None:
    d = run(command, repo, tool)
    assert d is not None and d.block and not d.allow, command
    m = HINT_RE.search(d.reason)
    assert m, (command, d.reason)
    assert m[2] == expected and m[1] in expected.split() and bool(m[3]) == dropped
    assert run(m[2], repo, tool) is None, m[2]


# BH-1
@pytest.mark.parametrize("command,call,dropped", [
    ("cd {wt} && git push origin work", "push origin work", False),
    ("cd {wt} && git merge --ff-only other 2>&1 | tail -3; git status", "merge --ff-only other", False),
    ("cd {wt}; GIT_SSH_COMMAND=ssh git push origin work; git status", "push origin work", True),
    ("cd {wt}; GIT_SSH_COMMAND='ssh -i key' git push origin work", "push origin work", True),
    ("cd {wt} && git push origin work > push.log 2>&1", "push origin work", False),
    ("cd {wt} && git push origin work 2>/dev/null", "push origin work", False),
    ('cd {wt} && git commit -m "one, two" && git push origin work', "push origin work", False),
])
def test_bh1_bash_suggests_a_form_that_passes(repo, command, call, dropped):
    wt = (repo.parent / "wt").as_posix()
    assert_suggests(command.format(wt=wt), repo, f"git -C {wt} {call}", dropped=dropped)


# BH-1
def test_bh1_relative_folder_and_folder_with_a_space(repo):
    assert_suggests("cd ../wt && git push origin work", repo, "git -C ../wt push origin work")
    assert_suggests('cd "../space dir" && git merge other', repo, 'git -C "../space dir" merge other')


# BH-1
def test_bh1_powershell_set_location(repo):
    wt = repo.parent / "wt"
    assert_suggests(f'Set-Location "{wt}"; git status; git push -u origin work', repo,
                    f"git -C {wt.as_posix()} push -u origin work", tool="PowerShell")


# BH-1
@pytest.mark.skipif(os.name != "nt", reason="only Git Bash on Windows reads /c/x as c:/x")
def test_bh1_git_bash_drive_folder(repo):
    wt = (repo.parent / "wt").as_posix()
    drive, rest = wt[0].lower(), wt[2:]
    assert_suggests(f"cd /{drive}{rest} && git push origin work", repo, f"git -C {drive}:{rest} push origin work")


# BH-2
@pytest.mark.parametrize("command", [
    "cd {wt} && git push origin main", "cd {wt} && git push origin work:main", "cd {wt} && git merge main",
    "cd {wt} && git push origin work && git push origin main",
    "cd {main} && git merge x",
    "cd {wt} && git push",
    "cd {wt} && git switch main && git merge work",
    "cd {wt} && cd ../repo && git merge work", "cd {wt} && git status; pushd ../repo; git merge work",
    "cd {wt} && git push origin work && git push origin side",
    "cd {wt}-missing && git push origin work",
    "cd {wt} && FOO=1 git push", "cd {wt} && FOO=1 git push origin work",
    "cd {wt} && GIT_SSH_COMMAND=ssh FOO=1 git push origin work",
    "cd {wt} && git push origin work; echo $(date)",
    "cd {wt} && git push origin work; echo " + "x" * 2000,
    # words that the shell or `_split` would change
    "cd {wt} && git push origin $branch", "cd {wt} && git push origin work,side",
    "cd {wt} && git push origin work{{,x}}", "cd {wt} && git push origin work >log side",
])
def test_bh2_no_suggestion_and_the_block_stays(repo, command):
    command = command.format(wt=(repo.parent / "wt").as_posix(), main=repo.as_posix())
    d = run(command, repo)
    assert d is not None and d.block and not d.allow, command
    assert "passes without a click" not in d.reason, command


# BH-2
def test_bh2_the_length_limit_is_exactly_2000_characters(repo):
    longest = "cd ../wt && git push origin work; echo ".ljust(2000, "x")
    assert_suggests(longest, repo, "git -C ../wt push origin work")
    d = run(longest + "x", repo)
    assert d is not None and d.block and not d.allow
    assert "passes without a click" not in d.reason


# BH-2
def test_bh2_no_suggestion_after_a_slow_scan(repo, monkeypatch):
    command = "cd ../wt && git push origin work"
    assert HINT_RE.search(run(command, repo).reason)
    monkeypatch.setattr(merge_click, "HINT_MAX_SCAN_S", 0.0)
    d = run(command, repo)
    assert d.block and "passes without a click" not in d.reason


# BH-3
def test_bh3_an_error_in_the_suggestion_keeps_the_plain_block(repo, monkeypatch):
    command = "cd ../wt && git push origin work"
    calls = []

    def boom(*args):
        calls.append(args)
        raise RuntimeError("boom")

    monkeypatch.setattr(merge_click, "_moved_hint", boom)
    d = run(command, repo)
    assert calls and d is not None and d.block and not d.allow
    assert d.reason == merge_click.REASON_NO_CLICK.format(target="main or master", label="Merge into main",
                                                          label_pl="Scal do main", line=command)
