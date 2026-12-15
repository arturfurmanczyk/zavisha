import re
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import pytest

from zavisha_core import bpmn
from zavisha_core.analysis_checks import check_artifact
from zavisha_core.analysis_spec import create_artifact
from zavisha_core.artifact import parse_artifact
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "analyst" / "templates" / "analysis"
NOW = date(2026, 3, 1)
NS = {"b": "http://www.omg.org/spec/BPMN/20100524/MODEL",
      "di": "http://www.omg.org/spec/BPMN/20100524/DI"}

LINEAR = [
    "| S1 | start | Request received | ROLE-001 | S2 | ASSUMPTION |",
    "| S2 | user-task | Check request | ROLE-001 | S3 | ASSUMPTION |",
    "| S3 | task | Send answer | Support | S4 | ASSUMPTION |",
    "| S4 | end | Done | Support |  | ASSUMPTION |",
]
XOR = [
    "| S1 | start | Start | Support | S2 | ASSUMPTION |",
    "| S2 | task | Review | Support | S3 | ASSUMPTION |",
    "| S3 | gateway-xor | Approved? | Support | S4 (approved), S2 (rework) | ASSUMPTION |",
    "| S4 | end | End | Support |  | ASSUMPTION |",
]


def _model(root, rows):
    path, results = create_artifact(root, "process-model", TEMPLATES, NOW, proc_id="PROC-001")
    assert not [r for r in results if r.status is CheckStatus.FAILED], results
    text = path.read_text(encoding="utf-8")
    lines = text.split("\n")
    i = next(n for n, line in enumerate(lines) if line.startswith("| S1 |"))
    lines[i:i + 1] = rows
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return path


def _failed(results, check_id=None):
    return [r for r in results if r.status is CheckStatus.FAILED and (check_id is None or r.check_id == check_id)]


def _steps(tmp_path, rows):
    steps, results = bpmn.parse_flow(_model(tmp_path, rows))
    assert not _failed(results), results
    return steps


def test_linear_flow_renders(tmp_path):
    steps = _steps(tmp_path, LINEAR)
    assert not _failed(bpmn.validate_flow(steps))
    xml = bpmn.to_bpmn_xml("PROC-001", "Returns", steps)
    assert xml.startswith('<?xml version="1.0" encoding="UTF-8"?>\n')
    root = ET.fromstring(xml.encode("utf-8"))
    assert len(root.findall(".//b:startEvent", NS)) == 1
    assert len(root.findall(".//b:task", NS)) == 1 and len(root.findall(".//b:userTask", NS)) == 1
    assert len(root.findall(".//b:endEvent", NS)) == 1
    assert len(root.findall(".//b:sequenceFlow", NS)) == 3
    assert root.find("b:collaboration/b:participant", NS) is not None
    shapes = {s.get("bpmnElement") for s in root.iter("{%s}BPMNShape" % NS["di"])}
    for tag in ("startEvent", "task", "userTask", "endEvent"):
        for el in root.iter("{%s}%s" % (NS["b"], tag)):
            assert el.get("id") in shapes
    assert len(list(root.iter("{%s}BPMNEdge" % NS["di"]))) == 3


def test_lanes_from_roles(tmp_path):
    path = _model(tmp_path, LINEAR)
    domain = tmp_path / "knowledge" / "domain.md"
    root_xml = lambda: ET.fromstring((path.parent / "PROC-001.bpmn").read_bytes())  # noqa: E731
    assert not _failed(bpmn.render(path, tmp_path))
    # the template's `Example:` role is a placeholder: its name is never used as a lane name
    assert not any("Example:" in (lane.get("name") or "") for lane in root_xml().iter("{%s}lane" % NS["b"]))
    text = domain.read_text(encoding="utf-8")
    domain.write_text(text.replace("| ROLE-001 | Example: support agent |", "| ROLE-001 | support agent |", 1),
                      encoding="utf-8")
    results = bpmn.render(path, tmp_path)
    assert not _failed(results), results
    root = ET.fromstring((path.parent / "PROC-001.bpmn").read_bytes())
    names = sorted(lane.get("name") for lane in root.iter("{%s}lane" % NS["b"]))
    assert len(names) == 2 and "Support" in names
    assert "ROLE-001" not in names  # replaced by the role name from domain.md
    assert domain.is_file()


def test_xor_conditions(tmp_path):
    steps = _steps(tmp_path, XOR)
    assert steps[2].next == [("S4", "approved"), ("S2", "rework")]
    root = ET.fromstring(bpmn.to_bpmn_xml("PROC-001", "x", steps).encode("utf-8"))
    assert len(root.findall(".//b:exclusiveGateway", NS)) == 1
    conds = sorted(c.text for c in root.iter("{%s}conditionExpression" % NS["b"]))
    assert conds == ["approved", "rework"]


def test_rework_loop_allowed(tmp_path):
    assert not _failed(bpmn.validate_flow(_steps(tmp_path, XOR)))


def test_unreachable_step_fails(tmp_path):
    rows = LINEAR + ["| S9 | task | Orphan | Support | S4 | ASSUMPTION |"]
    assert _failed(bpmn.validate_flow(_steps(tmp_path, rows)), "bpmn.reachable")


def test_gateway_single_out_fails(tmp_path):
    rows = [r.replace("S4 (approved), S2 (rework)", "S4 (approved)") for r in XOR]
    assert _failed(bpmn.validate_flow(_steps(tmp_path, rows)), "bpmn.gateway-out")


def test_missing_end_fails(tmp_path):
    rows = LINEAR[:3]
    rows[2] = rows[2].replace("| S4 |", "| S1 |")
    assert _failed(bpmn.validate_flow(_steps(tmp_path, rows)), "bpmn.end")


