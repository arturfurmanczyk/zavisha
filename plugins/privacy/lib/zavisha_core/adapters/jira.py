"""Jira adapter (Atlassian Rovo MCP; see docs/research/2026-12-plan05-trackers.md).

Descriptions are Markdown both ways (`contentFormat` / `responseContentFormat`); ADF is never sent or parsed.
The identity lives in a custom field `customfield_<n>`. A 200 response without an issue key (write) or without
an `issues` list (search) is a failure, not an empty result."""
from __future__ import annotations

import re
from datetime import datetime

from ..publish_config import Destination
from ..publish_plan import Observation
from ..publish_units import Unit
from .tracker import (MAX_CANDIDATES, Kind, ToolCall, candidates_outcome, check_kind, content_sha, error_obs,
                      error_text, limits_problems, search_outcome)

NAME_LIMIT = 255
DESCRIPTION_LIMIT = 30000  # Jira's own cap is 32767; working cap with a safety margin


def _fields(result: dict) -> dict:
    f = result.get("fields")
    return f if isinstance(f, dict) else {}


def _identity(issue: dict, field: str) -> str | None:
    value = _fields(issue).get(field)
    return value if isinstance(value, str) else None


def _exposes(issue: dict, field: str) -> bool:
    return field in _fields(issue)


def _key(issue: dict) -> str:
    return issue["key"] if isinstance(issue.get("key"), str) else ""


def _field_number(identity_field: str) -> str:
    m = re.fullmatch(r"(?:customfield_)?(\d+)", identity_field)
    if not m:
        raise ValueError(f"identity field is not a Jira custom field id: {identity_field!r}")
    return m.group(1)


def _field_key(identity_field: str) -> str:
    return "customfield_" + _field_number(identity_field)


