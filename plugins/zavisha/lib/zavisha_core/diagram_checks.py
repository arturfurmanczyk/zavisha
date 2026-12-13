"""Checks over the diagram table model (see `diagram_model`). Warnings are UNVERIFIED; output order is fixed."""
from __future__ import annotations

from .analysis_spec import _result
from .diagram_model import AUDIENCES, DIAGRAM_TYPES, GROUP_KINDS, PERSONAL_VALUES, Diagram
from .diagram_types import SCHEMAS
from .results import CheckResult, CheckStatus

_ID = SCHEMAS["data-flow"].id_pattern  # the grammar of `data-flow` and `context` ids
_IDS = ("diagram.empty", "diagram.id", "diagram.kind", "diagram.group-ref", "diagram.edge-endpoints",
        "diagram.orphan-node", "diagram.boundary-crossing", "diagram.source")


def boundary_path(d: Diagram, group_id: str) -> tuple[str, ...]:
    """Ids of the `boundary` groups enclosing `group_id` (itself included), outermost first; terminates on cycles."""
    by_id = {g.id: g for g in d.groups}
    chain: list[str] = []
    seen: set[str] = set()
    current = group_id
    while current and current in by_id and current not in seen:
        seen.add(current)
        if by_id[current].kind == "boundary":
            chain.append(current)
        current = by_id[current].parent
    return tuple(reversed(chain))


def validate_diagram(d: Diagram) -> list[CheckResult]:
    bad: dict[str, list[CheckResult]] = {cid: [] for cid in _IDS}

    def at(line: int) -> str:
        return f"{d.path}:{line}"

    def fail(cid: str, msg: str, line: int, status: CheckStatus = CheckStatus.FAILED) -> None:
        bad[cid].append(_result(cid, status, msg, at(line)))

    s = SCHEMAS.get(d.type, SCHEMAS["data-flow"])
    if not d.nodes:
        bad["diagram.empty"].append(_result("diagram.empty", CheckStatus.FAILED, f"diagram has no {s.node_table}",
                                            d.path))

    seen: set[str] = set()
    grammar = s.id_pattern.pattern.strip("^$")
    for item in [*d.nodes, *d.groups]:
        if not s.id_pattern.match(item.id):
            fail("diagram.id", f"id '{item.id}' must match {grammar}", item.line)
        elif item.id in seen:
            fail("diagram.id", f"duplicate id '{item.id}' (nodes and groups share one id space)", item.line)
        seen.add(item.id)

    allowed = DIAGRAM_TYPES.get(d.type, frozenset())
    for node in d.nodes:
        if node.kind not in allowed:
            fail("diagram.kind", f"node '{node.id}': kind '{node.kind}' not allowed in {d.type} "
                                 f"({', '.join(sorted(allowed))})", node.line)
        if node.audience not in AUDIENCES:
            fail("diagram.kind", f"node '{node.id}': audience '{node.audience}' not in {', '.join(AUDIENCES)}", node.line)
    for group in d.groups:
        if group.kind not in GROUP_KINDS:
            fail("diagram.kind", f"group '{group.id}': kind '{group.kind}' not in {', '.join(GROUP_KINDS)}", group.line)
    for edge in d.edges:
        if edge.audience not in AUDIENCES:
            fail("diagram.kind", f"edge {edge.src}->{edge.dst}: audience '{edge.audience}' not in "
                                 f"{', '.join(AUDIENCES)}", edge.line)
        if edge.personal and edge.personal not in PERSONAL_VALUES:
            fail("diagram.kind", f"edge {edge.src}->{edge.dst}: Personal '{edge.personal}' not in "
                                 f"{', '.join(PERSONAL_VALUES)}", edge.line)

    by_id = {g.id: g for g in d.groups}
    for node in d.nodes:
        if node.group and node.group not in by_id:
            fail("diagram.group-ref", f"node '{node.id}': group '{node.group}' does not exist", node.line)
    for group in d.groups:
        if group.parent and group.parent not in by_id:
            fail("diagram.group-ref", f"group '{group.id}': parent '{group.parent}' does not exist", group.line)
        visited = {group.id}
        current = group.parent
        while current and current in by_id:
            if current in visited:
                fail("diagram.group-ref", f"group '{group.id}': Parent chain forms a cycle", group.line)
                break
            visited.add(current)
            current = by_id[current].parent

    node_group = {n.id: n.group for n in d.nodes}
    used: set[str] = set()
    for edge in d.edges:
        used.update((edge.src, edge.dst))
        missing = [x for x in (edge.src, edge.dst) if x not in node_group]
        for x in missing:
            fail("diagram.edge-endpoints", f"edge {edge.src}->{edge.dst}: '{x}' is not a node", edge.line)
        if not missing and boundary_path(d, node_group[edge.src]) != boundary_path(d, node_group[edge.dst]) \
                and not (edge.data and edge.personal):
            fail("diagram.boundary-crossing", f"edge {edge.src}->{edge.dst} crosses a boundary: "
                                              "fill Data and Personal", edge.line)
    for node in d.nodes:
        if node.id not in used:
            fail("diagram.orphan-node", f"node '{node.id}' is in no edge", node.line, CheckStatus.UNVERIFIED)

    for kind, rows in (("node", d.nodes), ("group", d.groups), ("edge", d.edges)):
        for row in rows:
            if not row.source:
                label = row.id if kind != "edge" else f"{row.src}->{row.dst}"
                fail("diagram.source", f"{kind} '{label}': write a source or ASSUMPTION", row.line)

    results: list[CheckResult] = []
    for cid in _IDS:
        results += bad[cid] or [_result(cid, CheckStatus.PASSED, "ok", d.path)]
    return results
