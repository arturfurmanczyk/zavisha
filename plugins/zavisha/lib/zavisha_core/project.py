"""Is Zavisha active here? The hooks act only in projects initialised with /zavisha:init.

The plugins are usually installed at user scope, so their hooks run in every project. A project is initialised when
`.zavisha/config.yml` (written and committed by /zavisha:init) exists in the project directory or one of its
parents, or when a branch of its git repository holds that file: removing the file from the working tree, or
checking out a commit from before init, does not switch the guards off. Standard library only: session_check.py and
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
    `.zavisha/config.yml`, or when it lies in a git repository where HEAD or a branch (local or remote-tracking)
    holds `.zavisha/config.yml`. Git runs only in a repository without the file (two calls, 5 s timeout; a timeout
    counts as initialised). Other errors count as not initialised.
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
