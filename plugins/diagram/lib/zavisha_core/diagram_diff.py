"""The difference between an edited diagram file and the tables: `diff_view` compares an imported view with the
`audience` view of the tables and lists the changes (pure; nothing is written); `describe` puts them in words.

Matching is by `zavisha_id` when the file has any, else by unique labels. Positions, sizes, colours and waypoints are
layout and never a change; so is a shape, unless a box of a `.drawio` was redrawn in a shape that names another kind
of the type (`diagram_read_drawio.shape_kind`): that is a `kind` change (`change kind node X: process → store`).
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from .diagram_checks import boundary_path
from .diagram_mermaid import _edge_label, node_lines, view
from .diagram_model import Diagram, Edge, Group, Node
from .diagram_read_drawio import _BREAKS, shape_kind
from .diagram_rows import _slug, _unique, edge_keys, kind_for_shape
from .diagram_types import DEFAULT_TYPE, multiplicity_sides, schema_for
from .diagram_view import EMPTIED, ImportedEdge, ImportedGroup, ImportedNode, ImportedView, _clean, _emptied, \
    _marked, _norm, key

ACTIONS = ("add", "remove", "rename", "move", "kind", "relabel", "reconnect", "ambiguous")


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
    # (element, key, row) of every row of the view as `diff_view` read it: `apply_difference` refuses the difference
    # when a row it is about reads otherwise by then (a changed cell, not only a moved line). Empty: not checked.
    seen: tuple[tuple[str, str, Node | Edge | Group], ...] = ()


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
        sep = schema_for(st.d.type).slug_sep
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
        # the shape is compared with the one the box was drawn with, so a file not rendered again after a kind was
        # changed in the table never takes that change back; a box of an older file is compared with the table
        drawn = f.drawn_as if f.drawn_as in schema_for(st.d.type).kinds else t.kind
        shaped = shape_kind(st.d.type, f.shape, drawn)
        kind = shaped if shaped and shaped != t.kind else t.kind
        row = replace(t, name=name if name != _norm(t.name or t.id) else t.name, group=group if moved else t.group,
                      kind=kind, source="", **extra)
        st.final_nodes[t.id] = row
        if renamed:
            old_text = " ".join(node_lines(v, t, st.audience))
            new_text = " ".join(node_lines(v, replace(t, name=name, **extra), st.audience)) if extra else name
            st.node_changes.append(Change("rename", "node", t.id, f'rename node {t.id}: "{old_text}" '
                                          f'\u2192 "{new_text}"' + _marked(f.label), row))
        if moved:
            st.node_changes.append(Change("move", "node", t.id, f"move node {t.id}: {old_group or '(no group)'} "
                                          f"\u2192 {group or '(no group)'}", row))
        if kind != t.kind:
            st.node_changes.append(Change("kind", "node", t.id, f"change kind node {t.id}: {t.kind} \u2192 {kind}",
                                          row))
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
        sep = schema_for(st.d.type).slug_sep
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


def _end_name(st: _DiffState, ref: str) -> str:
    """How a message names an edge end of the file: a node's or a group's label (also of a group a type without
    groups left out), else the key itself."""
    item = st.file_nodes.get(ref) or st.file_groups.get(ref)
    return (_clean(item.label) or ref) if item is not None else ref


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
        # parallel edges (same ends) are matched by label first, then by order, as with Mermaid ids above: deleting
        # or reordering one of them must not shift the rows of the others
        rest = []
        for f in imported.edges:
            if f.src in st.namb_f or f.dst in st.namb_f:
                continue  # an end is reported as ambiguous already
            pair = (_end(st, f.src), _end(st, f.dst))
            queue = waiting.get(pair)  # type: ignore[arg-type]
            if None in pair or not queue:
                new_edges.append(f)
                continue
            same = [i for i in queue if _norm(_edge_label(v, v.edges[i], st.audience, group_of)) == _clean(f.label)]
            if same:
                queue.remove(same[0])
                matched_e[same[0]] = f
            else:
                rest.append((f, queue))
        for f, queue in rest:
            if queue:
                matched_e[queue.pop(0)] = f
            else:
                new_edges.append(f)
        new_edges.sort(key=imported.edges.index)  # new edges keep the order of the file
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
            if _one_sided(st.d.type, parsed):
                st.edge_changes.append(Change("ambiguous", "edge", k, f"relabel edge {k}: {ONE_SIDED}", None))
                continue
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
            names = [_end_name(st, r) for r in (f.src, f.dst)]
            st.edge_late.append(Change("ambiguous", "edge", f"{names[0]}->{names[1]}", f'ambiguous edge "{names[0]}" '
                                       f'-> "{names[1]}": an end is not a node that stays; nothing applied', None))
            continue
        crossing = boundary_path(after, group_after.get(src, "")) != boundary_path(after, group_after.get(dst, ""))
        parsed = _parse_label(st.d.type, text, audience, crossing, _NO_EDGE)
        if _one_sided(st.d.type, parsed):
            st.edge_late.append(Change("ambiguous", "edge", f"{src}->{dst}",
                                       f"new edge {src}->{dst}: {ONE_SIDED}", None))
            continue
        row = replace(Edge(src, dst, "", "", "", st.new_audience, "", 0),
                      **{k2: val or "" for k2, val in parsed.items()})
        st.edge_adds.append(Change("add", "edge", f"{src}->{dst}", f"add edge {src}->{dst}"
                                   + (f' "{text}"' if text else "") + _marked(f.label), row))


_NO_EDGE = Edge("", "", "", "", "", "", "", 0)  # the "old" edge of a new one: every column empty


ONE_SIDED = ("the multiplicity in the label misses a side; write both sides, e.g. '(1 : 0..*)', or leave the "
             "brackets out; nothing applied")


def _one_sided(diagram_type: str, parsed: dict[str, str | None]) -> bool:
    """True when a domain-model label brings a multiplicity without a value on each side of `:` (`(1 : )`): taken
    in, it would stop `render` at `diagram.multiplicity`, so the edit is refused instead."""
    data = parsed.get("data")
    if diagram_type != "domain-model" or not data:
        return False
    sides = multiplicity_sides(data)
    return not (sides and all(sides))


def _parse_label(diagram_type: str, text: str, audience: str, crossing: bool, old: Edge) -> dict[str, str | None]:
    """{edge field: value} of an edge label in the type's format (its `parse_label`; `data-flow`'s when it has
    none); None = that part is absent, so the column is kept."""
    parse = schema_for(diagram_type).parse_label or schema_for(DEFAULT_TYPE).parse_label
    return parse(text, audience, crossing, old)  # type: ignore[misc]


def _split_node_labels(v: Diagram, audience: str,
                       imported: ImportedView) -> tuple[ImportedView, dict[str, dict[str, str]]]:
    """The view with each box's text cut down to its name, and the other fields the text held (c4: `Name
    [Technology]` in the tech view), by file node key; unchanged for a type without `parse_node_label`.

    A box whose whole text is what the writer gives a table row is that row unchanged: its label becomes the row's
    name and nothing is split, so a name that itself ends in `[...]` reads back as written. With ids that row is
    the one of the box's id, and a box without one is new, so its text is split (a copy of `Shop app [Python]`
    keeps its technology); without ids it is any row of the view."""
    parse = schema_for(v.type).parse_node_label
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
        if imported.has_ids:
            same = by_id[n.zid][1] if n.zid in by_id and by_id[n.zid][0] == whole else None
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
    the group were not there, and one `ambiguous` change per group name (outermost first; groups of the same name
    share their line). Unchanged otherwise. An edge that ends at a dropped group still names it, so it is reported
    as not ending at a node."""
    if schema_for(diagram_type).group_table is not None or not imported.groups:
        return imported, []
    by_key = {key(g): g for g in imported.groups}
    names = dict.fromkeys(_clean(g.label) or key(g) for g in sorted(imported.groups, key=lambda g: _depth(g, by_key)))
    changes = [Change("ambiguous", "group", name, groups_left_out(diagram_type, name), None) for name in names]
    nodes = [replace(n, group=None) for n in imported.nodes]
    return replace(imported, nodes=nodes, groups=[]), changes


def diff_view(d: Diagram, audience: str, imported: ImportedView) -> Difference:
    """Changes that make the `audience` view of the tables show what `imported` shows (pure; nothing is written).

    Matching is by `zavisha_id` when the file has any, else by unique labels (Ruling 7). Only rows of the view are
    compared (Ruling 3); positions, sizes, colours, waypoints and shapes of existing elements are layout, except a
    `.drawio` shape that names another kind (a `kind` change)."""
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
    seen = ([("node", n.id, n) for n in v.nodes] + [("group", g.id, g) for g in v.groups]
            + [("edge", k, e) for k, e in zip(edge_keys(v.edges), v.edges)])
    return Difference(audience, st.matching, tuple(changes), not changes, tuple(seen))


def describe(diff: Difference) -> list[str]:
    """Plain English lines: a count (and the matching used), then one line per change."""
    if diff.layout_only:
        return ["layout only: no change to the tables"]
    held = sum(1 for c in diff.changes if c.action == "ambiguous")
    head = f"{len(diff.changes) - held} change(s) (matched by {diff.matching})"
    return [head + (f"; {held} not applied" if held else "")] + [c.detail for c in diff.changes]