def test_next_unknown_fails(tmp_path):
    rows = [r.replace("| S3 | ASSUMPTION", "| S7 | ASSUMPTION") for r in LINEAR]
    assert _failed(bpmn.validate_flow(_steps(tmp_path, rows)), "bpmn.next-exists")


def test_failed_flow_writes_nothing(tmp_path):
    path = _model(tmp_path, LINEAR[:3])
    before = path.read_bytes()
    results = bpmn.render(path, tmp_path)
    assert _failed(results)
    assert path.read_bytes() == before
    assert not (path.parent / "PROC-001.bpmn").exists()


def test_render_updates_only_diagram(tmp_path):
    path = _model(tmp_path, LINEAR)
    before = path.read_text(encoding="utf-8")
    assert not _failed(bpmn.render(path, tmp_path))
    after = path.read_text(encoding="utf-8")
    assert "```mermaid\nflowchart LR" in after
    assert before.split("<!-- section: diagram -->")[0] == after.split("<!-- section: diagram -->")[0]
    assert "<!-- section: open-questions -->" + before.split("<!-- section: open-questions -->")[1] \
        == "<!-- section: open-questions -->" + after.split("<!-- section: open-questions -->")[1]
    bpmn.render(path, tmp_path)
    assert path.read_text(encoding="utf-8") == after
    assert "\r" not in after


def test_output_deterministic(tmp_path):
    steps = _steps(tmp_path, XOR)
    assert bpmn.to_bpmn_xml("PROC-001", "x", steps) == bpmn.to_bpmn_xml("PROC-001", "x", steps)
    assert bpmn.to_mermaid(steps) == bpmn.to_mermaid(steps)
    assert "S3{" in bpmn.to_mermaid(steps) and "S1((" in bpmn.to_mermaid(steps)


def _check(path, root):
    return check_artifact(parse_artifact(path), root, "en")


def test_bpmn_sync_detects_stale_file(tmp_path):
    path = _model(tmp_path, LINEAR)
    assert _failed(_check(path, tmp_path), "analysis.bpmn-sync")  # no .bpmn yet
    bpmn.render(path, tmp_path)
    assert not _failed(_check(path, tmp_path))
    bpmn_file = path.parent / "PROC-001.bpmn"
    bpmn_file.write_bytes(bpmn_file.read_bytes().replace(b"Check request", b"Check"))
    stale = _failed(_check(path, tmp_path), "analysis.bpmn-sync")
    assert stale and "process_model.py" in stale[0].message


def test_polish_names_escaped(tmp_path):
    rows = [r.replace("Send answer", "Weryfikacja „zwrotu” & korekta <A>") for r in LINEAR]
    steps = _steps(tmp_path, rows)
    xml = bpmn.to_bpmn_xml("PROC-001", "x", steps)
    root = ET.fromstring(xml.encode("utf-8"))
    names = {t.get("name") for t in root.iter("{%s}task" % NS["b"])}
    assert "Weryfikacja „zwrotu” & korekta <A>" in names
    assert "&amp;" in xml


@pytest.mark.parametrize("row,check", [
    ("| S2 | subtask | X | Support | S3 | ASSUMPTION |", "bpmn.type"),
    ("| S2 | task | X |  | S3 | ASSUMPTION |", "bpmn.lane"),
])
def test_type_and_lane_fail(tmp_path, row, check):
    rows = [LINEAR[0], row, LINEAR[2], LINEAR[3]]
    assert _failed(bpmn.validate_flow(_steps(tmp_path, rows)), check)


def test_no_data_lane_is_accepted(tmp_path):
    """process-model SKILL.md: a step no source assigns to a performer gets Lane `no data` plus an open question."""
    rows = [LINEAR[0], LINEAR[1], LINEAR[2], "| S4 | end | Done | no data |  | ASSUMPTION |"]
    steps = _steps(tmp_path, rows)
    assert [s.lane for s in steps][-1] == "no data"
    assert not _failed(bpmn.validate_flow(steps))
    path = _model(tmp_path / "render", rows)
    assert not _failed(bpmn.render(path, tmp_path / "render"))
    assert not _failed(_check(path, tmp_path / "render"))
    root = ET.fromstring((path.parent / "PROC-001.bpmn").read_bytes())
    assert "no data" in {lane.get("name") for lane in root.iter("{%s}lane" % NS["b"])}


def _step(sid, type_="task", nxt=()):
    return bpmn.Step(sid, type_, sid, "ROLE-001", [(t, None) for t in nxt], 1)


def test_mermaid_step_ids_use_the_shared_flowchart_ids():
    """Hyphenated and keyword ids are written by `diagram_mermaid` (checked with mmdc), not by an own `re.sub`."""
    from zavisha_core.diagram_mermaid import any_mid
    steps = [_step("start", "start", ["end-user"]), _step("end-user", nxt=["class"]), _step("class", nxt=["a--b"]),
             _step("a--b", nxt=["end"]), _step("end", "end")]
    text = bpmn.to_mermaid(steps)
    assert '_end_huser["end-user"]' in text and 'class_["class"]' in text and '_a_h_hb["a--b"]' in text
    assert 'end_(("end"))' in text and "_a_h_hb --> end_" in text
    assert any_mid("S-1") == "S-1" and any_mid("style") == "style_" and any_mid("end_") == "end__"


def test_mermaid_step_ids_never_collide():
    from zavisha_core.diagram_mermaid import any_mid
    ids = ["a-b", "a_b", "a.b", "a b", "a_hb", "_a_hb", "end", "end_", "end__", "krok-ś", "krok-s", "a/b", "a_u2f_b"]
    mids = [any_mid(i) for i in ids]
    assert len(set(mids)) == len(ids)
    assert all(re.fullmatch(r"[A-Za-z0-9_-]+", m) for m in mids)
