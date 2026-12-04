"""PreToolUse guard: agents write drafts only; approval is a human shell command."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .artifact import Artifact, parse_artifact, parse_text

APPROVED_LINE_RE = re.compile(r"""^\s*status:\s*["'“”‘’]?approved["'“”‘’]?\s*$""", re.MULTILINE)
BASH_MARKERS = ("approve.py", "zavisha_core.approval", "from zavisha_core import approval")
MARKDOWN_SUFFIXES = (".md", ".markdown")
SHELL_TOOLS = {"Bash", "PowerShell"}
FILE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
PATH_KEYS = ("file_path", "notebook_path")

REASON_APPROVED_FILE = (
    "Blocked: this artifact is approved. Approved artifacts change only through a new draft; "
    "create a draft copy and ask the human to approve it."
)
REASON_SETS_APPROVED = (
    "Blocked: agents cannot set 'status: approved'. Only a human approves, by running "
    "approve.py themselves (CLI: '!' prefix; desktop app or IDE: in a terminal)."
)
REASON_BASH = (
    "Blocked: approve.py is human-only. Ask the user to run it themselves "
    "(CLI: '!' prefix; desktop app or IDE: in a terminal, e.g. the Terminal panel)."
)


@dataclass
class GuardDecision:
    block: bool
    reason: str = ""


def _new_contents(tool: str, tool_input: dict) -> list[str]:
    values: list[object] = []
    if tool == "Write":
        values.append(tool_input.get("content"))
    elif tool == "Edit":
        values.append(tool_input.get("new_string"))
    elif tool == "NotebookEdit":
        values.append(tool_input.get("new_source"))
    elif tool == "MultiEdit":
        edits = tool_input.get("edits")
        if isinstance(edits, list):
            values.extend(e.get("new_string") for e in edits if isinstance(e, dict))
    return [v for v in values if isinstance(v, str)]


def _is_markdown(path: Path) -> bool:
    """Markdown test on the name the filesystem will really create (Windows drops
    trailing dots/spaces and ignores NTFS stream suffixes such as '::$DATA')."""
    name = path.name.split(":", 1)[0]
    while True:
        stripped = name.rstrip(". ")
        if stripped == name:
            break
        name = stripped
    return name.lower().endswith(MARKDOWN_SUFFIXES)


def _resolve(raw: str, base: Path) -> Path:
    p = Path(raw)
    if not p.is_absolute():
        p = Path(base) / p
    try:
        return p.resolve()
    except OSError:
        return p


def _read(target: Path) -> str | None:
    try:
        return target.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _apply(text: str, old: object, new: object, replace_all: bool) -> str | None:
    if not isinstance(old, str) or not isinstance(new, str):
        return None
    # Simulation only: normalise line endings so CRLF files cannot dodge the check.
    text, old, new = (x.replace("\r\n", "\n") for x in (text, old, new))
    if old not in text:
        return None
    return text.replace(old, new) if replace_all else text.replace(old, new, 1)


def _resulting_text(tool: str, tool_input: dict, current: str | None) -> str | None:
    """Content the file would have after the tool call; None if it cannot be computed."""
    if tool == "Write":
        content = tool_input.get("content")
        return content if isinstance(content, str) else None
    if current is None:
        return None
    if tool == "Edit":
        return _apply(current, tool_input.get("old_string"), tool_input.get("new_string"),
                      bool(tool_input.get("replace_all")))
    if tool == "MultiEdit":
        edits = tool_input.get("edits")
        if not isinstance(edits, list):
            return None
        text = current
        for e in edits:
            if not isinstance(e, dict):
                return None
            text = _apply(text, e.get("old_string"), e.get("new_string"), bool(e.get("replace_all")))
            if text is None:
                return None
        return text
    return None


def decide(hook_input: dict, project_root: Path) -> GuardDecision:
    if not isinstance(hook_input, dict):
        return GuardDecision(False, "hook input is not a JSON object; allowing")
    tool = hook_input.get("tool_name")
    tool_input = hook_input.get("tool_input")
    if not isinstance(tool_input, dict):
        return GuardDecision(False, "no tool_input; allowing")

    if tool in SHELL_TOOLS:
        command = tool_input.get("command")
        lowered = command.lower() if isinstance(command, str) else ""
        if any(m in lowered for m in BASH_MARKERS):
            return GuardDecision(True, REASON_BASH)
        return GuardDecision(False)

    if tool not in FILE_TOOLS:
        return GuardDecision(False)
    raw = next((tool_input[k] for k in PATH_KEYS if isinstance(tool_input.get(k), str) and tool_input[k]), None)
    if raw is None:
        return GuardDecision(False, "no file path; allowing")
    cwd = hook_input.get("cwd")
    base = Path(cwd) if isinstance(cwd, str) and cwd else Path(project_root)
    target = _resolve(raw, base)

    current_text = _read(target) if target.is_file() else None
    if current_text is not None:
        current = parse_text(current_text, target)
        if isinstance(current, Artifact) and current.meta.get("status") == "approved":
            return GuardDecision(True, REASON_APPROVED_FILE)

    if _is_markdown(target):
        if any(APPROVED_LINE_RE.search(t) for t in _new_contents(tool, tool_input)):
            return GuardDecision(True, REASON_SETS_APPROVED)
        result = _resulting_text(tool, tool_input, current_text)
        if result is not None:
            after = parse_text(result, target)
            if isinstance(after, Artifact) and str(after.meta.get("status")).strip().lower() == "approved":
                return GuardDecision(True, REASON_SETS_APPROVED)
    return GuardDecision(False)
