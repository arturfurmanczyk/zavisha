"""PreToolUse guard: agents write drafts only; approval is a human shell command."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .artifact import Artifact, parse_artifact

APPROVED_LINE_RE = re.compile(r"^\s*status:\s*[\"']?approved[\"']?\s*$", re.MULTILINE)
FILE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
PATH_KEYS = ("file_path", "notebook_path")

REASON_APPROVED_FILE = (
    "Blocked: this artifact is approved. Approved artifacts change only through a new draft; "
    "create a draft copy and ask the human to approve it."
)
REASON_SETS_APPROVED = (
    "Blocked: agents cannot set 'status: approved'. Only a human approves, by running "
    "approve.py themselves with the '!' prefix."
)
REASON_BASH = (
    "Blocked: approve.py is human-only. Ask the user to run it themselves with the '!' prefix."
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


def _resolve(raw: str, project_root: Path) -> Path | None:
    p = Path(raw)
    if not p.is_absolute():
        p = Path(project_root) / p
    try:
        resolved = p.resolve()
        resolved.relative_to(Path(project_root).resolve())
    except (OSError, ValueError):
        return None
    return resolved


def decide(hook_input: dict, project_root: Path) -> GuardDecision:
    if not isinstance(hook_input, dict):
        return GuardDecision(False, "hook input is not a JSON object; allowing")
    tool = hook_input.get("tool_name")
    tool_input = hook_input.get("tool_input")
    if not isinstance(tool_input, dict):
        return GuardDecision(False, "no tool_input; allowing")

    if tool == "Bash":
        command = tool_input.get("command")
        if isinstance(command, str) and "approve.py" in command.lower():
            return GuardDecision(True, REASON_BASH)
        return GuardDecision(False)

    if tool not in FILE_TOOLS:
        return GuardDecision(False)
    raw = next((tool_input[k] for k in PATH_KEYS if isinstance(tool_input.get(k), str) and tool_input[k]), None)
    if raw is None:
        return GuardDecision(False, "no file path; allowing")
    target = _resolve(raw, project_root)
    if target is None:
        return GuardDecision(False, "file is outside the project; allowing")

    if target.is_file():
        current = parse_artifact(target)
        if isinstance(current, Artifact) and current.meta.get("status") == "approved":
            return GuardDecision(True, REASON_APPROVED_FILE)
    if any(APPROVED_LINE_RE.search(text) for text in _new_contents(tool, tool_input)):
        return GuardDecision(True, REASON_SETS_APPROVED)
    return GuardDecision(False)
