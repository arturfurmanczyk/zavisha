"""Tracker adapter protocol: pure functions that build MCP tool calls and read tool results.

Nothing here talks to a tracker. The skill executes each ToolCall with the session's MCP server (it adds the
server prefix; `tool` is the bare name such as `clickup_create_task`) and feeds the raw result back to
`observe` / `parse_write`. The identity (unit id, verbatim) lives only in the identity custom field, never in
the title, labels or tags (the description cites it only in the source reference). Content is never
truncated: a unit over a limit is refused."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from ..publish_config import Destination
from ..publish_markdown import normalize
from ..publish_plan import Observation
from ..publish_units import Unit

Kind = Literal["read", "search", "candidates"]
KINDS = ("read", "search", "candidates")
MAX_CANDIDATES = 5
UNVERIFIED = "unverified candidates: "


@dataclass
class ToolCall:
    tool: str  # tool name without the server prefix
    arguments: dict


class TrackerAdapter(Protocol):
    name_limit: int
    description_limit: int

    def limits_check(self, unit: Unit) -> list[str]: ...
    def create_call(self, unit: Unit, dest: Destination) -> ToolCall: ...
    def update_call(self, unit: Unit, dest: Destination, remote_id: str) -> ToolCall: ...
    def read_call(self, dest: Destination, remote_id: str) -> ToolCall: ...
    def search_call(self, dest: Destination, unit_id: str, page: str | int | None = None) -> ToolCall: ...
    def parse_write(self, result: dict) -> tuple[str, str]: ...
    def observe(self, unit_id: str, result: dict | list[dict] | None, error: str | None, now: datetime, *,
                kind: Kind, identity_field: str) -> Observation: ...
    def remote_sha(self, result: dict) -> str | None: ...
    def read_fields(self, result: dict) -> tuple[str, str | None]: ...
    def read_id(self, result: dict) -> str: ...
    def candidate_calls(self, dest: Destination, result: dict | list[dict] | None) -> list[ToolCall]: ...
    def next_page_call(self, dest: Destination, unit_id: str, result: dict | list[dict] | None) -> ToolCall | None: ...


def content_sha(name: str, description: str) -> str:
    """SHA-256 of `normalize(name) + "\\n\\n" + normalize(description)` (UTF-8)."""
    text = normalize(name) + "\n\n" + normalize(description)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def limits_problems(unit: Unit, name_limit: int, description_limit: int) -> list[str]:
    out = []
    if len(unit.title) > name_limit:
        out.append("too long: name")
    if len(unit.body) > description_limit:
        out.append("too long: description")
    return out


def error_obs(unit_id: str, detail: str, now: datetime) -> Observation:
    return Observation(unit_id, "error", None, None, now, detail)


def error_text(result: object) -> str | None:
    """The error message when a tool result is an error body, else None."""
    if not isinstance(result, dict):
        return "unexpected result shape"
    for key in ("error", "errors", "errorMessages"):
        value = result.get(key)
        if value:
            return str(value)[:300]
    return None


def adapter_for(target: str) -> TrackerAdapter:
    if target == "clickup":
        from .clickup import ClickUpAdapter
        return ClickUpAdapter()
    if target == "jira":
        from .jira import JiraAdapter
        return JiraAdapter()
    raise ValueError(f"unknown tracker target: {target!r}")


def check_kind(kind: str) -> None:
    if kind not in KINDS:
        raise ValueError(f"unknown observe kind: {kind!r}")


def search_outcome(unit_id: str, now: datetime, exact: list[dict], candidates: list[dict], id_of) -> Observation:
    """Decide a search from its hits. `exact` hits expose the identity field with the right value; `candidates`
    do not expose the field at all (the search cannot show it), so they are unverified and must be read."""
    if len(exact) > 1:
        return error_obs(unit_id, "duplicate identity", now)
    if candidates:
        if len(candidates) > MAX_CANDIDATES:
            return error_obs(unit_id, "too many unverified candidates", now)
        ids = [id_of(c) for c in candidates]
        if not all(ids):
            return error_obs(unit_id, "search hit has no id", now)
        return error_obs(unit_id, UNVERIFIED + ", ".join(ids), now)
    if not exact:
        return Observation(unit_id, "absent", None, None, now)
    return None  # type: ignore[return-value]  # one verified hit: the adapter builds the found observation


def candidates_outcome(unit_id: str, now: datetime, result, identity_of, id_of, sha_of) -> Observation:
    """`result` is the list of read results of the candidates; count exact identity matches."""
    reads = result if isinstance(result, list) else [result]
    if not reads:
        return error_obs(unit_id, "no result", now)
    exact = []
    for r in reads:
        err = error_text(r)
        if err:
            return error_obs(unit_id, err, now)
        if identity_of(r) == unit_id:
            exact.append(r)
    if not exact:
        return Observation(unit_id, "absent", None, None, now)
    if len(exact) > 1:
        return error_obs(unit_id, "duplicate identity", now)
    rid = id_of(exact[0])
    if not rid:
        return error_obs(unit_id, "read result has no id", now)
    return Observation(unit_id, "found", rid, sha_of(exact[0]), now)
