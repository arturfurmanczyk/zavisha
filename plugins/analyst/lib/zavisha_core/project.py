"""Is Zavisha active here? The hooks act only in projects initialised with /zavisha:init.

The plugins are usually installed at user scope, so their hooks run in every project. A project is initialised when
`.zavisha/config.yml` (written by /zavisha:init) exists in the project directory or one of its parents. Standard
library only: hooks run with plain `python` keep an inline copy of `zavisha_active`, kept equal to this one by
tests/test_hook_scope.py.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path


def zavisha_active(hook_input: object) -> bool:
    """True when `.zavisha/config.yml` exists in the project directory or the hook input `cwd`, or a parent of either.

    The project directory is $CLAUDE_PROJECT_DIR, else the hook input `cwd`. Both are checked, so an agent that
    changes directory out of an initialised project is still guarded. Errors count as not active.
    """
    try:
        cwd = hook_input.get("cwd") if isinstance(hook_input, dict) else None
        cwd = cwd if isinstance(cwd, str) and cwd else None
        project = os.environ.get("CLAUDE_PROJECT_DIR") or cwd
        for start in dict.fromkeys(s for s in (project, cwd) if s):
            try:
                here = Path(start).resolve()
                for folder in (here, *here.parents):
                    if (folder / ".zavisha" / "config.yml").is_file():
                        return True
            except (OSError, ValueError, RuntimeError):
                continue
    except Exception:
        return False
    return False


FILE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
PATH_KEYS = ("file_path", "notebook_path")
GIT_TIMEOUT = 5
MARKER = ".zavisha/config.yml"


def _initialised_ancestor(folder: Path) -> bool:
    for f in (folder, *folder.parents):
        if (f / ".zavisha" / "config.yml").is_file():
            return True
    return False


def target_in_project(hook_input: object) -> bool:
    """True when a file tool's target (file_path or notebook_path, relative to the input cwd) lies inside a project
    initialised with Zavisha, so a session started outside that project is still guarded when it edits inside it."""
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


def branch_initialised(folders: list[str | None]) -> bool:
    """True when a branch (local or remote-tracking) of the git repository in one of `folders` holds
    .zavisha/config.yml, so a merge from that branch is checked even before the marker reaches the checked-out
    branch (for example `git merge zavisha/init` on main right after /zavisha:init).

    Two git calls per folder, with a short timeout. Not a repository or no git: False. A timeout counts as True."""
    for folder in dict.fromkeys(f for f in folders if f):
        try:
            refs = subprocess.run(["git", "-C", folder, "for-each-ref", "--format=%(refname)", "refs/heads",
                                   "refs/remotes"], capture_output=True, text=True, timeout=GIT_TIMEOUT,
                                  stdin=subprocess.DEVNULL)
            if refs.returncode != 0:
                continue
            names = [r for r in refs.stdout.split() if r and not r.endswith("/HEAD")]
            if not names:
                continue
            batch = subprocess.run(["git", "-C", folder, "cat-file", "--batch-check"],
                                   input="".join(f"{r}:{MARKER}\n" for r in names), capture_output=True,
                                   text=True, timeout=GIT_TIMEOUT)
            if batch.returncode != 0:
                return True
            if any(line.split()[1:2] == ["blob"] for line in batch.stdout.splitlines()):
                return True
        except subprocess.TimeoutExpired:
            return True
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
    return False
