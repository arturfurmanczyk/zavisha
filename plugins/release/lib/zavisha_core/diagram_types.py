"""One `TypeSchema` per diagram type: the type's own tables and columns mapped onto the shared `Node`/`Edge`/`Group`
model, its kinds, id grammar and shapes, and the writer and reader functions of the type.

This module imports no other diagram module at load time (they import it): the functions of `data-flow` and
`context` are thin wrappers that import `diagram_mermaid` / `diagram_rows` / `diagram_read_mermaid` when they
are called. `sequence` is render-only: it has a writer but no Mermaid reader (`read_mermaid` None) and is not
importable.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Callable, Mapping

# Columns of the `groups` table (types with groups); table column -> model field.
GROUP_COLUMNS: dict[str, str] = {"Id": "id", "Name": "name", "Kind": "kind", "Parent": "parent", "Source": "source"}
_HYPHEN_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
_UNDERSCORE_ID = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


@dataclass(frozen=True)
class TypeSchema:
    name: str
    kinds: frozenset[str]
    default_kind: str
    node_table: str
    edge_table: str
    group_table: str | None
    node_columns: dict[str, str]  # table column -> Node field, in the order a missing column is reported
    edge_columns: dict[str, str]  # table column -> Edge field
    fixed_kind: str | None  # the kind of every node when the node table has no Kind column
    id_pattern: re.Pattern
    slug_sep: str  # separator of slugged ids ("-" or "_"), also before the counter that makes one unique
    importable: bool
    drawio_styles: Mapping[str, str]  # kind -> draw.io node style (read-only; a kind not listed: rounded box)
    # shape hint (`round`, `cylinder`, `external`, `thick`, `double`, `rect`; see `diagram_read_drawio._kind_hint`)
    # -> kind. Read back on import, and read the other way by the flowchart writer: a kind listed here is written in its
    # hint's Mermaid shape (`(["…"])`, `[("…")]`, `[["…"]]`), any other kind as `["…"]`
    shape_kinds: Mapping[str, str]
    # (d, e, audience, group_of) -> the edge's label text in a view
    edge_label: Callable[..., str] | None
    # (text, audience, crossing, old Edge) -> {model field: value}; None = the part is absent (column kept)
    parse_label: Callable[..., dict[str, str | None]] | None
    to_mermaid: Callable[..., str]  # (d, audience) -> Mermaid text
    read_mermaid: Callable[[str], Any] | None  # text -> ImportedView; None: the type has no Mermaid reader
    # (node, audience) -> the lines of a box's text, plain (each writer escapes and joins them); None: the name alone
    node_lines: Callable[..., list[str]] | None = None
    # (text, audience) -> (name, {model field: value}) of a box's text read back (lines joined by a space); None:
    # the whole text is the name
    parse_node_label: Callable[..., tuple[str, dict[str, str]]] | None = None
    # the vertical order of the edges is content (sequence): its draw.io file is written by `to_sequence_drawio`,
    # keeps no hand layout, and is compared with the tables in message order
    ordered_edges: bool = False

    def table_of(self, element: str) -> str | None:
        """Table name of an element word (`node`, `edge`, `group`); None when the type has no such table."""
        return {"node": self.node_table, "edge": self.edge_table, "group": self.group_table}[element]

    def columns_of(self, element: str) -> dict[str, str]:
        """Column map (table column -> model field) of an element word."""
        return {"node": self.node_columns, "edge": self.edge_columns, "group": GROUP_COLUMNS}[element]


def _flow_edge_label(d, e, audience, group_of):
    from .diagram_mermaid import flow_edge_label
    return flow_edge_label(d, e, audience, group_of)


def _flow_parse_label(text, audience, crossing, old):
    from .diagram_rows import parse_edge_label
    label, data, personal = parse_edge_label(text, audience, crossing, old.label)
    return {"label": label, "data": data, "personal": personal}


def _flow_to_mermaid(d, audience):
    from .diagram_mermaid import flow_to_mermaid
    return flow_to_mermaid(d, audience)


def _flow_read_mermaid(text):
    from .diagram_read_mermaid import read_mermaid
    return read_mermaid(text)


_TECH_TAIL = re.compile(r"^(.*?)\s*\[([^\[\]]*)\]$")
_BREAK = re.compile(r"<\s*br\s*/?\s*>", re.I)


def _c4_edge_label(d, e, audience, group_of):
    """tech: `label · data (personal) [technology]`; business: as `context` (no technology)."""
    text = _flow_edge_label(d, e, audience, group_of)
    if audience == "business" or not e.tech:
        return text
    return f"{text} [{e.tech}]" if text else f"[{e.tech}]"


def _c4_parse_label(text, audience, crossing, old):
    """The `[technology]` tail is the edge's Technology (tech view only); absent, the column is kept."""
    tech = None
    if audience != "business":
        m = _TECH_TAIL.match(re.sub(r"\s+", " ", text).strip())
        if m:
            text, tech = m.group(1), m.group(2).strip()
    return {**_flow_parse_label(text, audience, crossing, old), "tech": tech}


