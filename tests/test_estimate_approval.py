from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from zavisha_core import estimate_checks, flags
from zavisha_core.approval import approve
from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_approval import approval_problems
from zavisha_core.estimate_cost_case import refresh
from zavisha_core.estimate_digest import check_frozen, content_digest
from zavisha_core.judge import write_gate_report
from zavisha_core.results import CheckResult, CheckStatus

NOW = datetime(2026, 12, 23, 12, 0)
RATES = ".zavisha/estimate/rates.yml"
FOLDER = "knowledge/estimates/demo"
REPORTS = ("none", "passed", "older")
FRONT = """---
artifact: {artifact}
layer: product
version: "0.1"
date: 2026-12-01
owner: ROLE-002
review_by: 2027-06-01
status: draft
ai_generated: true
sources:
  - S-001
inputs: []
---
"""


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


ESTIMATE = FRONT.format(artifact="estimate") + "".join([
    _table("context", "| Field | Value |", ["| Running years | 3 |", "| Currency | PLN |"]),
    _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |",
           ["| WI-001 | Order form | build | first | REQ-001 | S-001 |"]),
    _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |",
           ["| ROLE-001 | WI-001 | 4 / 8 / 12 | depends on form size | 4 / 8 / 12 | confirmed | ROLE-002 |"]),
    _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source |",
           ["| COST-001 | Licence | yearly | first | 10 | 20 | 30 | vendor page |"]),
    _table("totals", "| Scope | Hours | Low | Likely | High |",
           [f"| {scope} | {hours} | {'4 | 8 | 12' if hours == 'own' and scope != 'later' else '0 | 0 | 0'} |"
            for scope in ("first", "later", "all") for hours in ("own", "business", "yearly")]),
])
COST_CASE = FRONT.format(artifact="cost-case") + "".join(
    f"<!-- section: {s} -->\n## {s}\n\nWritten by hand.\n\n" for s in ("decision", "cost-options", "range-drivers"))


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_bytes().decode("utf-8")
    assert old in text
    _write(path, text.replace(old, new, 1))


def _estimate(root: Path, text: str = ESTIMATE, name: str = "estimate-r1.md") -> Path:
    _write(root / ".zavisha" / "config.yml", "language: en\n")
    return _write(root / FOLDER / name, text)


def _cost_case(root: Path) -> Path:
    path = _write(root / FOLDER / "cost-case-r1.md", COST_CASE)
    assert [r.status for r in refresh(path)] == [CheckStatus.PASSED]
    return path


def _report(root: Path, path: Path, kind: str) -> None:
    if kind == "none":
        return
    current = path.read_bytes()
    if kind == "older":
        path.write_bytes(current + b"\nolder text\n")
    row = CheckResult("b1.version-bump", CheckStatus.PASSED, "new file")
    write_gate_report(root, path, [row], [], path_mode="short")
    path.write_bytes(current)


def _flag(root: Path) -> str:
    flag_id, _ = flags.add(root, "money", "Licence is paid", "S-001#page-1", f"effort: {FOLDER}/estimate-r1.md", [],
                           NOW.date())
    assert flag_id
    return flag_id


def _approve(root: Path, path: Path) -> list[CheckResult]:
    return approve(path, "ROLE-002", "", NOW, root / "knowledge" / "log.md")


