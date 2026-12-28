"""Is Zavisha active here? The hooks act only in projects initialised with /zavisha:init.

The plugins are usually installed at user scope, so their hooks run in every project. A project is initialised when
`.zavisha/config.yml` (written and committed by /zavisha:init) exists in the project directory or one of its
parents, or when a branch of its git repository holds that file, or when the repository's local git config sets
`zavisha.initialised` (written by the hooks once the project is in scope, see `mark_initialised`): removing the file
from the working tree, committing its removal, deleting branches or checking out a commit from before init does not
switch the guards off. Only a human takes a project out: remove `.zavisha/config.yml` and run
`git config --local --unset zavisha.initialised`. Standard library only: session_check.py and
tracker_guard.py run with plain `python` and keep an inline copy of `zavisha_active`, kept equal to this one by
tests/test_hook_scope.py.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path


def zavisha_active(hook_input: object) -> bool:
    """True when the project directory or the hook input `cwd` lies in a project initialised with Zavisha.

    The project directory is $CLAUDE_PROJECT_DIR, else the hook input `cwd`. Both are checked, so an agent that
    changes directory out of an initialised project is still guarded. A folder counts when it or a parent holds
    `.zavisha/config.yml`, or when it lies in a git repository whose local git config sets `zavisha.initialised`
    (the lasting marker the hooks write in an initialised project) or where HEAD or a branch (local or
    remote-tracking) holds `.zavisha/config.yml`. Git runs only in a repository without the file (at most three
    calls, 5 s timeout each; a timeout counts as initialised). Other errors count as not initialised.
    """
    try:
        cwd = hook_input.get("cwd") if isinstance(hook_input, dict) else None
        cwd = cwd if isinstance(cwd, str) and cwd else None
        project = os.environ.get("CLAUDE_PROJECT_DIR") or cwd
        repos: list[Path] = []
        for start in dict.fromkeys(s for s in (project, cwd) if s):
            try:
                here = Path(start).resolve()
                nearest = None  # the nearest repository; its branches decide below
                for folder in (here, *here.parents):
                    if (folder / ".zavisha" / "config.yml").is_file():
                        return True
                    if nearest is None and (folder / ".git").exists():
                        nearest = folder
                if nearest is not None and nearest not in repos:
                    repos.append(nearest)
            except (OSError, ValueError, RuntimeError):
                continue
        for repo in repos:
            try:
                mark = subprocess.run(["git", "-C", str(repo), "config", "--local", "--get", "zavisha.initialised"],
                                      capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
                if mark.returncode == 0 and mark.stdout.strip().lower() in ("true", "yes", "on", "1"):
                    return True
                refs = subprocess.run(["git", "-C", str(repo), "for-each-ref", "--format=%(refname)",
                                       "refs/heads", "refs/remotes"], capture_output=True, text=True,
                                      timeout=5, stdin=subprocess.DEVNULL)
                if refs.returncode != 0:
                    continue
                names = ["HEAD"] + [r for r in refs.stdout.split() if r and not r.endswith("/HEAD")]
                batch = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch-check"],
                                       input="".join(f"{r}:.zavisha/config.yml\n" for r in names),
                                       capture_output=True, text=True, timeout=5)
                if any(line.split()[1:2] == ["blob"] for line in batch.stdout.splitlines()):
                    return True
            except subprocess.TimeoutExpired:
                return True
            except (OSError, ValueError, subprocess.SubprocessError):
                continue
    except Exception:
        return False
    return False


FILE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
PATH_KEYS = ("file_path", "notebook_path")


def _initialised_ancestor(folder: Path) -> bool:
    for f in (folder, *folder.parents):
        if (f / ".zavisha" / "config.yml").is_file():
            return True
    return False


def target_in_project(hook_input: object) -> bool:
    """True when a file tool's target (file_path or notebook_path, relative to the input cwd) lies inside a project
    initialised with Zavisha, so a session started outside that project is still guarded when it edits inside it.
    Checks the target's folders for `.zavisha/config.yml` only (no git)."""
    try:
        if not isinstance(hook_input, dict) or hook_input.get("tool_name") not in FILE_TOOLS:
            return False
        tool_input = hook_input.get("tool_input")
        if not isinstance(tool_input, dict):
            return False
        raw = next((tool_input[k] for k in PATH_KEYS if isinstance(tool_input.get(k), str) and tool_input[k]), None)
        if raw is None:
            return False
        target = Path(raw)
        if not target.is_absolute():
            cwd = hook_input.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR")
            if not isinstance(cwd, str) or not cwd:
                return False
            target = Path(cwd) / target
        return _initialised_ancestor(target.resolve().parent)
    except Exception:
        return False


MARK_KEY = "zavisha.initialised"


def _git(repo: Path, *args: str, feed: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=5, input=feed,
                          stdin=None if feed is not None else subprocess.DEVNULL)


def _branch_holds_marker(repo: Path) -> bool:
    refs = _git(repo, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes")
    if refs.returncode != 0:
        return False
    names = ["HEAD"] + [r for r in refs.stdout.split() if r and not r.endswith("/HEAD")]
    batch = _git(repo, "cat-file", "--batch-check", feed="".join(f"{r}:.zavisha/config.yml\n" for r in names))
    return any(line.split()[1:2] == ["blob"] for line in batch.stdout.splitlines())


def mark_initialised(hook_input: object) -> list[Path]:
    """Write the lasting marker `zavisha.initialised = true` into the local git config of the repository of the
    project directory and of the hook input `cwd`, when that folder is itself in an initialised project (config.yml
    in it or a parent, or a branch holding it) and the marker is missing. Reads first, writes only if missing;
    every error is ignored. Returns the repositories written to. Called by the guard hook and the SessionStart hook
    only inside scope, so a project that was never initialised gets nothing."""
    written: list[Path] = []
    try:
        cwd = hook_input.get("cwd") if isinstance(hook_input, dict) else None
        cwd = cwd if isinstance(cwd, str) and cwd else None
        project = os.environ.get("CLAUDE_PROJECT_DIR") or cwd
        for start in dict.fromkeys(s for s in (project, cwd) if s):
            try:
                here = Path(start).resolve()
                has_config, repo = False, None
                for folder in (here, *here.parents):
                    has_config = has_config or (folder / ".zavisha" / "config.yml").is_file()
                    if repo is None and (folder / ".git").exists():
                        repo = folder
                if repo is None or repo in written:
                    continue
                if _git(repo, "config", "--local", "--get", MARK_KEY).stdout.strip().lower() == "true":
                    continue
                if has_config or _branch_holds_marker(repo):
                    if _git(repo, "config", "--local", MARK_KEY, "true").returncode == 0:
                        written.append(repo)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                continue
    except Exception:
        pass
    return written


def path_in_project(path_text: str) -> bool:
    """True when an absolute path lies inside a project holding .zavisha/config.yml (no git)."""
    try:
        p = Path(path_text)
        return p.is_absolute() and _initialised_ancestor(p.resolve().parent)
    except Exception:
        return False