def _c4_node_lines(node, audience):
    """A container's technology is a second line `[Technology]`, in the tech view only."""
    name = node.name or node.id
    return [name, f"[{node.tech}]"] if audience != "business" and node.tech else [name]


def _c4_parse_node_label(text, audience):
    """`Name [Technology]` (tech view) -> (name, {"tech": ...}); a box without the tail keeps its technology."""
    text = re.sub(r"\s+", " ", _BREAK.sub(" ", text)).strip()
    if audience != "business":
        m = _TECH_TAIL.match(text)
        if m and m.group(1):
            return m.group(1), {"tech": m.group(2).strip()}
    return text, {}


_GUARD_TAIL = re.compile(r"^(.*?)\s*\[(.*)\]$")


def _state_edge_label(d, e, audience, group_of):
    """`event [guard]` in both views (`event` without a guard, `[guard]` without an event)."""
    if not e.data:
        return e.label
    return f"{e.label} [{e.data}]" if e.label else f"[{e.data}]"


def _state_parse_label(text, audience, crossing, old):
    """`event [guard]` -> Event and Guard; without a `[guard]` tail the whole text is the event and Guard is kept."""
    text = re.sub(r"\s+", " ", text).strip()
    m = _GUARD_TAIL.match(text)
    if m:
        return {"label": m.group(1), "data": m.group(2).strip()}
    return {"label": text, "data": None}


def _state_to_mermaid(d, audience):
    from .diagram_mermaid import to_state_mermaid
    return to_state_mermaid(d, audience)


def _state_read_mermaid(text):
    from .diagram_read_mermaid import read_state_mermaid
    return read_state_mermaid(text)


_SIDES = re.compile(r"^([^:]*):([^:]*)$")
_MULTIPLICITY_TAIL = re.compile(r"^(.*?)\s*\(([^()]*:[^()]*)\)$")


def multiplicity_sides(value: str) -> tuple[str, str] | None:
    """(from side, to side) of a multiplicity `<from> : <to>` (spaces around the sides dropped); None when the value
    is not of that form (no `:`, or more than one)."""
    m = _SIDES.match(value.strip())
    return (m.group(1).strip(), m.group(2).strip()) if m else None


def multiplicity_text(value: str) -> str:
    """A multiplicity as the labels show it: `1 : 0..*` (one space each side of `:`); other values as written."""
    sides = multiplicity_sides(value)
    return f"{sides[0]} : {sides[1]}".strip() if sides else value.strip()


def _class_edge_label(d, e, audience, group_of):
    """tech: `verb (1 : 0..*)`; business: `verb` (the multiplicity is hidden)."""
    if audience == "business" or not e.data.strip():
        return e.label
    tail = f"({multiplicity_text(e.data)})"
    return f"{e.label} {tail}" if e.label else tail


