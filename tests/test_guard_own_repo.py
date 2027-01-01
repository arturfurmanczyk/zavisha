"""After the user's click on "Merge into main" a command may name the repository of its own folder (OR-1), and never
another one (OR-2)."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_merge_click import GIT, _git, clicked, needs_git, no_click, project, run, used
from zavisha_core.merge_click import (REASON_NOT_ON_TARGET, REASON_OTHER_REPO, _shell_folder, allowed_shape,
                                      named_repository)

pytestmark = needs_git
both_tools = pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
windows_only = pytest.mark.skipif(os.name != "nt", reason="only Windows has drive letters")


def _init(folder: Path) -> Path:
    folder.mkdir()
    subprocess.run([GIT, "init", "-q", "-b", "main", str(folder)], check=True)
    _git(folder, "commit", "-q", "--allow-empty", "-m", "x")
    return folder


@pytest.fixture
def repos(tmp_path, monkeypatch) -> dict[str, Path]:
    """`repo` on `feature` with a GitHub origin, its worktree `wt` on `main`, and other repositories."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    repo = _init(tmp_path / "repo")
    _git(repo, "remote", "add", "origin", "https://github.com/o/r.git")
    _git(repo, "switch", "-q", "-c", "feature")
    wt, clone = tmp_path / "wt", tmp_path / "clone"
    _git(repo, "worktree", "add", "-q", str(wt), "main")
    subprocess.run([GIT, "clone", "-q", str(repo), str(clone)], check=True, capture_output=True)
    return {"repo": repo, "wt": wt, "clone": clone, "other": _init(tmp_path / "other"), "nested": _init(repo / "nested")}


def _fill(command: str, repos: dict[str, Path]) -> str:
    return command.format(**{name: path.as_posix() for name, path in repos.items()})


GH_OWN = ["gh pr merge 482 --merge --repo o/r", "gh pr merge 482 -R O/R --squash --delete-branch"]
OWN = ["git -C {wt} push origin main", "git -C ../wt push origin main", "git -C {wt} merge --no-ff --no-edit feature",
       *GH_OWN]


def _assert_allowed_once(command: str, tmp_path: Path, repos: dict[str, Path], tool: str) -> None:
    root = project(tmp_path)
    d = run(command, clicked(tmp_path), root, tool, cwd=repos["repo"])
    assert d is not None and d.allow and not d.block, (tool, command, d)
    assert [u["command"] for u in used(root)] == [command]


@both_tools
@pytest.mark.parametrize("command", OWN)
def test_or_1_a_command_that_names_its_own_repository_runs(repos, tmp_path, command, tool):
    _assert_allowed_once(_fill(command, repos), tmp_path, repos, tool)


@both_tools
@pytest.mark.parametrize("command", GH_OWN)
@pytest.mark.parametrize("url", ["git@github.com:o/r.git", "ssh://git@github.com/o/r", "https://me@github.com/o/r/"])
def test_or_1_other_forms_of_the_github_address(repos, tmp_path, command, url, tool):
    _git(repos["repo"], "remote", "set-url", "origin", url)
    _assert_allowed_once(command, tmp_path, repos, tool)


@both_tools
def test_or_1_merge_then_head_push_in_the_same_worktree(repos, tmp_path, tool):
    # HEAD:main is judged by the branch of the named folder (main), not of the working folder (feature)
    root, transcript = project(tmp_path), clicked(tmp_path)
    for command in ("git -C {wt} merge feature", "git -C {wt} push origin HEAD:main"):
        assert run(_fill(command, repos), transcript, root, tool, cwd=repos["repo"]).allow, command
    assert [u["kind"] for u in used(root)] == ["merge", "push"]


def _assert_other_repo(command: str, tmp_path: Path, repos: dict[str, Path], tool: str) -> None:
    root = project(tmp_path)
    d = run(command, clicked(tmp_path), root, tool, cwd=repos["repo"])
    assert d is not None and d.block and not d.allow, (tool, command)
    assert d.reason == REASON_OTHER_REPO.format(line=command)
    assert used(root) == []


