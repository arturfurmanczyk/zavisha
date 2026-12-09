"""Tracker write guard: tracker writes go only through the publish plan.

The PreToolUse hook script calls `decide`. It acts only in a Zavisha project (`.zavisha/config.yml`).
The tool name's suffix after the last `__` is the real gate; the hook matcher only narrows what is checked.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from .canonical_json import arguments_sha

# Standard library and canonical_json only: the hook must not depend on yaml or any installed package.
CURRENT_OP_REL = Path(".zavisha") / "publish" / "runs" / "current-op.json"  # tested equal to publish_apply
# R26: the first matching write creates this marker (exclusive create); while it exists the op is spent.
USED_REL = Path(".zavisha") / "publish" / "runs" / "current-op.used"  # tested equal to publish_apply
Verdict = Literal["allow", "ask", "block"]

WRITE_TOOLS = frozenset({"clickup_create_task", "clickup_update_task", "createJiraIssue", "editJiraIssue"})
READ_TOOLS = frozenset({
    "clickup_get_task", "clickup_filter_tasks", "clickup_get_custom_fields", "getAccessibleAtlassianResources",
    "getJiraIssue", "searchJiraIssuesUsingJql", "getJiraIssueTypeMetaWithFields", "lookupJiraAccountId",
    "listJiraProjects", "listJiraProjectIssueTypesMetadata", "getContentFormatGuide",
})
# R28: deletes (any tool name containing "delete") and these are always blocked in a Zavisha project.
NEVER_TOOLS = frozenset({"clickup_merge_tasks", "clickup_remove_task_from_list"})
WRITE_CF = frozenset(t.casefold() for t in WRITE_TOOLS)
READ_CF = frozenset(t.casefold() for t in READ_TOOLS)
NEVER_CF = frozenset(t.casefold() for t in NEVER_TOOLS)
# Jira and Confluence are distinctive: anywhere in the suffix. Compass only as a camel-case token or a leading
# capitalised word, so unrelated names such as `notes_compass` or `compassionate_note` are not trackers.
COMPASS_RE = re.compile(r"(?<=[a-z])Compass|^Compass")
MAX_AGE = timedelta(minutes=30)
FUTURE_SLACK = timedelta(minutes=5)

REASON_PLAN = "run /publish:publish apply; tracker writes go through the plan"
REASON_STALE = ("run /publish:publish apply; the current operation is stale or dated in the future; "
                "tracker writes go through the plan")
REASON_DELETE = "Zavisha never deletes or merges tracker items"
REASON_USED = "operation already issued; record it, then recover"
REASON_MARK = "Zavisha tracker guard: cannot mark the current operation as issued; blocking"


def is_zavisha_project(root: Path) -> bool:
    return (Path(root) / ".zavisha" / "config.yml").is_file()


def _suffix(tool_name: str) -> str:
    return tool_name.rsplit("__", 1)[-1]


def is_tracker_tool(tool_name: str) -> bool:
    suffix = _suffix(tool_name)
    key = suffix.casefold()
    return (key.startswith("clickup_") or key in WRITE_CF or key in READ_CF or "atlassian" in tool_name.casefold()
            or "jira" in key or "confluence" in key or bool(COMPASS_RE.search(suffix)))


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
        created = datetime.fromisoformat(op["created_at"])
    except (KeyError, TypeError, ValueError):
        return False
    if created.tzinfo is None:
        return False
    return -FUTURE_SLACK <= now - created <= MAX_AGE


def claim(root: Path) -> tuple[bool, str]:
    """Mark the current operation as issued (exclusive create). (False, reason) when it already was or the
    marker cannot be written: the caller blocks (fail closed)."""
    path = Path(root) / USED_REL
    try:
        with open(path, "x", encoding="utf-8") as fh:
            fh.write(datetime.now(timezone.utc).isoformat() + "\n")
    except FileExistsError:
        return False, REASON_USED
    except OSError:
        return False, REASON_MARK
    return True, ""


def decide(payload: dict, root: Path, now: datetime | None = None, *, claim_op: bool = True,
           in_scope: bool = False) -> tuple[Verdict, str]:
    """The verdict for one hook call. A matching write answers "ask" once per current operation: with `claim_op`
    the marker is created here; the hook script passes False and claims only when its final verdict is ask.
    `in_scope`: the hook already found the project initialised (also when a branch holds config.yml but the
    working tree lost it), so the config.yml check here is skipped."""
    if not in_scope and not is_zavisha_project(root):
        return "allow", ""
    name = payload.get("tool_name") if isinstance(payload, dict) else None
    if not isinstance(name, str) or not name:
        return "block", "Zavisha tracker guard: malformed hook input (no tool_name)"
    if not is_tracker_tool(name):
        return "allow", ""
    suffix = _suffix(name)
    key = suffix.casefold()
    if "delete" in key or key in NEVER_CF:
        return "block", REASON_DELETE
    exists, op = _read_current_op(root)
    now = now or datetime.now(timezone.utc)
    fresh = op is not None and _fresh(op, now)
    if key in WRITE_CF:
        tool_input = payload.get("tool_input")
        if not isinstance(tool_input, dict):
            return "block", "Zavisha tracker guard: malformed hook input (tool_input is not an object)"
        if op is None:
            return "block", REASON_PLAN
        if not fresh:
            return "block", REASON_STALE
        if str(op.get("tool", "")).casefold() != key or op.get("arguments_sha") != arguments_sha(tool_input):
            return "block", REASON_PLAN
        used = Path(root) / USED_REL
        if os.path.lexists(used):
            return "block", REASON_USED
        if claim_op:
            ok, why = claim(root)
            if not ok:
                return "block", why
        return "ask", f"Zavisha publish: {op.get('operation_id')} {op.get('unit_id')}"
    # An unreadable op counts as active (fail closed); a stale one means no apply loop is running.
    active = exists and (op is None or fresh)
    if active and key not in READ_CF:
        return "block", f"Zavisha publish: {suffix} is not allowed while an apply loop is active; reads only"
    return "allow", ""
