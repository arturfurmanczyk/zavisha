"""Hand-edited diagram files -> typed view of what they show (reader half of `/diagram:import`).

`read_drawio` turns an mxfile into nodes, groups and edges with plain-text labels, absolute boxes, group membership
and the `zavisha_id` the writer put on every cell; `read_mermaid` does the same for a flowchart. `diff_view`
compares such a view with the tables and `describe` puts the changes in words. Nothing here touches the tables. Standard library only; reading
is deterministic. This module must not import `diagram_drawio` at module level (that module imports it back for typing).
"""
from __future__ import annotations

import base64
import html
import re
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field

from .diagram_checks import boundary_path
from .diagram_mermaid import NOTE, RESERVED_IDS, _edge_label, view
from .diagram_model import PERSONAL_VALUES, Diagram, Edge, Group, Node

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
_SHAPE_KINDS = {"data-flow": {"round": "actor", "cylinder": "store", "external": "external"},
                "context": {"round": "person", "external": "external"}}
_DEFAULT_KINDS = {"data-flow": "process", "context": "system"}
_PERSONAL_TAIL = re.compile(rf"^(.*?)\s*\(({'|'.join(PERSONAL_VALUES)})\)$", re.I)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _slug(label: str, prefix: str, fallback: str) -> str:
    """Ruling 5: ASCII, lowercase, `-`; `n-`/`g-` before a leading digit (Polish ł folded first, R4)."""
    text = unicodedata.normalize("NFKD", label.translate(_FOLD))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or fallback
    return prefix + slug if slug[0].isdigit() else slug


def _unique(base: str, used: set[str]) -> str:
    out, i = base, 1
    while out in used:
        i += 1
        out = f"{base}-{i}"
    used.add(out)
    return out


def parse_edge_label(text: str, audience: str, crossing: bool) -> tuple[str, str | None, str | None]:
    """(label, data, personal) of an edge label in the format `_edge_label` writes (Ruling 4); `None` = absent.

    tech: `label · data (personal)` (personal only when it is one of the allowed values); business across a
    boundary: `label: data`; otherwise the whole text is the label."""
    text = _norm(text)
    if audience != "business":
        personal = None
        m = _PERSONAL_TAIL.match(text)
        if m:
            text, personal = m.group(1), m.group(2).lower()
        label, sep, data = text.partition("\u00b7")
        return (label.strip(), data.strip(), personal) if sep else (text, None, personal)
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
        by_label_f.setdefault(_norm(item.label), []).append(item)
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