def _class_parse_label(text, audience, crossing, old):
    """tech: `verb (1 : 0..*)` -> Verb and Multiplicity; without a `(<from> : <to>)` tail the whole text is the verb
    and Multiplicity is kept. business: the whole text is the verb and Multiplicity is kept (that view never shows
    it, so a `(a : b)` tail typed there belongs to the verb)."""
    text = re.sub(r"\s+", " ", text).strip()
    m = _MULTIPLICITY_TAIL.match(text) if audience != "business" else None
    if m:
        return {"label": m.group(1), "data": multiplicity_text(m.group(2))}
    return {"label": text, "data": None}


def _class_to_mermaid(d, audience):
    from .diagram_mermaid import to_class_mermaid
    return to_class_mermaid(d, audience)


def _class_read_mermaid(text):
    from .diagram_read_mermaid import read_class_mermaid
    return read_class_mermaid(text)


def _sequence_edge_label(d, e, audience, group_of):
    """tech: `message (data)`; business: `message` (the data is hidden)."""
    if audience == "business" or not e.data:
        return e.label
    return f"{e.label} ({e.data})" if e.label else f"({e.data})"


def _sequence_to_mermaid(d, audience):
    from .diagram_mermaid import to_sequence_mermaid
    return to_sequence_mermaid(d, audience)


_NODES = {"Id": "id", "Kind": "kind", "Name": "name", "Group": "group", "Audience": "audience", "Source": "source"}
_EDGES = {"From": "src", "To": "dst", "Label": "label", "Data": "data", "Personal": "personal",
          "Audience": "audience", "Source": "source"}
# The four role colours of the owner's example, (fill, stroke), the same in draw.io styles and Mermaid `classDef`s
# (owner, 2026-12-14). A colour set by hand in draw.io still wins (see `diagram_drawio._kept`).
ROLE_COLOURS: Mapping[str, tuple[str, str]] = MappingProxyType({
    "gate": ("#fff2cc", "#d6b656"), "human": ("#dae8fc", "#6c8ebf"), "external": ("#f5f5f5", "#666666"),
    "result": ("#d5e8d4", "#82b366")})
# role of a node kind (the same word means the same role in every type) and of a group kind
KIND_ROLES: Mapping[str, str] = MappingProxyType({"actor": "human", "person": "human", "external": "external",
                                                  "final": "result"})
GROUP_ROLES: Mapping[str, str] = MappingProxyType({"group": "gate"})


def drawio_role(role: str) -> str:
    """draw.io colour keys of a role (`fillColor=…;strokeColor=…;`)."""
    fill, stroke = ROLE_COLOURS[role]
    return f"fillColor={fill};strokeColor={stroke};"


def mermaid_role(role: str) -> str:
    """Mermaid style of a role, for a `classDef` or a `style` line (`fill:…,stroke:…`)."""
    fill, stroke = ROLE_COLOURS[role]
    return f"fill:{fill},stroke:{stroke}"


_ROUND = "rounded=1;arcSize=50;whiteSpace=wrap;"
_HUMAN = _ROUND + drawio_role("human")
_EXTERNAL = "rounded=0;whiteSpace=wrap;dashed=0;" + drawio_role("external")
_FLOW = {"edge_label": _flow_edge_label, "parse_label": _flow_parse_label, "to_mermaid": _flow_to_mermaid,
         "read_mermaid": _flow_read_mermaid}
_CYLINDER = "shape=cylinder3;whiteSpace=wrap;boundedLbl=1;"
_INITIAL = "rounded=1;whiteSpace=wrap;strokeWidth=3;"
_FINAL = "rounded=1;whiteSpace=wrap;double=1;" + drawio_role("result")
_CONCEPT = "rounded=0;whiteSpace=wrap;"
_LIFELINE = "shape=umlLifeline;perimeter=lifelinePerimeter;whiteSpace=wrap;size=40;outlineConnect=0;"
_ACTOR_LIFELINE = ("shape=umlLifeline;participant=umlActor;perimeter=lifelinePerimeter;whiteSpace=wrap;size=40;"
                   "verticalAlign=top;spacingTop=36;outlineConnect=0;" + drawio_role("human"))


def _ro(mapping: dict[str, str] | None = None) -> Mapping[str, str]:
    """A read-only mapping of its own (one per schema, so nothing is shared or changed between types)."""
    return MappingProxyType(dict(mapping or {}))


