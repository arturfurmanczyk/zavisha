"""Type schemas: each diagram type's tables and columns mapped onto the one Node/Edge/Group model."""
from pathlib import Path

import pytest

from zavisha_core import diagram_types
from zavisha_core.diagram_checks import _ID, validate_diagram
from zavisha_core.diagram_import import write_tables
from zavisha_core.diagram_model import DIAGRAM_TYPES, Diagram, Edge, Node, parse_diagram
from zavisha_core.diagram_types import SCHEMAS, TypeSchema, schema
from zavisha_core.results import CheckStatus


def test_existing_types_unchanged():
    assert DIAGRAM_TYPES["data-flow"] == frozenset({"actor", "process", "store", "external"})
    assert DIAGRAM_TYPES["context"] == frozenset({"person", "system", "external"})
    for name in ("data-flow", "context"):
        s = schema(name)
        assert isinstance(s, TypeSchema) and s.name == name and s.kinds == DIAGRAM_TYPES[name]
        assert (s.node_table, s.edge_table, s.group_table) == ("nodes", "edges", "groups")
        assert tuple(s.node_columns) == ("Id", "Kind", "Name", "Group", "Audience", "Source")
        assert tuple(s.edge_columns) == ("From", "To", "Label", "Data", "Personal", "Audience", "Source")
        assert s.node_columns["Id"] == "id" and s.edge_columns["From"] == "src" and s.edge_columns["To"] == "dst"
        assert s.fixed_kind is None and s.slug_sep == "-" and s.importable
        assert s.id_pattern.pattern == _ID.pattern
        assert s.read_mermaid is not None and s.edge_label is not None and s.parse_label is not None
    assert schema("data-flow").default_kind == "process" and schema("context").default_kind == "system"
    assert schema("data-flow").shape_kinds == {"round": "actor", "cylinder": "store", "external": "external"}
    assert schema("context").shape_kinds == {"round": "person", "external": "external"}
    assert set(SCHEMAS) == {"data-flow", "context", "c4-container", "state-machine", "domain-model", "sequence"}
    assert {k: v for k, v in DIAGRAM_TYPES.items()} == {k: s.kinds for k, s in SCHEMAS.items()}
    with pytest.raises(KeyError):
        schema("mind-map")


def test_new_type_schemas():
    c4 = schema("c4-container")
    assert c4.kinds == frozenset({"person", "container", "database", "external"}) and c4.group_table == "groups"
    assert c4.node_columns["Technology"] == "tech" and c4.edge_columns["Technology"] == "tech"
    sm = schema("state-machine")
    assert (sm.node_table, sm.edge_table, sm.group_table) == ("states", "transitions", None)
    assert sm.kinds == frozenset({"initial", "state", "final"}) and sm.default_kind == "state"
    assert tuple(sm.edge_columns) == ("From", "To", "Event", "Guard", "Audience", "Source")
    dm = schema("domain-model")
    assert (dm.node_table, dm.edge_table, dm.fixed_kind) == ("concepts", "relations", "concept")
    assert "Kind" not in dm.node_columns and dm.node_columns["Term"] == "term"
    assert dm.edge_columns["Verb"] == "label" and dm.edge_columns["Multiplicity"] == "data"
    sq = schema("sequence")
    assert (sq.node_table, sq.edge_table, sq.group_table) == ("participants", "messages", None)
    assert sq.edge_columns["#"] == "order" and not sq.importable
    for name in ("state-machine", "domain-model"):
        assert schema(name).slug_sep == "_" and not schema(name).id_pattern.match("a-b")
    assert sq.read_mermaid is None  # render-only: written, never imported
    assert sq.to_mermaid(Diagram("sequence", [], [], [], Path("d.md")), "tech").splitlines()[1] == "sequenceDiagram"


def test_write_tables_uses_type_columns():
    text = ("---\ntitle: t\n---\n\n<!-- section: states -->\n| Id | Kind | Name | Audience | Source |\n"
            "|---|---|---|---|---|\n| <id> | state | <name> |  | ASSUMPTION |\n\n"
            "<!-- section: transitions -->\n| From | To | Event | Guard | Audience | Source |\n"
            "|---|---|---|---|---|---|\n| <from> | <to> | <event> |  |  | ASSUMPTION |\n")
    nodes = [Node("New", "initial", "New order", "", "", "ASSUMPTION", 0),
             Node("Paid", "final", "Paid", "", "", "ASSUMPTION", 0)]
    edges = [Edge("New", "Paid", "pay", "amount > 0", "", "", "ASSUMPTION", 0)]
    out = write_tables(text, nodes, edges, [], diagram_type="state-machine")
    assert "| New | initial | New order |  | ASSUMPTION |\n" in out
    assert "| New | Paid | pay | amount > 0 |  | ASSUMPTION |\n" in out
    assert "<id>" not in out and "<from>" not in out


def test_id_grammar_per_type():
    def ids(dtype: str, node_id: str) -> list[CheckStatus]:
        d = Diagram(dtype, [Node(node_id, "concept" if dtype == "domain-model" else "process", "x", "", "all",
                                 "ASSUMPTION", 1)], [], [], Path("d.md"))
        return [r.status for r in validate_diagram(d) if r.check_id == "diagram.id"]

    assert ids("domain-model", "order-line") == [CheckStatus.FAILED]
    assert ids("data-flow", "order-line") == [CheckStatus.PASSED]
    assert ids("domain-model", "order_line") == [CheckStatus.PASSED]
    assert ids("data-flow", "order_line") == [CheckStatus.PASSED]


@pytest.mark.parametrize("first", ["diagram_types", "diagram_model", "diagram_mermaid", "diagram_import"])
def test_no_import_cycle(first):
    import os
    import subprocess
    import sys
    core = str(Path(diagram_types.__file__).resolve().parents[1])
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([core, os.environ.get("PYTHONPATH", "")])}
    code = (f"import zavisha_core.{first}; from zavisha_core.diagram_types import schema; "
            "schema('data-flow').to_mermaid; print('ok')")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
    assert out.stdout.strip() == "ok", out.stderr


def test_slug_uses_type_separator():
    from zavisha_core.diagram_import import ImportedEdge, ImportedNode, ImportedView, tables_from_view
    v = ImportedView([ImportedNode(None, "Order line", "rect", None, None, cell="a"),
                      ImportedNode(None, "1st order", "rect", None, None, cell="b"),
                      ImportedNode("bad-id", "Order line", "rect", None, None)],
                     [], [ImportedEdge(None, "cell:a", "cell:b", "has", ())])
    nodes, edges, _ = tables_from_view(v, "domain-model", "ASSUMPTION")
    assert [(n.id, n.kind) for n in nodes] == [("order_line", "concept"), ("n_1st_order", "concept"),
                                               ("order_line_2", "concept")]
    assert (edges[0].src, edges[0].dst) == ("order_line", "n_1st_order")
    nodes, _, _ = tables_from_view(v, "data-flow", "ASSUMPTION")
    assert [n.id for n in nodes] == ["order-line", "n-1st-order", "bad-id"]
