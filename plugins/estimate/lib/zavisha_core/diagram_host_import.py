"""`/diagram:import` of a file the check script drew from a host: edits written back into the host's own rows.

`host_of` reads the marker a generated file carries (`%% zavisha-host: <path>#<key>` on the first line of a `.mmd`;
for a `.drawio` the `zavisha-host` attribute of `<mxfile>`, else the `zavisha-host:` id of its first `<diagram>` page,
which draw.io Desktop keeps when it rebuilds `<mxfile>` on save); a file with neither is found by its place and name
(`located_host`), confirmed through the host's adapter. The difference is the standalone one (`diff_view` of the
host diagram's model); `plan_host_difference` says, change by change, where the host holds that fact:

- a name defined in the host row is renamed there (a container, actor, data store, a system the file defines
  itself, a boundary); a state name is renamed in every `From`/`To` of its object in `domain.md#states`;
- a label (a relation's verb, label, data, an event or rule, an integration's name and data) is changed in its row;
- a name defined elsewhere is listed and not written: a `see SYS-NNN` system (`knowledge/architecture.md`,
  `/architect:as-is-architecture`) and a glossary term (`/analyst:domain-glossary`);
- a new edge is a new relation row of the host (`domain.md#relations` or `#states`, the concept's `relations`, the
  as-is `integrations` with a new `IF-NNN` and its `data-flows` row) with `Source: EDIT-NNN` and an entry in the one
  register of diagram edits, `knowledge/diagrams/edits.md`;
- a new box of a kind the host has a table for is a new row (the next free id, its other cells `TBD`,
  `Source: EDIT-NNN`); a box whose fact lives outside the host (a `SYS-` system, a glossary term) is listed;
- any other change (a removed or reconnected edge, a moved box, a box redrawn as another kind, a group change) has
  no host row to go to: listed, never written. While any change is listed, the import is not recorded, so render
  keeps protecting the file.

Files of a host whose diagrams are export only are refused (`refusal`): `PROC-NNN.*` (the flow table; `.bpmn`
import comes later) and the interface `sequence`. Standard library only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .analysis_spec import _result
from .approval import bump_minor
from .artifact import Artifact, parse_artifact
from .diagram_host import SINGLE_VIEW, HostDiagram, _cell, _plain, _views, adapter_for, importable
from .diagram_apply import _decode, _reopen, edits_register, next_edit, write_with_register
from .diagram_diff import Change, Difference
from .diagram_read_drawio import drawio_marker, read_drawio
from .diagram_read_mermaid import read_mermaid
from .diagram_rows import initial_as_edges, view_edge_rows
from .diagram_table_write import _is_placeholder, _locate, _rebuild, _row_text
from .diagram_view import HOST_MARKER, ImportedView
from .diagram_model import INITIAL, Edge, Node
from .diagram_types import SCHEMAS
from .knowledge_checks import _split_row, table_rows
from .results import CheckResult, CheckStatus
from .states import _FINAL_RE as _FINAL

CHECK = "diagram.import"
_MMD_MARKER = re.compile(rf"^%% {HOST_MARKER}: (\S+)[ \t]*$")
GLOSSARY_SKILL = "/analyst:domain-glossary"
ARCHITECTURE_SKILL = "/architect:as-is-architecture"
# host key -> why its files are not imported (keys are those of `diagram_host`)
_EXPORT_ONLY = {
    "process": ("PROC-NNN diagrams are drawn from the flow table and are not imported (BPMN import comes in a later "
                "stage): change the flow table of the process model and run the check again"),
    "interface": ("import of sequence diagrams comes in a later stage: change the participants and flow tables of "
                  "the interface spec and run the check again"),
}
# (diagram type, host section of the edge row) -> {Edge field: host column} a relabel writes
_EDGE_COLUMNS = {
    ("state-machine", "states"): {"label": "Event", "data": "Rule"},
    ("domain-model", "relations"): {"label": "Verb", "data": "Multiplicity"},
    ("c4-container", "relations"): {"label": "Label", "data": "Data", "personal": "Personal", "tech": "Technology"},
    ("data-flow", "integrations"): {"label": "Integration"},
    ("data-flow", "data-stores"): {"data": "Holds"},
}
_FLOW_COLUMNS = {"data": "Data", "personal": "Personal"}  # as-is: an integration's data lives in data-flows
_EMPHASIS = re.compile(r"(\*\*|__|\*|_|`)(?=\S)(.+?)(?<=\S)\1")


def _raw(row, column: str) -> str:
    """A cell of `row` by header name (case-insensitive) as written, emphasis kept ("" when the column is missing)."""
    header = [_plain(h).lower() for h in (row.header or [])]
    i = header.index(column) if column in header else -1
    return row.cells[i].strip() if 0 <= i < len(row.cells) else ""


def _emphasised(raw: str, value: str) -> str:
    """`value` wrapped in the emphasis (`**`, `*`, `__`, `_` or a backtick) that wraps the whole of `raw`, so a
    rename keeps a bold or italic cell bold or italic; `value` as it is otherwise."""
    m = _EMPHASIS.fullmatch(raw.strip())
    return f"{m.group(1)}{value}{m.group(1)}" if m else value


_NAME_COLUMNS = {"systems": "System", "data-stores": "Store", "containers": "Container", "actors": "Name",
                 "boundaries": "Name"}
_THINGS = {"states": "state", "glossary": "concept", "systems": "system", "data-stores": "data store",
           "containers": "container", "actors": "actor", "boundaries": "boundary"}


@dataclass
class HostEdit:
    """One change of the difference in the host's words. `written`: it goes into the host (`cells`: host line ->
    {column: value} edited in place; `rows`: (section, {column: value}) appended, `Source` set on apply to the EDIT id
    of this edit); otherwise it is only listed. `entry` is the change as `edits.md` records it."""
    detail: str
    written: bool
    cells: dict[int, dict[str, str]] = field(default_factory=dict)
    rows: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    entry: str = ""


def file_marker(file: Path, root: Path) -> tuple[Path, str] | None:
    """(host file, diagram key) named by the marker of a generated `.mmd` (first line) or `.drawio` (`<mxfile>` or
    page, `drawio_marker`); None when it has none, cannot be read, or names a path outside `root`."""
    file = Path(file)
    try:
        text = file.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    value = None
    if file.suffix.lower() == ".mmd":
        m = _MMD_MARKER.match(text.replace("\r\n", "\n").split("\n", 1)[0])
        value = m.group(1) if m else None
    elif file.suffix.lower() == ".drawio":
        value = drawio_marker(text)
    if not value or "#" not in value:
        return None
    rel, _, key = value.rpartition("#")
    host = Path(root) / rel
    try:
        host.resolve().relative_to(Path(root).resolve())
    except (ValueError, OSError):
        return None  # a marker never leads out of the project
    return host, key


_PROC_FILE = re.compile(r"^(PROC-\d+)\.(?:mmd|drawio)$")
_VIEW_FILE = re.compile(r"^(.+)\.(?:business|tech)\.(?:mmd|drawio)$")
_DOMAIN_FILE = re.compile(r"^(?:TERM-\d+\.states|domain-model)\.(?:mmd|drawio)$")


def located_host(file: Path, root: Path) -> tuple[Path, str] | None:
    """(host file, diagram key) of a generated file found by its place and name alone (its marker lost, as when
    draw.io rebuilds `<mxfile>` on save): `PROC-NNN.*` -> the sibling `PROC-NNN-model.md`; `<base>.business|tech.*`
    -> the sibling `<base>.md` (as-is, a concept, an interface spec; never a standalone `artifact: diagram`);
    `knowledge/domain-diagrams/TERM-NNN.states.*` and `domain-model.*` -> `knowledge/domain.md`. Accepted only when
    the host's adapter writes exactly this file (one of its diagrams' base, view and extension); else None."""
    file = Path(file)
    name = file.name
    if m := _PROC_FILE.match(name):
        candidate = file.parent / f"{m.group(1)}-model.md"
    elif m := _VIEW_FILE.match(name):
        candidate = file.parent / f"{m.group(1)}.md"
    elif _DOMAIN_FILE.match(name) and file.parent.name == "domain-diagrams":
        candidate = file.parent.parent / "domain.md"
    else:
        return None
    art = parse_artifact(candidate) if candidate.is_file() else None
    adapter = adapter_for(art) if isinstance(art, Artifact) else None
    if adapter is None or art.meta.get("artifact") == "diagram":
        return None
    want = file.resolve()
    for hd in adapter.diagrams(art, root):
        for _, suffix in _views(hd):
            if hd.files_base.with_name(f"{hd.files_base.name}{suffix}{file.suffix.lower()}").resolve() == want:
                return candidate, hd.key
    return None


def host_of(file: Path, root: Path) -> tuple[Path, str] | None:
    """(host file, diagram key) of a file the check script drew: by its marker (`file_marker`), else by its place
    and name (`located_host`); None for a standalone file."""
    return file_marker(file, root) or located_host(file, root)


def refusal(key: str) -> str | None:
    """Why the files of host diagram `key` are not imported; None when they are."""
    return _EXPORT_ONLY.get(key)


def host_diagram(host: Path, key: str, root: Path) -> tuple[Artifact, HostDiagram] | CheckResult:
    """The host artifact and its diagram `key`, or the FAILED result saying why there is none."""
    art = parse_artifact(host) if Path(host).is_file() else None
    if art is None:
        return _result(CHECK, CheckStatus.FAILED, "the host file the zavisha-host marker names is not found; nothing "
                       "written", host)
    if not isinstance(art, Artifact):
        return art
    adapter = adapter_for(art)
    hd = next((h for h in adapter.diagrams(art, root) if h.key == key), None) if adapter else None
    if hd is None:
        return _result(CHECK, CheckStatus.FAILED, f"the host has no diagram '{key}' (any more); run the check script "
                       "to draw it again; nothing written", host)
    if not importable(adapter, hd):
        return _result(CHECK, CheckStatus.FAILED, f"{refusal(key) or 'its files are export only'}; nothing written",
                       host)
    return art, hd


def host_audience(file: Path, hd: HostDiagram) -> str:
    """The view a generated file shows: `business`/`tech` from `<base>.business|tech.<ext>`, else the single view."""
    if hd.split_audience and Path(file).name.split(".")[-2:-1] == ["tech"]:
        return "tech"
    return SINGLE_VIEW


def read_host_view(text: str, ext: str, diagram_type: str) -> ImportedView:
    """A generated file read with its type's reader; a lifecycle with both forms of its first transitions read
    alike (`initial_as_edges`). Raises what the reader raises."""
    s = SCHEMAS[diagram_type]
    view_ = read_drawio(text) if ext.lower() == ".drawio" else (s.read_mermaid or read_mermaid)(text)
    return initial_as_edges(view_) if diagram_type == "state-machine" else view_


# --- the plan -----------------------------------------------------------------------------------------

def _rows(path: Path, section: str) -> dict[int, object]:
    return {r.line: r for r in table_rows(path, section) if r.cells}


def _listed(detail: str) -> HostEdit:
    return HostEdit(detail, False)


@dataclass
class _Plan:
    art: Artifact
    hd: HostDiagram
    root: Path
    nodes: dict[str, Node]
    new_nodes: dict[str, Node]  # nodes the file adds (a new state of a new transition)
    edge_rows: dict[str, Edge]  # view edge key -> its edge (with its host line)
    edge_refs: dict[int, object]  # host line of an edge -> its RowRef
    next_ids: dict[str, int] = field(default_factory=dict)  # id prefix -> the next free number (`_next_id`)
    new_ids: dict[str, tuple[str, str]] = field(default_factory=dict)  # new box's diagram id -> (section, host id)

    def name(self, nid: str) -> str:
        n = self.nodes.get(nid) or self.new_nodes.get(nid)
        return (n.name or n.id) if n else nid


def plan_host_difference(art: Artifact, hd: HostDiagram, diff: Difference, root: Path) -> list[HostEdit]:
    """Each change of `diff` (a difference of `hd`'s model) as a `HostEdit`: written into a host row or listed."""
    p = _Plan(art, hd, Path(root), {n.id: n for n in hd.diagram.nodes},
              {c.key: c.row for c in diff.changes if c.action == "add" and c.element == "node"},
              view_edge_rows(hd.diagram, diff.audience),
              {ref.line: ref for k, ref in hd.refs.items() if k.startswith("edge:")})
    ends = {e for c in diff.changes if c.action == "add" and c.element == "edge" for e in (c.row.src, c.row.dst)}
    out: list[HostEdit] = []
    for c in diff.changes:
        if c.action == "ambiguous":
            out.append(_listed(c.detail))
        elif c.element == "edge":
            out += _edge(p, c)
        elif c.action == "rename":
            out.append(_rename(p, c))
        elif c.action == "add" and c.element == "node" and hd.diagram.type == "state-machine" and c.key in ends:
            continue  # a new state comes with its new transition row
        elif c.action == "add":
            out.append(_new_box(p, c))
        else:
            out.append(_listed(f"{c.detail}: not written; change the host table by hand"))
    return out


def _rename(p: _Plan, c: Change) -> HostEdit:
    """A renamed node or group: its name (and a container's technology) in its own row."""
    ref = p.hd.refs.get(c.key)
    old = p.nodes.get(c.key)
    if ref is None or c.row is None:
        return _listed(f"{c.detail}: the host has no row for it; not written")
    new_name = c.row.name
    thing = _THINGS.get(ref.section, ref.section)
    if ref.section == "states":
        return _rename_state(p, c, (old.name if old else c.key), new_name)
    if ref.section == "glossary":
        return _listed(f'{c.detail}: concept {ref.row_id} is a glossary Term; not written: rename it with '
                       f"{GLOSSARY_SKILL}")
    rows = _rows(p.art.path, ref.section)
    row = rows.get(ref.line)
    if row is None:
        return _listed(f"{c.detail}: the {ref.section} row of {ref.row_id} is not found; not written")
    if ref.section == "systems" and _plain(row.cells[0]) != ref.row_id:
        return _listed(f"{c.detail}: system {ref.row_id} is defined in knowledge/architecture.md; not written: rename "
                       f"it with {ARCHITECTURE_SKILL}")
    column = _NAME_COLUMNS.get(ref.section)
    if column is None:
        return _listed(f"{c.detail}: not written; change the {ref.section} table by hand")
    cells: dict[str, str] = {}
    if old is None or new_name != (old.name or old.id) or not isinstance(c.row, Node):
        cells[column] = _emphasised(_raw(row, column.lower()), new_name)
    if isinstance(c.row, Node) and old is not None and c.row.tech != old.tech:
        if ref.section != "containers":
            return _listed(f"{c.detail}: a {thing} has no Technology column; not written")
        cells["Technology"] = _emphasised(_raw(row, "technology"), c.row.tech)
    changes = ", ".join(f'{col} "{_raw(row, col.lower())}" → "{val}"' for col, val in cells.items())
    return HostEdit(f"{thing} {ref.row_id} ({ref.section} row {ref.line}): {changes}", True, {ref.line: cells})


def _rename_state(p: _Plan, c: Change, old: str, new: str) -> HostEdit:
    """A state renamed in every From/To of its object's rows (its `(final)` mark kept), each row listed."""
    obj = p.hd.key.removeprefix("states-")
    want = " ".join(old.split()).lower()
    cells: dict[int, dict[str, str]] = {}
    lines = []
    for line, row in sorted(_rows(p.art.path, "states").items()):
        if _cell(row, "object") != obj:
            continue
        for column in ("From", "To"):
            raw = _raw(row, column.lower())
            if " ".join(_FINAL.sub("", _plain(raw)).split()).lower() != want:
                continue
            mark = _FINAL.search(raw)
            value = _emphasised(_FINAL.sub("", raw).strip(), new)
            value = f"{value} {mark.group(0).strip()}" if mark else value
            cells.setdefault(line, {})[column] = value
            lines.append(f'\n    states row {line}: {column} "{raw}" → "{value}"')
    if not cells:
        return _listed(f"{c.detail}: no states row of {obj} names it; not written")
    return HostEdit(f'rename state "{old}" → "{new}" of {obj} in {len(cells)} states row(s):' + "".join(lines),
                    True, cells)


def _edge(p: _Plan, c: Change) -> list[HostEdit]:
    if c.action == "add":
        return [_new_edge(p, c)]
    if c.action != "relabel":
        return [_listed(f"{c.detail}: not written; change the relation row in the host table by hand")]
    old = p.edge_rows.get(c.key)
    ref = p.edge_refs.get(old.line) if old is not None else None
    if ref is None or not isinstance(c.row, Edge):
        return [_listed(f"{c.detail}: the host has no row for it; not written")]
    fields = {f: getattr(c.row, f) for f in ("label", "data", "personal", "tech")
              if getattr(c.row, f) != getattr(old, f)}
    columns = _EDGE_COLUMNS.get((p.hd.diagram.type, ref.section), {})
    out: list[HostEdit] = []
    cells = {columns[f]: v for f, v in fields.items() if f in columns}
    flow = {_FLOW_COLUMNS[f]: v for f, v in fields.items() if ref.section == "integrations" and f in _FLOW_COLUMNS}
    left = [f for f in fields if f not in columns and not (ref.section == "integrations" and f in _FLOW_COLUMNS)]
    edits: dict[int, dict[str, str]] = {ref.line: cells} if cells else {}
    if flow:
        line = next((ln for ln, r in _rows(p.art.path, "data-flows").items() if _plain(r.cells[0]) == ref.row_id), None)
        if line is None:
            out.append(_listed(f"{c.detail}: {ref.row_id} has no data-flows row for its data; not written: add the row "
                               "by hand"))
        else:
            edits[line] = flow
    if edits:
        words = ", ".join(f'{col} "{val}"' for part in edits.values() for col, val in part.items())
        out.insert(0, HostEdit(f"{ref.section} row {ref.row_id} (line {ref.line}): {words}", True, edits))
    if left:
        out.append(_listed(f"{c.detail}: the {ref.section} row has no column for its {', '.join(left)}; not written"))
    return out


def _host_id(p: _Plan, nid: str, sections: tuple[str, ...]) -> str | None:
    if nid in p.new_ids:  # a box this import adds a row for
        section, hid = p.new_ids[nid]
        return hid if section in sections else None
    ref = p.hd.refs.get(nid)
    return ref.row_id if ref is not None and ref.section in sections else None


def _new_edge(p: _Plan, c: Change) -> HostEdit:
    """A new edge as a new row of the host's relation table (Source set on apply)."""
    e = c.row
    dtype = p.hd.diagram.type
    words = f'"{e.label}"' if e.label else "(no label)"
    if dtype == "state-machine":
        if e.dst == INITIAL:
            return _listed(f"{c.detail}: a transition back to the initial is not a states row; not written")
        src = "-" if e.src == INITIAL else p.name(e.src)
        row = {"From": src, "Event": e.label, "To": p.name(e.dst), "Object": p.hd.key.removeprefix("states-"),
               "Rule": e.data}
        detail = f"add transition {src} -> {row['To']} {words} of {row['Object']} (domain.md states)"
        return HostEdit(detail, True, rows=[("states", row)], entry=detail)
    if dtype == "domain-model":
        a, b = _host_id(p, e.src, ("glossary",)), _host_id(p, e.dst, ("glossary",))
        if not (a and b):
            return _listed(f"{c.detail}: an end is not a glossary term of the diagram; not written: add the term "
                           f"with {GLOSSARY_SKILL}")
        detail = f"add relation {a} {words} {b} (domain.md relations)"
        return HostEdit(detail, True, rows=[("relations", {"From": a, "Verb": e.label, "To": b,
                                                           "Multiplicity": e.data})], entry=detail)
    if dtype == "c4-container":
        a, b = (_host_id(p, n, ("containers", "actors")) for n in (e.src, e.dst))
        if not (a and b):
            return _listed(f"{c.detail}: an end is not a container or actor row; not written: add the row first")
        detail = f"add relation {a} -> {b} {words} (concept relations)"
        return HostEdit(detail, True, rows=[("relations", {"From": a, "To": b, "Label": e.label, "Data": e.data,
                                                           "Personal": e.personal, "Technology": e.tech})],
                        entry=detail)
    a, b = (_host_id(p, n, ("systems", "data-stores")) for n in (e.src, e.dst))
    if not (a and b):
        return _listed(f"{c.detail}: an end is not a system or data store row; not written: add the row first")
    iid = _next_id(p, "IF")
    rows = [("integrations", {"ID": iid, "Integration": e.label, "From": a, "To": b})]
    if e.data or e.personal:
        rows.append(("data-flows", {"Integration": iid, "Data": e.data, "Personal": e.personal}))
    detail = f"add integration {iid} {a} -> {b} {words}" + (" and its data-flows row" if len(rows) > 1 else "") \
        + " (as-is)"
    return HostEdit(detail, True, rows=rows, entry=detail)


def _next_id(p: _Plan, prefix: str) -> str:
    """A new `<prefix>-NNN`: one past the highest of `knowledge/` and the host (and of the ones this plan gave out)."""
    if prefix not in p.next_ids:
        top = 0
        knowledge = p.root / "knowledge"
        for md in [*(knowledge.rglob("*.md") if knowledge.is_dir() else []), p.art.path]:
            try:
                found = re.findall(rf"\b{prefix}-(\d+)\b", md.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                continue
            top = max([top, *(int(n) for n in found)])
        p.next_ids[prefix] = top + 1
    number = p.next_ids[prefix]
    p.next_ids[prefix] += 1
    return f"{prefix}-{number:03d}"


def _new_box(p: _Plan, c: Change) -> HostEdit:
    """A new box (or as-is boundary) as a new row of the host table for its kind: the next free id, the name from the
    box, the other cells `TBD`. A box whose fact lives outside the host (an as-is system, a glossary concept) or that
    the host has no table for is listed."""
    row, dtype = c.row, p.hd.diagram.type
    name = row.name if row is not None else ""
    section = values = None
    if dtype == "c4-container" and isinstance(row, Node) and row.kind in ("person", "external"):
        hid = _next_id(p, "ACT")
        section, values = "actors", {"Id": hid, "Kind": row.kind, "Name": name}
    elif dtype == "c4-container" and isinstance(row, Node):
        hid = _next_id(p, "CNT")
        tech = row.tech or ("database" if row.kind == "database" else "TBD")
        section, values = "containers", {"ID": hid, "Container": name, "Technology": tech, "Responsibility": "TBD",
                                         "System": "TBD"}
    elif dtype == "data-flow" and isinstance(row, Node) and row.kind == "store":
        hid = _next_id(p, "SRC")
        section, values = "data-stores", {"ID": hid, "Store": name, "Holds": "TBD", "Owner": "TBD"}
    elif dtype == "data-flow" and c.element == "group":
        hid = _next_id(p, "BND")
        section, values = "boundaries", {"Id": hid, "Name": name, "Members": "TBD"}
    elif dtype == "data-flow":
        return _listed(f"{c.detail}: a system is defined in knowledge/architecture.md; not written: add it with "
                       f"{ARCHITECTURE_SKILL}")
    elif dtype == "domain-model":
        return _listed(f"{c.detail}: a concept is a glossary term; not written: add it with {GLOSSARY_SKILL}")
    else:
        return _listed(f"{c.detail}: the host has no table for a new {c.element} of this kind; not written")
    p.new_ids[c.key] = (section, hid)
    detail = f'add {_THINGS.get(section, section)} {hid} "{name}" ({section} row; other cells TBD)'
    return HostEdit(detail, True, rows=[(section, values)], entry=detail)


def describe_host(diff: Difference, edits: list[HostEdit], host: str) -> list[str]:
    """Plain English lines: a count, then one line per change, written or listed."""
    if diff.layout_only:
        return ["layout only: no change to the tables"]
    written = sum(1 for e in edits if e.written)
    return ([f"{written} change(s) to write into {host} (matched by {diff.matching}); "
             f"{len(edits) - written} listed and not written"]
            + [("write: " if e.written else "not written: ") + e.detail for e in edits])


# --- applying -----------------------------------------------------------------------------------------

def apply_host_difference(host: Path, key: str, root: Path, diff: Difference, source_file: str, by: str,
                          today: date, templates_dir: Path | None = None) -> list[CheckResult]:
    """Write the changes of `diff` that the host holds (`plan_host_difference`) into the host file `host`: cells in
    place, new rows appended with `Source: EDIT-NNN`; every written change gets an entry in
    `knowledge/diagrams/edits.md` (a new register from `templates_dir`'s `edits.md`), the new rows first, as
    `apply_difference` records them; cells edited in place keep their Source. One SKIPPED result per change listed and not written (the caller then
    does not record the import, so render keeps protecting the file), then the
    summary (PASSED, or FAILED with nothing written). An approved host becomes a draft with its version raised.
    Refused for export-only diagrams (`refusal`)."""
    host, root = Path(host), Path(root)

    def fail(message: str) -> list[CheckResult]:
        return [_result(CHECK, CheckStatus.FAILED, f"{message}; nothing written", host)]

    if refusal(key):
        return fail(refusal(key))
    found = host_diagram(host, key, root)
    if isinstance(found, CheckResult):
        return [found]
    art, hd = found
    if diff.layout_only:
        return [_result(CHECK, CheckStatus.PASSED, "layout only: no change to the tables; nothing written", host)]
    edits = plan_host_difference(art, hd, diff, root)
    listed = [_result(CHECK, CheckStatus.SKIPPED, f"not written: {e.detail}", host) for e in edits if not e.written]
    written = [e for e in edits if e.written]
    if not written:
        return listed + [_result(CHECK, CheckStatus.PASSED, f"0 change(s) written{_held(len(listed), source_file)}", host)]
    adds = [e for e in written if e.rows]
    recorded = adds + [e for e in written if not e.rows]  # new rows first, as `apply_difference` numbers them
    try:
        text = _decode(host)
        register = edits_register(root, templates_dir, today)
    except (OSError, UnicodeDecodeError) as exc:
        return fail(f"cannot read: {exc}")
    if register is None:
        return fail("template edits.md not found")
    start = next_edit(register[0])
    numbers = {id(e): f"EDIT-{start + i:03d}" for i, e in enumerate(recorded)}
    sources = {id(e): numbers[id(e)] for e in adds}
    try:
        new_text = _write_edits(text, written, sources)
    except ValueError as exc:
        return fail(str(exc))
    reopened = None
    if art.meta.get("status") == "approved":
        reopened = bump_minor(art.meta.get("version"))
        if reopened is None:
            return fail(f"the host is approved and its version {art.meta.get('version')!r} cannot be raised")
        edited = _reopen(new_text, reopened)
        if edited == new_text:
            return fail("the host is approved and its status could not be set to draft")
        new_text = edited
    error = write_with_register(root, host, new_text, register,
                                [(numbers[id(e)], e.entry or e.detail) for e in recorded], source_file, by, today)
    if error:
        return fail(f"cannot write: {error}")
    message = f"{len(written)} change(s) written into {host.name}" + (
        _held(len(listed), source_file) if listed else "") + (
        f"; new draft version {reopened}" if reopened else "")
    return listed + [_result(CHECK, CheckStatus.PASSED, message, host)]


def _template_row(line: str) -> bool:
    """A template row of a host table: first cell `<...>` or `XXX-NNN`, or (as `knowledge_checks.is_placeholder`) a
    cell after the id starting with `Example:`. A real row that mentions "Example:" elsewhere is not one."""
    cells = [_plain(c) for c in _split_row(line.rstrip("\r\n"))]
    return bool(cells) and (_is_placeholder(line) or bool(re.fullmatch(r"[A-Z]+-NNN", cells[0]))
                            or any(c.startswith("Example:") for c in cells[1:3]))


def _held(listed: int, file: str) -> str:
    """The end of the summary when changes were listed, naming the imported `file`: a `.drawio` stays protected until
    the tables show them; a `.mmd` is not protected, the next check draws it again without them."""
    if not listed:
        return ""
    name = Path(file).name
    if name.lower().endswith(".drawio"):
        what = f"make them in the tables (render then accepts {name}) or delete {name} to discard them"
    else:
        what = f"make them in the tables; the next check draws {name} again without them"
    return f"; {listed} listed change(s) not written: {what}"


def _write_edits(text: str, edits: list[HostEdit], sources: dict[int, str]) -> str:
    """`text` with the cells of `edits` set in place and their rows appended (placeholder rows of a table that gets
    rows dropped). ValueError when a row or column is not where the plan found it."""
    lines = text.splitlines(keepends=True)
    appended: dict[str, list[str]] = {}
    sections = {s for e in edits for s, _ in e.rows}
    tables = _locate(lines, tuple(sorted(sections | {"states", "relations", "systems", "data-stores", "containers",
                                                      "actors", "boundaries", "integrations", "data-flows"})))
    by_line = {i: name for name, t in tables.items() for i in t.body}
    updates: dict[int, dict[str, str]] = {}
    header_of: dict[int, list[str]] = {}
    for e in edits:
        for line, cells in e.cells.items():
            name = by_line.get(line - 1)
            if name is None:
                raise ValueError(f"host line {line} is not a row of a host table; the host changed, run diff again")
            lost = [col for col in cells if col.lower() not in tables[name].header]
            if lost:
                raise ValueError(f"the {name} table has no {', '.join(lost)} column")
            updates.setdefault(line - 1, {}).update(cells)
            header_of[line - 1] = tables[name].header
        for section, values in e.rows:
            if section not in tables:
                raise ValueError(f"the host has no {section} table; add the section from the template")
            header = tables[section].header
            missing = [col for col in [*values, "Source"] if col.lower() not in header and values.get(col, "x")]
            if missing:
                raise ValueError(f"the {section} table has no {', '.join(missing)} column")
            appended.setdefault(section, []).append(_row_text(header, {**values, "Source": sources[id(e)]}))
    dropped = {i for s in appended for i in tables[s].body if _template_row(lines[i])}
    return _rebuild(lines, tables, dropped, updates, header_of, appended)