@both_tools
@pytest.mark.parametrize("command", [
    "git -C {other} push origin main", "git -C {other} merge feature", "git -C missing push origin main",
    "git -C {clone} push origin main", "git -C {nested} push origin main", "gh pr merge 482 --merge --repo o/other",
])
def test_or_2_a_command_that_names_another_repository_blocks(repos, tmp_path, command, tool):
    _assert_other_repo(_fill(command, repos), tmp_path, repos, tool)


@both_tools
@pytest.mark.parametrize("url", ["https://example.com/o/r.git", "https://github.com.example.com/o/r.git",
                                 "http://github.com/o/r.git", None])
def test_or_2_an_origin_that_is_not_on_github_or_missing_blocks(repos, tmp_path, url, tool):
    _git(repos["repo"], "remote", *(["set-url", "origin", url] if url else ["remove", "origin"]))
    _assert_other_repo("gh pr merge 482 --repo o/r", tmp_path, repos, tool)


@both_tools
def test_or_2_a_folder_the_shell_may_expand_blocks(repos, tmp_path, tool):
    # the folder with this literal name is a worktree of the repository, but Bash reads `~wt` as a home folder
    _git(repos["repo"], "worktree", "add", "-q", "-b", "side", str(repos["repo"] / "~wt"))
    _assert_other_repo("git -C ~wt push origin main", tmp_path, repos, tool)


@both_tools
@pytest.mark.parametrize("command", [
    "gh pr merge --repo o/r", "gh pr merge https://github.com/o/x/pull/1 --repo o/r", "gh pr merge 482 --repo=o/r",
    "gh pr merge 482 -Ro/r", "gh pr merge 482 --repo o/r --repo o/r", "gh pr merge 482 --repo o/r -R o/r",
    "gh pr merge 482 --repo", "gh pr merge 482 --repo github.com/o/r", "gh pr merge 482 --admin --repo o/r",
    "git -C {wt} -C {other} push origin main", "git -C {wt} -c a.b=c push origin main",
    "git -C {wt} push -f origin main", "git -C {wt}, push origin main",
])
def test_or_2_other_spellings_stay_blocked(repos, tmp_path, command, tool):
    root = project(tmp_path)
    d = run(_fill(command, repos), clicked(tmp_path), root, tool, cwd=repos["repo"])
    assert d is not None and d.block and not d.allow, (tool, command)
    assert used(root) == []


@both_tools
def test_or_2_a_merge_in_a_worktree_on_another_branch_is_refused(repos, tmp_path, tool):
    # `+` in the name: the scan does not judge such a folder by its branch, so the command reaches the click check
    side = tmp_path / "wt+side"
    _git(repos["repo"], "worktree", "add", "-q", "-b", "side", str(side))
    root = project(tmp_path)
    command = f"git -C {side.as_posix()} merge feature"
    # the working folder stands on main: only the branch of the named folder may count
    d = run(command, clicked(tmp_path), root, tool, cwd=repos["wt"])
    assert d is not None and d.block and not d.allow
    assert d.reason == REASON_NOT_ON_TARGET.format(target="main", line=command)
    assert used(root) == []


@both_tools
def test_or_2_a_merge_in_a_plain_folder_on_feature_does_not_use_the_click(repos, tmp_path, tool):
    # the scan sees that this merge changes `feature`, not main, so the merge guard has no say, with or without a click
    root = project(tmp_path)
    command = _fill("git -C {repo} merge feature", repos)
    assert run(command, clicked(tmp_path), root, tool, cwd=repos["repo"]) is None
    assert used(root) == []