def _files(folder: Path) -> dict[Path, bytes]:
    return {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def _refused(root: Path, path: Path, check_id: str, folder: Path | None = None) -> list[CheckResult]:
    """Approve; every result is a failed `check_id`, and no file (artifact, log, signals) was written."""
    before = _files(folder or root)
    results = _approve(root, path)
    assert {(r.check_id, r.status) for r in results} == {(check_id, CheckStatus.FAILED)}, results
    assert _files(folder or root) == before
    return results


def _by_id(results: list[CheckResult], check_id: str) -> CheckResult | None:
    return next((r for r in results if r.check_id == check_id), None)


# --- refusals ------------------------------------------------------------------------------------------

CONFIRMED = "| 4 / 8 / 12 | confirmed | ROLE-002 |"
LABEL = "artifact: estimate\n"


# AC-16
@pytest.mark.parametrize("report", REPORTS)
@pytest.mark.parametrize("old, new, check_id", [
    (CONFIRMED, "|  | proposed |  |", "estimate.confirmed"),
    (CONFIRMED, "| 4 / 8 / 12 | confirmed |  |", "estimate.confirmed"),
    ("| 10 | 20 | 30 |", "| 30 | 20 | 10 |", "estimate.range"),
    ("| first | own | 4 | 8 | 12 |", "| first | own | 4 | 8 | 13 |", "estimate.totals"),
    ("| Scope | Hours |", "| Scope | Time |", "estimate.format"),
    ("<!-- section: effort -->", "The team costs 150 PLN/h.\n\n<!-- section: effort -->", "estimate.no-rates"),
    ("status: draft\n", 'status: draft\ndigest: "abc"\n', "estimate.frozen"),
    (LABEL, "artifact: Estimate\n", "estimate.approval"),
    (LABEL, 'artifact: " estimate "\n', "estimate.approval"),
    (LABEL, "artifact: cost-case\n", "estimate.approval"),
    (LABEL, "artifact: gaps\n", "estimate.approval"),
    (LABEL, "artifact: [estimate]\n", "estimate.approval"),
    (LABEL, "artifact:\n", "estimate.approval"),
    (LABEL, "", "estimate.approval"),
])
def test_ac_16_estimate_that_is_not_ready_is_refused(tmp_path, old, new, check_id, report):
    path = _estimate(tmp_path)
    _replace(path, old, new)
    _flag(tmp_path)  # an open flag never replaces the refusal
    _report(tmp_path, path, report)
    _refused(tmp_path, path, check_id)


# AC-16
@pytest.mark.parametrize("report", REPORTS)
@pytest.mark.parametrize("old, new, check_id", [
    ("{{money.first.total}}", "1000", "cost-case.source"),
    ("Written by hand.", "The team costs 150 PLN/h.", "estimate.no-rates"),
    ("status: draft\n", 'status: draft\ndigest: "abc"\n', "estimate.frozen"),
    ("artifact: cost-case\n", "artifact: Cost-Case\n", "estimate.approval"),
    ("artifact: cost-case\n", "artifact: estimate\n", "estimate.approval"),
    ("artifact: cost-case\n", "", "estimate.approval"),
])
def test_ac_16_cost_case_that_is_not_ready_is_refused(tmp_path, old, new, check_id, report):
    assert _by_id(_approve(tmp_path, _estimate(tmp_path)), "approval.approve")
    path = _cost_case(tmp_path)
    _replace(path, old, new)
    _report(tmp_path, path, report)
    _refused(tmp_path, path, check_id)


# AC-16
@pytest.mark.parametrize("report", REPORTS)
def test_ac_16_cost_case_of_a_draft_estimate_is_refused(tmp_path, report):
    _estimate(tmp_path)
    path = _cost_case(tmp_path)
    _report(tmp_path, path, report)
    assert "approve the estimate first" in _refused(tmp_path, path, "cost-case.source")[0].message


# AC-16
@pytest.mark.parametrize("report", REPORTS)
def test_ac_16_unreadable_rates_stop_both_types(tmp_path, report):
    path = _estimate(tmp_path)
    assert _by_id(_approve(tmp_path, path), "approval.approve")
    case = _cost_case(tmp_path)
    second = _estimate(tmp_path / "second")
    for root, target in ((tmp_path, case), (tmp_path / "second", second)):
        _write(root / RATES, "sets: [unclosed\n")
        _report(root, target, report)
        _refused(root, target, "estimate.no-rates")


# AC-16
@pytest.mark.parametrize("report", REPORTS)
@pytest.mark.parametrize("name, label", [
    (f"{FOLDER}/Estimate-R2.md", "gaps"),
    ("knowledge/estimates/cost-case-r3.md", "gaps"),
    ("knowledge/plan.md", "ESTIMATE"),
    ("knowledge/plan.md", '"cost-case "'),
    ("knowledge/plan.md", "Cost case"),
])
def test_ac_16_changed_label_is_no_way_around(tmp_path, name, label, report):
    path = _write(tmp_path / name, FRONT.format(artifact=label) + "Text.\n")
    _report(tmp_path, path, report)
    _refused(tmp_path, path, "estimate.approval")


# AC-16
@pytest.mark.parametrize("name", [f"{FOLDER}/estimate-r1.md", "loose/plan.md"])
@pytest.mark.parametrize("artifact", ["estimate", "cost-case"])
def test_ac_16_file_outside_the_root_is_refused(tmp_path, name, artifact):
    text = ESTIMATE.replace("artifact: estimate", f"artifact: {artifact}")
    path = _write(tmp_path / "elsewhere" / name, text)
    _refused(tmp_path / "project", path, "estimate.approval", folder=tmp_path)


# AC-16
@pytest.mark.parametrize("report", REPORTS)
def test_ac_16_exception_in_a_check_refuses_without_its_text(tmp_path, monkeypatch, report):
    def broken(*_args):
        raise RuntimeError("value 150.10")

    path = _estimate(tmp_path)
    _report(tmp_path, path, report)
    monkeypatch.setattr(estimate_checks, "_check_totals", broken)
    results = _refused(tmp_path, path, "estimate.approval")
    assert len(results) == 1
    assert "RuntimeError" in results[0].message and "150.10" not in results[0].message


# AC-16
@pytest.mark.parametrize("report", REPORTS)
def test_ac_16_file_changed_while_it_is_checked_is_refused(tmp_path, monkeypatch, report):
    path = _estimate(tmp_path)
    _report(tmp_path, path, report)
    changed = path.read_bytes() + b"\nsneaked in\n"
    real = estimate_checks._check_totals

    def sneaky(est, root):
        path.write_bytes(changed)
        return real(est, root)

    monkeypatch.setattr(estimate_checks, "_check_totals", sneaky)
    results = _approve(tmp_path, path)
    assert [(r.check_id, r.status) for r in results] == [("approval.changed", CheckStatus.ERROR)]
    assert path.read_bytes() == changed
    assert not (tmp_path / "knowledge" / "log.md").exists()
    assert not (tmp_path / ".zavisha" / "feedback").exists()


# --- approvals -----------------------------------------------------------------------------------------

# AC-16
@pytest.mark.parametrize("report", REPORTS)
def test_ac_16_open_flag_only_adds_its_row(tmp_path, report):
    path = _estimate(tmp_path)
    flag_id = _flag(tmp_path)
    _report(tmp_path, path, report)
    results = _approve(tmp_path, path)
    assert _by_id(results, "approval.approve").status is CheckStatus.PASSED
    row = _by_id(results, "approval.flags")
    assert row.status is CheckStatus.UNVERIFIED and flag_id in row.message
    assert _by_id(results, "approval.gate" if report == "passed" else "approval.gate-missing") is not None


# AC-16
@pytest.mark.parametrize("report", REPORTS)
def test_ac_16_estimate_and_then_cost_case_are_approved_without_rates(tmp_path, report):
    path = _estimate(tmp_path)
    case = _cost_case(tmp_path)  # written while the estimate is a draft; its approval changes no content
    for target in (path, case):
        _report(tmp_path, target, report)
        assert _by_id(_approve(tmp_path, target), "approval.approve").status is CheckStatus.PASSED
        art = parse_artifact(target)
        assert art.meta["status"] == "approved" and art.meta["version"] == "0.2"
        assert art.meta["digest"] == content_digest(art)
    assert not (tmp_path / RATES).exists()


# AC-12
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_ac_12_one_changed_byte_after_approval_fails(tmp_path, newline):
    path = _estimate(tmp_path, ESTIMATE.replace("\n", newline))
    digest = content_digest(parse_artifact(path))
    assert _by_id(_approve(tmp_path, path), "approval.approve").status is CheckStatus.PASSED
    data = path.read_bytes()
    assert f'digest: "{digest}"{newline}'.encode("utf-8") in data
    assert data.count(b"\r\n") == (data.count(b"\n") if newline == "\r\n" else 0)
    assert [r.status for r in check_frozen(parse_artifact(path))] == [CheckStatus.PASSED]
    path.write_bytes(data.replace(b"Order form", b"Order farm", 1))
    assert [(r.check_id, r.status) for r in check_frozen(parse_artifact(path))] == [
        ("estimate.frozen", CheckStatus.FAILED)]


# AC-12
def test_ac_12_digest_that_cannot_be_edited_safely_is_refused(tmp_path):
    path = _estimate(tmp_path)
    _replace(path, "status: draft\n", 'status: draft\ndigest: ""\ndigest: ""\n')
    before = _files(tmp_path)
    results = _approve(tmp_path, path)
    assert [(r.check_id, r.status) for r in results] == [("approval.edit", CheckStatus.ERROR)]
    assert _files(tmp_path) == before


# AC-12
def test_ac_12_other_types_get_no_checks_and_no_digest(tmp_path):
    path = _estimate(tmp_path, FRONT.format(artifact="gaps") + "Text.\n", "notes.md")
    assert approval_problems(parse_artifact(path), tmp_path) == []
    assert _by_id(_approve(tmp_path, path), "approval.approve").status is CheckStatus.PASSED
    assert "digest" not in parse_artifact(path).meta
