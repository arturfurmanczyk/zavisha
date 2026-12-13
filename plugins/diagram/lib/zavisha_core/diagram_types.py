"""One `TypeSchema` per diagram type: the type's own tables and columns mapped onto the shared `Node`/`Edge`/`Group`
model, its kinds, id grammar and shapes, and the writer and reader functions of the type.

This module imports no other diagram module at load time (they import it): the functions of `data-flow` and
`context` are thin wrappers that import `diagram_mermaid` / `diagram_import` when they are called. Types whose
writers and readers come later have `to_mermaid` raising NotImplementedError and `None` for the rest.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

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
    drawio_styles: dict[str, str]  # kind -> draw.io style
    shape_kinds: dict[str, str]  # shape hint read from a drawn file -> kind
    # (d, e, audience, group_of) -> the edge's label text in a view
    edge_label: Callable[..., str] | None
    # (text, audience, crossing, old Edge) -> {model field: value}; None = the part is absent (column kept)
    parse_label: Callable[..., dict[str, str | None]] | None
    to_mermaid: Callable[..., str]  # (d, audience) -> Mermaid text
    read_mermaid: Callable[[str], Any] | None  # text -> ImportedView; None: the type has no Mermaid reader

    def table_of(self, element: str) -> str | None:
        """Table name of an element word (`node`, `edge`, `group`); None when the type has no such table."""
        return {"node": self.node_table, "edge": self.edge_table, "group": self.group_table}[element]

    def columns_of(self, element: str) -> dict[str, str]:
        """Column map (table column -> model field) of an element word."""
        return {"node": self.node_columns, "edge": self.edge_columns, "group": GROUP_COLUMNS}[element]


def _flow_edge_label(d, e, audience, group_of):
    from .diagram_mermaid import _edge_label
    return _edge_label(d, e, audience, group_of)


def _flow_parse_label(text, audience, crossing, old):
    from .diagram_import import parse_edge_label
    label, data, personal = parse_edge_label(text, audience, crossing, old.label)
    return {"label": label, "data": data, "personal": personal}


def _flow_to_mermaid(d, audience):
    from .diagram_mermaid import to_mermaid
    return to_mermaid(d, audience)


def _flow_read_mermaid(text):
    from .diagram_import import read_mermaid
    return read_mermaid(text)


def _not_yet(d, audience):
    raise NotImplementedError(f"Mermaid output for {d.type} diagrams is not written yet")


_NODES = {"Id": "id", "Kind": "kind", "Name": "name", "Group": "group", "Audience": "audience", "Source": "source"}
_EDGES = {"From": "src", "To": "dst", "Label": "label", "Data": "data", "Personal": "personal",
          "Audience": "audience", "Source": "source"}
_ROUND = "rounded=1;arcSize=50;whiteSpace=wrap;"
_EXTERNAL = "rounded=0;whiteSpace=wrap;dashed=0;fillColor=#f5f5f5;"
_FLOW = {"edge_label": _flow_edge_label, "parse_label": _flow_parse_label, "to_mermaid": _flow_to_mermaid,
         "read_mermaid": _flow_read_mermaid}
_LATER = {"edge_label": None, "parse_label": None, "to_mermaid": _not_yet, "read_mermaid": None,
          "drawio_styles": {}, "shape_kinds": {}}

SCHEMAS: dict[str, TypeSchema] = {s.name: s for s in (
    TypeSchema("data-flow", frozenset({"actor", "process", "store", "external"}), "process",
               "nodes", "edges", "groups", dict(_NODES), dict(_EDGES), None, _HYPHEN_ID, "-", True,
               {"actor": _ROUND, "store": "shape=cylinder3;whiteSpace=wrap;boundedLbl=1;", "external": _EXTERNAL},
               {"round": "actor", "cylinder": "store", "external": "external"}, **_FLOW),
    TypeSchema("context", frozenset({"person", "system", "external"}), "system",
               "nodes", "edges", "groups", dict(_NODES), dict(_EDGES), None, _HYPHEN_ID, "-", True,
               {"person": _ROUND, "external": _EXTERNAL},
               {"round": "person", "external": "external"}, **_FLOW),
    TypeSchema("c4-container", frozenset({"person", "container", "database", "external"}), "container",
               "nodes", "edges", "groups",
               {"Id": "id", "Kind": "kind", "Name": "name", "Group": "group", "Technology": "tech",
                "Audience": "audience", "Source": "source"},
               {"From": "src", "To": "dst", "Label": "label", "Data": "data", "Personal": "personal",
                "Technology": "tech", "Audience": "audience", "Source": "source"},
               None, _HYPHEN_ID, "-", True, **_LATER),
    TypeSchema("state-machine", frozenset({"initial", "state", "final"}), "state",
               "states", "transitions", None,
               {"Id": "id", "Kind": "kind", "Name": "name", "Audience": "audience", "Source": "source"},
               {"From": "src", "To": "dst", "Event": "label", "Guard": "data", "Audience": "audience",
                "Source": "source"},
               None, _UNDERSCORE_ID, "_", True, **_LATER),
    TypeSchema("domain-model", frozenset({"concept"}), "concept",
               "concepts", "relations", None,
               {"Id": "id", "Term": "term", "Name": "name", "Audience": "audience", "Source": "source"},
               {"From": "src", "To": "dst", "Verb": "label", "Multiplicity": "data", "Audience": "audience",
                "Source": "source"},
               "concept", _UNDERSCORE_ID, "_", True, **_LATER),
    TypeSchema("sequence", frozenset({"actor", "system"}), "system",
               "participants", "messages", None,
               {"Id": "id", "Kind": "kind", "Name": "name", "Audience": "audience", "Source": "source"},
               {"#": "order", "From": "src", "To": "dst", "Message": "label", "Data": "data", "Audience": "audience",
                "Source": "source"},
               None, _HYPHEN_ID, "-", False, **_LATER),
)}


def schema(diagram_type: str) -> TypeSchema:
    """The schema of a diagram type; KeyError when the type is unknown."""
    return SCHEMAS[diagram_type]
