"""Diagram artifact tables -> typed model.

A diagram artifact keeps three tables: `nodes` (`| Id | Kind | Name | Group | Audience | Source |`), `edges`
(`| From | To | Label | Data | Personal | Audience | Source |`) and `groups`
(`| Id | Name | Kind | Parent | Source |`). Column order is free; header names match case-insensitively.
A row whose first cell starts with `<` is a template placeholder and is skipped. An empty `Audience` means `all`.
Only the standard library is used; parsing is deterministic.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .analysis_spec import _result
from .knowledge_checks import table_rows
from .results import CheckResult, CheckStatus

DIAGRAM_TYPES: dict[str, frozenset[str]] = {
    "data-flow": frozenset({"actor", "process", "store", "external"}),
    "context": frozenset({"person", "system", "external"}),
}
PERSONAL_VALUES = ("personal", "pseudonymised", "none")
AUDIENCES = ("all", "tech")
GROUP_KINDS = ("boundary", "group")

_COLUMNS = {
    "nodes": ("Id", "Kind", "Name", "Group", "Audience", "Source"),
    "edges": ("From", "To", "Label", "Data", "Personal", "Audience", "Source"),
    "groups": ("Id", "Name", "Kind", "Parent", "Source"),
}


@dataclass(frozen=True)
class Node:
    id: str
    kind: str
    name: str
    group: str
    audience: str
    source: str
    line: int


@dataclass(frozen=True)
class Edge:
    src: str
    dst: str
    label: str
    data: str
    personal: str
    audience: str
    source: str
    line: int


@dataclass(frozen=True)
class Group:
    id: str
    name: str
    kind: str
    parent: str
    source: str
    line: int


@dataclass
class Diagram:
    type: str
    nodes: list[Node]
    edges: list[Edge]
    groups: list[Group]
    path: Path


def _plain(text: str) -> str:
    return re.sub(r"[*`]", "", text).strip()


def _table(path: Path, section: str) -> tuple[list[dict[str, str]], list[int], list[CheckResult]]:
    """Rows of one section as {Column: cell} dicts (placeholders skipped), their lines, and structural results."""
    rows = table_rows(path, section)
    if not rows and section == "groups":
        return [], [], []  # a diagram without groups is valid; an empty table cannot be told from a missing one
    if not rows:
        return [], [], [_result("diagram.table", CheckStatus.FAILED,
                                f"section '{section}' has no table rows", path)]
    header = [_plain(h).lower() for h in (rows[0].header or [])]
    missing = [c for c in _COLUMNS[section] if c.lower() not in header]
    if missing:
        return [], [], [_result("diagram.table", CheckStatus.FAILED,
                                f"table in '{section}' lacks column(s): {', '.join(missing)}",
                                f"{path}:{rows[0].line}")]
    out: list[dict[str, str]] = []
    lines: list[int] = []
    for row in rows:
        cells = [_plain(c) for c in row.cells]
        if not cells or cells[0].startswith("<"):
            continue
        out.append({c: (cells[header.index(c.lower())] if header.index(c.lower()) < len(cells) else "")
                    for c in _COLUMNS[section]})
        lines.append(row.line)
    return out, lines, []


def parse_diagram(path: Path, diagram_type: str) -> tuple[Diagram, list[CheckResult]]:
    """Model of the `nodes`, `edges` and `groups` tables; results hold structural problems (missing table or column)."""
    path = Path(path)
    results: list[CheckResult] = []
    node_rows, node_lines, res = _table(path, "nodes")
    results += res
    edge_rows, edge_lines, res = _table(path, "edges")
    results += res
    group_rows, group_lines, res = _table(path, "groups")
    results += res
    nodes = [Node(r["Id"], r["Kind"], r["Name"], r["Group"], r["Audience"] or "all", r["Source"], n)
             for r, n in zip(node_rows, node_lines)]
    edges = [Edge(r["From"], r["To"], r["Label"], r["Data"], r["Personal"], r["Audience"] or "all", r["Source"], n)
             for r, n in zip(edge_rows, edge_lines)]
    groups = [Group(r["Id"], r["Name"], r["Kind"], r["Parent"], r["Source"], n)
              for r, n in zip(group_rows, group_lines)]
    return Diagram(diagram_type, nodes, edges, groups, path), results
