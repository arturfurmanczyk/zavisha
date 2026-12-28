"""PreToolUse guard: the agent reads processed sources/, never unprocessed raw/."""
from __future__ import annotations

import os
import re
from pathlib import Path

from .guard import GuardDecision

SHELL_TOOLS = {"Bash", "PowerShell"}
PATH_TOOLS = {"Read", "Grep", "Glob", "NotebookRead"}
RAW_TEXT_RE = re.compile(
    r"""(^|[\s"'=/\\:,({@])raw[/\\]|\{[^}]*\braw\b[^}]*\}""", re.IGNORECASE)  # 2nd branch: {raw,x}
WORKSHOP_SCRIPTS = ("source_import.py", "anonymize.py", "media_import.py", "offer_import.py")
PYTHON_RE = re.compile(r"python(3(\.\d+)?)?|py|pythonw")
PYTHON_FLAGS = {"-I", "-u", "-B", "-E", "-s", "-O"}
UV_FLAGS = {"--script", "-q", "--quiet", "--no-project", "--isolated"}
UV_VALUE_FLAGS = {"--with", "-w", "--python", "-p"}
TOKEN_RE = re.compile(r"\"[^\"]*\"|'[^']*'|\S+")
CHAIN_CHARS = (";", "&", "|", "`", "$", ">", "<", "(", ")", "{", "}", "\n", "\r")
GLOB_CHARS = "*?[{"

REASON_SEARCH = (
    "Blocked: raw/ holds unprocessed sources and this search would reach it. "
    "Search sources/ instead (set path=sources/ or another folder that does not contain raw/)."
)
REASON_SCRIPT_HINT = (" Workshop script calls need the resolved plugin path, without $ { } ( ) & ; | and "
                      "without --root or --level (run those yourself in a terminal).")
REASON = (
    "Blocked: raw/ holds unprocessed sources. Import and anonymise them first "
    "(/analyst:source-import for a single file, or /zavisha:ingest); then read sources/."
)
# R39: a workshop call that picks its own project root or privacy level could copy raw/ unmasked
OVERRIDE_FLAGS = ("--root", "--level")


def _clean(raw_path: str) -> str:
    for prefix in ("\\\\?\\", "//?/"):
        if raw_path.startswith(prefix):
            return raw_path[len(prefix):]
    return raw_path


def _norm(p: Path) -> str:
    return os.path.normcase(str(p))


def _resolved(raw_path: str, base: Path) -> Path:
    p = Path(_clean(raw_path))
    if not p.is_absolute():
        p = Path(base) / p
    try:
        return p.resolve()
    except OSError:
        return p


def _is_within(child: Path, parent: Path) -> bool:
    c, r = _norm(child), _norm(parent).rstrip("\\/")
    return c.rstrip("\\/") == r or c.startswith(r + os.sep)


def _inside_raw(raw_path: str, base: Path, raw_dir: Path) -> bool:
    return _is_within(_resolved(raw_path, base), raw_dir)


def _search_blocked(search_base: Path, raw_dir: Path) -> bool:
    """A recursive search from a directory that is or contains raw/ would reach it."""
    if not raw_dir.exists():
        return False
    return _is_within(search_base, raw_dir) or _is_within(raw_dir, search_base)


def _glob_literal_prefix(pattern: str) -> str:
    cut = next((i for i, ch in enumerate(pattern) if ch in GLOB_CHARS), len(pattern))
    prefix = pattern[:cut]
    if cut < len(pattern):  # drop the partial path segment that holds the wildcard
        prefix = re.sub(r"[^/\\]*$", "", prefix)
    return prefix


def _base(t: str) -> str:
    name = re.split(r"[/\\]", t)[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


def _is_workshop_script(token: str) -> bool:
    parts = re.split(r"[/\\]", token)
    return len(parts) >= 2 and parts[-1].lower() in WORKSHOP_SCRIPTS and parts[-2].lower() == "scripts"


def _is_workshop_script_call(command: str) -> bool:
    """True only when the program executed is a workshop script (R28/R29): a plain python or
    `uv run` call, no -c/-m, no chaining, redirection, substitution or grouping, and (R39) no
    --root or --level option."""
    if any(c in command for c in CHAIN_CHARS) or any(f in command.lower() for f in OVERRIDE_FLAGS):
        return False
    tokens = [t.strip("\"'") for t in TOKEN_RE.findall(command)]
    if not tokens:
        return False
    first = _base(tokens[0])
    i = 1
    if PYTHON_RE.fullmatch(first):
        while i < len(tokens) and tokens[i] in PYTHON_FLAGS:
            i += 1
    elif first == "uv":
        if len(tokens) < 2 or tokens[1] != "run":
            return False
        i = 2
        while i < len(tokens) and tokens[i].startswith("-"):
            flag = tokens[i]
            if flag in UV_FLAGS:
                i += 1
            elif flag in UV_VALUE_FLAGS:
                i += 2
            elif flag.split("=", 1)[0] in ("--with", "--python") and "=" in flag:
                i += 1
            else:
                return False  # any other flag may take a value and swallow the script path
    else:
        return False
    return i < len(tokens) and _is_workshop_script(tokens[i])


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
        if any(name in command.lower() for name in WORKSHOP_SCRIPTS):
            return GuardDecision(True, REASON + REASON_SCRIPT_HINT)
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

    if tool in ("Read", "NotebookRead"):
        for key in ("file_path", "notebook_path"):
            value = tool_input.get(key)
            if isinstance(value, str) and value and _inside_raw(value, base, raw_dir):
                return GuardDecision(True, REASON)
        return GuardDecision(False)

    # Grep / Glob: the search base is `path`, or the project root when it is missing or ".".
    root = Path(project_root)
    value = tool_input.get("path")
    if isinstance(value, str) and value and value != ".":
        if _inside_raw(value, base, raw_dir):
            return GuardDecision(True, REASON)
        search_base = _resolved(value, base)
    else:
        search_base = _resolved(str(root), root)

    if tool == "Grep":
        glob = tool_input.get("glob")
        if isinstance(glob, str) and RAW_TEXT_RE.search(glob):
            return GuardDecision(True, REASON)
        if _search_blocked(search_base, raw_dir):
            return GuardDecision(True, REASON_SEARCH)
        return GuardDecision(False)

    pattern = tool_input.get("pattern")  # Glob
    if not isinstance(pattern, str) or not pattern:
        if _search_blocked(search_base, raw_dir):
            return GuardDecision(True, REASON_SEARCH)
        return GuardDecision(False)
    if RAW_TEXT_RE.search(pattern) or pattern.lower().startswith("raw/") or pattern.lower() == "raw":
        return GuardDecision(True, REASON)
    # The directory the pattern starts walking from; a wildcard in the first segment keeps it
    # at the search base, which then contains raw/.
    effective = _resolved(_glob_literal_prefix(_clean(pattern)) or ".", search_base)
    if _inside_raw(str(effective), search_base, raw_dir) or _search_blocked(effective, raw_dir):
        return GuardDecision(True, REASON_SEARCH if _is_within(raw_dir, effective) else REASON)
    return GuardDecision(False)
