"""Hand-edited diagram files -> typed view of what they show (reader half of `/diagram:import`).

`read_drawio` turns an mxfile into nodes, groups and edges with plain-text labels, absolute boxes, group membership
and the `zavisha_id` the writer put on every cell; `read_mermaid` does the same for a flowchart,
`read_state_mermaid` for a state diagram and `read_class_mermaid` for a class diagram (`read_sequence_reference`
reads back only what the sequence writer writes, for `render`; sequence diagrams are not imported). `diff_view`
compares such a view with the tables and `describe` puts the changes in words; `apply_difference` is the only
writer: it edits the table rows a difference is about, in place, and keeps the `edits.md` register. Standard
library only; reading is deterministic. This module must not import `diagram_drawio` at module level (that module
imports it back for typing).
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from pathlib import Path

from .analysis_spec import REVIEW_DAYS, _result, _set_meta
from .approval import bump_minor
from .artifact import SECTION_RE, Artifact, parse_artifact
from .chain import _atomic_write, _cell
from .diagram_checks import boundary_path
from .diagram_mermaid import (CLASS_RESERVED_IDS, NOTE, RESERVED_IDS, SEQUENCE_RESERVED_IDS, STATE_RESERVED_IDS,
                              _edge_label, node_lines, view)
from .diagram_model import DIAGRAM_TYPES, INITIAL, PERSONAL_VALUES, Diagram, Edge, Group, Node, parse_diagram
from .diagram_model import _plain as _plain_cell
from .diagram_types import SCHEMAS, TypeSchema
from .knowledge_checks import _SEPARATOR_CELL_RE, _body_start, _split_row
from .markdown_scan import FenceTracker
from .results import CheckResult, CheckStatus

_Box = tuple[float, float, float, float]  # x, y, width, height


@dataclass(frozen=True)
class ImportedNode:
    zid: str | None
    label: str
    kind_hint: str  # round | cylinder | external | thick | double | rect
    group: str | None  # key of the enclosing group
    box: _Box | None  # absolute
    cell: str = field(default="", compare=False)  # draw.io cell id (names the element when it has no `zid`)


@dataclass(frozen=True)
class ImportedGroup:
    zid: str | None
    label: str
    dashed: bool
    parent: str | None  # key of the enclosing group
    box: _Box | None  # absolute
    cell: str = field(default="", compare=False)


@dataclass(frozen=True)
class ImportedEdge:
    zid: str | None
    src: str  # node key
    dst: str
    label: str
    points: tuple[tuple[float, float], ...]  # explicit waypoints, absolute


def key(item: ImportedNode | ImportedGroup) -> str:
    """Identity of an element in its file: its `zavisha_id`, else `cell:<cell id>` (set at read time)."""
    return item.zid or f"cell:{item.cell}"


@dataclass
class ImportedView:
    nodes: list[ImportedNode] = field(default_factory=list)
    groups: list[ImportedGroup] = field(default_factory=list)
    edges: list[ImportedEdge] = field(default_factory=list)
    has_ids: bool = False
    source_format: str = "drawio"


@dataclass
class _Cell:
    id: str
    label: str
    zid: str | None
    style: dict[str, str]
    vertex: bool
    edge: bool
    parent: str
    source: str
    target: str
    box: _Box | None  # relative to the parent
    points: list[tuple[float, float]]
    html: bool


_BREAKS = re.compile(r"<\s*/?\s*(?:br|div|p)\b[^>]*>", re.I)
_TAGS = re.compile(r"<[^>]*>")


def _plain(text: str, is_html: bool) -> str:
    if is_html:
        text = html.unescape(_TAGS.sub("", _BREAKS.sub(" ", text)))
    return re.sub(r"\s+", " ", text).strip()


def _style(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in text.split(";"):
        if part.strip():
            k, _, v = part.partition("=")
            out[k.strip()] = v.strip()
    return out


MAX_DIAGRAM_BYTES = 20_000_000  # a compressed diagram is never unpacked past this size
_DOCTYPE = re.compile(r"<!DOCTYPE", re.I)


def _no_doctype(text: str) -> None:
    """Entities are declared in a DOCTYPE; draw.io never writes one, so it is refused before parsing."""
    if _DOCTYPE.search(text):
        raise ValueError("a draw.io file never has a DOCTYPE")


def _inflate(packed: str) -> str:
    """The text of a compressed `<diagram>` (base64, raw deflate, URL-encoded), unpacked to at most
    MAX_DIAGRAM_BYTES."""
    try:
        raw = base64.b64decode(packed, validate=True)
        unpacker = zlib.decompressobj(-15)
        data = unpacker.decompress(raw, MAX_DIAGRAM_BYTES + 1)
        too_large = len(data) > MAX_DIAGRAM_BYTES or bool(unpacker.unconsumed_tail)
    except (ValueError, zlib.error) as exc:
        raise ValueError("not a draw.io file (the compressed diagram cannot be read)") from exc
    if too_large:
        raise ValueError("the diagram is too large to read")
    try:
        return urllib.parse.unquote(data.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise ValueError("not a draw.io file (the compressed diagram cannot be read)") from exc


def _model(text: str) -> tuple[ET.Element, str]:
    _no_doctype(text)
    try:
        top = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"not a draw.io file (not valid XML: {exc})") from exc
    if top.tag != "mxfile":
        raise ValueError("not a draw.io file (no mxfile element)")
    diagram = top.find("diagram")
    if diagram is None:
        raise ValueError("not a draw.io file (no diagram in it)")
    model = diagram.find("mxGraphModel")
    if model is not None:
        return model, "drawio"
    packed = "".join(diagram.itertext()).strip()
    if not packed:
        raise ValueError("not a draw.io file (the diagram is empty)")
    inner = _inflate(packed)
    _no_doctype(inner)
    try:
        model = ET.fromstring(inner)
    except ET.ParseError as exc:
        raise ValueError("not a draw.io file (the compressed diagram cannot be read)") from exc
    if model.tag != "mxGraphModel":
        raise ValueError("not a draw.io file (no mxGraphModel in the diagram)")
    return model, "drawio-compressed"


def _num(el: ET.Element, name: str) -> float:
    return float(el.get(name) or 0)


def _cells(model: ET.Element) -> list[_Cell]:
    root = model.find("root")
    if root is None:
        raise ValueError("not a draw.io file (no cells in the diagram)")
    out: list[_Cell] = []
    for el in root:
        if el.tag in ("object", "UserObject", "XmlObject"):
            cell, label, zid = el.find("mxCell"), el.get("label", ""), el.get("zavisha_id")
        elif el.tag == "mxCell":
            cell, label, zid = el, el.get("value", ""), None
        else:
            continue
        if cell is None:
            continue
        style = _style(cell.get("style", ""))
        box, points = None, []
        geometry = cell.find("mxGeometry")
        if geometry is not None:
            try:
                if cell.get("vertex") == "1":
                    box = (_num(geometry, "x"), _num(geometry, "y"), _num(geometry, "width"), _num(geometry, "height"))
                for p in geometry.findall("Array[@as='points']/mxPoint"):
                    points.append((_num(p, "x"), _num(p, "y")))
            except ValueError as exc:
                raise ValueError(f"not a draw.io file (bad geometry in cell {el.get('id')})") from exc
        out.append(_Cell(el.get("id") or "", label, zid or None, style, cell.get("vertex") == "1",
                         cell.get("edge") == "1", cell.get("parent", ""), cell.get("source", ""),
                         cell.get("target", ""), box, points, style.get("html") == "1"))
    return out


def _kind_hint(style: dict[str, str]) -> str:
    if "ellipse" in style and style.get("fillColor", "").lower() == "#000000":
        return "dot"  # the implicit initial of a state machine (`diagram_drawio._DOT_STYLE`)
    if style.get("arcSize") == "50":
        return "round"
    if style.get("shape") == "cylinder3":
        return "cylinder"
    if style.get("fillColor", "").lower() == "#f5f5f5":
        return "external"
    if style.get("strokeWidth") == "3":
        return "thick"
    if style.get("double") == "1":
        return "double"
    return "rect"


def read_drawio(text: str) -> ImportedView:
    """Read an mxfile (plain or compressed) into a view; ValueError with a plain message when it is not one."""
    model, fmt = _model(text)
    cells = _cells(model)
    has_ids = any(c.zid for c in cells if c.vertex or c.edge)
    seen: set[tuple[bool, str]] = set()
    for c in cells:  # a copy pasted in draw.io keeps the attribute: the first cell keeps the id, later ones read as new
        if c.zid and (c.edge, c.zid) in seen:
            c.zid = None
        elif c.zid:
            seen.add((c.edge, c.zid))
    by_id = {c.id: c for c in cells}

    origins: dict[str, tuple[float, float]] = {}

    def origin(cell_id: str) -> tuple[float, float]:
        """Absolute position of a cell's own origin: the sum of the boxes up its parent chain (iterative, so a deep
        chain cannot overflow the stack; a parent cycle is cut where it closes)."""
        chain: list[str] = []
        on_chain: set[str] = set()
        current = cell_id
        while current not in origins and current not in on_chain:
            c = by_id.get(current)
            if c is None or not c.vertex or c.box is None:
                origins[current] = (0.0, 0.0)
                break
            chain.append(current)
            on_chain.add(current)
            current = c.parent
        base = origins.get(current, (0.0, 0.0))
        for cid in reversed(chain):
            box = by_id[cid].box
            base = (box[0] + base[0], box[1] + base[1])  # type: ignore[index]
            origins[cid] = base
        return origins.get(cell_id, (0.0, 0.0))

    vertices = [c for c in cells if c.vertex and "edgeLabel" not in c.style]
    absolute: dict[str, _Box | None] = {}
    for c in vertices:
        if c.box is None:
            absolute[c.id] = None
        else:
            ox, oy = origin(c.parent)
            absolute[c.id] = (c.box[0] + ox, c.box[1] + oy, c.box[2], c.box[3])

    def centre(box: _Box) -> tuple[float, float]:
        return box[0] + box[2] / 2, box[1] + box[3] / 2

    def inside(box: _Box, point: tuple[float, float]) -> bool:
        return box[0] <= point[0] <= box[0] + box[2] and box[1] <= point[1] <= box[1] + box[3]

    def is_group(c: _Cell) -> bool:
        if c.style.get("container") == "1" or "swimlane" in c.style:
            return True
        if c.id.startswith("g-") and c.zid:  # the writer's own group cell
            return True
        box = absolute[c.id]
        if box is None or c.style.get("dashed") != "1" or c.style.get("fillColor") != "none":
            return False
        return any(o.id != c.id and absolute[o.id] is not None and inside(box, centre(absolute[o.id]))  # type: ignore[arg-type]
                   for o in vertices)

    group_ids = {c.id for c in vertices if is_group(c)}
    keys = {c.id: (c.zid or f"cell:{c.id}") for c in vertices}

    def enclosing(c: _Cell) -> str | None:
        """Key of the group a vertex sits in: its parent cell when that is a group, else the smallest box around it."""
        if c.parent in group_ids and c.parent != c.id:
            return keys[c.parent]
        box = absolute[c.id]
        if box is None:
            return None
        mid, own_area = centre(box), box[2] * box[3]
        best: tuple[float, str] | None = None
        for gid in sorted(group_ids):  # sorted, and ties go to the smaller area, then the smaller id
            gbox = absolute[gid]
            if gid == c.id or gbox is None or (c.id in group_ids and gbox[2] * gbox[3] <= own_area):
                continue
            if inside(gbox, mid) and (best is None or (gbox[2] * gbox[3], gid) < best):
                best = (gbox[2] * gbox[3], gid)
        return keys[best[1]] if best else None

    view = ImportedView(source_format=fmt)
    for c in vertices:
        label = _plain(c.label, c.html)
        if c.id in group_ids:
            item: ImportedNode | ImportedGroup = ImportedGroup(c.zid, label, c.style.get("dashed") == "1",
                                                               enclosing(c), absolute[c.id], c.id)
            view.groups.append(item)
        else:
            item = ImportedNode(c.zid, label, _kind_hint(c.style), enclosing(c), absolute[c.id], c.id)
            view.nodes.append(item)
    for c in cells:
        if not c.edge:
            continue
        src = keys.get(c.source, "")
        dst = keys.get(c.target, "")
        if (not src or not dst) and c.zid and "->" in c.zid:  # the writer leaves out ends that are not drawn nodes
            a, _, b = c.zid.partition("->")
            src, dst = src or a, dst or b.split("#")[0]
        if not src or not dst:
            continue
        ox, oy = origin(c.parent)
        view.edges.append(ImportedEdge(c.zid, src, dst, _plain(c.label, c.html),
                                       tuple((x + ox, y + oy) for x, y in c.points)))
    view.has_ids = has_ids
    return view


def edges_in_order(v: ImportedView) -> list[ImportedEdge]:
    """The view's edges from top to bottom: by the y of their first waypoint; an edge without waypoints (a Mermaid
    view has none) comes after those with one, and ties keep the order of the file."""
    def y(item: tuple[int, ImportedEdge]) -> tuple[float, int]:
        i, e = item
        return (e.points[0][1] if e.points else float("inf"), i)
    return [e for _, e in sorted(enumerate(v.edges), key=y)]


def same_content(a: ImportedView, b: ImportedView, ordered: bool = False) -> bool:
    """Do two views show the same thing? Node keys, labels and groups; group keys, labels and parents; edge keys,
    ends and labels. Positions, sizes, waypoints, shapes, fills, dashes and draw.io cell ids are layout, as in
    `diff_view`, and are ignored; labels are compared as import would write them (spaces normalised, comment
    markers removed, a `<br/>` a space). With `ordered` (sequence diagrams) the edges are also compared in their
    vertical order (`edges_in_order`): a message dragged above another is content, a message nudged within its place
    is not."""
    def text(label: str) -> str:  # a Mermaid `<br/>` and a draw.io line break are the same break
        return _clean(_BREAKS.sub(" ", label))

    def content(v: ImportedView) -> tuple[list, list, list]:
        edges = [(e.zid or "", e.src, e.dst, text(e.label)) for e in (edges_in_order(v) if ordered else v.edges)]
        return (sorted((key(n), text(n.label), n.group or "") for n in v.nodes),
                sorted((key(g), text(g.label), g.parent or "") for g in v.groups),
                edges if ordered else sorted(edges))
    return content(a) == content(b)


# --- Mermaid -----------------------------------------------------------------------------------------

_WORD = r"[\w\u0080-\uffff]"
_ID = rf"{_WORD}+(?:-{_WORD}+)*"  # a hyphen only between word characters, so `A-->B` still splits
_ID_RE = re.compile(_ID)
_ENTITY = re.compile(r"#(\w+);")
_ENTITIES = {"35": "#", "amp": "&", "quot": '"', "124": "|", "lt": "<", "gt": ">"}
# (opening, closing, kind_hint); the longer openings come first
_SHAPES = (("([", "])", "round"), ("[(", ")]", "cylinder"), ("[[", "]]", "external"), ("((", "))", "rect"),
           ("[", "]", "rect"), ("(", ")", "rect"), ("{", "}", "rect"), (">", "]", "rect"))
_PLAIN_LINK = re.compile(r"<?(?:-{2,}>|-{3,}|={2,}>|={3,}|-\.+->|-\.+-)")
_TEXT_LINKS = tuple(re.compile(p) for p in (r"--\s+(.+?)\s+(?:-->|---)", r"-\.\s+(.+?)\s+\.->",
                                            r"==\s+(.+?)\s+(?:==>|===)"))
_SKIPPED = ("classdef", "class", "linkstyle", "click", "direction", "accTitle", "accDescr")
_MERMAID_DIRS = ("LR", "RL", "TB", "TD", "BT")


HOST_MARKER = "zavisha-host"  # names the host file of a file the check script drew (see `diagram_host`)


PAGE_MARKER = f"{HOST_MARKER}:"  # the same marker as the `id` of the `<diagram>` page (draw.io keeps page ids)


def drawio_marker(text: str) -> str | None:
    """The host marker (`<path>#<key>`) of a `.drawio`: the `zavisha-host` attribute of `<mxfile>`, else the `id` of
    a `<diagram>` page starting with `zavisha-host:` (draw.io may rebuild `<mxfile>` on save); None when it has
    neither or is not XML. A DOCTYPE is refused (None)."""
    try:
        _no_doctype(text)
        mxfile = ET.fromstring(text)
    except (ValueError, ET.ParseError):
        return None
    if mxfile.get(HOST_MARKER):
        return mxfile.get(HOST_MARKER)
    for page in mxfile.iter("diagram"):
        if (page.get("id") or "").startswith(PAGE_MARKER):
            return page.get("id")[len(PAGE_MARKER):]
    return None


def _generated_note(line: str) -> bool:
    """A line a writer put at the top of a generated Mermaid file: the note of `diagram.py`, or the host marker of a
    file the check script drew from a host (its ids are the writer's too)."""
    return line.startswith(NOTE[:len("%% generated by diagram.py")]) or line.startswith(f"%% {HOST_MARKER}:")


def _unescape(text: str) -> str:
    return _ENTITY.sub(lambda m: _ENTITIES.get(m.group(1), m.group(0)), text)


def _plain_id(mid: str) -> str:
    """Table id of a Mermaid id: the `_` the writer adds to a reserved flowchart word is taken off again."""
    return mid[:-1] if mid.endswith("_") and mid[:-1].lower() in RESERVED_IDS else mid


def _label(raw: str) -> str:
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        raw = raw[1:-1]
    return _unescape(raw)


class _MermaidReader:
    def __init__(self) -> None:
        self.nodes: dict[str, list] = {}  # id -> [label, kind_hint, group]
        self.groups: dict[str, list] = {}  # id -> [label, dashed, parent]
        self.edges: list[tuple[str, str, str]] = []
        self.stack: list[str] = []

    def node(self, text: str, pos: int) -> tuple[str, int] | None:
        m = _ID_RE.match(text, pos)
        if m is None:
            return None
        nid, pos = _plain_id(m.group()), m.end()
        label, hint = None, "rect"
        for opening, closing, shape in _SHAPES:
            if not text.startswith(opening, pos):
                continue
            start = pos + len(opening)
            if text.startswith('"', start):
                end_quote = text.find('"', start + 1)
                if end_quote < 0 or not text.startswith(closing, end_quote + 1):
                    raise ValueError(f"unclosed label of {nid}")
                label, pos = text[start + 1:end_quote], end_quote + 1 + len(closing)
            else:
                end = text.find(closing, start)
                if end < 0:
                    raise ValueError(f"unclosed label of {nid}")
                label, pos = text[start:end], end + len(closing)
            hint = shape
            break
        cls = re.compile(r":::[\w-]+").match(text, pos)
        if cls:
            pos = cls.end()
        entry = self.nodes.get(nid)
        group = self.stack[-1] if self.stack else None
        if entry is None:
            self.nodes[nid] = [nid, "rect", group]
            entry = self.nodes[nid]
        elif entry[2] is None and group is not None:
            entry[2] = group
        if label is not None:
            entry[0], entry[1] = _unescape(label.strip()), hint
        return nid, pos

    def link(self, text: str, pos: int) -> tuple[str, int] | None:
        m = _PLAIN_LINK.match(text, pos)
        label = ""
        if m:
            pos = m.end()
            bar = re.compile(r'\s*\|\s*("[^"]*"|[^|]*)\|').match(text, pos)
            if bar:
                label, pos = _label(bar.group(1)), bar.end()
            return label, pos
        for rx in _TEXT_LINKS:
            m = rx.match(text, pos)
            if m:
                return _label(m.group(1)), m.end()
        return None

    def statement(self, line: str) -> None:
        pos = 0
        first = self.node(line, pos)
        if first is None:
            raise ValueError(f"cannot read {line!r}")
        prev, pos = first
        while True:
            while pos < len(line) and line[pos] == " ":
                pos += 1
            if pos >= len(line):
                return
            lk = self.link(line, pos)
            if lk is None:
                raise ValueError(f"cannot read {line[pos:]!r}")
            label, pos = lk
            while pos < len(line) and line[pos] == " ":
                pos += 1
            nxt = self.node(line, pos)
            if nxt is None:
                raise ValueError("an arrow needs a node after it")
            self.edges.append((prev, nxt[0], label))
            prev, pos = nxt

    def subgraph(self, rest: str) -> None:
        m = re.fullmatch(rf"({_ID})\s*\[(.*)\]", rest)
        if m:
            gid, label = _plain_id(m.group(1)), _label(m.group(2))
        else:
            gid = label = _label(rest)
            if not gid:
                raise ValueError("a subgraph needs a name")
            if not re.fullmatch(_ID, gid):
                gid = re.sub(r"\s+", "_", gid)
        self.groups.setdefault(gid, [label, False, self.stack[-1] if self.stack else None])
        self.stack.append(gid)


def read_mermaid(text: str) -> ImportedView:
    """Read a Mermaid `flowchart`/`graph` into a view (ids are the Mermaid ids, no boxes).

    ValueError `line N: ...` for a line it cannot read; only flowcharts are read."""
    reader = _MermaidReader()
    seen_header = False
    has_ids = False
    dashed: set[str] = set()
    for number, raw in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        line = raw.strip()
        if _generated_note(line):
            has_ids = True
        if not line or line.startswith("%%"):
            continue
        line = line.rstrip(";").strip()
        if not seen_header:
            m = re.fullmatch(r"(?:flowchart|graph)(?:\s+(\w+))?", line)
            if m is None or (m.group(1) and m.group(1) not in _MERMAID_DIRS):
                raise ValueError(f"line {number}: only flowchart is read")
            seen_header = True
            continue
        word = line.split(None, 1)[0]
        try:
            if word == "end":
                if not reader.stack:
                    raise ValueError("'end' without a subgraph")
                reader.stack.pop()
            elif word == "subgraph":
                reader.subgraph(line[len(word):].strip())
            elif word == "style":
                parts = line.split(None, 2)
                if len(parts) == 3 and "stroke-dasharray" in parts[2]:
                    dashed.add(_plain_id(parts[1]))
            elif word.lower() in (w.lower() for w in _SKIPPED):
                continue
            else:
                reader.statement(line)
        except ValueError as exc:
            raise ValueError(f"line {number}: {exc}") from exc
    if not seen_header:
        raise ValueError("line 1: only flowchart is read")
    if reader.stack:
        raise ValueError(f"line {len(text.splitlines())}: subgraph '{reader.stack[-1]}' is not closed with 'end'")
    view = ImportedView(has_ids=has_ids, source_format="mmd")
    for gid, (label, _, parent) in reader.groups.items():
        view.groups.append(ImportedGroup(gid, label, gid in dashed, parent, None, gid))
    for nid, (label, hint, group) in reader.nodes.items():
        view.nodes.append(ImportedNode(nid, label, hint, group, None, nid))
    used: dict[str, int] = {}
    for src, dst, label in reader.edges:
        base = f"{src}->{dst}"
        used[base] = used.get(base, 0) + 1
        view.edges.append(ImportedEdge(base if used[base] == 1 else f"{base}#{used[base]}", src, dst, label, ()))
    return view


# --- Mermaid sequence diagrams (render's reference only) ---------------------------------------------------

_SEQUENCE_PARTICIPANT = re.compile(r"(actor|participant)\s+(\S+)\s+as\s+(.*)")
_SEQUENCE_MESSAGE = re.compile(r"([^\s>-]+(?:-[^\s>-]+)*)->>([^\s:]+):\s?(.*)")
_SEQUENCE_ENTITIES = {**_ENTITIES, "59": ";"}


def _sequence_id(mid: str) -> str:
    return mid[:-1] if mid.endswith("_") and mid[:-1].rstrip("_").lower() in SEQUENCE_RESERVED_IDS else mid


def read_sequence_reference(text: str) -> ImportedView:
    """Read back a `sequenceDiagram` as `to_sequence_mermaid` writes it (participants with `as`, `a->>b: text`
    messages), so `render` can tell the last render of a sequence `.drawio` from hand edits. Not an import reader:
    ValueError `line N: ...` for any other line."""
    view_ = ImportedView(has_ids=True, source_format="mmd")
    seen_header = False
    used: dict[str, int] = {}

    def plain(raw: str) -> str:
        return _ENTITY.sub(lambda m: _SEQUENCE_ENTITIES.get(m.group(1), m.group(0)), raw.strip())

    for number, raw in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        line = raw.strip()
        if not line or line.startswith("%%"):
            continue
        if not seen_header:
            if line != "sequenceDiagram":
                raise ValueError(f"line {number}: only sequenceDiagram is read")
            seen_header = True
            continue
        participant = _SEQUENCE_PARTICIPANT.fullmatch(line)
        message = _SEQUENCE_MESSAGE.fullmatch(line)
        if participant:
            pid = _sequence_id(participant.group(2))
            view_.nodes.append(ImportedNode(pid, plain(participant.group(3)),
                                            "round" if participant.group(1) == "actor" else "rect", None, None, pid))
        elif message:
            src, dst = _sequence_id(message.group(1)), _sequence_id(message.group(2))
            base = f"{src}->{dst}"
            used[base] = used.get(base, 0) + 1
            view_.edges.append(ImportedEdge(base if used[base] == 1 else f"{base}#{used[base]}", src, dst,
                                            plain(message.group(3)), ()))
        else:
            raise ValueError(f"line {number}: not a participant or a message")
    if not seen_header:
        raise ValueError("line 1: only sequenceDiagram is read")
    return view_


# --- Mermaid state diagrams ----------------------------------------------------------------------------

_STATE = r"(?:\[\*\]|\w+)"
_STATE_LINE = re.compile(r'state\s+(?:"([^"]*)"\s+as\s+)?(\w+)\s*(\{)?')
_STATE_LINK = re.compile(rf"({_STATE})\s*-->\s*({_STATE})(?:\s*:\s*(.*))?")
_STATE_NAME = re.compile(r"(\w+)\s*:\s*(.*)")


def _state_id(mid: str) -> str:
    """Table id of a state's Mermaid id: the `_` the writer adds to a reserved word is taken off again."""
    return mid[:-1] if mid.endswith("_") and mid.rstrip("_").lower() in STATE_RESERVED_IDS else mid


def read_state_mermaid(text: str) -> ImportedView:
    """Read a Mermaid `stateDiagram` / `stateDiagram-v2` into a view (ids are the Mermaid ids, no boxes).

    Reads `state "Name" as id`, `id : Name`, `[*] --> id` (kind hint `thick`: initial), `id --> [*]` (`double`:
    final), `a --> b` and `a --> b : text`. A `[*] --> id : text` (a transition from the implicit initial, which a
    host lifecycle writes) is a node `[*]` (hint `dot`, as the draw.io dot reads) and an edge `[*]` -> id. A
    `state X {` ... `}` block is reported as a group (`dashed` False) with its states as members. ValueError `line N: ...` for any other line."""
    nodes: dict[str, list] = {}  # id -> [label, kind_hint, group]
    groups: dict[str, list] = {}  # id -> [label, parent]
    edges: list[tuple[str, str, str]] = []
    stack: list[str] = []
    seen_header = has_ids = False

    def state(mid: str, label: str | None = None) -> str:
        sid = _state_id(mid)
        entry = nodes.setdefault(sid, [sid, "rect", stack[-1] if stack else None])
        if label is not None:
            entry[0] = _unescape(label.strip())
        return sid

    for number, raw in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        line = raw.strip()
        if _generated_note(line):
            has_ids = True
        if not line or line.startswith("%%"):
            continue
        if not seen_header:
            if line not in ("stateDiagram", "stateDiagram-v2"):
                raise ValueError(f"line {number}: only stateDiagram is read")
            seen_header = True
            continue
        if line == "}":
            if not stack:
                raise ValueError(f"line {number}: '}}' without a 'state ... {{' block")
            stack.pop()
            continue
        m = _STATE_LINE.fullmatch(line)
        if m:
            label, mid, block = m.groups()
            if block:
                gid = _state_id(mid)
                groups.setdefault(gid, [_unescape(label.strip()) if label is not None else gid,
                                        stack[-1] if stack else None])
                stack.append(gid)
            else:
                state(mid, label)
            continue
        m = _STATE_LINK.fullmatch(line)
        if m:
            src, dst, label = m.groups()
            if src == "[*]" and dst == "[*]":
                raise ValueError(f"line {number}: '[*] --> [*]' joins no state")
            if src == "[*]" and label is not None and label.strip():
                nodes.setdefault("[*]", ["", "dot", None])
                edges.append(("[*]", state(dst), _unescape(label.strip())))
            elif src == "[*]":
                nodes[state(dst)][1] = "thick"
            elif dst == "[*]":
                sid = state(src)
                if nodes[sid][1] != "thick":
                    nodes[sid][1] = "double"
            else:
                edges.append((state(src), state(dst), _unescape((label or "").strip())))
            continue
        m = _STATE_NAME.fullmatch(line)
        if m:
            state(m.group(1), m.group(2))
            continue
        raise ValueError(f"line {number}: cannot read {line!r}")
    if not seen_header:
        raise ValueError("line 1: only stateDiagram is read")
    if stack:
        raise ValueError(f"line {len(text.splitlines())}: state block '{stack[-1]}' is not closed with '}}'")
    view = ImportedView(has_ids=has_ids, source_format="mmd")
    for gid, (label, parent) in groups.items():
        view.groups.append(ImportedGroup(gid, label, False, parent, None, gid))
    for sid, (label, hint, group) in nodes.items():
        view.nodes.append(ImportedNode(sid, label, hint, group, None, sid))
    used: dict[str, int] = {}
    for src, dst, label in edges:
        base = f"{src}->{dst}"
        used[base] = used.get(base, 0) + 1
        view.edges.append(ImportedEdge(base if used[base] == 1 else f"{base}#{used[base]}", src, dst, label, ()))
    return view


def initial_as_edges(view_: ImportedView) -> ImportedView:
    """A state view of a host lifecycle, whose first transitions leave the implicit initial (`[*]`), with both
    written forms read alike: the draw.io dot (and a Mermaid `[*] --> x : text`, hint `dot`) is no node, its edges
    start at `[*]`; a Mermaid `[*] --> x` without text (hint `thick`) is an edge `[*]` -> x with an empty label, x
    a plain state. Edge ids of the new edges count on from those already there (`[*]->x`, `[*]->x#2` ...)."""
    dots = {key(n) for n in view_.nodes if n.kind_hint == "dot"}
    nodes = [n if n.kind_hint != "thick" else replace(n, kind_hint="rect") for n in view_.nodes if key(n) not in dots]
    edges = [replace(e, src=INITIAL) if e.src in dots else e for e in view_.edges]
    used: dict[str, int] = {}
    for e in edges:
        if e.zid:
            base, _, n = e.zid.partition("#")
            used[base] = max(used.get(base, 0), int(n) if n.isdigit() else 1)
    for n in view_.nodes:
        if n.kind_hint == "thick":
            base = f"{INITIAL}->{key(n)}"
            used[base] = used.get(base, 0) + 1
            edges.append(ImportedEdge(base if used[base] == 1 else f"{base}#{used[base]}", INITIAL, key(n), "", ()))
    return replace(view_, nodes=nodes, edges=edges)


# --- Mermaid class diagrams ----------------------------------------------------------------------------

_CLASS_LINE = re.compile(r'class\s+(\w+)(?:\s*\["([^"]*)"\])?')
_NAMESPACE_LINE = re.compile(r"namespace\s+(\w+)\s*\{")
_CLASS_LINK = re.compile(r'(\w+)\s*(?:"([^"]*)"\s*)?(?:-->|--)\s*(?:"([^"]*)"\s*)?(\w+)(?:\s*:\s*(.*))?')


def _class_id(mid: str) -> str:
    """Table id of a class's Mermaid id: the `_` the writer adds to a reserved word is taken off again."""
    return mid[:-1] if mid.endswith("_") and mid.rstrip("_").lower() in CLASS_RESERVED_IDS else mid


def read_class_mermaid(text: str) -> ImportedView:
    """Read a Mermaid `classDiagram` into a view (ids are the Mermaid ids, no boxes; every class has hint `rect`).

    Reads `class id["Name"]`, `class id`, and relations `a --> b`, `a -- b`, each with an optional `: verb` and
    optional quoted multiplicities on both sides (`a "1" --> "0..*" b : verb`), which come back in the label as the
    technical view writes it: `verb (1 : 0..*)`. A `namespace X {` ... `}` block is reported as a group (`dashed`
    False) with its classes as members. ValueError `line N: ...` for any other line."""
    nodes: dict[str, list] = {}  # id -> [label, group]
    groups: dict[str, list] = {}  # id -> [label, parent]
    edges: list[tuple[str, str, str]] = []
    stack: list[str] = []
    seen_header = has_ids = False

    def concept(mid: str, label: str | None = None) -> str:
        cid = _class_id(mid)
        entry = nodes.setdefault(cid, [cid, stack[-1] if stack else None])
        if label is not None:
            entry[0] = _unescape(label.strip())
        return cid

    for number, raw in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        line = raw.strip()
        if _generated_note(line):
            has_ids = True
        if not line or line.startswith("%%"):
            continue
        if not seen_header:
            if line != "classDiagram":
                raise ValueError(f"line {number}: only classDiagram is read")
            seen_header = True
            continue
        if line == "}":
            if not stack:
                raise ValueError(f"line {number}: '}}' without a 'namespace ... {{' block")
            stack.pop()
            continue
        m = _NAMESPACE_LINE.fullmatch(line)
        if m:
            gid = _class_id(m.group(1))
            groups.setdefault(gid, [gid, stack[-1] if stack else None])
            stack.append(gid)
            continue
        m = _CLASS_LINE.fullmatch(line)
        if m:
            cid = concept(m.group(1), m.group(2))
            if stack:  # declared inside a namespace: a member, even when a relation named it first
                nodes[cid][1] = stack[-1]
            continue
        m = _CLASS_LINK.fullmatch(line)
        if m:
            src, left, right, dst, verb = m.groups()
            label = _unescape((verb or "").strip())
            if left is not None or right is not None:
                sides = f"{_unescape((left or '').strip())} : {_unescape((right or '').strip())}".strip()
                label = f"{label} ({sides})" if label else f"({sides})"
            edges.append((concept(src), concept(dst), label))
            continue
        raise ValueError(f"line {number}: cannot read {line!r}")
    if not seen_header:
        raise ValueError("line 1: only classDiagram is read")
    if stack:
        raise ValueError(f"line {len(text.splitlines())}: namespace '{stack[-1]}' is not closed with '}}'")
    view = ImportedView(has_ids=has_ids, source_format="mmd")
    for gid, (label, parent) in groups.items():
        view.groups.append(ImportedGroup(gid, label, False, parent, None, gid))
    for cid, (label, group) in nodes.items():
        view.nodes.append(ImportedNode(cid, label, "rect", group, None, cid))
    used: dict[str, int] = {}
    for src, dst, label in edges:
        base = f"{src}->{dst}"
        used[base] = used.get(base, 0) + 1
        view.edges.append(ImportedEdge(base if used[base] == 1 else f"{base}#{used[base]}", src, dst, label, ()))
    return view


# --- The difference ----------------------------------------------------------------------------------

ACTIONS = ("add", "remove", "rename", "move", "relabel", "reconnect", "ambiguous")


@dataclass(frozen=True)
class Change:
    """One difference between an edited view and the tables.

    `key` names the table row: a node or group id; for an edge `remove`/`rename`/`move`/`relabel`/`reconnect`
    the `src->dst[#n]` counted over `view(d, audience).edges` (the `zavisha_id` the writers use; find the table
    row with `view_edge_rows`); for a name clash the label. For `add` the key is only a name (the new id or
    `src->dst`, not unique for parallel edges): an `add` is applied from `row`, never from `key`. `row` is the
    complete row after every change to that element (a rename and a move of one node carry the same row), with
    `source` empty for the caller to fill and `line` kept from the table (0 for a new row); `None` for `remove`
    and `ambiguous`. `detail` is the plain English line `describe` shows."""
    action: str
    element: str  # node | edge | group
    key: str
    detail: str
    row: Node | Edge | Group | None


@dataclass(frozen=True)
class Difference:
    audience: str
    matching: str  # ids | names
    changes: tuple[Change, ...]
    layout_only: bool


_FOLD = str.maketrans({"ł": "l", "Ł": "L", "ß": "ss", "æ": "ae", "Æ": "AE", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D"})
_PERSONAL_TAIL = re.compile(rf"^(.*?)\s*\(({'|'.join(PERSONAL_VALUES)})\)$", re.I)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


_COMMENT_MARKERS = re.compile(r"<!--|--!?>")
MARKERS_REMOVED = " (comment markers removed)"


def clean_label(text: str) -> tuple[str, bool]:
    """(label, markers removed?) of an imported label: HTML comment markers (`<!--`, `-->`, `--!>`) taken out until none
    is left, since one in a table cell would break the artifact's sections; spaces normalised."""
    out = text
    while True:
        stripped = _COMMENT_MARKERS.sub("", out)
        if stripped == out:
            break
        out = stripped
    return _norm(out), out != text


def _clean(text: str) -> str:
    return clean_label(text)[0]


EMPTIED = "label is empty after removing comment markers; not applied"


def _emptied(text: str) -> bool:
    """Was the label only comment markers (and spaces)? Such a label is never applied."""
    name, marked = clean_label(text)
    return marked and not name


def _marked(text: str) -> str:
    """The note added to a change's detail when its label lost comment markers."""
    return MARKERS_REMOVED if clean_label(text)[1] else ""


def _schema(diagram_type: str) -> TypeSchema:
    """The schema of `diagram_type`; an unknown type is read with the tables of `data-flow`."""
    return SCHEMAS.get(diagram_type, SCHEMAS["data-flow"])


def _slug(label: str, letter: str, fallback: str, sep: str = "-") -> str:
    """Ruling 5: ASCII, lowercase, `sep` (the type's: `-` or `_`); `n`/`g` + `sep` before a leading digit (Polish ł
    folded first, R4)."""
    text = unicodedata.normalize("NFKD", label.translate(_FOLD))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", sep, text.lower()).strip(sep) or fallback
    return letter + sep + slug if slug[0].isdigit() else slug


def _unique(base: str, used: set[str], sep: str = "-") -> str:
    out, i = base, 1
    while out in used:
        i += 1
        out = f"{base}{sep}{i}"
    used.add(out)
    return out


def kind_for_shape(diagram_type: str, hint: str) -> tuple[str, bool]:
    """(kind, known) for a drawn shape in a diagram of `diagram_type`; an unknown shape gets the type's default."""
    if diagram_type not in SCHEMAS:
        return "process", False
    s = SCHEMAS[diagram_type]
    shaped = s.shape_kinds.get(hint)
    return (shaped or s.default_kind), bool(shaped)


def tables_from_view(view_: ImportedView, diagram_type: str,
                     source: str) -> tuple[list[Node], list[Edge], list[Group]]:
    """Table rows for a whole imported view (promoting a sketch). An id the view carries is kept when it fits the
    table id grammar and is unique, else it is slugged from the label (Ruling 5). Every row gets `source`; Audience,
    Data and Personal stay empty. Raises ValueError when an edge ends at something that is not a node."""
    s = _schema(diagram_type)
    ids: dict[str, str] = {}
    used: set[str] = set()
    items = [("g", "group", g) for g in view_.groups] + [("n", "node", n) for n in view_.nodes]
    for _, _, item in items:  # keep the valid, unique ids first so that a slug never takes one of them
        if item.zid and s.id_pattern.match(item.zid) and item.zid not in used:
            ids[key(item)] = item.zid
            used.add(item.zid)
    for letter, fallback, item in items:
        if key(item) not in ids:
            ids[key(item)] = _unique(_slug(_clean(item.label), letter, fallback, s.slug_sep), used, s.slug_sep)
    groups = [Group(ids[key(g)], _clean(g.label), "boundary" if g.dashed else "group",
                    ids.get(g.parent or "", ""), source, 0) for g in view_.groups]
    nodes = [Node(ids[key(n)], kind_for_shape(diagram_type, n.kind_hint)[0], _clean(n.label),
                  ids.get(n.group or "", ""), "", source, 0) for n in view_.nodes]
    known = {key(n) for n in view_.nodes}
    edges = []
    for e in view_.edges:
        if e.src not in known or e.dst not in known:
            raise ValueError(f"an edge ends at '{e.src if e.src not in known else e.dst}', which is not a node")
        edges.append(Edge(ids[e.src], ids[e.dst], _clean(e.label), "", "", "", source, 0))
    return nodes, edges, groups


def parse_edge_label(text: str, audience: str, crossing: bool,
                     old_label: str = "") -> tuple[str, str | None, str | None]:
    """(label, data, personal) of an edge label in the format `_edge_label` writes (Ruling 4); `None` = absent.

    tech: `label · data (personal)` (personal only when it is one of the allowed values); business across a
    boundary: `label: data`, except when the table's `old_label` itself holds `: ` (then the text splits only
    after that whole old label; otherwise all of it is the label and Data is kept); otherwise the whole text is
    the label."""
    text = _norm(text)
    if audience != "business":
        personal = None
        m = _PERSONAL_TAIL.match(text)
        if m:
            text, personal = m.group(1), m.group(2).lower()
        label, sep, data = text.partition("\u00b7")
        return (label.strip(), data.strip(), personal) if sep else (text, None, personal)
    if crossing and ": " in old_label:
        head = _norm(old_label) + ": "
        if text.startswith(head):
            return _norm(old_label), text[len(head):].strip(), None
        return text, None, None
    if crossing:
        label, sep, data = text.partition(": ")
        if sep:
            return label.strip(), data.strip(), None
    return text, None, None


def edge_keys(edges: list[Edge]) -> list[str]:
    """`src->dst`, `src->dst#2`, ... in the given order: the `zavisha_id` the writers give each edge of a view."""
    used: dict[str, int] = {}
    out: list[str] = []
    for e in edges:
        base = f"{e.src}->{e.dst}"
        used[base] = used.get(base, 0) + 1
        out.append(base if used[base] == 1 else f"{base}#{used[base]}")
    return out


def view_edge_rows(d: Diagram, audience: str) -> dict[str, Edge]:
    """View edge key (`src->dst[#n]`, as in a `Change`) -> the table `Edge` it stands for (with its `line`)."""
    edges = view(d, audience).edges
    return dict(zip(edge_keys(edges), edges))


def _match(table: list, items: list, matching: str, element: str) -> tuple[dict[str, str], set[str], set[str],
                                                                            list[Change]]:
    """file key -> table id for matched elements; file keys and table ids left out as ambiguous; their changes."""
    pairs: dict[str, str] = {}
    if matching == "ids":
        ids = {t.id for t in table}
        for item in items:
            if item.zid in ids and item.zid not in pairs.values():
                pairs[key(item)] = item.zid
        return pairs, set(), set(), []
    by_label_t: dict[str, list] = {}
    by_label_f: dict[str, list] = {}
    for t in table:
        by_label_t.setdefault(_norm(t.name or t.id), []).append(t)
    for item in items:
        by_label_f.setdefault(_clean(item.label), []).append(item)
    amb_f: set[str] = set()
    amb_t: set[str] = set()
    changes: list[Change] = []
    for label, found in by_label_f.items():
        rows = by_label_t.get(label, [])
        if len(rows) == 1 and len(found) == 1:
            pairs[key(found[0])] = rows[0].id
        elif rows:
            amb_f.update(key(i) for i in found)
            amb_t.update(r.id for r in rows)
            changes.append(Change("ambiguous", element, label,
                                  f'ambiguous {element} "{label}": {len(rows)} in the tables, {len(found)} in the '
                                  "file; not matched, nothing applied", None))
    return pairs, amb_f, amb_t, changes


def _depth(item: ImportedGroup, by_key: dict[str, ImportedGroup]) -> int:
    depth, seen, current = 0, {key(item)}, item.parent
    while current and current in by_key and current not in seen:
        seen.add(current)
        depth += 1
        current = by_key[current].parent
    return depth


@dataclass
class _DiffState:
    """What the four steps of `diff_view` share: the inputs, the matching, and the changes found so far."""
    d: Diagram
    audience: str
    imported: ImportedView
    v: Diagram
    matching: str
    new_audience: str
    used: set[str]  # ids taken (and handed out) so that a new id is unique
    all_ids: set[str]  # the node and group ids of the tables as they were
    hidden_edges: list[Edge]  # table edges the audience's view does not show
    vgroups: dict[str, Group]
    file_groups: dict[str, ImportedGroup]
    file_nodes: dict[str, ImportedNode]
    node_fields: dict[str, dict[str, str]]  # file node key -> fields its box text holds besides the name (c4 tech)
    gid: dict[str, str] = field(default_factory=dict)  # file group key -> group id (table or new)
    nid: dict[str, str] = field(default_factory=dict)  # file node key -> node id (table or new)
    unresolved: set[str] = field(default_factory=set)  # file group keys that cannot be told
    final_groups: dict[str, Group] = field(default_factory=dict)
    final_nodes: dict[str, Node] = field(default_factory=dict)
    group_adds: list[Change] = field(default_factory=list)
    group_late: list[Change] = field(default_factory=list)
    group_amb: list[Change] = field(default_factory=list)  # groups the matching left out as ambiguous
    group_changes: list[Change | str] = field(default_factory=list)  # a str is a group missing from the file
    gpairs: dict[str, str] = field(default_factory=dict)
    gamb_t: set[str] = field(default_factory=set)
    npairs: dict[str, str] = field(default_factory=dict)
    namb_f: set[str] = field(default_factory=set)
    namb_t: set[str] = field(default_factory=set)
    node_amb: list[Change] = field(default_factory=list)
    node_changes: list[Change] = field(default_factory=list)
    node_adds: list[Change] = field(default_factory=list)
    node_late: list[Change] = field(default_factory=list)
    edge_changes: list[Change] = field(default_factory=list)
    edge_adds: list[Change] = field(default_factory=list)
    edge_late: list[Change] = field(default_factory=list)


def _group_ref(st: _DiffState, ref: str | None) -> str | None:
    """Table id of a file group key; '' for none; None when it cannot be told."""
    if not ref:
        return ""
    return None if ref in st.unresolved or ref not in st.gid else st.gid[ref]


def _diff_groups(st: _DiffState) -> None:
    """Groups of the file against the groups of the view: new ones (outermost first), renamed, moved, missing."""
    matching, imported, v = st.matching, st.imported, st.v
    gpairs, gamb_f, st.gamb_t, st.group_amb = _match(v.groups, imported.groups, matching, "group")
    st.gpairs = gpairs
    st.gid = dict(gpairs)
    st.unresolved = set(gamb_f)
    for g in sorted((g for g in imported.groups if key(g) not in gpairs and key(g) not in gamb_f),
                    key=lambda g: _depth(g, st.file_groups)):
        if _emptied(g.label):
            st.unresolved.add(key(g))
            st.group_late.append(Change("ambiguous", "group", key(g), f"new group {key(g)}: {EMPTIED}", None))
            continue
        if g.parent and g.parent not in st.gid:
            st.unresolved.add(key(g))
            st.group_late.append(Change("ambiguous", "group", _clean(g.label), f'ambiguous group "{_clean(g.label)}": '
                                        "the group around it is not matched; nothing applied", None))
            continue
        sep = _schema(st.d.type).slug_sep
        new_id = _unique(_slug(_clean(g.label), "g", "group", sep), st.used, sep)
        st.gid[key(g)] = new_id
        parent = st.gid[g.parent] if g.parent else ""
        kind = "boundary" if g.dashed else "group"
        row = Group(new_id, _clean(g.label), kind, parent, "", 0)
        st.group_adds.append(Change("add", "group", new_id, f'add group {new_id} "{row.name}" ({kind})'
                                    + (f" in {parent}" if parent else "") + _marked(g.label), row))
    matched_g = {tid: st.file_groups[k] for k, tid in gpairs.items()}
    for t in v.groups:
        f = matched_g.get(t.id)
        if f is None:
            if t.id in st.gamb_t:
                st.final_groups[t.id] = t
            else:
                st.group_changes.append(t.id)
            continue
        name = _clean(f.label)
        parent = _group_ref(st, f.parent)
        old_parent = t.parent if t.parent in st.vgroups else ""
        if _emptied(f.label):
            st.group_changes.append(Change("ambiguous", "group", t.id, f"rename group {t.id}: {EMPTIED}", None))
            name = _norm(t.name or t.id)
        renamed = name != _norm(t.name or t.id)
        moved = parent is not None and parent != old_parent
        row = Group(t.id, name if renamed else t.name, t.kind, parent if moved else t.parent, "", t.line)
        st.final_groups[t.id] = row
        if renamed:
            st.group_changes.append(Change("rename", "group", t.id, f'rename group {t.id}: "{t.name or t.id}" '
                                           f'\u2192 "{name}"' + _marked(f.label), row))
        if moved:
            st.group_changes.append(Change("move", "group", t.id, f"move group {t.id}: {old_parent or '(no parent)'} "
                                           f"\u2192 {parent or '(no parent)'}", row))
    for c in st.group_adds:
        st.final_groups[c.key] = c.row  # type: ignore[assignment]


def _diff_nodes(st: _DiffState) -> None:
    """Nodes of the file against the nodes of the view: removed, renamed, moved, and new ones."""
    imported, v = st.imported, st.v
    npairs, namb_f, st.namb_t, st.node_amb = _match(v.nodes, imported.nodes, st.matching, "node")
    st.npairs, st.namb_f = npairs, namb_f
    st.nid = dict(npairs)
    matched_n = {tid: st.file_nodes[k] for k, tid in npairs.items()}
    edge_ends = {e.src for e in st.hidden_edges} | {e.dst for e in st.hidden_edges}
    kept_edges: dict[str, str] = {}  # node id -> a key of an edge that stays because it touches an ambiguous node
    for k, e in zip(edge_keys(v.edges), v.edges):
        if e.src in st.namb_t or e.dst in st.namb_t:
            kept_edges.setdefault(e.src, k)
            kept_edges.setdefault(e.dst, k)
    for t in v.nodes:
        f = matched_n.get(t.id)
        if f is None:
            if t.id in st.namb_t:
                continue
            if t.id in edge_ends:
                st.node_changes.append(Change("ambiguous", "node", t.id, f"not removed: node {t.id} still has edges "
                                              "of the tech view; edit the tech view", None))
                continue
            if t.id in kept_edges:
                st.node_changes.append(Change("ambiguous", "node", t.id, f"not removed: node {t.id} still has edge "
                                              f"{kept_edges[t.id]}, which is kept", None))
                continue
            st.node_changes.append(Change("remove", "node", t.id, f"remove node {t.id}", None))
            continue
        name = _clean(f.label)
        group = _group_ref(st, f.group)
        old_group = t.group if t.group in st.vgroups else ""
        extra = {k: val for k, val in st.node_fields.get(key(f), {}).items() if val != getattr(t, k)}
        if _emptied(f.label):
            st.node_changes.append(Change("ambiguous", "node", t.id, f"rename node {t.id}: {EMPTIED}", None))
            name, extra = _norm(t.name or t.id), {}
        renamed = name != _norm(t.name or t.id) or bool(extra)
        moved = group is not None and group != old_group
        row = replace(t, name=name if name != _norm(t.name or t.id) else t.name, group=group if moved else t.group,
                      source="", **extra)
        st.final_nodes[t.id] = row
        if renamed:
            old_text = " ".join(node_lines(v, t, st.audience))
            new_text = " ".join(node_lines(v, replace(t, name=name, **extra), st.audience)) if extra else name
            st.node_changes.append(Change("rename", "node", t.id, f'rename node {t.id}: "{old_text}" '
                                          f'\u2192 "{new_text}"' + _marked(f.label), row))
        if moved:
            st.node_changes.append(Change("move", "node", t.id, f"move node {t.id}: {old_group or '(no group)'} "
                                          f"\u2192 {group or '(no group)'}", row))
    _new_nodes(st)


def _new_nodes(st: _DiffState) -> None:
    """Nodes the file has and the tables do not: added, or reported when their label or group cannot be used."""
    for f in st.imported.nodes:
        if key(f) in st.npairs or key(f) in st.namb_f:
            continue
        label = _clean(f.label)
        group = _group_ref(st, f.group)
        if _emptied(f.label):
            st.node_late.append(Change("ambiguous", "node", key(f), f"new node {key(f)}: {EMPTIED}", None))
            continue
        if group is None:
            st.node_late.append(Change("ambiguous", "node", label, f'ambiguous node "{label}": the group around it '
                                       "is not matched; nothing applied", None))
            continue
        sep = _schema(st.d.type).slug_sep
        new_id = _unique(_slug(label, "n", "node", sep), st.used, sep)
        st.nid[key(f)] = new_id
        kind, shaped = kind_for_shape(st.d.type, f.kind_hint)
        row = replace(Node(new_id, kind, label, group, st.new_audience, "", 0), **st.node_fields.get(key(f), {}))
        st.final_nodes[new_id] = row
        st.node_adds.append(Change("add", "node", new_id, f'add node {new_id} "{label}" ({kind}'
                                   + ("" if shaped else ", kind guessed") + ")" + (f" in {group}" if group else "")
                                   + _marked(f.label), row))


def _held_groups(st: _DiffState) -> None:
    """Groups missing from the file are removed unless a row that stays still refers to them (up the chain)."""
    d = st.d
    removed_nodes = {c.key for c in st.node_changes if c.action == "remove"}
    missing = [x for x in st.group_changes if isinstance(x, str)]
    held: dict[str, str] = {}  # group id -> the row that keeps it

    def holder(group_id: str) -> str | None:
        gone = set(missing) - set(held)
        for n in d.nodes:
            if n.id not in removed_nodes and (st.final_nodes[n.id] if n.id in st.final_nodes else n).group == group_id:
                return f"node {n.id}"
        for n in st.final_nodes.values():
            if n.id not in st.all_ids and n.group == group_id:
                return f"node {n.id}"
        for g in [*d.groups, *(c.row for c in st.group_adds)]:
            if g.id not in gone and g.id != group_id \
                    and (st.final_groups[g.id] if g.id in st.final_groups else g).parent == group_id:
                return f"group {g.id}"
        return None

    growing = True
    while growing:
        growing = False
        for group_id in missing:
            if group_id not in held and (who := holder(group_id)) is not None:
                held[group_id] = who
                st.final_groups[group_id] = st.vgroups[group_id]
                growing = True
    st.group_changes = [x if not isinstance(x, str) else
                        Change("ambiguous", "group", x, f"not removed: group {x} still holds {held[x]}, which is kept",
                               None) if x in held else Change("remove", "group", x, f"remove group {x}", None)
                        for x in st.group_changes]


def _end(st: _DiffState, ref: str) -> str | None:
    """Table id of an edge end in the file; None when it is not a node that stays."""
    if ref in st.nid:
        return st.nid[ref]
    if ref in st.file_nodes or ref in st.file_groups or ref in {n.id for n in st.d.nodes} or ref.startswith("cell:"):
        return None
    return ref  # an end the tables already name but which is no node (written as such, left as it is)


def _match_edges(st: _DiffState, tkeys: list[str], group_of: dict[str, str]
                 ) -> tuple[dict[int, ImportedEdge], list[ImportedEdge], set[int]]:
    """(view edge index -> its file edge, file edges with no row, view edges left out as ambiguous)."""
    v, imported = st.v, st.imported
    matched_e: dict[int, ImportedEdge] = {}
    new_edges: list[ImportedEdge] = []
    skipped_t: set[int] = set()
    if st.matching == "ids" and imported.source_format == "mmd":
        # Mermaid has no edge ids: `a->b#2` only counts lines, so parallel edges are matched by label, then order
        by_base: dict[str, list[int]] = {}
        for i, k in enumerate(tkeys):
            by_base.setdefault(k.split("#")[0], []).append(i)
        rest: list[ImportedEdge] = []
        for f in imported.edges:
            free = [i for i in by_base.get((f.zid or "").split("#")[0], []) if i not in matched_e]
            same = [i for i in free if _norm(_edge_label(v, v.edges[i], st.audience, group_of)) == _clean(f.label)]
            if same:
                matched_e[same[0]] = f
            else:
                rest.append(f)
        for f in rest:
            free = [i for i in by_base.get((f.zid or "").split("#")[0], []) if i not in matched_e]
            if free:
                matched_e[free[0]] = f
            else:
                new_edges.append(f)
    elif st.matching == "ids":
        index = {k: i for i, k in enumerate(tkeys)}
        for f in imported.edges:
            i = index.get(f.zid or "")
            if i is not None and i not in matched_e:
                matched_e[i] = f
            else:
                new_edges.append(f)
    else:
        skipped_t = {i for i, e in enumerate(v.edges) if e.src in st.namb_t or e.dst in st.namb_t}
        waiting: dict[tuple[str, str], list[int]] = {}
        for i, e in enumerate(v.edges):
            if i not in skipped_t:
                waiting.setdefault((e.src, e.dst), []).append(i)
        for f in imported.edges:
            if f.src in st.namb_f or f.dst in st.namb_f:
                continue  # an end is reported as ambiguous already
            pair = (_end(st, f.src), _end(st, f.dst))
            queue = waiting.get(pair)  # type: ignore[arg-type]
            if None not in pair and queue:
                matched_e[queue.pop(0)] = f
            else:
                new_edges.append(f)
    return matched_e, new_edges, skipped_t


def _diff_edges(st: _DiffState) -> None:
    """Edges of the file against the edges of the view: removed, reconnected, relabelled, and new ones."""
    v, audience = st.v, st.audience
    group_of = {n.id: n.group for n in v.nodes}
    after = Diagram(st.d.type, list(st.final_nodes.values()), [], list(st.final_groups.values()), st.d.path)
    group_after = {n.id: (n.group if n.group in st.final_groups else "") for n in after.nodes}
    tkeys = edge_keys(v.edges)
    matched_e, new_edges, skipped_t = _match_edges(st, tkeys, group_of)
    for i, e in enumerate(v.edges):
        if i in skipped_t:
            continue
        k = tkeys[i]
        f = matched_e.get(i)
        src, dst = (_end(st, f.src), _end(st, f.dst)) if f is not None else (None, None)
        if f is None or src is None or dst is None:
            st.edge_changes.append(Change("remove", "edge", k, f"remove edge {k}", None))
            continue
        old_text = _edge_label(v, e, audience, group_of)
        parts: dict[str, str] = {}
        if _emptied(f.label):
            st.edge_changes.append(Change("ambiguous", "edge", k, f"relabel edge {k}: {EMPTIED}", None))
        elif _clean(f.label) != _norm(old_text):
            crossing = boundary_path(v, group_of.get(e.src, "")) != boundary_path(v, group_of.get(e.dst, ""))
            parsed = _parse_label(st.d.type, _clean(f.label), audience, crossing, e)
            parts = {k2: val for k2, val in parsed.items() if val is not None and val != getattr(e, k2)}
        relabelled = bool(parts)
        moved = (src, dst) != (e.src, e.dst)
        row = replace(e, src=src, dst=dst, source="", **parts)
        if moved:
            st.edge_changes.append(Change("reconnect", "edge", k, f"reconnect edge {k} \u2192 {src}->{dst}", row))
        if relabelled:
            st.edge_changes.append(Change("relabel", "edge", k, f'relabel edge {k}: "{_norm(old_text)}" '
                                          f'\u2192 "{_clean(f.label)}"' + _marked(f.label), row))
    for f in new_edges:
        if f.src in st.namb_f or f.dst in st.namb_f:
            continue
        src, dst = _end(st, f.src), _end(st, f.dst)
        text = _clean(f.label)
        if _emptied(f.label):
            st.edge_late.append(Change("ambiguous", "edge", f"{f.src}->{f.dst}",
                                       f"new edge {f.src}->{f.dst}: {EMPTIED}", None))
            continue
        if src is None or dst is None:
            names = [_clean(st.file_nodes[r].label) if r in st.file_nodes else r for r in (f.src, f.dst)]
            st.edge_late.append(Change("ambiguous", "edge", f"{names[0]}->{names[1]}", f'ambiguous edge "{names[0]}" '
                                       f'-> "{names[1]}": an end is not a node that stays; nothing applied', None))
            continue
        crossing = boundary_path(after, group_after.get(src, "")) != boundary_path(after, group_after.get(dst, ""))
        parsed = _parse_label(st.d.type, text, audience, crossing, _NO_EDGE)
        row = replace(Edge(src, dst, "", "", "", st.new_audience, "", 0),
                      **{k2: val or "" for k2, val in parsed.items()})
        st.edge_adds.append(Change("add", "edge", f"{src}->{dst}", f"add edge {src}->{dst}"
                                   + (f' "{text}"' if text else "") + _marked(f.label), row))


_NO_EDGE = Edge("", "", "", "", "", "", "", 0)  # the "old" edge of a new one: every column empty


def _parse_label(diagram_type: str, text: str, audience: str, crossing: bool, old: Edge) -> dict[str, str | None]:
    """{edge field: value} of an edge label in the type's format (its `parse_label`; `data-flow`'s when it has
    none); None = that part is absent, so the column is kept."""
    parse = _schema(diagram_type).parse_label or SCHEMAS["data-flow"].parse_label
    return parse(text, audience, crossing, old)  # type: ignore[misc]


def _split_node_labels(v: Diagram, audience: str,
                       imported: ImportedView) -> tuple[ImportedView, dict[str, dict[str, str]]]:
    """The view with each box's text cut down to its name, and the other fields the text held (c4: `Name
    [Technology]` in the tech view), by file node key; unchanged for a type without `parse_node_label`.

    A box whose whole text is what the writer gives a table row (the row it is matched to by id, else any row of
    the view) is that row unchanged: its label becomes the row's name and nothing is split, so a name that itself
    ends in `[...]` reads back as written."""
    parse = _schema(v.type).parse_node_label
    if parse is None:
        return imported, {}
    written: dict[str, str] = {}  # the text the writer gives a row -> the row's name (first row wins)
    by_id: dict[str, tuple[str, str]] = {}
    for t in v.nodes:
        text = _norm(" ".join(node_lines(v, t, audience)))
        written.setdefault(text, t.name or t.id)
        by_id.setdefault(t.id, (text, t.name or t.id))
    nodes: list[ImportedNode] = []
    fields: dict[str, dict[str, str]] = {}
    for n in imported.nodes:
        whole = _clean(_BREAKS.sub(" ", n.label))
        if imported.has_ids and n.zid in by_id:
            same = by_id[n.zid][1] if by_id[n.zid][0] == whole else None
        else:
            same = written.get(whole)
        if same is not None:
            nodes.append(replace(n, label=same))
            continue
        name, extra = parse(n.label, audience)
        nodes.append(replace(n, label=name))
        if extra:
            fields[key(n)] = {k: _clean(val) for k, val in extra.items()}
    return replace(imported, nodes=nodes), fields


def groups_left_out(diagram_type: str, label: str) -> str:
    """The `not applied` line of a group in a type without groups."""
    return (f"group {label}: groups are not part of a {diagram_type} diagram; its members are kept, "
            "the group is not applied")


def drop_groups(diagram_type: str, imported: ImportedView) -> tuple[ImportedView, list[Change]]:
    """For a type without groups (state-machine, domain-model): the view without its groups, every member kept as if
    the group were not there, and one `ambiguous` change per group (outermost first). Unchanged otherwise. An edge
    that ends at a dropped group still names it, so it is reported as not ending at a node."""
    if _schema(diagram_type).group_table is not None or not imported.groups:
        return imported, []
    by_key = {key(g): g for g in imported.groups}
    changes = [Change("ambiguous", "group", _clean(g.label) or key(g),
                      groups_left_out(diagram_type, _clean(g.label) or key(g)), None)
               for g in sorted(imported.groups, key=lambda g: _depth(g, by_key))]
    nodes = [replace(n, group=None) for n in imported.nodes]
    return replace(imported, nodes=nodes, groups=[]), changes


def diff_view(d: Diagram, audience: str, imported: ImportedView) -> Difference:
    """Changes that make the `audience` view of the tables show what `imported` shows (pure; nothing is written).

    Matching is by `zavisha_id` when the file has any, else by unique labels (Ruling 7). Only rows of the view are
    compared (Ruling 3); positions, sizes, colours, waypoints and shapes of existing elements are layout."""
    v = view(d, audience)
    file_groups = {key(g): g for g in imported.groups}
    imported, dropped = drop_groups(d.type, imported)
    imported, node_fields = _split_node_labels(v, audience, imported)
    used = {n.id for n in d.nodes} | {g.id for g in d.groups}
    st = _DiffState(d, audience, imported, v, "ids" if imported.has_ids else "names",
                    "" if audience == "business" else "tech", used, set(used), [e for e in d.edges if e not in v.edges],
                    {g.id: g for g in v.groups}, file_groups, {key(n): n for n in imported.nodes}, node_fields)
    st.group_late.extend(dropped)
    _diff_groups(st)
    _diff_nodes(st)
    _held_groups(st)
    _diff_edges(st)
    changes = (st.group_changes + st.group_adds + st.group_amb + st.group_late + st.node_changes + st.node_adds
               + st.node_amb + st.node_late + st.edge_changes + st.edge_adds + st.edge_late)
    return Difference(audience, st.matching, tuple(changes), not changes)


def describe(diff: Difference) -> list[str]:
    """Plain English lines: a count (and the matching used), then one line per change."""
    if diff.layout_only:
        return ["layout only: no change to the tables"]
    held = sum(1 for c in diff.changes if c.action == "ambiguous")
    head = f"{len(diff.changes) - held} change(s) (matched by {diff.matching})"
    return [head + (f"; {held} not applied" if held else "")] + [c.detail for c in diff.changes]


# --- Applying a difference ---------------------------------------------------------------------------

IMPORTED_FILE = ".zavisha/diagrams-imported.json"  # project path -> sha256 of the bytes import applied


def _record_key(root: Path, file: Path) -> str | None:
    try:
        return Path(file).resolve().relative_to(Path(root).resolve()).as_posix()
    except (ValueError, OSError):
        return None


def _read_record(root: Path) -> tuple[dict[str, str], bool]:
    """(recorded digests, readable?); a missing record is readable and empty."""
    path = Path(root) / IMPORTED_FILE
    if not path.exists():
        return {}, True
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}, False
    if not isinstance(data, dict):
        return {}, False
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}, True


def _imported(root: Path) -> dict[str, str]:
    return _read_record(root)[0]


def imported_digest(root: Path, file: Path) -> str | None:
    """The sha256 recorded when `file` was last imported, or None."""
    rel = _record_key(root, file)
    return _imported(root).get(rel) if rel else None


def record_import(root: Path, file: Path) -> CheckResult | None:
    """Record the sha256 of the bytes of `file` (a `.drawio` or `.mmd` just imported) in `.zavisha/
    diagrams-imported.json`, written atomically; nothing for a file outside the project. An unreadable record is
    started again, with an UNVERIFIED note saying so (None otherwise). Raises OSError when it cannot be written."""
    rel = _record_key(root, file)
    if rel is None:
        return None
    data, readable = _read_record(root)
    data[rel] = hashlib.sha256(Path(file).read_bytes()).hexdigest()
    target = Path(root) / IMPORTED_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(target, json.dumps(data, indent=2, sort_keys=True) + "\n")
    if readable:
        return None
    return _result("diagram.import", CheckStatus.UNVERIFIED,
                   "the import record was unreadable and was started again; render may ask to import other files "
                   "again", target)


EDITS_FILE = "knowledge/diagrams/edits.md"
_EDITS_REL = "diagrams/edits.md"  # as listed in knowledge/index.md
_EDIT_ID = re.compile(r"(?m)^[ \t]*\|[ \t]*EDIT-(\d+)[ \t]*\|")
_ELEMENTS = ("node", "edge", "group")
# Model fields a change may rewrite (written to the columns the type maps them to); every other cell of an existing
# row keeps its original text.
# `tech` is written only for a type that maps it to a column (c4-container's Technology).
_EDITED = {"node": ("name", "group", "tech"), "group": ("name", "parent", "kind"),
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
    s = _schema(diagram_type)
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


def _edit_tables(text: str, d: Diagram, audience: str, changes: list[Change], sources: dict[int, str]) -> str:
    """`text` with `changes` made: rows of renamed, moved, relabelled and reconnected elements edited in place
    (only the cells the change is about), removed rows deleted, new rows appended to their table in change order.
    Raises _NotApplied when the tables no longer match the difference."""
    s = _schema(d.type)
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


def reopen_note(meta: dict, file: str | None = None) -> str | None:
    """The sentence shown before the consent question when the artifact is approved; None otherwise."""
    if meta.get("status") != "approved":
        return None
    name = file or "this diagram"
    new = bump_minor(meta.get("version"))
    if new is None:
        return f"{name} is approved, but its version {meta.get('version')!r} cannot be raised; fix the version first"
    return f"{name} is approved; applying makes a new draft version {new}"


def _reopen(text: str, version: str) -> str:
    """`text` with `status: draft` and the quoted `version` in its frontmatter (`_set_meta` on the frontmatter
    alone, so the line breaks of a CRLF file are kept); unchanged when there is no frontmatter."""
    lines = text.splitlines(keepends=True)
    end = _body_start(lines)
    head = "".join(_ending(line)[0] + "\n" for line in lines[:end])
    new_head = _set_meta(head, {"status": "draft", "version": f'"{version}"'})
    if not end or new_head == head:
        return text
    return "".join(new + _ending(old)[1] for new, old in zip(new_head.splitlines(), lines[:end])) + "".join(lines[end:])


def _decode(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def edits_register(root: Path, templates_dir: Path | None, today: date) -> tuple[str, str | None] | None:
    """(text to add entries to, what `knowledge/diagrams/edits.md` holds now or None when it is new) of the one
    register of diagram edits (standalone and host imports alike); a new one is made from `templates_dir`'s
    `edits.md`. None when there is no register and no template. Raises OSError / UnicodeDecodeError."""
    edits_path = Path(root) / EDITS_FILE
    if edits_path.is_file():
        text = _decode(edits_path)
        return text, text
    if templates_dir is not None and (Path(templates_dir) / "edits.md").is_file():
        return _set_meta(_decode(Path(templates_dir) / "edits.md"), {
            "date": today.isoformat(), "review_by": (today + timedelta(days=REVIEW_DAYS)).isoformat()}), None
    return None


def next_edit(register: str) -> int:
    """The number of the next `EDIT-NNN` of a register text."""
    return max((int(n) for n in _EDIT_ID.findall(register)), default=0) + 1


def write_with_register(root: Path, path: Path, new_text: str, register: tuple[str, str | None] | None,
                        entries: list[tuple[str, str]], source_file: str, by: str, today: date) -> str | None:
    """Write the register with one row per (EDIT id, change) of `entries` (and list it in `knowledge/index.md`),
    then `new_text` into `path`; with no entries only `path`. When a write fails, the files already written are put
    back and the error is returned (None on success)."""
    written: list[tuple[Path, str | None]] = []  # files written so far and what they held before
    root = Path(root)
    try:
        if entries and register is not None:
            base, old_edits = register
            nl = "\r\n" if "\r\n" in base else "\n"
            text = base if not base or base.endswith(("\n", "\r")) else base + nl
            text += "".join(f"| {edit} | {today.isoformat()} | {_cell(source_file)} | {_cell(detail)} | "
                            f"{_cell(by)} |{nl}" for edit, detail in entries)
            edits_path = root / EDITS_FILE
            edits_path.parent.mkdir(parents=True, exist_ok=True)
            written.append((edits_path, old_edits))
            _atomic_write(edits_path, text)
            index = root / "knowledge" / "index.md"
            if index.is_file():
                listed = _decode(index)
                if not re.search(rf"(?<![\w./\-]){re.escape(_EDITS_REL)}(?![\w.\-])", listed):
                    sep = "" if not listed or listed.endswith("\n") else "\n"
                    written.append((index, listed))
                    _atomic_write(index, listed + sep + f"| {_EDITS_REL} | domain | diagram edits register | TBD |\n")
        _atomic_write(path, new_text)
    except (OSError, UnicodeDecodeError) as exc:
        for target, before in reversed(written):
            try:
                if before is None:
                    target.unlink(missing_ok=True)
                else:
                    target.write_bytes(before.encode("utf-8"))
            except OSError:
                pass
        return str(exc)
    return None


def apply_difference(path: Path, root: Path, diff: Difference, source_file: str, by: str, today: date,
                     templates_dir: Path) -> list[CheckResult]:
    """Write `diff` into the tables of the diagram artifact `path` (see `_edit_tables`); every `add` row gets
    `Source: EDIT-NNN` and a row in `knowledge/diagrams/edits.md` (created from the template, listed in the index).
    `ambiguous` changes are skipped. An approved artifact becomes a draft with its version raised. `edits.md` is
    written first and the artifact last; when a write fails, the files already written are put back."""
    path, root = Path(path), Path(root)
    if diff.layout_only:
        return [_result("diagram.import", CheckStatus.PASSED,
                        "layout only: no change to the tables; nothing written", path)]

    def fail(message: str) -> list[CheckResult]:
        return [_result("diagram.import", CheckStatus.FAILED, f"{message}; nothing written", path)]

    art = parse_artifact(path) if path.is_file() else None
    if art is None:
        return fail("file not found")
    if not isinstance(art, Artifact):
        return [art, *fail("the artifact cannot be read")]
    kind = art.meta.get("artifact")
    if kind != "diagram":
        return fail(f"artifact '{kind}' is not a diagram")
    dtype = str(art.meta.get("diagram_type") or "")
    if dtype not in DIAGRAM_TYPES:
        return fail(f"diagram_type '{dtype}' not in {', '.join(DIAGRAM_TYPES)}")
    if diff.audience not in ("business", "tech"):
        return fail(f"view '{diff.audience}' is not business or tech")
    applied = [c for c in diff.changes if c.action != "ambiguous"]
    held = len(diff.changes) - len(applied)
    if not applied:
        return [_result("diagram.import", CheckStatus.PASSED, f"0 change(s) applied; {held} not applied", path)]
    s = _schema(dtype)
    foreign = sorted({c.row.kind for c in applied if isinstance(c.row, Node)} - s.kinds)
    if foreign:
        return fail(f"the difference is not for a {dtype} diagram (kind {', '.join(foreign)})")
    if s.group_table is None and any(c.element == "group" or (isinstance(c.row, Node) and c.row.group)
                                     for c in applied):
        return fail(f"groups are not part of a {dtype} diagram; the difference is not for it")
    d, problems = parse_diagram(path, dtype)
    broken = [r for r in problems if r.status is CheckStatus.FAILED]
    if broken:
        return [*broken, *fail("the tables cannot be read: " + "; ".join(r.message for r in broken))]

    adds = [c for c in applied if c.action == "add"]
    try:
        text = _decode(path)
        register = edits_register(root, templates_dir, today) if adds else None
    except (OSError, UnicodeDecodeError) as exc:
        return fail(f"cannot read: {exc}")
    if adds and register is None:
        return fail("template edits.md not found")
    start = next_edit(register[0]) if register else 1
    sources = {id(c): f"EDIT-{start + i:03d}" for i, c in enumerate(adds)}
    try:
        new_text = _edit_tables(text, d, diff.audience, applied, sources)
    except _NotApplied as exc:
        return fail(str(exc))
    reopened = None
    if art.meta.get("status") == "approved":
        reopened = bump_minor(art.meta.get("version"))
        if reopened is None:
            return fail(f"the artifact is approved and its version {art.meta.get('version')!r} cannot be raised")
        edited = _reopen(new_text, reopened)
        if edited == new_text:
            return fail("the artifact is approved and its status could not be set to draft")
        new_text = edited
    error = write_with_register(root, path, new_text, register,
                                [(sources[id(c)], c.detail) for c in adds], source_file, by, today)
    if error:
        return fail(f"cannot write: {error}")
    message = f"{len(applied)} change(s) applied" + (f"; {held} not applied" if held else "")
    if reopened:
        message += f"; new draft version {reopened}"
    return [_result("diagram.import", CheckStatus.PASSED, message, path)]
