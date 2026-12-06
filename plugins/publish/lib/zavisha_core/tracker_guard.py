"""Tracker write guard: tracker writes go only through the publish plan.

The PreToolUse hook script calls `decide`. It acts only in a Zavisha project (`.zavisha/config.yml`).
The tool name's suffix after the last `__` is the real gate; the hook matcher only narrows what is checked.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from .publish_apply import CURRENT_OP_REL, arguments_sha
from .publish_ledger import parse_utc

Verdict = Literal["allow", "ask", "block"]

WRITE_TOOLS = frozenset({"clickup_create_task", "clickup_update_task", "createJiraIssue", "editJiraIssue"})
READ_TOOLS = frozenset({
    "clickup_get_task", "clickup_filter_tasks", "clickup_get_custom_fields", "getAccessibleAtlassianResources",
    "getJiraIssue", "searchJiraIssuesUsingJql", "getJiraIssueTypeMetaWithFields", "lookupJiraAccountId",
    "listJiraProjects", "listJiraProjectIssueTypesMetadata", "getContentFormatGuide",
})
TRACKER_NAME_RE = re.compile(r"jira|confluence|atlassian|compass", re.IGNORECASE)
MAX_AGE = timedelta(minutes=30)
FUTURE_SLACK = timedelta(minutes=5)

REASON_PLAN = "run /publish:publish apply; tracker writes go through the plan"
REASON_DELETE = "Zavisha never deletes tracker items"


def is_zavisha_project(root: Path) -> bool:
    return (Path(root) / ".zavisha" / "config.yml").is_file()


def _suffix(tool_name: str) -> str:
    return tool_name.rsplit("__", 1)[-1]


def is_tracker_tool(tool_name: str) -> bool:
    return _suffix(tool_name).lower().startswith("clickup_") or bool(TRACKER_NAME_RE.search(tool_name))


def _read_current_op(root: Path) -> tuple[bool, dict | None]:
    """(exists, op); op is None when the file is unreadable or not a JSON object."""
    path = Path(root) / CURRENT_OP_REL
    if not path.exists():
        return False, None
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return True, None
    return True, data if isinstance(data, dict) else None


def _fresh(op: dict, now: datetime) -> bool:
    try:
        created = parse_utc(op["created_at"])
    except (KeyError, TypeError, ValueError):
        return False
    return -FUTURE_SLACK <= now - created <= MAX_AGE


def decide(payload: dict, root: Path, now: datetime | None = None) -> tuple[Verdict, str]:
    if not is_zavisha_project(root):
        return "allow", ""
    name = payload.get("tool_name") if isinstance(payload, dict) else None
    if not isinstance(name, str) or not name:
        return "block", "Zavisha tracker guard: malformed hook input (no tool_name)"
    if not is_tracker_tool(name):
        return "allow", ""
    suffix = _suffix(name)
    if "delete" in suffix.lower():
        return "block", REASON_DELETE
    exists, op = _read_current_op(root)
    if suffix in WRITE_TOOLS:
        tool_input = payload.get("tool_input")
        if not isinstance(tool_input, dict):
            return "block", "Zavisha tracker guard: malformed hook input (tool_input is not an object)"
        now = now or datetime.now(timezone.utc)
        if (op is None or not _fresh(op, now) or op.get("tool") != suffix
                or op.get("arguments_sha") != arguments_sha(tool_input)):
            return "block", REASON_PLAN
        return "ask", f"Zavisha publish: {op.get('operation_id')} {op.get('unit_id')}"
    if exists and suffix not in READ_TOOLS:
        return "block", f"Zavisha publish: {suffix} is not allowed while an apply loop is active; reads only"
    return "allow", ""
