"""Checks over the diagram table model (see `diagram_model`). Warnings are UNVERIFIED; output order is fixed."""
from __future__ import annotations

from .analysis_spec import _result
from .diagram_model import AUDIENCES, DIAGRAM_TYPES, GROUP_KINDS, INITIAL, PERSONAL_VALUES, Diagram
from .diagram_types import SCHEMAS, multiplicity_sides
from .results import CheckResult, CheckStatus
from .states import names_state

_ID = SCHEMAS["data-flow"].id_pattern  # the grammar of `data-flow` and `context` ids
_IDS = ("diagram.empty", "diagram.id", "diagram.kind", "diagram.group-ref", "diagram.edge-endpoints",
        "diagram.orphan-node", "diagram.boundary-crossing", "diagram.source")
_STATE_IDS = ("diagram.state-initial", "diagram.state-reachable", "diagram.state-exit")  # state-machine only
_SEQUENCE_IDS = ("diagram.message-order",)  # sequence only
_DOMAIN_IDS = ("diagram.multiplicity",)  # domain-model only
_BUSINESS = " in the business view"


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


def validate_diagram(d: Diagram, open_questions: list[str] = ()) -> list[CheckResult]:
    """Table checks of a diagram. `open_questions`: lower-case texts of the diagram's open `open-questions` rows
    (`states.question_texts`); a state-machine dead end one of them names is a warning, not a failure."""
    bad: dict[str, list[CheckResult]] = {cid: [] for cid in (*_IDS, *_STATE_IDS, *_SEQUENCE_IDS, *_DOMAIN_IDS)}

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
        missing = [x for x in (edge.src, edge.dst) if x not in node_group
                   and not (x == edge.src == INITIAL and d.type == "state-machine")]
        for x in missing:
            fail("diagram.edge-endpoints", f"edge {edge.src}->{edge.dst}: '{x}' is not a node", edge.line)
        if not missing and edge.src in node_group \
                and boundary_path(d, node_group[edge.src]) != boundary_path(d, node_group[edge.dst]) \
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

    ids = _IDS
    if d.type == "state-machine":
        ids += _STATE_IDS
        questions = list(open_questions)
        full = _state_problems(d.nodes, d.edges, questions)
        business_nodes = [n for n in d.nodes if n.audience != "tech"]
        kept = {n.id for n in business_nodes}
        business = _state_problems(business_nodes, [e for e in d.edges if e.audience != "tech"
                                                    and e.src in kept | {INITIAL} and e.dst in kept], questions)
        for cid in _STATE_IDS:
            found = {problem for problem, _, _, _ in full[cid]}
            for _, msg, line, status in full[cid]:
                fail(cid, msg, line, status)
            for problem, msg, line, status in business[cid]:
                if problem not in found:  # shown only because the business view drops `tech` rows
                    fail(cid, msg + _BUSINESS, line, status)
    if d.type == "sequence":
        ids += _SEQUENCE_IDS
        for i, edge in enumerate(d.edges, 1):  # `#` is the order: 1, 2, 3 ... in table order
            if edge.order != str(i):
                fail("diagram.message-order", f"message {edge.src}->{edge.dst}: # is '{edge.order}', expected {i}; "
                                              "number the messages 1, 2, 3 ... in table order, without gaps or "
                                              "repeats", edge.line)

    if d.type == "domain-model":
        ids += _DOMAIN_IDS
        for edge in d.edges:  # empty, or `<from> : <to>` with both sides filled (the tech view splits it at `:`)
            sides = multiplicity_sides(edge.data)
            if edge.data.strip() and not (sides and all(sides)):
                fail("diagram.multiplicity", f"relation {edge.src}->{edge.dst}: Multiplicity '{edge.data}' is not "
                                             "'<from> : <to>' (one ':' with a value on each side, e.g. '1 : 0..*'); "
                                             "write both sides or leave it empty", edge.line)

    results: list[CheckResult] = []
    for cid in ids:
        results += bad[cid] or [_result(cid, CheckStatus.PASSED, "ok", d.path)]
    return results


def _state_problems(nodes: list, edges: list,
                    questions: list[str]) -> dict[str, list[tuple[tuple, str, int, CheckStatus]]]:
    """Problems of one view of a state machine per check id, as (problem key, message, line, status): exactly one
    initial state; every state reachable from it (a walk from the initial states over the view's transitions); every
    state that is not final has a way out to another state (a self-loop alone is a dead end), a final state no
    transition out at all (a self-loop included). A dead end that an open question names (by id or name, as
    `domain.state-exit` does) is UNVERIFIED, everything else FAILED. Transitions to or from an unknown state are
    left out. Transitions from `INITIAL` (the implicit initial pseudo-state) count as one initial source: the walk
    starts at their targets, and a diagram with them and a state of kind initial has two initials."""
    failed = CheckStatus.FAILED
    out: dict[str, list[tuple[tuple, str, int, CheckStatus]]] = {cid: [] for cid in _STATE_IDS}
    by_id = {n.id: n for n in nodes}
    transitions = [e for e in edges if e.src in by_id and e.dst in by_id]
    implicit = [e for e in edges if e.src == INITIAL and e.dst in by_id]
    initial = [n for n in nodes if n.kind == "initial"]
    if implicit and initial:
        out["diagram.state-initial"].append((("many",), f"{len(initial) + 1} initials ([*] and "
                                                         f"{', '.join(n.id for n in initial)}); keep exactly one",
                                             initial[0].line, failed))
    elif not initial and not implicit:
        out["diagram.state-initial"].append((("none",), "no state of kind initial; mark the one state the "
                                                         "lifecycle starts in", nodes[0].line if nodes else 0, failed))
    elif len(initial) > 1:
        out["diagram.state-initial"].append((("many",), f"{len(initial)} states of kind initial "
                                                         f"({', '.join(n.id for n in initial)}); keep exactly one",
                                             initial[1].line, failed))
    if initial or implicit:
        reached = {n.id for n in initial} | {e.dst for e in implicit}
        queue = list(dict.fromkeys([n.id for n in initial] + [e.dst for e in implicit]))
        while queue:
            current = queue.pop(0)
            for e in transitions:
                if e.src == current and e.dst not in reached:
                    reached.add(e.dst)
                    queue.append(e.dst)
        for n in nodes:
            if n.id not in reached:
                out["diagram.state-reachable"].append(((n.id,), f"state '{n.id}' cannot be reached from the initial "
                                                               "state", n.line, failed))
    exits: dict[str, list[str]] = {}  # every transition out, a self-loop too (a final state has none at all)
    for e in transitions:
        exits.setdefault(e.src, []).append(e.dst)
    for n in nodes:
        if n.kind == "final" and n.id in exits:
            out["diagram.state-exit"].append(((n.id, "final"), f"final state '{n.id}' has a transition out "
                                                               f"(to {', '.join(exits[n.id])})", n.line, failed))
        elif n.kind != "final" and all(dst == n.id for dst in exits.get(n.id, [])):
            # no transition, or only back to itself: the lifecycle can never leave the state
            if names_state(n.id, questions) or names_state(n.name, questions):
                msg, status = (f"state '{n.id}' has no transition to another state yet, an open question names it; "
                               "a human confirms what happens next"), CheckStatus.UNVERIFIED
            else:
                msg, status = (f"state '{n.id}' has no transition to another state; add one from a source, make it "
                               "final only when a source says so, or keep it and name it in an open question"), failed
            out["diagram.state-exit"].append(((n.id, "dead end"), msg, n.line, status))
    return out