SCHEMAS: dict[str, TypeSchema] = {s.name: s for s in (
    TypeSchema("data-flow", frozenset({"actor", "process", "store", "external"}), "process",
               "nodes", "edges", "groups", dict(_NODES), dict(_EDGES), None, _HYPHEN_ID, "-", True,
               _ro({"actor": _HUMAN, "store": _CYLINDER, "external": _EXTERNAL}),
               _ro({"round": "actor", "cylinder": "store", "external": "external"}), **_FLOW),
    TypeSchema("context", frozenset({"person", "system", "external"}), "system",
               "nodes", "edges", "groups", dict(_NODES), dict(_EDGES), None, _HYPHEN_ID, "-", True,
               _ro({"person": _HUMAN, "external": _EXTERNAL}),
               _ro({"round": "person", "external": "external"}), **_FLOW),
    TypeSchema("c4-container", frozenset({"person", "container", "database", "external"}), "container",
               "nodes", "edges", "groups",
               {"Id": "id", "Kind": "kind", "Name": "name", "Group": "group", "Technology": "tech",
                "Audience": "audience", "Source": "source"},
               {"From": "src", "To": "dst", "Label": "label", "Data": "data", "Personal": "personal",
                "Technology": "tech", "Audience": "audience", "Source": "source"},
               None, _HYPHEN_ID, "-", True,
               _ro({"person": _HUMAN, "database": _CYLINDER, "external": _EXTERNAL}),
               _ro({"round": "person", "cylinder": "database", "external": "external"}),
               _c4_edge_label, _c4_parse_label, _flow_to_mermaid, _flow_read_mermaid,
               _c4_node_lines, _c4_parse_node_label),
    TypeSchema("state-machine", frozenset({"initial", "state", "final"}), "state",
               "states", "transitions", None,
               {"Id": "id", "Kind": "kind", "Name": "name", "Audience": "audience", "Source": "source"},
               {"From": "src", "To": "dst", "Event": "label", "Guard": "data", "Audience": "audience",
                "Source": "source"},
               None, _UNDERSCORE_ID, "_", True, _ro({"initial": _INITIAL, "final": _FINAL}),
               _ro({"thick": "initial", "double": "final"}),
               _state_edge_label, _state_parse_label, _state_to_mermaid, _state_read_mermaid),
    TypeSchema("domain-model", frozenset({"concept"}), "concept",
               "concepts", "relations", None,
               {"Id": "id", "Term": "term", "Name": "name", "Audience": "audience", "Source": "source"},
               {"From": "src", "To": "dst", "Verb": "label", "Multiplicity": "data", "Audience": "audience",
                "Source": "source"},
               "concept", _UNDERSCORE_ID, "_", True, _ro({"concept": _CONCEPT}), _ro({"rect": "concept"}),
               _class_edge_label, _class_parse_label, _class_to_mermaid, _class_read_mermaid),
    TypeSchema("sequence", frozenset({"actor", "system"}), "system",
               "participants", "messages", None,
               {"Id": "id", "Kind": "kind", "Name": "name", "Audience": "audience", "Source": "source"},
               {"#": "order", "From": "src", "To": "dst", "Message": "label", "Data": "data", "Audience": "audience",
                "Source": "source"},
               None, _HYPHEN_ID, "-", False, _ro({"actor": _ACTOR_LIFELINE, "system": _LIFELINE}), _ro(),
               _sequence_edge_label, None, _sequence_to_mermaid, None, ordered_edges=True),
)}


DEFAULT_TYPE = "data-flow"


def schema_for(diagram_type: str, default: str = DEFAULT_TYPE) -> TypeSchema:
    """The schema of `diagram_type`; an unknown or empty type is read with the schema of `default` (`data-flow`
    unless the caller names another), so a file with a broken `diagram_type` can still be read and reported."""
    return SCHEMAS.get(diagram_type, SCHEMAS[default])


def schema(diagram_type: str) -> TypeSchema:
    """The schema of a diagram type; KeyError when the type is unknown."""
    return SCHEMAS[diagram_type]