def diff_view(d: Diagram, audience: str, imported: ImportedView) -> Difference:
    """Changes that make the `audience` view of the tables show what `imported` shows (pure; nothing is written).

    Matching is by `zavisha_id` when the file has any, else by unique labels (Ruling 7). Only rows of the view are
    compared (Ruling 3); positions, sizes, colours, waypoints and shapes of existing elements are layout."""
    v = view(d, audience)
    matching = "ids" if imported.has_ids else "names"
    new_audience = "" if audience == "business" else "tech"
    used = {n.id for n in d.nodes} | {g.id for g in d.groups}
    all_ids = set(used)
    hidden_edges = [e for e in d.edges if e not in v.edges]

    # --- groups
    vgroups = {g.id: g for g in v.groups}
    file_groups = {key(g): g for g in imported.groups}
    gpairs, gamb_f, gamb_t, gamb = _match(v.groups, imported.groups, matching, "group")
    gid: dict[str, str] = dict(gpairs)  # file key -> group id (table or new)
    unresolved: set[str] = set(gamb_f)
    group_adds: list[Change] = []
    group_late: list[Change] = []
    for g in sorted((g for g in imported.groups if key(g) not in gpairs and key(g) not in gamb_f),
                    key=lambda g: _depth(g, file_groups)):
        if g.parent and g.parent not in gid:
            unresolved.add(key(g))
            group_late.append(Change("ambiguous", "group", _norm(g.label), f'ambiguous group "{_norm(g.label)}": '
                                     "the group around it is not matched; nothing applied", None))
            continue
        new_id = _unique(_slug(g.label, "g-", "group"), used)
        gid[key(g)] = new_id
        parent = gid[g.parent] if g.parent else ""
        kind = "boundary" if g.dashed else "group"
        row = Group(new_id, _norm(g.label), kind, parent, "", 0)
        group_adds.append(Change("add", "group", new_id, f'add group {new_id} "{row.name}" ({kind})'
                                 + (f" in {parent}" if parent else ""), row))

    def group_ref(ref: str | None) -> str | None:
        """Table id of a file group key; '' for none; None when it cannot be told."""
        if not ref:
            return ""
        return None if ref in unresolved or ref not in gid else gid[ref]

    matched_g = {tid: file_groups[k] for k, tid in gpairs.items()}
    final_groups: dict[str, Group] = {}
    group_changes: list[Change | str] = []  # a str is a group missing from the file, decided after the nodes
    for t in v.groups:
        f = matched_g.get(t.id)
        if f is None:
            if t.id in gamb_t:
                final_groups[t.id] = t
            else:
                group_changes.append(t.id)
            continue
        name = _norm(f.label)
        parent = group_ref(f.parent)
        old_parent = t.parent if t.parent in vgroups else ""
        renamed = name != _norm(t.name or t.id)
        moved = parent is not None and parent != old_parent
        row = Group(t.id, name if renamed else t.name, t.kind, parent if moved else t.parent, "", t.line)
        final_groups[t.id] = row
        if renamed:
            group_changes.append(Change("rename", "group", t.id, f'rename group {t.id}: "{t.name or t.id}" '
                                        f'\u2192 "{name}"', row))
        if moved:
            group_changes.append(Change("move", "group", t.id, f"move group {t.id}: {old_parent or '(no parent)'} "
                                        f"\u2192 {parent or '(no parent)'}", row))
    for c in group_adds:
        final_groups[c.key] = c.row  # type: ignore[assignment]

    # --- nodes
    vnodes = {n.id: n for n in v.nodes}
    file_nodes = {key(n): n for n in imported.nodes}
    npairs, namb_f, namb_t, namb = _match(v.nodes, imported.nodes, matching, "node")
    nid: dict[str, str] = dict(npairs)
    node_changes: list[Change] = []
    node_adds: list[Change] = []
    node_late: list[Change] = []
    final_nodes: dict[str, Node] = {}
    matched_n = {tid: file_nodes[k] for k, tid in npairs.items()}
    edge_ends = {e.src for e in hidden_edges} | {e.dst for e in hidden_edges}
    kept_edges: dict[str, str] = {}  # node id -> a key of an edge that stays because it touches an ambiguous node
    for k, e in zip(edge_keys(v.edges), v.edges):
        if e.src in namb_t or e.dst in namb_t:
            kept_edges.setdefault(e.src, k)
            kept_edges.setdefault(e.dst, k)
    for t in v.nodes:
        f = matched_n.get(t.id)
        if f is None:
            if t.id in namb_t:
                continue
            if t.id in edge_ends:
                node_changes.append(Change("ambiguous", "node", t.id, f"not removed: node {t.id} still has edges "
                                           "of the tech view; edit the tech view", None))
                continue
            if t.id in kept_edges:
                node_changes.append(Change("ambiguous", "node", t.id, f"not removed: node {t.id} still has edge "
                                           f"{kept_edges[t.id]}, which is kept", None))
                continue
            node_changes.append(Change("remove", "node", t.id, f"remove node {t.id}", None))
            continue
        name = _norm(f.label)
        group = group_ref(f.group)
        old_group = t.group if t.group in vgroups else ""
        renamed = name != _norm(t.name or t.id)
        moved = group is not None and group != old_group
        row = Node(t.id, t.kind, name if renamed else t.name, group if moved else t.group, t.audience, "", t.line)
        final_nodes[t.id] = row
        if renamed:
            node_changes.append(Change("rename", "node", t.id, f'rename node {t.id}: "{t.name or t.id}" '
                                       f'\u2192 "{name}"', row))
        if moved:
            node_changes.append(Change("move", "node", t.id, f"move node {t.id}: {old_group or '(no group)'} "
                                       f"\u2192 {group or '(no group)'}", row))
    for f in imported.nodes:
        if key(f) in npairs or key(f) in namb_f:
            continue
        label = _norm(f.label)
        group = group_ref(f.group)
        if group is None:
            node_late.append(Change("ambiguous", "node", label, f'ambiguous node "{label}": the group around it '
                                    "is not matched; nothing applied", None))
            continue
        new_id = _unique(_slug(label, "n-", "node"), used)
        nid[key(f)] = new_id
        shaped = _SHAPE_KINDS.get(d.type, {}).get(f.kind_hint)
        kind = shaped or _DEFAULT_KINDS.get(d.type, "process")
        row = Node(new_id, kind, label, group, new_audience, "", 0)
        final_nodes[new_id] = row
        node_adds.append(Change("add", "node", new_id, f'add node {new_id} "{label}" ({kind}'
                                + ("" if shaped else ", kind guessed") + ")" + (f" in {group}" if group else ""), row))

    # --- groups missing from the file: removed unless a row that stays still refers to them (up the chain)
    removed_nodes = {c.key for c in node_changes if c.action == "remove"}
    missing = [x for x in group_changes if isinstance(x, str)]
    held: dict[str, str] = {}  # group id -> the row that keeps it

    def holder(group_id: str) -> str | None:
        gone = set(missing) - set(held)
        for n in d.nodes:
            if n.id not in removed_nodes and (final_nodes[n.id] if n.id in final_nodes else n).group == group_id:
                return f"node {n.id}"
        for n in final_nodes.values():
            if n.id not in all_ids and n.group == group_id:
                return f"node {n.id}"
        for g in [*d.groups, *(c.row for c in group_adds)]:
            if g.id not in gone and g.id != group_id \
                    and (final_groups[g.id] if g.id in final_groups else g).parent == group_id:
                return f"group {g.id}"
        return None

    growing = True
    while growing:
        growing = False
        for group_id in missing:
            if group_id not in held and (who := holder(group_id)) is not None:
                held[group_id] = who
                final_groups[group_id] = vgroups[group_id]
                growing = True
    group_changes = [x if not isinstance(x, str) else
                     Change("ambiguous", "group", x, f"not removed: group {x} still holds {held[x]}, which is kept",
                            None) if x in held else Change("remove", "group", x, f"remove group {x}", None)
                     for x in group_changes]

    # --- edges
    file_node_keys = set(file_nodes)
    all_node_ids = {n.id for n in d.nodes}

    def end(ref: str) -> str | None:
        """Table id of an edge end in the file; None when it is not a node that stays."""
        if ref in nid:
            return nid[ref]
        if ref in file_node_keys or ref in file_groups or ref in all_node_ids or ref.startswith("cell:"):
            return None
        return ref  # an end the tables already name but which is no node (written as such, left as it is)

    group_of = {n.id: n.group for n in v.nodes}
    after = Diagram(d.type, list(final_nodes.values()), [], list(final_groups.values()), d.path)
    group_after = {n.id: (n.group if n.group in final_groups else "") for n in after.nodes}
    tkeys = edge_keys(v.edges)
    edge_changes: list[Change] = []
    edge_adds: list[Change] = []
    edge_late: list[Change] = []
    matched_e: dict[int, ImportedEdge] = {}
    new_edges: list[ImportedEdge] = []
    skipped_t: set[int] = set()
    if matching == "ids":
        index = {k: i for i, k in enumerate(tkeys)}
        for f in imported.edges:
            i = index.get(f.zid or "")
            if i is not None and i not in matched_e:
                matched_e[i] = f
            else:
                new_edges.append(f)
    else:
        skipped_t = {i for i, e in enumerate(v.edges) if e.src in namb_t or e.dst in namb_t}
        waiting: dict[tuple[str, str], list[int]] = {}
        for i, e in enumerate(v.edges):
            if i not in skipped_t:
                waiting.setdefault((e.src, e.dst), []).append(i)
        for f in imported.edges:
            if f.src in namb_f or f.dst in namb_f:
                continue  # an end is reported as ambiguous already
            pair = (end(f.src), end(f.dst))
            queue = waiting.get(pair)  # type: ignore[arg-type]
            if None not in pair and queue:
                matched_e[queue.pop(0)] = f
            else:
                new_edges.append(f)
    for i, e in enumerate(v.edges):
        if i in skipped_t:
            continue
        k = tkeys[i]
        f = matched_e.get(i)
        src, dst = (end(f.src), end(f.dst)) if f is not None else (None, None)
        if f is None or src is None or dst is None:
            edge_changes.append(Change("remove", "edge", k, f"remove edge {k}", None))
            continue
        old_text = _edge_label(v, e, audience, group_of)
        label, data, personal = e.label, e.data, e.personal
        if _norm(f.label) != _norm(old_text):
            crossing = boundary_path(v, group_of.get(e.src, "")) != boundary_path(v, group_of.get(e.dst, ""))
            p_label, p_data, p_personal = parse_edge_label(f.label, audience, crossing)
            label = p_label
            data = data if p_data is None else p_data
            personal = personal if p_personal is None else p_personal
        relabelled = (label, data, personal) != (e.label, e.data, e.personal)
        moved = (src, dst) != (e.src, e.dst)
        row = Edge(src, dst, label, data, personal, e.audience, "", e.line)
        if moved:
            edge_changes.append(Change("reconnect", "edge", k, f"reconnect edge {k} \u2192 {src}->{dst}", row))
        if relabelled:
            edge_changes.append(Change("relabel", "edge", k, f'relabel edge {k}: "{_norm(old_text)}" '
                                       f'\u2192 "{_norm(f.label)}"', row))
    for f in new_edges:
        if f.src in namb_f or f.dst in namb_f:
            continue
        src, dst = end(f.src), end(f.dst)
        text = _norm(f.label)
        if src is None or dst is None:
            names = [file_nodes[r].label if r in file_nodes else r for r in (f.src, f.dst)]
            edge_late.append(Change("ambiguous", "edge", f"{names[0]}->{names[1]}", f'ambiguous edge "{names[0]}" '
                                    f'-> "{names[1]}": an end is not a node that stays; nothing applied', None))
            continue
        crossing = boundary_path(after, group_after.get(src, "")) != boundary_path(after, group_after.get(dst, ""))
        label, data, personal = parse_edge_label(f.label, audience, crossing)
        row = Edge(src, dst, label, data or "", personal or "", new_audience, "", 0)
        edge_adds.append(Change("add", "edge", f"{src}->{dst}", f"add edge {src}->{dst}"
                                + (f' "{text}"' if text else ""), row))

    changes = (group_changes + group_adds + gamb + group_late + node_changes + node_adds + namb + node_late
               + edge_changes + edge_adds + edge_late)
    return Difference(audience, matching, tuple(changes), not changes)


def describe(diff: Difference) -> list[str]:
    """Plain English lines: a count (and the matching used), then one line per change."""
    if diff.layout_only:
        return ["layout only: no change to the tables"]
    held = sum(1 for c in diff.changes if c.action == "ambiguous")
    head = f"{len(diff.changes) - held} change(s) (matched by {diff.matching})"
    return [head + (f"; {held} not applied" if held else "")] + [c.detail for c in diff.changes]
