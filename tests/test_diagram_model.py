from pathlib import Path

from zavisha_core.diagram_model import Diagram, Edge, Group, Node, parse_diagram
from zavisha_core.results import CheckStatus

NODES = """<!-- section: nodes -->
| Id | Kind | Name | Group | Audience | Source |
|---|---|---|---|---|---|
| A1 | actor | **Customer** | G1 |  | ASSUMPTION |
| P1 | process | `Place order` | G1 | tech | ASSUMPTION |
| D1 | store | Orders DB |  | all | ASSUMPTION |
"""
EDGES = """<!-- section: edges -->
| From | To | Label | Data | Personal | Audience | Source |
|---|---|---|---|---|---|---|
| A1 | P1 | order | order form | personal |  | ASSUMPTION |
| P1 | D1 | save | order | none | tech | ASSUMPTION |
"""
GROUPS = """<!-- section: groups -->
| Id | Name | Kind | Parent | Source |
|---|---|---|---|---|
| G1 | Shop | boundary |  | ASSUMPTION |
"""


def write(tmp_path: Path, *parts: str) -> Path:
    path = tmp_path / "diagram.md"
    path.write_text("---\ntitle: t\n---\n\n" + "\n".join(parts), encoding="utf-8")
    return path


def test_parses_three_tables(tmp_path):
    diagram, results = parse_diagram(write(tmp_path, NODES, EDGES, GROUPS), "data-flow")
    assert isinstance(diagram, Diagram) and diagram.type == "data-flow"
    assert [r for r in results if r.status is CheckStatus.FAILED] == []
    assert [(n.id, n.kind, n.name, n.group, n.audience) for n in diagram.nodes] == [
        ("A1", "actor", "Customer", "G1", "all"),
        ("P1", "process", "Place order", "G1", "tech"),
        ("D1", "store", "Orders DB", "", "all")]
    assert isinstance(diagram.nodes[0], Node) and diagram.nodes[0].line > 0
    assert diagram.nodes[0].source == "ASSUMPTION"
    assert [(e.src, e.dst, e.label, e.data, e.personal, e.audience) for e in diagram.edges] == [
        ("A1", "P1", "order", "order form", "personal", "all"),
        ("P1", "D1", "save", "order", "none", "tech")]
    assert isinstance(diagram.edges[0], Edge) and diagram.edges[1].line > diagram.edges[0].line
    assert diagram.groups == [Group("G1", "Shop", "boundary", "", "ASSUMPTION", diagram.groups[0].line)]
    assert diagram.groups[0].line > 0


def test_placeholder_rows_skipped(tmp_path):
    nodes = NODES + "| <id> | <kind> | <name> |  |  |  |\n"
    diagram, _ = parse_diagram(write(tmp_path, nodes, EDGES, GROUPS), "data-flow")
    assert [n.id for n in diagram.nodes] == ["A1", "P1", "D1"]


def test_missing_column_is_failed(tmp_path):
    edges = EDGES.replace(" Personal |", "").replace("| personal ", "").replace("| none ", "")
    _, results = parse_diagram(write(tmp_path, NODES, edges, GROUPS), "data-flow")
    failed = [r for r in results if r.status is CheckStatus.FAILED]
    assert len(failed) == 1 and failed[0].check_id == "diagram.table"
    assert "Personal" in failed[0].message


def test_missing_section_is_failed(tmp_path):
    _, results = parse_diagram(write(tmp_path, EDGES, GROUPS), "data-flow")
    failed = [r for r in results if r.status is CheckStatus.FAILED]
    assert len(failed) == 1 and failed[0].check_id == "diagram.table"
    assert "nodes" in failed[0].message


