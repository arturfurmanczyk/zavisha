from __future__ import annotations

from pathlib import Path

import pytest

from zavisha_core.estimate_confirm import confirm
from zavisha_core.estimate_spec import load_estimate
from zavisha_core.results import CheckResult, CheckStatus


def _estimate(tmp_path: Path, status: str = "draft", count: int = 2, newline: str = "\n",
              totals: bool = True) -> Path:
    domain = tmp_path / "knowledge" / "domain.md"
    domain.parent.mkdir(parents=True)
    domain.write_text("| ID | Role |\n|---|---|\n| ROLE-001 | Developer |\n| STK-001 | Sponsor |\n", encoding="utf-8")
    path = tmp_path / "knowledge" / "estimates" / "demo" / "estimate-r1.md"
    path.parent.mkdir(parents=True)
    lines = ["---", "artifact: estimate", f"status: {status}", "---", "<!-- section: work-items -->",
             "| ID | Work item | Kind | Release | Covers | Source |", "|---|---|---|---|---|---|"]
    lines += [f"| WI-{n:03} | Item | build | first | REQ-001 | source |" for n in range(1, count + 1)]
    lines += ["", "<!-- section: effort -->",
              "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |",
              "|---|---|---|---|---|---|---|"]
    lines += [f"| ROLE-001 | WI-{n:03} | 1 / 2 / 3 | depends on scope |  | proposed |  |" for n in range(1, count + 1)]
    if totals:
        lines += ["", "<!-- section: totals -->", "| Scope | Hours | Low | Likely | High |", "|---|---|---|---|---|"]
    path.write_bytes((newline.join(lines) + newline).encode("utf-8"))
    return path


def _effort(path: Path) -> list[tuple[str, str, str, str, str]]:
    return [(r.proposed, r.reason, r.confirmed, r.status, r.by) for r in load_estimate(path).effort]


# AC-8
def test_ac_8_accepted_as_proposed_and_totals_written(tmp_path):
    path = _estimate(tmp_path, newline="\r\n")
    [result] = confirm(path, [("ROLE-001", "WI-001")], "STK-001")
    assert result.status == CheckStatus.PASSED
    assert result.message == "1 accepted as proposed, 0 corrected, 1 still proposed"
    assert _effort(path) == [("1 / 2 / 3", "depends on scope", "1 / 2 / 3", "confirmed", "STK-001"),
                             ("1 / 2 / 3", "depends on scope", "", "proposed", "")]
    assert ("first", "own") in {(t.scope, t.hours) for t in load_estimate(path).totals}
    assert b"\n" not in path.read_bytes().replace(b"\r\n", b"")


# AC-8
def test_ac_8_corrected_then_confirmed_again(tmp_path):
    path = _estimate(tmp_path)
    [result] = confirm(path, [("ROLE-001", "WI-001")], "STK-001", "4 / 5 / 6")
    assert result.message == "0 accepted as proposed, 1 corrected, 1 still proposed"
    assert _effort(path)[0] == ("1 / 2 / 3", "depends on scope", "4 / 5 / 6", "confirmed", "STK-001")
    total = next(t for t in load_estimate(path).totals if (t.scope, t.hours) == ("all", "own"))
    assert (total.low, total.likely, total.high) == ("5", "7", "9")
    [result] = confirm(path, [("ROLE-001", "WI-001")], "ROLE-001")
    assert result.message == "1 accepted as proposed, 0 corrected, 1 still proposed"
    assert _effort(path)[0] == ("1 / 2 / 3", "depends on scope", "1 / 2 / 3", "confirmed", "ROLE-001")


# AC-8
@pytest.mark.parametrize(("rows", "by", "hours"), [
    ([("ROLE-001", "WI-001"), ("ROLE-001", "WI-009")], "STK-001", None),
    ([("ROLE-001", "WI-001"), ("ROLE-001", "WI-001")], "STK-001", None),
    ([], "STK-001", None),
    ([("ROLE-001", "WI-001")], "STK-009", None),
    ([("ROLE-001", "WI-001")], "ROLE-001, STK-001", None),
    ([("ROLE-001", "WI-001")], "someone", None),
    ([("ROLE-001", "WI-001")], "STK-001", "3 / 2 / 1"),
    ([("ROLE-001", "WI-001")], "STK-001", "5"),
    ([("ROLE-001", "WI-001"), ("ROLE-001", "WI-002")], "STK-001", "1 / 2 / 3"),
])
def test_ac_8_wrong_input_writes_nothing(tmp_path, rows, by, hours):
    path = _estimate(tmp_path)
    before = path.read_bytes()
    results = confirm(path, rows, by, hours)
    assert results
    assert all(r.check_id == "estimate.confirm" and r.status == CheckStatus.FAILED for r in results)
    assert path.read_bytes() == before


# AC-8
def test_ac_8_every_problem_is_reported(tmp_path):
    path = _estimate(tmp_path)
    assert len(confirm(path, [("ROLE-001", "WI-008"), ("ROLE-001", "WI-009")], "STK-009")) == 3


# AC-8
@pytest.mark.parametrize(("status", "totals"), [("approved", True), ("draft", False)])
def test_ac_8_approved_or_without_totals_table_is_not_changed(tmp_path, status, totals):
    path = _estimate(tmp_path, status=status, totals=totals)
    before = path.read_bytes()
    [result] = confirm(path, [("ROLE-001", "WI-001")], "STK-001")
    assert result.check_id == "estimate.confirm" and result.status == CheckStatus.FAILED
    assert path.read_bytes() == before


# AC-8
@pytest.mark.parametrize("location", ["estimate-r1.md:3", ""])
def test_ac_8_unreadable_after_writing_is_taken_back(tmp_path, monkeypatch, location):
    path = _estimate(tmp_path)
    before = path.read_bytes()
    loaded = []

    def load_once(target):
        if loaded:
            return CheckResult("estimate.format", CheckStatus.FAILED, "unreadable", location)
        loaded.append(target)
        return load_estimate(target)

    monkeypatch.setattr("zavisha_core.estimate_confirm.load_estimate", load_once)
    [result] = confirm(path, [("ROLE-001", "WI-001")], "STK-001")
    assert result == CheckResult("estimate.confirm", CheckStatus.FAILED, "unreadable", location or str(path))
    assert path.read_bytes() == before


# AC-8
def test_ac_8_at_most_twelve_items(tmp_path):
    path = _estimate(tmp_path, count=13)
    rows = [("ROLE-001", f"WI-{n:03}") for n in range(1, 14)]
    before = path.read_bytes()
    [result] = confirm(path, rows, "STK-001")
    assert result.status == CheckStatus.FAILED
    assert "at most 12 work items at once: confirm in groups the person has seen" in result.message
    assert path.read_bytes() == before
    [result] = confirm(path, rows[:12], "STK-001")
    assert result.message == "12 accepted as proposed, 0 corrected, 1 still proposed"
