"""Hand-edited diagram files -> typed view of what they show (reader half of `/diagram:import`).

`read_drawio` turns an mxfile into nodes, groups and edges with plain-text labels, absolute boxes, group membership
and the `zavisha_id` the writer put on every cell. Nothing here touches the tables. Standard library only; reading
is deterministic. This module must not import `diagram_drawio` at module level (that module imports it back for typing).
"""
from __future__ import annotations

import base64
import html
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field

from .diagram_mermaid import NOTE, RESERVED_IDS

_Box = tuple[float, float, float, float]  # x, y, width, height


@dataclass(frozen=True)
class ImportedNode:
    zid: str | None
    label: str
    kind_hint: str  # round | cylinder | external | rect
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


def _model(text: str) -> tuple[ET.Element, str]:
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
    try:
        inner = urllib.parse.unquote(zlib.decompress(base64.b64decode(packed, validate=True), -15).decode("utf-8"))
        model = ET.fromstring(inner)
    except (ValueError, zlib.error, ET.ParseError) as exc:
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
    if style.get("arcSize") == "50":
        return "round"
    if style.get("shape") == "cylinder3":
        return "cylinder"
    if style.get("fillColor", "").lower() == "#f5f5f5":
        return "external"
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

    def origin(cell_id: str, seen: frozenset[str] = frozenset()) -> tuple[float, float]:
        c = by_id.get(cell_id)
        if c is None or not c.vertex or c.box is None or cell_id in seen:
            return 0.0, 0.0
        ox, oy = origin(c.parent, seen | {cell_id})
        return c.box[0] + ox, c.box[1] + oy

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
        for gid in group_ids:
            gbox = absolute[gid]
            if gid == c.id or gbox is None or (c.id in group_ids and gbox[2] * gbox[3] <= own_area):
                continue
            if inside(gbox, mid) and (best is None or gbox[2] * gbox[3] < best[0]):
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
        if line.startswith(NOTE[:len("%% generated by diagram.py")]):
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
