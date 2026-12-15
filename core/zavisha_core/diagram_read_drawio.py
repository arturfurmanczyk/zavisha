"""Reader of draw.io files: an mxfile (plain or compressed) into an `ImportedView`.

Labels become plain text, boxes absolute, group membership is found from container cells or, for a hand-drawn dashed
box, from what sits inside it. Standard library only; reading is deterministic.
"""
from __future__ import annotations

import base64
import html
import math
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass

from .diagram_view import _BREAKS, HOST_MARKER, ImportedEdge, ImportedGroup, ImportedNode, ImportedView, _Box


class _Grid:
    """Items in the squares of an even grid over the page, so a look-up by position sees only the items near it
    instead of every item (a file with thousands of dashed boxes would otherwise compare every box with every other).
    It only narrows the candidates: the caller still tests each one, so the answer is the same as a full scan."""
    _MAX_SQUARES = 4096  # an item (or a query) over more squares than this is kept aside (or scans everything)

    def __init__(self, size: float) -> None:
        self.size = size if math.isfinite(size) and size > 0 else 100.0
        self.squares: dict[tuple[int, int], list[str]] = {}
        self.aside: list[str] = []  # always among the candidates
        self.every: list[str] = []

    def _span(self, box: _Box) -> tuple[range, range] | None:
        x, y, w, h = box
        try:
            xs = sorted((math.floor(x / self.size), math.floor((x + w) / self.size)))
            ys = sorted((math.floor(y / self.size), math.floor((y + h) / self.size)))
        except (OverflowError, ValueError):  # inf or nan
            return None
        if (xs[1] - xs[0] + 1) * (ys[1] - ys[0] + 1) > self._MAX_SQUARES:
            return None
        return range(xs[0], xs[1] + 1), range(ys[0], ys[1] + 1)

    def add(self, key: str, box: _Box) -> None:
        """File `key` under every square `box` touches (a point is a box of no size)."""
        self.every.append(key)
        span = self._span(box)
        if span is None:
            self.aside.append(key)
            return
        for i in span[0]:
            for j in span[1]:
                self.squares.setdefault((i, j), []).append(key)

    def near(self, box: _Box) -> list[str]:
        """Keys that may touch `box`: those filed under the squares it touches, and those kept aside."""
        span = self._span(box)
        if span is None:
            return self.every
        found = [k for i in span[0] for j in span[1] for k in self.squares.get((i, j), ())]
        return found + self.aside if self.aside else found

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
    drawn_as: str = ""  # `zavisha_kind`: the kind the writer drew the cell as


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


def _model(text: str) -> tuple[ET.Element, str, tuple[str, ...], tuple[tuple[int, str], ...]]:
    """-> (model, format, names of the other pages, the other pages as (place, XML text)). The diagram's page is the
    first page whose cells carry a `zavisha_id`; with none, the first page. A page that cannot be read counts as one
    without ids (it is still kept); when the first page is the one read, its error is raised."""
    _no_doctype(text)
    try:
        top = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"not a draw.io file (not valid XML: {exc})") from exc
    if top.tag != "mxfile":
        raise ValueError("not a draw.io file (no mxfile element)")
    pages = top.findall("diagram")
    if not pages:
        raise ValueError("not a draw.io file (no diagram in it)")
    chosen: tuple[int, ET.Element, str] | None = None
    if len(pages) > 1:
        for i, page in enumerate(pages):
            try:
                model, fmt = _page_model(page)
            except ValueError:
                continue
            if any(el.get("zavisha_id") for el in model.iter()):
                chosen = (i, model, fmt)
                break
    if chosen is None:
        chosen = (0, *_page_model(pages[0]))
    at, model, fmt = chosen
    names, kept = [], []
    for i, page in enumerate(pages):
        if i == at:
            continue
        names.append(page.get("name") or f"page {i + 1}")
        page.tail = None
        kept.append((i, ET.tostring(page, encoding="unicode")))
    return model, fmt, tuple(names), tuple(kept)


def _page_model(diagram: ET.Element) -> tuple[ET.Element, str]:
    """The `mxGraphModel` of one `<diagram>` page (plain or compressed) and its format."""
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
                         cell.get("target", ""), box, points, style.get("html") == "1",
                         el.get("zavisha_kind", "") if el is not cell else ""))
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


_SHAPE_MARKS = (("arcSize", "50", "round"), ("shape", "cylinder3", "cylinder"), ("strokeWidth", "3", "thick"),
                ("double", "1", "double"))
_RECTANGLES = ("", "rect", "rectangle")


