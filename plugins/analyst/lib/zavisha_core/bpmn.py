"""Process flow table -> validated BPMN 2.0 XML (with diagram layout) and Mermaid.

The `flow` section of a process-model artifact is a table `| Step | Type | Name | Lane | Next | Source |`.
`Next` is a comma-separated list of step ids; an exit of an XOR gateway carries its condition in
parentheses: `S4 (approved), S2 (rework)`. Cycles (rework loops) are allowed. Output is deterministic:
fixed attribute order, 2-space indentation, LF line endings, UTF-8. Only the standard library is used.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from .analysis_spec import _result
from .artifact import Artifact, parse_artifact
from .chain import _atomic_write
from .diagram_mermaid import any_mid, role_classes
from .knowledge_checks import is_placeholder, table_rows
from .results import CheckResult, CheckStatus

STEP_TYPES = ("start", "task", "user-task", "gateway-xor", "gateway-and", "end")
STEP_W, STEP_H = 180, 120
LANE_LABEL_W = 30
_BPMN = "http://www.omg.org/spec/BPMN/20100524/MODEL"
_DI = "http://www.omg.org/spec/BPMN/20100524/DI"
_DC = "http://www.omg.org/spec/DD/20100524/DC"
_BDI = "http://www.omg.org/spec/DD/20100524/DI"
_XSI = "http://www.w3.org/2001/XMLSchema-instance"
for _prefix, _uri in (("bpmn", _BPMN), ("bpmndi", _DI), ("dc", _DC), ("di", _BDI), ("xsi", _XSI)):
    ET.register_namespace(_prefix, _uri)

_ELEMENT = {"start": "startEvent", "task": "task", "user-task": "userTask",
            "gateway-xor": "exclusiveGateway", "gateway-and": "parallelGateway", "end": "endEvent"}
_SIZE = {"startEvent": (36, 36), "endEvent": (36, 36), "task": (100, 80), "userTask": (100, 80),
         "exclusiveGateway": (50, 50), "parallelGateway": (50, 50)}
_ROLE_RE = re.compile(r"ROLE-\d+")
_PROC_RE = re.compile(r"(PROC-\d+)")


@dataclass
class Step:
    id: str
    type: str
    name: str
    lane: str
    next: list[tuple[str, str | None]]
    line: int


def _plain(text: str) -> str:
    return re.sub(r"[*`]", "", text).strip()


def _split_top(text: str) -> list[str]:
    parts, depth, cur = [], 0, ""
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [p.strip() for p in parts if p.strip()]


def _parse_next(text: str) -> list[tuple[str, str | None]]:
    out: list[tuple[str, str | None]] = []
    for part in _split_top(text):
        m = re.fullmatch(r"([^\s(]+)\s*(?:\((.*)\))?", part, re.DOTALL)
        if m:
            cond = (m.group(2) or "").strip()
            out.append((m.group(1), cond or None))
    return out


def _col(row, name: str) -> str:
    header = [h.strip().lower() for h in (row.header or [])]
    if name in header and header.index(name) < len(row.cells):
        return row.cells[header.index(name)].strip()
    return ""


def parse_flow(path: Path) -> tuple[list[Step], list[CheckResult]]:
    """Steps of the `flow` section; results hold structural problems (duplicate or empty step ids)."""
    steps: list[Step] = []
    results: list[CheckResult] = []
    seen: dict[str, int] = {}
    for row in table_rows(Path(path), "flow"):
        sid = _plain(_col(row, "step"))
        loc = f"{row.path}:{row.line}"
        if not sid:
            results.append(_result("bpmn.step-id", CheckStatus.FAILED, "step has an empty Step id", loc))
            continue
        if sid in seen:
            results.append(_result("bpmn.step-id", CheckStatus.FAILED,
                                   f"step id '{sid}' is already used at line {seen[sid]}", loc))
            continue
        seen[sid] = row.line
        steps.append(Step(sid, _plain(_col(row, "type")).lower(), _plain(_col(row, "name")),
                          _plain(_col(row, "lane")), _parse_next(_col(row, "next")), row.line))
    return steps, results


def _verdict(check_id: str, failures: list[CheckResult], ok: str) -> list[CheckResult]:
    return failures or [_result(check_id, CheckStatus.PASSED, ok)]


def _reachable(steps: list[Step]) -> set[str]:
    by_id = {s.id: s for s in steps}
    starts = [s.id for s in steps if s.type == "start"]
    seen = set(starts)
    queue = deque(starts)
    while queue:
        for target, _ in by_id[queue.popleft()].next:
            if target in by_id and target not in seen:
                seen.add(target)
                queue.append(target)
    return seen


def validate_flow(steps: list[Step]) -> list[CheckResult]:
    """bpmn.start/end/next-exists/reachable/gateway-out/type/lane. Never raises; cycles are allowed."""
    def at(step: Step) -> str:
        return f"flow line {step.line}"

    ids = {s.id for s in steps}
    results: list[CheckResult] = []
    starts = [s for s in steps if s.type == "start"]
    results += _verdict("bpmn.start", [] if len(starts) == 1 else [_result(
        "bpmn.start", CheckStatus.FAILED, f"expected exactly one start step, found {len(starts)}")],
        "exactly one start step")
    ends = [s for s in steps if s.type == "end"]
    bad_end = [_result("bpmn.end", CheckStatus.FAILED, f"end step {s.id} must not have exits", at(s))
               for s in ends if s.next]
    if not ends:
        bad_end.append(_result("bpmn.end", CheckStatus.FAILED, "no end step"))
    results += _verdict("bpmn.end", bad_end, "end step(s) present and without exits")
    bad_next = []
    for s in steps:
        if s.type != "end" and not s.next:
            bad_next.append(_result("bpmn.next-exists", CheckStatus.FAILED,
                                    f"step {s.id} has no Next (only end steps may be last)", at(s)))
        bad_next += [_result("bpmn.next-exists", CheckStatus.FAILED,
                             f"step {s.id} points to unknown step '{t}'", at(s))
                     for t, _ in s.next if t not in ids]
    results += _verdict("bpmn.next-exists", bad_next, "every Next points to an existing step")
    if len(starts) == 1:
        reach = _reachable(steps)
        unreachable = [_result("bpmn.reachable", CheckStatus.FAILED,
                               f"step {s.id} is not reachable from the start", at(s))
                       for s in steps if s.id not in reach]
        results += _verdict("bpmn.reachable", unreachable, "every step is reachable from the start")
    else:
        results.append(_result("bpmn.reachable", CheckStatus.SKIPPED, "needs exactly one start step"))
    results += _verdict("bpmn.gateway-out", [
        _result("bpmn.gateway-out", CheckStatus.FAILED,
                f"gateway {s.id} needs at least 2 exits, has {len(s.next)}", at(s))
        for s in steps if s.type.startswith("gateway") and len(s.next) < 2], "every gateway has 2+ exits")
    results += _verdict("bpmn.type", [
        _result("bpmn.type", CheckStatus.FAILED,
                f"step {s.id} has type '{s.type}'; expected one of {', '.join(STEP_TYPES)}", at(s))
        for s in steps if s.type not in STEP_TYPES], "every step type is known")
    results += _verdict("bpmn.lane", [
        _result("bpmn.lane", CheckStatus.FAILED, f"step {s.id} has no Lane (ROLE-NNN or a name)", at(s))
        for s in steps if not s.lane], "every step has a lane")
    return results


# --- XML ---------------------------------------------------------------------------------------------

def _ncname(text: str) -> str:
    out = re.sub(r"[^A-Za-z0-9_.-]", "_", text)
    return out if re.match(r"[A-Za-z_]", out) else "id_" + out


def _q(ns: str, tag: str) -> str:
    return "{%s}%s" % (ns, tag)


def _layout(steps: list[Step]) -> tuple[dict[str, int], list[str]]:
    """Column = BFS distance from the start (unreachable steps go after the last column); lane order = first use."""
    by_id = {s.id: s for s in steps}
    col: dict[str, int] = {}
    queue: deque[str] = deque()
    for s in steps:
        if s.type == "start" and s.id not in col:
            col[s.id] = 0
            queue.append(s.id)
    while queue:
        cur = queue.popleft()
        for target, _ in by_id[cur].next:
            if target in by_id and target not in col:
                col[target] = col[cur] + 1
                queue.append(target)
    extra = max(col.values(), default=-1) + 1
    for s in steps:
        if s.id not in col:
            col[s.id] = extra
    lanes: list[str] = []
    for s in steps:
        if s.lane not in lanes:
            lanes.append(s.lane)
    return col, lanes


def to_bpmn_xml(process_id: str, name: str, steps: list[Step], lane_names: dict[str, str] | None = None) -> str:
    """BPMN 2.0 with collaboration, lanes and a grid layout. `lane_names` maps a Lane value to its label."""
    lane_names = lane_names or {}
    pid = _ncname(process_id)
    sid = {s.id: f"{pid}_{_ncname(s.id)}" for s in steps}
    by_id = {s.id: s for s in steps}
    col, lanes = _layout(steps)
    lane_id = {lane: f"{pid}_L{i + 1}" for i, lane in enumerate(lanes)}

    defs = ET.Element(_q(_BPMN, "definitions"), {"id": f"{pid}_defs", "targetNamespace": "urn:zavisha:process"})
    collab = ET.SubElement(defs, _q(_BPMN, "collaboration"), {"id": f"{pid}_collab"})
    ET.SubElement(collab, _q(_BPMN, "participant"), {"id": f"{pid}_participant", "name": name,
                                                      "processRef": pid})
    proc = ET.SubElement(defs, _q(_BPMN, "process"), {"id": pid, "name": name, "isExecutable": "false"})
    lane_set = ET.SubElement(proc, _q(_BPMN, "laneSet"), {"id": f"{pid}_lanes"})
    for lane in lanes:
        el = ET.SubElement(lane_set, _q(_BPMN, "lane"), {"id": lane_id[lane], "name": lane_names.get(lane, lane)})
        for s in steps:
            if s.lane == lane:
                ET.SubElement(el, _q(_BPMN, "flowNodeRef")).text = sid[s.id]
    flows: list[tuple[str, Step, str]] = []
    used: dict[str, int] = {}
    for s in steps:
        if s.type not in _ELEMENT:
            continue
        ET.SubElement(proc, _q(_BPMN, _ELEMENT[s.type]), {"id": sid[s.id], "name": s.name})
    for s in steps:
        for target, cond in s.next:
            if target not in by_id or s.type not in _ELEMENT:
                continue
            base = f"{pid}_F_{_ncname(s.id)}_{_ncname(target)}"
            used[base] = used.get(base, 0) + 1
            fid = base if used[base] == 1 else f"{base}_{used[base]}"
            attrs = {"id": fid, "sourceRef": sid[s.id], "targetRef": sid[target]}
            flow = ET.SubElement(proc, _q(_BPMN, "sequenceFlow"), attrs)
            if cond:
                ce = ET.SubElement(flow, _q(_BPMN, "conditionExpression"), {_q(_XSI, "type"): "bpmn:tFormalExpression"})
                ce.text = cond
            flows.append((fid, s, target))

    diagram = ET.SubElement(defs, _q(_DI, "BPMNDiagram"), {"id": f"{pid}_diagram"})
    plane = ET.SubElement(diagram, _q(_DI, "BPMNPlane"), {"id": f"{pid}_plane", "bpmnElement": f"{pid}_collab"})
    width = LANE_LABEL_W + STEP_W * (max(col.values(), default=0) + 1)
    height = STEP_H * max(len(lanes), 1)

    def shape(element: str, x: int, y: int, w: int, h: int, horizontal: bool = False) -> None:
        attrs = {"id": f"{element}_di", "bpmnElement": element}
        if horizontal:
            attrs["isHorizontal"] = "true"
        sh = ET.SubElement(plane, _q(_DI, "BPMNShape"), attrs)
        ET.SubElement(sh, _q(_DC, "Bounds"), {"x": str(x), "y": str(y), "width": str(w), "height": str(h)})

    shape(f"{pid}_participant", 0, 0, width, height, True)
    for i, lane in enumerate(lanes):
        shape(lane_id[lane], LANE_LABEL_W, STEP_H * i, width - LANE_LABEL_W, STEP_H, True)
    centre: dict[str, tuple[int, int, int, int]] = {}
    for s in steps:
        if s.type not in _ELEMENT:
            continue
        w, h = _SIZE[_ELEMENT[s.type]]
        cx = LANE_LABEL_W + STEP_W * col[s.id] + STEP_W // 2
        cy = STEP_H * lanes.index(s.lane) + STEP_H // 2
        centre[s.id] = (cx, cy, w, h)
        shape(sid[s.id], cx - w // 2, cy - h // 2, w, h)
    for fid, s, target in flows:
        sx, sy, sw, _ = centre[s.id]
        tx, ty, tw, _ = centre[target]
        edge = ET.SubElement(plane, _q(_DI, "BPMNEdge"), {"id": f"{fid}_di", "bpmnElement": fid})
        for px, py in ((sx + sw // 2, sy), (tx - tw // 2, ty)):
            ET.SubElement(edge, _q(_BDI, "waypoint"), {"x": str(px), "y": str(py)})

    ET.indent(defs, space="  ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(defs, encoding="unicode") + "\n"


# --- Mermaid -----------------------------------------------------------------------------------------

def _label(text: str) -> str:
    return text.replace('"', "#quot;").replace("\n", " ")


# role colours of the owner's example (see `diagram_types.ROLE_COLOURS`) per step type
STEP_ROLES = {"gateway-xor": "gate", "gateway-and": "gate", "user-task": "human", "end": "result"}


def to_mermaid(steps: list[Step]) -> str:
    """`flowchart LR`: start/end as circles, gateways as diamonds, tasks as rectangles; gateways, user tasks and end
    events in the role colours (gate, human decision, result)."""
    lines = ["flowchart LR"]
    for s in steps:
        label, node = _label(s.name or s.id), any_mid(s.id)
        if s.type in ("start", "end"):
            lines.append(f'  {node}(("{label}"))')
        elif s.type.startswith("gateway"):
            lines.append(f'  {node}{{"{label}"}}')
        else:
            lines.append(f'  {node}["{label}"]')
    ids = {s.id for s in steps}
    for s in steps:
        for target, cond in s.next:
            if target in ids:
                arrow = f'-->|"{_label(cond)}"|' if cond else "-->"
                lines.append(f"  {any_mid(s.id)} {arrow} {any_mid(target)}")
    lines += role_classes([(s.id, STEP_ROLES.get(s.type)) for s in steps], any_mid)
    return "\n".join(lines) + "\n"


# --- render ------------------------------------------------------------------------------------------

def process_id(path: Path, meta: dict | None = None) -> str | None:
    value = str((meta or {}).get("id") or "")
    if re.fullmatch(r"PROC-\d+", value):
        return value
    m = _PROC_RE.search(Path(path).name)
    return m.group(1) if m else None


def lane_names(root: Path) -> dict[str, str]:
    """ROLE-NNN -> role name from the `roles` table of knowledge/domain.md (empty when unavailable)."""
    domain = Path(root) / "knowledge" / "domain.md"
    if not domain.is_file():
        return {}
    return {_plain(r.cells[0]): _plain(r.cells[1]) for r in table_rows(domain, "roles")
            if len(r.cells) > 1 and not is_placeholder(r) and _ROLE_RE.fullmatch(_plain(r.cells[0])) and _plain(r.cells[1])}


def expected_xml(path: Path, root: Path, steps: list[Step], pid: str) -> str:
    return to_bpmn_xml(pid, pid, steps, lane_names(root))


_DIAGRAM_RE = re.compile(r"(<!--\s*section:\s*diagram\s*-->)(.*?)(?=<!--\s*section:|\Z)", re.DOTALL)


def _diagram_block(pid: str, mermaid: str) -> str:
    return (f"\n## Diagram\n\nGenerated from the flow table by `process_model.py` "
            f"(BPMN file `{pid}.bpmn` next to this one).\n\n```mermaid\n{mermaid}```\n\n")


def render(path: Path, root: Path) -> list[CheckResult]:
    """Validate the flow; without a failed result write PROC-NNN.bpmn and the Mermaid `diagram` section."""
    path, root = Path(path), Path(root)
    art = parse_artifact(path) if path.is_file() else None
    if art is None:
        return [_result("bpmn.file", CheckStatus.ERROR, "file not found", path)]
    if not isinstance(art, Artifact):
        return [art]
    pid = process_id(path, art.meta)
    if pid is None:
        return [_result("bpmn.file", CheckStatus.FAILED, "no PROC-NNN id in frontmatter `id` or file name", path)]
    steps, results = parse_flow(path)
    results += validate_flow(steps)
    if any(r.status is CheckStatus.FAILED for r in results):
        return results
    text = path.read_bytes().decode("utf-8")
    if not _DIAGRAM_RE.search(text):
        return results + [_result("bpmn.diagram", CheckStatus.FAILED, "section 'diagram' is missing", path)]
    block = _diagram_block(pid, to_mermaid(steps))
    new_text = _DIAGRAM_RE.sub(lambda m: m.group(1) + block, text, count=1)
    target = path.parent / f"{pid}.bpmn"
    _atomic_write(target, expected_xml(path, root, steps, pid))
    if new_text != text:
        _atomic_write(path, new_text)
    return results + [_result("bpmn.render", CheckStatus.PASSED, f"wrote {target.name} and the diagram section", target)]