STATES = """<!-- section: states -->
| Id | Kind | Name | Audience | Source |
|---|---|---|---|---|
| New | initial | New order |  | ASSUMPTION |
| Paid | final | Paid | tech | ASSUMPTION |
"""
TRANSITIONS = """<!-- section: transitions -->
| From | To | Event | Guard | Audience | Source |
|---|---|---|---|---|---|
| New | Paid | pay | amount > 0 |  | ASSUMPTION |
"""
CONCEPTS = """<!-- section: concepts -->
| Id | Term | Name | Audience | Source |
|---|---|---|---|---|
| Order | TERM-001 | Order |  | ASSUMPTION |
"""
RELATIONS = """<!-- section: relations -->
| From | To | Verb | Multiplicity | Audience | Source |
|---|---|---|---|---|---|
| Order | Order | follows | 1 : 0..* |  | ASSUMPTION |
"""
PARTICIPANTS = """<!-- section: participants -->
| Id | Kind | Name | Audience | Source |
|---|---|---|---|---|
| clerk | actor | Clerk |  | ASSUMPTION |
| shop | system | Shop |  | ASSUMPTION |
"""
MESSAGES = """<!-- section: messages -->
| # | From | To | Message | Data | Audience | Source |
|---|---|---|---|---|---|---|
| 1 | clerk | shop | place order | order form |  | ASSUMPTION |
"""


def test_parse_through_schema(tmp_path):
    d, results = parse_diagram(write(tmp_path, STATES, TRANSITIONS), "state-machine")
    assert results == []
    assert d.nodes[0] == Node("New", "initial", "New order", "", "all", "ASSUMPTION", d.nodes[0].line)
    assert d.nodes[1].audience == "tech" and d.nodes[1].kind == "final"
    assert (d.edges[0].label, d.edges[0].data, d.edges[0].personal) == ("pay", "amount > 0", "")
    assert d.groups == []
    d, results = parse_diagram(write(tmp_path, CONCEPTS, RELATIONS), "domain-model")
    assert results == []
    assert (d.nodes[0].kind, d.nodes[0].term, d.nodes[0].name) == ("concept", "TERM-001", "Order")
    assert (d.edges[0].label, d.edges[0].data) == ("follows", "1 : 0..*")
    d, results = parse_diagram(write(tmp_path, PARTICIPANTS, MESSAGES), "sequence")
    assert results == []
    assert [n.kind for n in d.nodes] == ["actor", "system"]
    assert (d.edges[0].order, d.edges[0].label, d.edges[0].data) == ("1", "place order", "order form")


def test_parse_c4_technology(tmp_path):
    nodes = NODES.replace("| Group |", "| Group | Technology |").replace("|---|---|---|---|---|---|",
                                                                         "|---|---|---|---|---|---|---|")
    nodes = nodes.replace("| A1 | actor | **Customer** | G1 |", "| A1 | person | **Customer** | G1 |  |")
    nodes = nodes.replace("| P1 | process | `Place order` | G1 |", "| P1 | container | `Place order` | G1 | Java |")
    nodes = nodes.replace("| D1 | store | Orders DB |  |", "| D1 | database | Orders DB |  | Postgres |")
    edges = EDGES.replace("| Personal |", "| Personal | Technology |").replace(
        "|---|---|---|---|---|---|---|", "|---|---|---|---|---|---|---|---|")
    edges = edges.replace("| personal |", "| personal | HTTPS |").replace("| none |", "| none | JDBC |")
    d, results = parse_diagram(write(tmp_path, nodes, edges, GROUPS), "c4-container")
    assert results == []
    assert [(n.kind, n.tech) for n in d.nodes] == [("person", ""), ("container", "Java"), ("database", "Postgres")]
    assert [e.tech for e in d.edges] == ["HTTPS", "JDBC"] and len(d.groups) == 1


def test_missing_type_table_named(tmp_path):
    _, results = parse_diagram(write(tmp_path, STATES), "state-machine")
    failed = [r for r in results if r.status is CheckStatus.FAILED]
    assert len(failed) == 1 and failed[0].check_id == "diagram.table"
    assert failed[0].message == "section 'transitions' has no table rows"
    _, results = parse_diagram(write(tmp_path, CONCEPTS, RELATIONS.replace(" Verb |", " Label |")), "domain-model")
    assert [r.message for r in results if r.status is CheckStatus.FAILED] == [
        "table in 'relations' lacks column(s): Verb"]