@both_tools
@pytest.mark.parametrize("command", OWN)
def test_or_2_its_own_repository_still_needs_the_click(repos, tmp_path, command, tool):
    root = project(tmp_path)
    d = run(_fill(command, repos), no_click(tmp_path), root, tool, cwd=repos["repo"])
    assert d is not None and d.block and not d.allow, (tool, command)
    assert used(root) == []


def test_or_1_named_repository_unit():
    assert named_repository('git -C "a b" push origin main') == ("folder", "a b")
    assert named_repository("gh pr merge 3 -R o/r") == ("slug", "o/r")
    assert named_repository("git push origin main") is None and named_repository("gh pr merge 3") is None
    assert allowed_shape("git -C x push origin HEAD:main") == ("push", "main")
    assert allowed_shape("git -C x merge feature") == ("merge", None)
    assert allowed_shape("gh pr merge --repo o/r 3") == ("gh", None)


def msys(path: Path) -> str:
    """The path as Git Bash writes it: `C:/x` is `/c/x`."""
    text = path.as_posix()
    return "/" + text[0].lower() + text[2:]


GIT_BASH = ["git -C {folder} push origin main", "git -C {folder} merge feature"]


@windows_only
@pytest.mark.parametrize("upper", [False, True])
@pytest.mark.parametrize("command", GIT_BASH)
def test_ms_1_a_git_bash_folder_of_the_own_repository_runs(repos, tmp_path, command, upper):
    folder = msys(repos["wt"])
    if upper:
        folder = folder[:2].upper() + folder[2:]
    _assert_allowed_once(command.format(folder=folder), tmp_path, repos, "Bash")


@windows_only
def test_ms_1_merge_then_head_push_with_a_git_bash_folder(repos, tmp_path):
    root, transcript, folder = project(tmp_path), clicked(tmp_path), msys(repos["wt"])
    for command in (f"git -C {folder} merge feature", f"git -C {folder} push origin HEAD:main"):
        d = run(command, transcript, root, "Bash", cwd=repos["repo"])
        assert d is not None and d.allow and not d.block, (command, d)
    assert [u["kind"] for u in used(root)] == ["merge", "push"]


@windows_only
@pytest.mark.parametrize("command", GIT_BASH)
def test_ms_2_the_same_folder_from_powershell_blocks(repos, tmp_path, command):
    _assert_other_repo(command.format(folder=msys(repos["wt"])), tmp_path, repos, "PowerShell")


@windows_only
@pytest.mark.parametrize("name", ["other", "clone", "nested", "missing"])
def test_ms_2_a_git_bash_folder_of_another_repository_blocks(repos, tmp_path, name):
    folder = msys(repos.get(name, tmp_path / "missing"))
    # only a push: the clone stands on `feature`, so a merge there does not reach the click check
    _assert_other_repo(f"git -C {folder} push origin main", tmp_path, repos, "Bash")


@windows_only
@pytest.mark.parametrize("value, powershell, expected", [
    ("/c", False, None), ("//c/x", False, None), ("/tmp/x", False, None), ("/cygdrive/c/x", False, None),
    ("~/x", False, None), ("D:x", False, None), ("/é/x", False, None), ("/c/x", False, "c:/x"),
    ("C:/x", False, "C:/x"), ("../x", False, "../x"), ("/c/x", True, None),
])
def test_ms_2_other_rooted_forms_stay_blocked(value, powershell, expected):
    assert _shell_folder(value, powershell) == expected


@both_tools
@pytest.mark.parametrize("value, expected", [
    ("/c/x", "/c/x"), ("/tmp/x", "/tmp/x"), ("//c/x", "//c/x"), ("D:x", "D:x"), ("../x", "../x"), ("~/x", None),
])
def test_ms_2_other_systems_read_the_folder_as_written(monkeypatch, value, expected, tool):
    # only the module's own `os` is replaced: a changed `os.name` in the real one would break `pathlib` and pytest
    monkeypatch.setattr("zavisha_core.merge_click.os", SimpleNamespace(name="posix"))
    assert _shell_folder(value, tool == "PowerShell") == expected
