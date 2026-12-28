"""Between imported views and table rows: ids slugged from labels, kinds from drawn shapes, edge labels split back
into their columns, and the `src->dst[#n]` keys the writers give edges.

`tables_from_view` turns a whole view into rows (promoting a sketch); the rest serves `diagram_diff`.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import replace

from .diagram_mermaid import view
from .diagram_model import INITIAL, PERSONAL_VALUES, Diagram, Edge, Group, Node
from .diagram_types import SCHEMAS, schema_for
from .diagram_view import ImportedEdge, ImportedView, _clean, _norm, key, numbered_keys

_FOLD = str.maketrans({"ł": "l", "Ł": "L", "ß": "ss", "æ": "ae", "Æ": "AE", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D"})
_PERSONAL_TAIL = re.compile(rf"^(.*?)\s*\(({'|'.join(PERSONAL_VALUES)})\)$", re.I)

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
    s = schema_for(diagram_type)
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
    return numbered_keys((e.src, e.dst) for e in edges)


def view_edge_rows(d: Diagram, audience: str) -> dict[str, Edge]:
    """View edge key (`src->dst[#n]`, as in a `Change`) -> the table `Edge` it stands for (with its `line`)."""
    edges = view(d, audience).edges
    return dict(zip(edge_keys(edges), edges))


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