def shape_of(style: str | dict[str, str]) -> str:
    """The shape of a box that can name a kind, read without its colour: `round`, `cylinder`, `thick`, `double` or
    `rect` (a plain or rounded rectangle); "" when it is unclear (two marks at once, or another draw.io shape such as
    an ellipse), so that it names no kind."""
    st = _style(style) if isinstance(style, str) else style
    marks = [name for k, value, name in _SHAPE_MARKS if st.get(k) == value]
    # a style name such as `ellipse;` (read as a key without a value), or a `shape=` other than a rectangle
    other = any(v == "" and k not in COLOUR_KEYS for k, v in st.items()) \
        or st.get("shape", "") not in (*_RECTANGLES, "cylinder3")
    if other or len(marks) > 1:
        return ""
    return marks[0] if marks else "rect"


def _drawn_shapes(diagram_type: str) -> dict[str, str]:
    """kind -> the shape the writer draws it with (a kind without a style of its own: a rounded rectangle)."""
    from .diagram_types import SCHEMAS
    s = SCHEMAS[diagram_type]
    return {kind: shape_of(s.drawio_styles.get(kind, "")) for kind in s.kinds}


def shape_kind(diagram_type: str, shape: str, drawn_kind: str) -> str | None:
    """The kind a box's shape names, when it was drawn as `drawn_kind` and its shape is now `shape`; None when the
    shape is the one the writer drew for that kind, is unclear, or names no other kind of the type (a colour is never
    a shape, so an `external` box is told by its rectangle). Types with one kind (`domain-model`) and the
    render-only `sequence` never change a kind this way."""
    from .diagram_types import SCHEMAS
    s = SCHEMAS.get(diagram_type)
    if s is None or not shape or s.fixed_kind or s.ordered_edges or drawn_kind not in s.kinds:
        return None
    if shape == _drawn_shapes(diagram_type)[drawn_kind]:
        return None
    kind = s.default_kind if shape == "rect" else s.shape_kinds.get(shape)
    return kind if kind and kind != drawn_kind and kind in s.kinds else None


COLOUR_KEYS = ("fillColor", "strokeColor", "fontColor", "gradientColor", "gradientDirection", "opacity", "fillOpacity",
               "strokeOpacity", "textOpacity", "labelBackgroundColor", "labelBorderColor", "swimlaneFillColor")


def colours_of(style: dict[str, str]) -> tuple[tuple[str, str], ...]:
    """The colour keys of a parsed style, sorted by key: what `render` keeps of a hand-coloured element."""
    return tuple(sorted((k, style[k]) for k in COLOUR_KEYS if k in style))


def read_drawio(text: str) -> ImportedView:
    """Read an mxfile (plain or compressed) into a view; ValueError with a plain message when it is not one.
    In a file with several pages only the diagram's page is read (see `_model`); the others are named in
    `other_pages` and carried in `kept_pages`."""
    model, fmt, other_pages, kept_pages = _model(text)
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

    sides = sorted(max(b[2], b[3]) for b in absolute.values() if b is not None and max(b[2], b[3]) > 0)
    square = sides[len(sides) // 2] if sides else 100.0  # median box side: a box touches only a few squares
    centres = {cid: centre(b) for cid, b in absolute.items() if b is not None}
    centre_grid = _Grid(square)
    for cid, point in centres.items():
        centre_grid.add(cid, (point[0], point[1], 0.0, 0.0))

    def is_group(c: _Cell) -> bool:
        if c.style.get("container") == "1" or "swimlane" in c.style:
            return True
        if c.id.startswith("g-") and c.zid:  # the writer's own group cell
            return True
        box = absolute[c.id]
        if box is None or c.style.get("dashed") != "1" or c.style.get("fillColor") != "none":
            return False
        return any(oid != c.id and inside(box, centres[oid]) for oid in centre_grid.near(box))

    group_ids = {c.id for c in vertices if is_group(c)}
    keys = {c.id: (c.zid or f"cell:{c.id}") for c in vertices}
    group_grid = _Grid(square)
    for gid in group_ids:
        if absolute[gid] is not None:
            group_grid.add(gid, absolute[gid])  # type: ignore[arg-type]

    def enclosing(c: _Cell) -> str | None:
        """Key of the group a vertex sits in: its parent cell when that is a group, else the smallest box around it."""
        if c.parent in group_ids and c.parent != c.id:
            return keys[c.parent]
        box = absolute[c.id]
        if box is None:
            return None
        mid, own_area = centre(box), box[2] * box[3]
        best: tuple[float, str] | None = None
        for gid in group_grid.near((mid[0], mid[1], 0.0, 0.0)):  # ties go to the smaller area, then the smaller id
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
                                                               enclosing(c), absolute[c.id], c.id, colours_of(c.style),
                                                               c.drawn_as)
            view.groups.append(item)
        else:
            item = ImportedNode(c.zid, label, _kind_hint(c.style), enclosing(c), absolute[c.id], c.id,
                                colours_of(c.style), c.drawn_as, shape_of(c.style))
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
                                       tuple((x + ox, y + oy) for x, y in c.points), colours_of(c.style)))
    view.has_ids = has_ids
    view.other_pages, view.kept_pages = other_pages, kept_pages
    return view

