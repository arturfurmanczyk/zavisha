from pathlib import Path

from zavisha_core.diagram_checks import boundary_path, validate_diagram
from zavisha_core.diagram_model import Diagram, Edge, Group, Node
from zavisha_core.results import CheckStatus

P = Path("d.md")


def n(id, kind="process", group="", source="ASSUMPTION", audience="all", line=1):
    return Node(id, kind, id, group, audience, source, line)


def e(src, dst, data="x", personal="none", source="ASSUMPTION", line=2):
    return Edge(src, dst, "", data, personal, "all", source, line)


def g(id, kind="group", parent="", source="ASSUMPTION", line=3):
    return Group(id, id, kind, parent, source, line)


def diagram(nodes, edges=(), groups=(), type="data-flow"):
    return Diagram(type, list(nodes), list(edges), list(groups), P)


def statuses(d, check_id):
    return [r.status for r in validate_diagram(d) if r.check_id == check_id]


def test_empty_fails():
    assert statuses(diagram([]), "diagram.empty") == [CheckStatus.FAILED]


def test_id_invalid_and_duplicate_fail():
    assert CheckStatus.FAILED in statuses(diagram([n("1bad")]), "diagram.id")
    assert CheckStatus.FAILED in statuses(diagram([n("A"), n("A")]), "diagram.id")
    assert CheckStatus.FAILED in statuses(diagram([n("A")], groups=[g("A")]), "diagram.id")
    assert statuses(diagram([n("A-1_x")]), "diagram.id") == [CheckStatus.PASSED]


def test_kind_fails():
    assert CheckStatus.FAILED in statuses(diagram([n("A", "person")]), "diagram.kind")
    assert CheckStatus.FAILED in statuses(diagram([n("A")], groups=[g("G", "zone")]), "diagram.kind")
    assert CheckStatus.FAILED in statuses(diagram([n("A", audience="vip")]), "diagram.kind")
    assert CheckStatus.FAILED in statuses(diagram([n("A"), n("B")], [e("A", "B", personal="maybe")]), "diagram.kind")
    assert statuses(diagram([n("A"), n("B")], [e("A", "B", personal="")]), "diagram.kind") == [CheckStatus.PASSED]


def test_group_ref_fails():
    assert CheckStatus.FAILED in statuses(diagram([n("A", group="nope")]), "diagram.group-ref")
    assert CheckStatus.FAILED in statuses(diagram([n("A")], groups=[g("G", parent="nope")]), "diagram.group-ref")


def test_edge_endpoints_fail():
    assert CheckStatus.FAILED in statuses(diagram([n("A")], [e("A", "Z")]), "diagram.edge-endpoints")


def test_orphan_node_unverified():
    assert statuses(diagram([n("A"), n("B"), n("C")], [e("A", "B")]), "diagram.orphan-node") == [CheckStatus.UNVERIFIED]
    assert statuses(diagram([n("A"), n("B")], [e("A", "B")]), "diagram.orphan-node") == [CheckStatus.PASSED]


def test_boundary_crossing_fails_without_data_or_personal():
    groups = [g("B1", "boundary")]
    nodes = [n("A", group="B1"), n("B")]
    assert CheckStatus.FAILED in statuses(diagram(nodes, [e("A", "B", data="")], groups), "diagram.boundary-crossing")
    assert CheckStatus.FAILED in statuses(diagram(nodes, [e("A", "B", personal="")], groups), "diagram.boundary-crossing")
    assert statuses(diagram(nodes, [e("A", "B")], groups), "diagram.boundary-crossing") == [CheckStatus.PASSED]


def test_source_empty_fails():
    assert CheckStatus.FAILED in statuses(diagram([n("A", source="")]), "diagram.source")
    results = validate_diagram(diagram([n("A"), n("B")], [e("A", "B", source="")]))
    assert any(r.check_id == "diagram.source" and r.status is CheckStatus.FAILED and r.location == "d.md:2" for r in results)


def test_valid_data_flow_all_passed():
    groups = [g("B1", "boundary"), g("G1", "group", "B1")]
    nodes = [n("N1", group="G1"), n("LLM", "external")]
    edges = [e("N1", "LLM", data="pseudonymised text", personal="pseudonymised")]
    results = validate_diagram(diagram(nodes, edges, groups))
    assert [r for r in results if r.status is CheckStatus.FAILED] == []
    assert len({r.check_id for r in results}) == 8


def test_parent_cycle_terminates():
    groups = [g("G1", parent="G2"), g("G2", parent="G1")]
    assert CheckStatus.FAILED in statuses(diagram([n("A", group="G1")], groups=groups), "diagram.group-ref")
    assert boundary_path(diagram([n("A")], groups=groups), "G1") == ()


def test_boundary_path_outermost_first():
    groups = [g("B1", "boundary"), g("B2", "boundary", "B1"), g("G1", "group", "B2")]
    d = diagram([n("A")], groups=groups)
    assert boundary_path(d, "G1") == ("B1", "B2")
    assert boundary_path(d, "") == ()
    assert boundary_path(d, "missing") == ()


def _sm(nodes, edges):
    return diagram(nodes, edges, type="state-machine")


def _t(src, dst, event="go"):
    return Edge(src, dst, event, "", "", "all", "ASSUMPTION", 2)


def test_implicit_initial_counts_as_one_initial():
    """Transitions from INITIAL (a host lifecycle's `-` rows) are one initial source, however many there are."""
    from zavisha_core.diagram_model import INITIAL
    states = [n("a", "state"), n("b", "state"), n("c", "final")]
    d = _sm(states, [_t(INITIAL, "a"), _t(INITIAL, "b"), _t("a", "c"), _t("b", "c")])
    res = {r.check_id: r.status for r in validate_diagram(d)}
    assert res["diagram.state-initial"] is CheckStatus.PASSED
    assert res["diagram.state-reachable"] is CheckStatus.PASSED
    assert res["diagram.edge-endpoints"] is CheckStatus.PASSED  # `[*]` is no node and needs none
    # the implicit initial and a state of kind initial: two initials
    mixed = _sm([n("s", "initial"), *states], [_t(INITIAL, "a"), _t("s", "b"), _t("a", "c"), _t("b", "c")])
    assert statuses(mixed, "diagram.state-initial") == [CheckStatus.FAILED]
    # outside a state machine `[*]` is an unknown endpoint as before
    flow = diagram([n("a")], [e(INITIAL, "a")])
    assert CheckStatus.FAILED in statuses(flow, "diagram.edge-endpoints")


def test_standalone_initial_rule_unchanged():
    two = _sm([n("a", "initial"), n("b", "initial"), n("c", "final")], [_t("a", "c"), _t("b", "c")])
    assert statuses(two, "diagram.state-initial") == [CheckStatus.FAILED]
