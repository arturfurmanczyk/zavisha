"""Is Zavisha active here? The hooks act only in projects initialised with /zavisha:init.

The plugins are usually installed at user scope, so their hooks run in every project. A project is initialised when
`.zavisha/config.yml` (written by /zavisha:init) exists in the project directory or one of its parents. Standard
library only: hooks run with plain `python` keep an inline copy of `zavisha_active`, kept equal to this one by
tests/test_hook_scope.py.
"""
from __future__ import annotations

import os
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
