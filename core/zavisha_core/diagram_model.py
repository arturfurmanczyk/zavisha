"""Diagram artifact tables -> typed model.

A `data-flow` or `context` artifact keeps three tables: `nodes` (`| Id | Kind | Name | Group | Audience | Source |`),
`edges` (`| From | To | Label | Data | Personal | Audience | Source |`) and `groups`
(`| Id | Name | Kind | Parent | Source |`). Other types name their tables and columns in their `TypeSchema`
(`diagram_types`), which maps them onto the same model. Column order is free; header names match case-insensitively.
A row whose first cell starts with `<` is a template placeholder and is skipped. An empty `Audience` means `all`.
Only the standard library is used; parsing is deterministic.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .analysis_spec import _result
from .diagram_types import GROUP_COLUMNS, SCHEMAS, TypeSchema
from .knowledge_checks import table_rows
from .results import CheckResult, CheckStatus

DIAGRAM_TYPES: dict[str, frozenset[str]] = {name: s.kinds for name, s in SCHEMAS.items()}
PERSONAL_VALUES = ("personal", "pseudonymised", "none")
AUDIENCES = ("all", "tech")
# The `src` of a state-machine edge that leaves the implicit initial pseudo-state (Mermaid `[*]`, a dot in draw.io):
# no node stands for it. A host lifecycle uses it for each first transition, so its event and guard are drawn and
# several first transitions keep one initial; a standalone diagram marks its initial state by kind instead.
INITIAL = "[*]"
GROUP_KINDS = ("boundary", "group")


@dataclass(frozen=True)
class Node:
    id: str
    kind: str
    name: str
    group: str
    audience: str
    source: str
    line: int
    term: str = ""  # domain-model: the glossary TERM-NNN id
    tech: str = ""  # c4-container: technology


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
    tech: str = ""  # c4-container: technology / protocol
    order: str = ""  # sequence: the `#` cell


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


# Columns whose `*` is content, not emphasis (domain-model multiplicity `0..*`): only backticks are taken out.
_STARS_KEPT = frozenset({"multiplicity"})


def _cell_text(text: str, column: str) -> str:
    return re.sub(r"`", "", text).strip() if column.lower() in _STARS_KEPT else _plain(text)


def _table(path: Path, section: str, columns: tuple[str, ...],
           optional: bool = False) -> tuple[list[dict[str, str]], list[int], list[CheckResult]]:
    """Rows of one section as {Column: cell} dicts (placeholders skipped), their lines, and structural results."""
    rows = table_rows(path, section)
    if not rows and optional:
        return [], [], []  # a diagram without groups is valid; an empty table cannot be told from a missing one
    if not rows:
        return [], [], [_result("diagram.table", CheckStatus.FAILED,
                                f"section '{section}' has no table rows", path)]
    header = [_plain(h).lower() for h in (rows[0].header or [])]
    missing = [c for c in columns if c.lower() not in header]
    if missing:
        return [], [], [_result("diagram.table", CheckStatus.FAILED,
                                f"table in '{section}' lacks column(s): {', '.join(missing)}",
                                f"{path}:{rows[0].line}")]
    out: list[dict[str, str]] = []
    lines: list[int] = []
    for row in rows:
        if not row.cells or _plain(row.cells[0]).startswith("<"):
            continue
        out.append({c: (_cell_text(row.cells[header.index(c.lower())], c)
                        if header.index(c.lower()) < len(row.cells) else "") for c in columns})
        lines.append(row.line)
    return out, lines, []


def _fields(row: dict[str, str], columns: dict[str, str]) -> dict[str, str]:
    return {columns[c]: value for c, value in row.items()}


def _node(row: dict[str, str], line: int, s: TypeSchema) -> Node:
    f = _fields(row, s.node_columns)
    return Node(f["id"], s.fixed_kind or f.get("kind", ""), f.get("name", ""), f.get("group", ""),
                f.get("audience") or "all", f.get("source", ""), line, f.get("term", ""), f.get("tech", ""))


def _edge(row: dict[str, str], line: int, s: TypeSchema) -> Edge:
    f = _fields(row, s.edge_columns)
    return Edge(f["src"], f["dst"], f.get("label", ""), f.get("data", ""), f.get("personal", ""),
                f.get("audience") or "all", f.get("source", ""), line, f.get("tech", ""), f.get("order", ""))


def parse_diagram(path: Path, diagram_type: str) -> tuple[Diagram, list[CheckResult]]:
    """Model of the type's node, edge and group tables (see `diagram_types`); results hold structural problems
    (missing table or column), naming the type's own tables."""
    path = Path(path)
    s = SCHEMAS.get(diagram_type, SCHEMAS["data-flow"])
    results: list[CheckResult] = []
    node_rows, node_lines, res = _table(path, s.node_table, tuple(s.node_columns))
    results += res
    edge_rows, edge_lines, res = _table(path, s.edge_table, tuple(s.edge_columns))
    results += res
    group_rows, group_lines, res = (_table(path, s.group_table, tuple(GROUP_COLUMNS), optional=True)
                                    if s.group_table else ([], [], []))
    results += res
    nodes = [_node(r, n, s) for r, n in zip(node_rows, node_lines)]
    edges = [_edge(r, n, s) for r, n in zip(edge_rows, edge_lines)]
    groups = [Group(r["Id"], r["Name"], r["Kind"], r["Parent"], r["Source"], n)
              for r, n in zip(group_rows, group_lines)]
    return Diagram(diagram_type, nodes, edges, groups, path), results
