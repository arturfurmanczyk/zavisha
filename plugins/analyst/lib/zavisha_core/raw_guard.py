"""PreToolUse guard: the agent reads processed sources/, never unprocessed raw/."""
from __future__ import annotations

import os
import re
from pathlib import Path

from .guard import GuardDecision

SHELL_TOOLS = {"Bash", "PowerShell"}
PATH_TOOLS = {"Read", "Grep", "Glob", "NotebookRead"}
PATH_KEYS = ("file_path", "notebook_path", "path")
RAW_TEXT_RE = re.compile(r"""(^|[\s"'=/\\])raw[/\\]""", re.IGNORECASE)
WORKSHOP_SCRIPTS = ("source_import.py", "anonymize.py")
INTERPRETERS = {"uv", "python", "python3", "py", "pythonw"}
CHAIN_CHARS = (";", "&&", "||", "|", "`", "$(", ">", "<", "\n", "\r")
GLOB_CHARS = "*?[{"

REASON = (
    "Blocked: raw/ holds unprocessed sources. Import and anonymise them first "
    "(/zavisha:ingest); then read sources/."
)


def _norm(p: Path) -> str:
    return os.path.normcase(str(p))


def _inside_raw(raw_path: str, base: Path, raw_dir: Path) -> bool:
    p = Path(raw_path)
    if not p.is_absolute():
        p = Path(base) / p
    try:
        p = p.resolve()
    except OSError:
        pass
    target, root = _norm(p), _norm(raw_dir)
    return target == root or target.startswith(root.rstrip("\\/") + os.sep)


def _glob_literal_prefix(pattern: str) -> str:
    cut = next((i for i, ch in enumerate(pattern) if ch in GLOB_CHARS), len(pattern))
    prefix = pattern[:cut]
    if cut < len(pattern):  # drop the partial path segment that holds the wildcard
        prefix = re.sub(r"[^/\\]*$", "", prefix)
    return prefix


def _is_workshop_script_call(command: str) -> bool:
    """True only for a plain interpreter call of a workshop script: no chaining, redirection or substitution."""
    if any(c in command for c in CHAIN_CHARS):
        return False
    tokens = [t.strip("\"'") for t in command.split()]
    if not tokens:
        return False

    def base(t: str) -> str:
        name = re.split(r"[/\\]", t)[-1].lower()
        return name[:-4] if name.endswith(".exe") else name

    if base(tokens[0]) not in INTERPRETERS and base(tokens[0]) not in WORKSHOP_SCRIPTS:
        return False
    return any(base(t) in WORKSHOP_SCRIPTS for t in tokens)


def decide_raw(hook_input: dict, project_root: Path) -> GuardDecision:
    if not isinstance(hook_input, dict):
        return GuardDecision(False, "hook input is not a JSON object; allowing")
    tool = hook_input.get("tool_name")
    tool_input = hook_input.get("tool_input")
    if not isinstance(tool_input, dict):
        return GuardDecision(False, "no tool_input; allowing")

    if tool in SHELL_TOOLS:
        command = tool_input.get("command")
        if not isinstance(command, str) or not RAW_TEXT_RE.search(command):
            return GuardDecision(False)
        if _is_workshop_script_call(command):
            return GuardDecision(False)
        return GuardDecision(True, REASON)

    if tool not in PATH_TOOLS:
        return GuardDecision(False)

    cwd = hook_input.get("cwd")
    base = Path(cwd) if isinstance(cwd, str) and cwd else Path(project_root)
    raw_dir = Path(project_root) / "raw"
    try:
        raw_dir = raw_dir.resolve()
    except OSError:
        pass

    # A missing path means the project root (or cwd), which is not blocked.
    search_base = base
    for key in PATH_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            if _inside_raw(value, base, raw_dir):
                return GuardDecision(True, REASON)
            if key == "path":
                search_base = Path(value) if Path(value).is_absolute() else base / value

    for key in ("pattern", "glob"):
        if tool == "Glob" and key == "glob":
            continue
        if tool == "Grep" and key == "pattern":
            continue  # a regex, not a path
        value = tool_input.get(key)
        if not isinstance(value, str) or not value:
            continue
        if RAW_TEXT_RE.search(value) or value.lower().startswith("raw/"):
            return GuardDecision(True, REASON)
        prefix = _glob_literal_prefix(value)
        if prefix and _inside_raw(prefix, search_base, raw_dir):
            return GuardDecision(True, REASON)
    return GuardDecision(False)