class JiraAdapter:
    name_limit = NAME_LIMIT
    description_limit = DESCRIPTION_LIMIT

    def limits_check(self, unit: Unit) -> list[str]:
        return limits_problems(unit, NAME_LIMIT, DESCRIPTION_LIMIT)

    def _guard(self, unit: Unit) -> None:
        if self.limits_check(unit):
            raise ValueError("too long")

    def create_call(self, unit: Unit, dest: Destination) -> ToolCall:
        self._guard(unit)
        return ToolCall("createJiraIssue", {
            "cloudId": dest.container["cloud_id"],
            "projectKey": dest.container["project_key"],
            "issueType": dest.container.get("issue_type", "Story"),
            "summary": unit.title,
            "description": unit.body,
            "contentFormat": "markdown",
            "additional_fields": {_field_key(dest.identity_field): unit.id},
        })

    def update_call(self, unit: Unit, dest: Destination, remote_id: str) -> ToolCall:
        self._guard(unit)
        return ToolCall("editJiraIssue", {
            "cloudId": dest.container["cloud_id"],
            "issueIdOrKey": remote_id,
            "fields": {"summary": unit.title, "description": unit.body},
            "additional_fields": {_field_key(dest.identity_field): unit.id},
            "contentFormat": "markdown",
        })

    def read_call(self, dest: Destination, remote_id: str) -> ToolCall:
        return ToolCall("getJiraIssue", {
            "cloudId": dest.container["cloud_id"],
            "issueIdOrKey": remote_id,
            "fields": ["summary", "description", _field_key(dest.identity_field)],
            "responseContentFormat": "markdown",
        })

    def search_call(self, dest: Destination, unit_id: str, page: str | int | None = None) -> ToolCall:
        token = unit_id.replace("\\", "\\\\").replace('"', '\\"')
        project = dest.container["project_key"].replace("\\", "\\\\").replace('"', '\\"')
        jql = f'project = "{project}" AND cf[{_field_number(dest.identity_field)}] ~ "\\"{token}\\""'
        args: dict = {"cloudId": dest.container["cloud_id"], "jql": jql, "fields": [_field_key(dest.identity_field)]}
        if page is not None:
            args["nextPageToken"] = page
        return ToolCall("searchJiraIssuesUsingJql", args)

    def parse_write(self, result: dict) -> tuple[str, str]:
        err = error_text(result)
        if err:
            raise ValueError(f"tool error: {err}")
        key = result.get("key")
        if not key or not isinstance(key, str):
            raise ValueError("write result has no issue key")
        return key, str(result.get("url") or "")

    def remote_sha(self, result: dict) -> str | None:
        f = _fields(result)
        summary, description = f.get("summary"), f.get("description")
        if not isinstance(summary, str) or not isinstance(description, str):
            return None  # missing, or not Markdown text (for example ADF): not comparable
        return content_sha(summary, description)

    def read_id(self, result: dict) -> str:
        """The item id of a read result as a search lists it ("" when there is none)."""
        return _key(result)

    def read_fields(self, result: dict) -> tuple[str, str | None]:
        """The summary and description of a read result (description None when missing or not Markdown text)."""
        f = _fields(result)
        summary, description = f.get("summary"), f.get("description")
        return (summary if isinstance(summary, str) else ""), (description if isinstance(description, str) else None)

    def next_page_call(self, dest: Destination, unit_id: str, result: dict | list[dict] | None) -> ToolCall | None:
        """The search call for the next page when the last page carries a `nextPageToken`, else None."""
        pages = result if isinstance(result, list) else [result]
        last = pages[-1] if pages and isinstance(pages[-1], dict) else {}
        token = last.get("nextPageToken")
        return self.search_call(dest, unit_id, token) if token else None

    def candidate_calls(self, dest: Destination, result: dict | list[dict] | None) -> list[ToolCall]:
        """Read calls for the search hits that do not expose the identity field (at most 5), plus the verified
        hit when there is one, so the later `candidates` observation sees every possible match."""
        field = _field_key(dest.identity_field)
        pages = result if isinstance(result, list) else [result]
        hits = [i for p in pages if isinstance(p, dict) and isinstance(p.get("issues"), list)
                for i in p["issues"] if isinstance(i, dict)]
        cands = [i for i in hits if not _exposes(i, field)]
        if not cands or len(cands) > MAX_CANDIDATES or not all(_key(i) for i in cands):
            return []
        verified = [i for i in hits if _exposes(i, field) and _identity(i, field) and _key(i)]
        return [self.read_call(dest, _key(i)) for i in [*cands, *verified]]

    def observe(self, unit_id: str, result: dict | list[dict] | None, error: str | None, now: datetime, *,
                kind: Kind, identity_field: str) -> Observation:
        check_kind(kind)
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        if error:
            return error_obs(unit_id, error, now)
        if result is None:
            return error_obs(unit_id, "no result", now)
        field = _field_key(identity_field)
        if kind == "read":
            if not isinstance(result, dict):
                return error_obs(unit_id, "unexpected result shape", now)
            err = error_text(result)
            if err:
                return error_obs(unit_id, err, now)
            if not result.get("key"):
                return error_obs(unit_id, "read result has no issue key", now)
            if _identity(result, field) != unit_id:
                return error_obs(unit_id, "identity field mismatch", now)
            return Observation(unit_id, "found", result["key"], self.remote_sha(result), now)
        if kind == "candidates":
            return candidates_outcome(unit_id, now, result, lambda r: _identity(r, field), _key, self.remote_sha)
        pages = result if isinstance(result, list) else [result]
        if not pages:
            return error_obs(unit_id, "no result", now)
        hits: list[dict] = []
        for page in pages:
            err = error_text(page)
            if err:
                return error_obs(unit_id, err, now)
            issues = page.get("issues")
            if not isinstance(issues, list):
                return error_obs(unit_id, "search result has no issues list", now)
            hits.extend(i for i in issues if isinstance(i, dict))
        if pages[-1].get("nextPageToken"):
            return error_obs(unit_id, "incomplete search", now)
        exact = [i for i in hits if _identity(i, field) == unit_id]
        candidates = [i for i in hits if not _exposes(i, field)]
        out = search_outcome(unit_id, now, exact, candidates, _key)
        if out is not None:
            return out
        if not _key(exact[0]):
            return error_obs(unit_id, "search hit has no issue key", now)
        return Observation(unit_id, "found", _key(exact[0]), self.remote_sha(exact[0]), now)
