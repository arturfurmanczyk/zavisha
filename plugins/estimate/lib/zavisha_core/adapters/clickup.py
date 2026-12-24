"""ClickUp adapter (claude.ai connector tools; see docs/research/2026-12-plan05-trackers.md).

Description on read: the get_task shape is unconfirmed, so the first non-empty of `markdown_description`
(closest to what was sent), `text_content`, `description` is used; `normalize` makes Markdown and plain text
comparable. The search re-verifies every hit's identity value client-side because an unknown `field_id`
silently drops the filter on the server."""
from __future__ import annotations

from datetime import datetime

from ..publish_config import Destination
from ..publish_plan import Observation
from ..publish_units import Unit
from .tracker import (MAX_CANDIDATES, Kind, ToolCall, candidates_outcome, check_kind, content_sha, error_obs,
                      error_text, limits_problems, search_outcome)

NAME_LIMIT = 255
DESCRIPTION_LIMIT = 50000
DESCRIPTION_KEYS = ("markdown_description", "text_content", "description")


def _description(result: dict) -> str | None:
    present = [result[k] for k in DESCRIPTION_KEYS if k in result and isinstance(result[k], str)]
    if not present:
        return None
    return next((v for v in present if v), "")


def _identity(task: dict, field_id: str) -> str | None:
    for f in task.get("custom_fields") or []:
        if isinstance(f, dict) and f.get("id") == field_id:
            value = f.get("value")
            return value if isinstance(value, str) else None
    return None


def _exposes(task: dict, field_id: str) -> bool:
    return any(isinstance(f, dict) and f.get("id") == field_id for f in task.get("custom_fields") or [])


def _task_id(task: dict) -> str:
    return str(task["id"]) if task.get("id") else ""


