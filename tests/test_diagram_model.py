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
