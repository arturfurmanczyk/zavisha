"""What an imported diagram file shows: nodes, groups and edges read from a `.drawio` or `.mmd`, with plain-text
labels, absolute boxes and the `zavisha_id` the writers put on every element; plus how an imported label is cleaned.

Shared by the readers (`diagram_read_drawio`, `diagram_read_mermaid`), the comparison (`diagram_diff`) and `render`.
Standard library only.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

_Box = tuple[float, float, float, float]  # x, y, width, height
HOST_MARKER = "zavisha-host"  # names the host file of a file the check script drew (see `diagram_host`)
_BREAKS = re.compile(r"<\s*/?\s*(?:br|div|p)\b[^>]*>", re.I)  # an HTML line break of a label (`<br>`, `<div>`)
Colours = tuple[tuple[str, str], ...]  # (style key, value), sorted by key

@dataclass(frozen=True)
class ImportedNode:
    zid: str | None
    label: str
    kind_hint: str  # round | cylinder | external | thick | double | dot | rect
    group: str | None  # key of the enclosing group
    box: _Box | None  # absolute
    cell: str = field(default="", compare=False)  # draw.io cell id (names the element when it has no `zid`)
    colours: Colours = field(default=(), compare=False)  # colour keys of its draw.io style (layout, never content)
    drawn_as: str = field(default="", compare=False)  # the kind the writer drew it as (`zavisha_kind`); "" = unknown
    # its draw.io shape without the colour (`diagram_read_drawio.shape_of`): round | cylinder | thick | double | rect,
    # "" when unclear or not read from draw.io
    shape: str = field(default="", compare=False)


@dataclass(frozen=True)
class ImportedGroup:
    zid: str | None
    label: str
    dashed: bool
    parent: str | None  # key of the enclosing group
    box: _Box | None  # absolute
    cell: str = field(default="", compare=False)
    colours: Colours = field(default=(), compare=False)
    drawn_as: str = field(default="", compare=False)


@dataclass(frozen=True)
class ImportedEdge:
    zid: str | None
    src: str  # node key
    dst: str
    label: str
    points: tuple[tuple[float, float], ...]  # explicit waypoints, absolute
    colours: Colours = field(default=(), compare=False)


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
    # a draw.io file with several pages: the names of the pages not read, and every page not read as
    # (its place among the file's pages, its `<diagram>` element as XML text), so `render` writes them back
    other_pages: tuple[str, ...] = ()
    kept_pages: tuple[tuple[int, str], ...] = ()



def edges_in_order(v: ImportedView) -> list[ImportedEdge]:
    """The view's edges from top to bottom: by the y of their first waypoint; an edge without waypoints (a Mermaid
    view has none) comes after those with one, and ties keep the order of the file."""
    def y(item: tuple[int, ImportedEdge]) -> tuple[float, int]:
        i, e = item
        return (e.points[0][1] if e.points else float("inf"), i)
    return [e for _, e in sorted(enumerate(v.edges), key=y)]


def same_content(a: ImportedView, b: ImportedView, ordered: bool = False, diagram_type: str = "") -> bool:
    """Do two views show the same thing? Node keys, labels and groups; group keys, labels and parents; edge keys,
    ends and labels. Positions, sizes, waypoints, shapes, fills, dashes and draw.io cell ids are layout, as in
    `diff_view`, and are ignored; labels are compared as import would write them (spaces normalised, comment
    markers removed, a `<br/>` a space). With `ordered` (sequence diagrams) the edges are also compared in their
    vertical order (`edges_in_order`): a message dragged above another is content, a message nudged within its place
    is not. With `diagram_type`, a draw.io box redrawn in a shape that names another kind than the one it was drawn
    as is content too (`diagram_read_drawio.shape_kind`, as in `diff_view`); a box without `zavisha_kind` is not
    compared so."""
    def text(label: str) -> str:  # a Mermaid `<br/>` and a draw.io line break are the same break
        return _clean(_BREAKS.sub(" ", label))

    def kind_of(n: ImportedNode) -> str:
        if not diagram_type or not n.drawn_as:
            return ""
        from .diagram_read_drawio import shape_kind
        return shape_kind(diagram_type, n.shape, n.drawn_as) or ""

    def content(v: ImportedView) -> tuple[list, list, list]:
        edges = [(e.zid or "", e.src, e.dst, text(e.label)) for e in (edges_in_order(v) if ordered else v.edges)]
        return (sorted((key(n), text(n.label), n.group or "", kind_of(n)) for n in v.nodes),
                sorted((key(g), text(g.label), g.parent or "") for g in v.groups),
                edges if ordered else sorted(edges))
    return content(a) == content(b)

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


def numbered_keys(ends: Iterable[tuple[str, str]]) -> list[str]:
    """`src->dst`, `src->dst#2`, ... for each `(src, dst)` in the given order: the `zavisha_id` the writers give each
    edge of a view (a parallel edge is told apart by its count)."""
    used: dict[str, int] = {}
    out: list[str] = []
    for src, dst in ends:
        base = f"{src}->{dst}"
        used[base] = used.get(base, 0) + 1
        out.append(base if used[base] == 1 else f"{base}#{used[base]}")
    return out