class ClickUpAdapter:
    name_limit = NAME_LIMIT
    description_limit = DESCRIPTION_LIMIT

    def limits_check(self, unit: Unit) -> list[str]:
        return limits_problems(unit, NAME_LIMIT, DESCRIPTION_LIMIT)

    def _guard(self, unit: Unit) -> None:
        if self.limits_check(unit):
            raise ValueError("too long")

    def create_call(self, unit: Unit, dest: Destination) -> ToolCall:
        self._guard(unit)
        return ToolCall("clickup_create_task", {
            "list_id": dest.container["list_id"],
            "name": unit.title,
            "markdown_description": unit.body,
            "custom_fields": [{"id": dest.identity_field, "value": unit.id}],
        })

    def update_call(self, unit: Unit, dest: Destination, remote_id: str) -> ToolCall:
        self._guard(unit)
        return ToolCall("clickup_update_task", {
            "task_id": remote_id,
            "name": unit.title,
            "markdown_description": unit.body,
            "custom_fields": [{"id": dest.identity_field, "value": unit.id}],
        })

    def read_call(self, dest: Destination, remote_id: str) -> ToolCall:
        return ToolCall("clickup_get_task", {"task_id": remote_id, "include": ["custom_fields", "description"]})

    def search_call(self, dest: Destination, unit_id: str, page: str | int | None = None) -> ToolCall:
        args: dict = {
            "list_ids": [dest.container["list_id"]],
            "custom_fields": [{"field_id": dest.identity_field, "operator": "==", "value": unit_id}],
            "include_closed": True,
            "subtasks": True,
        }
        if page is not None:
            args["page"] = page
        return ToolCall("clickup_filter_tasks", args)

    def parse_write(self, result: dict) -> tuple[str, str]:
        err = error_text(result)
        if err:
            raise ValueError(f"tool error: {err}")
        if result.get("success") is False:
            raise ValueError("tool reported success: false")
        # The ClickUp MCP server returns {"success", "task_id", "task_url"} (live, Task 13); the REST API "id", "url".
        remote_id = result.get("id") or result.get("task_id")
        if not remote_id or not isinstance(remote_id, (str, int)):
            raise ValueError("write result has no task id")
        return str(remote_id), str(result.get("url") or result.get("task_url") or "")

    def remote_sha(self, result: dict) -> str | None:
        name = result.get("name")
        description = _description(result)
        if not isinstance(name, str) or description is None:
            return None
        return content_sha(name, description)

    def read_id(self, result: dict) -> str:
        """The item id of a read result as a search lists it ("" when there is none)."""
        return _task_id(result)

    def read_fields(self, result: dict) -> tuple[str, str | None]:
        """The name and description of a read result (description None when the result has none)."""
        name = result.get("name")
        return (name if isinstance(name, str) else ""), _description(result)

    def next_page_call(self, dest: Destination, unit_id: str, result: dict | list[dict] | None) -> ToolCall | None:
        """The search call for the next page when the last page says `has_more`, else None."""
        pages = result if isinstance(result, list) else [result]
        last = pages[-1] if pages and isinstance(pages[-1], dict) else {}
        if not last.get("has_more"):
            return None
        page = last.get("next_page")
        return self.search_call(dest, unit_id, page if isinstance(page, (int, str)) and page != "" else len(pages))

    def candidate_calls(self, dest: Destination, result: dict | list[dict] | None) -> list[ToolCall]:
        """Read calls for the search hits that do not expose the identity field (at most 5), plus the verified
        hit when there is one, so the later `candidates` observation sees every possible match."""
        pages = result if isinstance(result, list) else [result]
        hits = [t for p in pages if isinstance(p, dict) and isinstance(p.get("tasks"), list)
                for t in p["tasks"] if isinstance(t, dict)]
        cands = [t for t in hits if not _exposes(t, dest.identity_field)]
        if not cands or len(cands) > MAX_CANDIDATES or not all(_task_id(t) for t in cands):
            return []
        verified = [t for t in hits if _exposes(t, dest.identity_field) and _identity(t, dest.identity_field)
                    and _task_id(t)]
        return [self.read_call(dest, _task_id(t)) for t in [*cands, *verified]]

    def observe(self, unit_id: str, result: dict | list[dict] | None, error: str | None, now: datetime, *,
                kind: Kind, identity_field: str) -> Observation:
        check_kind(kind)
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        if error:
            return error_obs(unit_id, error, now)
        if result is None:
            return error_obs(unit_id, "no result", now)
        if kind == "read":
            if not isinstance(result, dict):
                return error_obs(unit_id, "unexpected result shape", now)
            err = error_text(result)
            if err:
                return error_obs(unit_id, err, now)
            if _identity(result, identity_field) != unit_id:
                return error_obs(unit_id, "identity field mismatch", now)
            if not result.get("id"):
                return error_obs(unit_id, "read result has no task id", now)
            return Observation(unit_id, "found", str(result["id"]), self.remote_sha(result), now)
        if kind == "candidates":
            return candidates_outcome(unit_id, now, result, lambda r: _identity(r, identity_field), _task_id,
                                      self.remote_sha)
        pages = result if isinstance(result, list) else [result]
        if not pages:
            return error_obs(unit_id, "no result", now)
        hits: list[dict] = []
        for page in pages:
            err = error_text(page)
            if err:
                return error_obs(unit_id, err, now)
            tasks = page.get("tasks")
            if not isinstance(tasks, list):
                return error_obs(unit_id, "search result has no tasks list", now)
            hits.extend(t for t in tasks if isinstance(t, dict))
        if pages[-1].get("has_more"):
            return error_obs(unit_id, "incomplete search", now)
        exact = [t for t in hits if _identity(t, identity_field) == unit_id]
        candidates = [t for t in hits if not _exposes(t, identity_field)]
        out = search_outcome(unit_id, now, exact, candidates, _task_id)
        if out is not None:
            return out
        if not _task_id(exact[0]):
            return error_obs(unit_id, "search hit has no task id", now)
        return Observation(unit_id, "found", _task_id(exact[0]), self.remote_sha(exact[0]), now)
