"""Writing the tables of a diagram artifact: `write_tables` replaces every body row of the type's tables,
`_edit_tables` edits in place only the rows and cells a difference is about. Everything else in the text stays
byte-identical, line breaks included."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .artifact import SECTION_RE
from .chain import _cell
from .diagram_diff import Change
from .diagram_mermaid import view
from .diagram_model import Diagram, Edge, Group, Node
from .diagram_model import _plain as _plain_cell
from .diagram_rows import view_edge_rows
from .diagram_types import TypeSchema, schema_for
from .knowledge_checks import _SEPARATOR_CELL_RE, _body_start, _split_row
from .markdown_scan import FenceTracker

_ELEMENTS = ("node", "edge", "group")
# Model fields a change may rewrite (written to the columns the type maps them to); every other cell of an existing
# row keeps its original text.
# `tech` is written only for a type that maps it to a column (c4-container's Technology).
_EDITED = {"node": ("name", "group", "tech", "kind"), "group": ("name", "parent", "kind"),
           "edge": ("src", "dst", "label", "data", "personal", "tech")}


class _NotApplied(Exception):
    """The difference cannot be applied to the file as it is now; nothing is written."""


@dataclass
class _Table:
    header: list[str]  # column names, plain and lowercase
    first: int  # index of the header line
    last: int  # index of the last line of the table
    body: list[int] = field(default_factory=list)  # indexes of body rows (separator excluded)


def _element(row: Node | Edge | Group) -> str:
    return "node" if isinstance(row, Node) else "edge" if isinstance(row, Edge) else "group"


def _values(row: Node | Edge | Group, s: TypeSchema) -> dict[str, str]:
    """{table column: cell} of a row in the tables of the type `s`."""
    return {col: getattr(row, f) for col, f in s.columns_of(_element(row)).items()}


def _tables(s: TypeSchema) -> dict[str, str]:
    """element word -> table name, for the tables the type has."""
    return {el: t for el in _ELEMENTS if (t := s.table_of(el))}


def _ending(line: str) -> tuple[str, str]:
    """(text, line break) of one line kept with its break."""
    parts = line.splitlines()
    body = parts[0] if parts else ""
    return body, line[len(body):]


def _locate(lines: list[str], sections: tuple[str, ...] = ("nodes", "edges", "groups")) -> dict[str, _Table]:
    """The first table of each of `sections` (a type's tables), found the way `table_rows` reads them
    (frontmatter and fenced blocks skipped, so line indexes agree with the `line` of a parsed row)."""
    found: dict[str, _Table] = {}
    fence = FenceTracker()
    section: str | None = None
    current: _Table | None = None
    in_table = False
    for idx in range(_body_start(lines), len(lines)):
        text = _ending(lines[idx])[0]
        if fence.skip(text):
            continue
        marker = SECTION_RE.search(text)
        if marker:
            section = marker.group(1)
        if not text.lstrip().startswith("|"):
            in_table, current = False, None
            continue
        cells = _split_row(text)
        if cells and all(_SEPARATOR_CELL_RE.match(c) for c in cells if c):
            if current is not None:
                current.last = idx
            continue
        if not in_table:
            in_table = True
            if section in sections and section not in found:
                current = found[section] = _Table([_plain_cell(c).lower() for c in cells], idx, idx)
            continue
        if current is not None:
            current.last = idx
            current.body.append(idx)
    return found


def _row_text(header: list[str], values: dict[str, str]) -> str:
    by_name = {k.lower(): v for k, v in values.items()}
    return "| " + " | ".join(_cell(by_name.get(h, "")) for h in header) + " |"


def _set_cells(line: str, header: list[str], values: dict[str, str]) -> str:
    """`line` with the named cells replaced; every other cell, the padding and the line break kept as they are."""
    body, end = _ending(line)
    parts = re.split(r"(?<!\\)\|", body)
    lead, cells = parts[0], parts[1:]
    trail = cells.pop() if cells and not cells[-1].strip() else None
    for name, value in values.items():
        i = header.index(name.lower())
        while len(cells) <= i:
            cells.append("  ")
        cells[i] = f" {_cell(value)} " if value else "  "
    return "|".join([lead, *cells] + ([trail] if trail is not None else [])) + end


def _is_placeholder(line: str) -> bool:
    cells = _split_row(_ending(line)[0])
    return bool(cells) and _plain_cell(cells[0]).startswith("<")


def _rebuild(lines: list[str], tables: dict[str, _Table], dropped: set[int], updates: dict[int, dict[str, str]],
             header_of: dict[int, list[str]], appended: dict[str, list[str]]) -> str:
    after = {tables[s].last: s for s, rows in appended.items() if rows}
    out: list[str] = []
    for idx, line in enumerate(lines):
        if idx not in dropped:
            out.append(_set_cells(line, header_of[idx], updates[idx]) if idx in updates else line)
        if idx in after:
            section = after[idx]
            nl = _ending(lines[tables[section].first])[1] or "\n"
            if out and not _ending(out[-1])[1]:
                out[-1] += nl
            out += [row + nl for row in appended[section]]
    return "".join(out)


def write_tables(text: str, nodes: list[Node], edges: list[Edge], groups: list[Group],
                 diagram_type: str = "data-flow") -> str:
    """`text` with the body rows of the type's node, edge and group tables replaced by the given rows (written in
    each table's own column order, `|` escaped, placeholder rows dropped); everything else stays byte-identical.
    Raises ValueError when a section with rows to write has no table (or the type has no such table)."""
    s = schema_for(diagram_type)
    names = _tables(s)
    lines = text.splitlines(keepends=True)
    tables = _locate(lines, tuple(names.values()))
    given = {"node": nodes, "edge": edges, "group": groups}
    missing = [names.get(el, el + "s") for el in _ELEMENTS if given[el] and names.get(el) not in tables]
    if missing:
        raise ValueError(f"no table in section(s): {', '.join(missing)}")
    dropped = {i for t in tables.values() for i in t.body}
    appended = {t: [_row_text(tables[t].header, _values(r, s)) for r in given[el]]
                for el, t in names.items() if t in tables}
    return _rebuild(lines, tables, dropped, {}, {}, appended)


def _edit_tables(text: str, d: Diagram, audience: str, changes: list[Change], sources: dict[int, str],
                 seen: tuple = ()) -> str:
    """`text` with `changes` made: rows of renamed, moved, relabelled and reconnected elements edited in place
    (only the cells the change is about), removed rows deleted, new rows appended to their table in change order.
    Raises _NotApplied when the tables no longer match the difference: a row moved to another line, or (`seen`, the
    rows the difference was made from) a row of a change that reads otherwise now."""
    s = schema_for(d.type)
    names = _tables(s)
    lines = text.splitlines(keepends=True)
    tables = _locate(lines, tuple(names.values()))
    v = view(d, audience)
    rows: dict[str, dict[str, Node | Edge | Group]] = {"node": {}, "group": {},
                                                       "edge": dict(view_edge_rows(d, audience))}
    for n in v.nodes:
        rows["node"].setdefault(n.id, n)
    for g in v.groups:
        rows["group"].setdefault(g.id, g)
    seen_rows = {(element, k): row for element, k, row in seen}
    dropped: set[int] = set()
    updates: dict[int, dict[str, str]] = {}
    header_of: dict[int, list[str]] = {}
    appended: dict[str, list[str]] = {t: [] for t in names.values()}
    for c in changes:
        section = names.get(c.element, c.element + "s")
        if c.action == "add":
            if section not in tables:
                raise _NotApplied(f"the artifact has no {section} table for {c.element} {c.key}; "
                                  "add the section from the template")
            if "source" not in tables[section].header:
                raise _NotApplied(f"the {section} table has no Source column, so the EDIT id of {c.element} {c.key} "
                                  "would be lost; add the column from the template")
            appended[section].append(_row_text(tables[section].header,
                                               {**_values(c.row, s), "Source": sources[id(c)]}))  # type: ignore[arg-type]
            continue
        fresh = rows[c.element].get(c.key)
        if fresh is None or (c.row is not None and c.row.line != fresh.line):
            raise _NotApplied(f"{c.element} {c.key} is not where the difference found it; the tables changed, "
                              "run diff again")
        was = seen_rows.get((c.element, c.key))
        if was is not None and was != fresh:
            raise _NotApplied(f"{c.element} {c.key} was changed after the difference was made; the tables changed, "
                              "run diff again")
        idx = fresh.line - 1
        if section not in tables or idx not in tables[section].body:
            raise _NotApplied(f"{c.element} {c.key} (line {fresh.line}) is not in the first {section} table")
        if c.action == "remove":
            if idx in updates:
                raise _NotApplied(f"{c.element} {c.key} is both changed and removed")
            dropped.add(idx)
            continue
        if idx in dropped:
            raise _NotApplied(f"{c.element} {c.key} is both changed and removed")
        new, old = _values(c.row, s), _values(fresh, s)  # type: ignore[arg-type]
        column = {f: col for col, f in s.columns_of(c.element).items()}
        edited = [column[f] for f in _EDITED[c.element] if f in column]
        cells = {col: new[col] for col in edited if new[col] != old[col]}
        lost = [col for col in cells if col.lower() not in tables[section].header]
        if lost:
            raise _NotApplied(f"the {section} table has no {', '.join(lost)} column for {c.element} {c.key}; "
                              "add the column from the template")
        if cells:
            updates.setdefault(idx, {}).update(cells)
            header_of[idx] = tables[section].header
    for section, new_rows in appended.items():
        if new_rows:
            dropped |= {i for i in tables[section].body if _is_placeholder(lines[i])}
    return _rebuild(lines, tables, dropped, updates, header_of, appended)

