from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from fakes.project import init_zavisha
from zavisha_core.approval import _gate_state
from zavisha_core.estimate_spec import KINDS
from zavisha_core.gates import run_b1
from zavisha_core.results import CheckStatus


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


def _coverage_rows() -> list[str]:
    return [f"| {kind} | {'WI-001' if kind == 'build' else 'none'} |"
            f"{'' if kind == 'build' else ' not needed here'} |" for kind in KINDS]


def _project(root: Path, *, with_estimate: bool = True) -> Path:
    init_zavisha(root)
    _write(root / "knowledge" / "analysis" / "requirements.md",
           _table("functional", "| ID | Requirement | Priority |", ["| REQ-001 | a | must |"])
           + _table("non-functional", "| ID | Measure |", ["| NFR-001 | 2 s |"]))
    _write(root / "knowledge" / "product.md",
           _table("first-version", "| ID | Capability | Release |", ["| MVP-001 | orders | first |"]))
    if not with_estimate:
        return root / "knowledge" / "product.md"
    text = "---\nartifact: estimate\ninputs: []\n---\n" + "".join([
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |",
               ["| WI-001 | Order form | build | first | REQ-001, NFR-001 | S-001 |"]),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |",
               ["| ROLE-001 | WI-001 | 4 / 8 / 12 | depends on form size | 4 / 8 / 12 | confirmed | ROLE-002 |"]),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source |",
               ["| COST-001 | Licence | yearly | first | 10 | 20 | 30 | vendor price page |"]),
        _table("coverage", "| Kind | Items | Reason |", _coverage_rows()),
        _table("not-estimated", "| Requirement | Reason |", []),
    ])
    return _write(root / "knowledge" / "estimates" / "demo" / "estimate-r1.md", text)


# AC-6
def test_run_b1_on_estimate_returns_estimate_results(tmp_path):
    path = _project(tmp_path)
    results = run_b1(tmp_path, [path], None)
    estimate = [r for r in results if r.check_id.startswith("estimate.")]
    assert estimate
    assert "estimate.confirmed" in {r.check_id for r in estimate}
    assert "estimate.item-size" in {r.check_id for r in estimate}


# AC-6
def test_run_b1_without_estimates_returns_no_estimate_results(tmp_path):
    target = _project(tmp_path, with_estimate=False)
    results = run_b1(tmp_path, [target], None)
    assert not [r for r in results if r.check_id.startswith("estimate.")]


def _gate_state_for(tmp_path: Path, check_id: str) -> tuple[str, str, int]:
    path = _project(tmp_path)
    rel = path.relative_to(tmp_path).as_posix()
    raw = path.read_bytes()
    report = {
        "target": rel,
        "path": "short",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "date": "2026-12-23T00:00:00+00:00",
        "results": [{"check_id": check_id, "status": CheckStatus.UNVERIFIED.value,
                     "message": "unverified row", "location": f"{rel}:1"}],
        "findings": [],
        "b2_status": "not_run",
        "open_critical": 0,
    }
    _write(tmp_path / ".zavisha" / "gates" / (rel.replace("/", "__") + ".json"),
           json.dumps(report, ensure_ascii=False) + "\n")
    return _gate_state(tmp_path, rel, False, raw)


# AC-6
@pytest.mark.parametrize("check_id, expected", [("estimate.item-size", "passed"),
                                                ("estimate.mode-ratio", "passed"),
                                                ("estimate.confirmed", "no-verdict")])
def test_gate_state_treats_unverified_remarks_as_advice(tmp_path, check_id, expected):
    state, _text, _critical = _gate_state_for(tmp_path, check_id)
    assert state == expected


# AC-6
def test_run_b1_non_estimate_string_artifact_gets_its_own_checks(tmp_path):
    # A string `artifact` that is not an estimate type must fall through to its own checks
    # (here the diagram-sketch ones), not be claimed by the estimate checks, which return nothing for it.
    _project(tmp_path, with_estimate=False)
    path = _write(tmp_path / "knowledge" / "diagrams" / "sketch.md",
                  "---\nartifact: diagram-sketch\nstatus: draft\ninputs: []\n---\nNotes.\n")
    results = run_b1(tmp_path, [path], None)
    assert not [r for r in results if r.check_id.startswith("estimate.")]
    assert "diagram.sketch-block" in {r.check_id for r in results}


# AC-6
@pytest.mark.parametrize("artifact_line", ["artifact: [diagram]", "artifact: {kind: diagram}"])
def test_run_b1_non_string_artifact_is_not_an_estimate(tmp_path, artifact_line):
    # A non-string `artifact` (a list or a mapping in YAML) is not a string naming an estimate type:
    # the gate must not look it up among the estimate artifacts (unhashable) nor report estimate results.
    _project(tmp_path, with_estimate=False)
    path = _write(tmp_path / "knowledge" / "notes.md",
                  f"---\n{artifact_line}\ninputs: []\n---\nNotes.\n")
    results = run_b1(tmp_path, [path], None)
    assert not [r for r in results if r.check_id.startswith("estimate.")]
