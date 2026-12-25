"""Totals, the pool and the gate checks of a work log (AC-41)."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact, parse_text
from zavisha_core.estimate_digest import content_digest, set_meta
from zavisha_core.gates import run_b1
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.work_log_calc import carried_over, pool_lines, pool_state, total_lines, write_totals
from zavisha_core.work_log_checks import check_work_log
from zavisha_core.work_log_edit import create_log
from zavisha_core.work_log_spec import load_all, load_work_log, log_path

TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "estimate" / "templates" / "work-log"
NOW = date(2026, 12, 24)


def _row(ident: str, day: str = "2026-11-03", hours: str = "1", *, spec: str = "SPEC-developer",
         billed: str = "yes", corrects: str = "", earlier: str = "", work: str = "Meeting") -> str:
    return f"| {ident} | {day} | {work} | {spec} | {hours} | {billed} | {corrects} | {earlier} |  |"


def _text(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _replace(path: Path, old: str, new: str) -> None:
    text = _text(path)
    assert old in text, old
    path.write_bytes(text.replace(old, new, 1).encode("utf-8"))


def _log(root: Path, period: str, *rows: str, pool: str = "10", carry: str = "no") -> Path:
    results = create_log(root, period, TEMPLATES, NOW, currency="EUR", owner="ROLE-001", pool=pool, carry_over=carry)
    assert all(r.status is CheckStatus.PASSED for r in results), results
    path = log_path(root, period)
    template = next(line for line in _text(path).splitlines() if line.startswith("| WL-NNN"))
    _replace(path, template + "\n", "".join(f"{row}\n" for row in rows))
    return path


def _totals(path: Path) -> None:
    results = write_totals(path)
    assert [r.status for r in results] == [CheckStatus.PASSED], results


def _close(path: Path) -> None:
    _totals(path)
    text = _text(path)
    digest = content_digest(parse_text(text, path))
    path.write_bytes(set_meta(set_meta(text, "status", "approved"), "digest", f'"{digest}"').encode("utf-8"))


def _state(root: Path, path: Path):
    return pool_state(load_work_log(path), load_all(root))


def _checks(root: Path, path: Path) -> list[CheckResult]:
    return check_work_log(parse_artifact(path), root, "en")


def _bad(results: list[CheckResult]) -> list[tuple[str, CheckStatus]]:
    return [(r.check_id, r.status) for r in results
            if r.status in (CheckStatus.FAILED, CheckStatus.ERROR, CheckStatus.UNVERIFIED)]


# AC-41
def test_ac41_sums_with_quarters(tmp_path):
    path = _log(tmp_path, "2026-11",
                _row("WL-001", hours="1.25"),
                _row("WL-002", hours="2.5", spec="SPEC-analyst"),
                _row("WL-003", hours="3", billed="no"),
                _row("WL-004", "2026-10-30", "0.75", earlier="yes"),
                _row("WL-005", hours="-0.25", corrects="WL-900"),
                _row("WL-006", hours=""),
                _row("WL-007", hours="", billed="no"))
    log = load_work_log(path)
    assert total_lines(log, [log]) == [
        ("specialisation", "SPEC-analyst", "2.5"), ("specialisation", "SPEC-developer", "1.75"),
        ("work", "", "3.75"), ("earlier", "", "0.75"), ("corrections", "", "-0.25"), ("total", "", "4.25"),
        ("not billed", "", "3"), ("agreed", "", "10"), ("carried over", "", "0"), ("used", "", "4.25"),
        ("left", "", "5.75"), ("above pool", "", "0"), ("without hours", "", "2"),
    ]
    state = _state(tmp_path, path)
    assert state.without_hours == ("WL-006", "WL-007")
    lines = pool_lines(state)
    assert "used: 4.25" in lines and "entries without hours: WL-006, WL-007" in lines


# AC-41
@pytest.mark.parametrize("hours, passed, left, above", [
    ("6.75", (), "3.25", "0"),
    ("7", ("70%",), "3", "0"),
    ("10", ("70%", "90%"), "0", "0"),
    ("10.25", ("70%", "90%", "above the pool"), "0", "0.25"),
])
def test_ac41_thresholds(tmp_path, hours, passed, left, above):
    state = _state(tmp_path, _log(tmp_path, "2026-11", _row("WL-001", hours=hours)))
    assert (state.passed, state.left, state.above) == (passed, Decimal(left), Decimal(above))


# AC-41
def test_ac41_no_pool(tmp_path):
    path = _log(tmp_path, "2026-11", _row("WL-001", hours="50"), pool="none", carry="yes")
    state = _state(tmp_path, path)
    assert (state.agreed, state.left, state.above, state.passed, state.carried) == (None, None, None, (), 0)
    log = load_work_log(path)
    lines = {name: hours for name, _spec, hours in total_lines(log, [log])}
    assert (lines["agreed"], lines["left"], lines["above pool"]) == ("none", "", "")
    _totals(path)
    assert _bad(_checks(tmp_path, path)) == []


# AC-41
def test_ac41_two_month_period(tmp_path):
    path = _log(tmp_path, "2026-11-01--2026-12-31", _row("WL-001", "2026-11-01"), _row("WL-002", "2026-12-31"))
    _totals(path)
    assert _bad(_checks(tmp_path, path)) == []
    assert _state(tmp_path, path).used == 2


# AC-41
def test_ac41_carry_over_previous_open_then_closed(tmp_path):
    first = _log(tmp_path, "2026-10", _row("WL-001", "2026-10-02", "6"))
    second = _log(tmp_path, "2026-11", _row("WL-002", hours="1"), carry="yes")
    logs = load_all(tmp_path)
    hours, note = carried_over(logs[1], logs)
    assert hours == 0 and "not closed" in note
    _close(first)
    state = _state(tmp_path, second)
    assert (state.carried, state.left) == (4, 13)
    _close(second)
    assert _state(tmp_path, second).carried == 4
    assert _bad(_checks(tmp_path, second)) == []


# AC-41
def test_ac41_carried_hours_are_used_first_and_not_carried_twice(tmp_path):
    _close(_log(tmp_path, "2026-09", _row("WL-001", "2026-09-02", "4")))
    _close(_log(tmp_path, "2026-10", _row("WL-002", "2026-10-02", "8"), carry="yes"))
    assert _state(tmp_path, _log(tmp_path, "2026-11", carry="yes")).carried == 8


# AC-41
@pytest.mark.parametrize("line", ["carried over", "used"])
def test_ac41_previous_with_one_unreadable_total(tmp_path, line):
    first = _log(tmp_path, "2026-10", _row("WL-001", "2026-10-02", "6"))
    _close(first)
    text, count = re.subn(rf"(\| {line} \|[^|]*\|)[^|\n]*\|", r"\1 x |", _text(first))
    assert count == 1
    first.write_bytes(text.encode("utf-8"))
    state = _state(tmp_path, _log(tmp_path, "2026-11", carry="yes"))
    assert state.carried == 0 and "cannot be read" in state.note


# AC-41
def test_ac41_gap_between_periods(tmp_path):
    _close(_log(tmp_path, "2026-09", _row("WL-001", "2026-09-02")))
    state = _state(tmp_path, _log(tmp_path, "2026-11", carry="yes"))
    assert state.carried == 0 and "no work log" in state.note


# AC-41
@pytest.mark.parametrize("row", [
    _row("WL-x"),
    _row("WL-002", "3 November"),
    _row("WL-002", "2026-12-01"),
    _row("WL-002", "2026-11-02", earlier="yes"),
    _row("WL-002", "2026-10-02", corrects="WL-001", earlier="yes"),
    _row("WL-002", billed="maybe"),
    _row("WL-002", earlier="maybe"),
    _row("WL-002", work=""),
    _row("WL-002", spec="SPEC-unknown"),
    _row("WL-002", spec="ROLE-001"),
    _row("WL-002", hours="0"),
    _row("WL-002", hours="0.1"),
    _row("WL-002", hours="some"),
    _row("WL-002", hours="-1"),
    _row("WL-002", corrects="WL-099"),
    _row("WL-002", corrects="WL-001", spec="SPEC-analyst"),
    _row("WL-002", corrects="WL-001", billed="no"),
    _row("WL-002", hours="-2.25", corrects="WL-001"),
])
def test_ac41_bad_entry(tmp_path, row):
    _close(_log(tmp_path, "2026-10", _row("WL-001", "2026-10-02", "2")))
    path = _log(tmp_path, "2026-11", row)
    failed = [r for r in _checks(tmp_path, path) if r.check_id == "work-log.entries"]
    assert failed and all(r.status is CheckStatus.FAILED for r in failed)


# AC-41
def test_ac41_good_correction_and_earlier_entry(tmp_path):
    _close(_log(tmp_path, "2026-10", _row("WL-001", "2026-10-02", "2")))
    path = _log(tmp_path, "2026-11", _row("WL-002", hours="-2", corrects="WL-001"),
                _row("WL-003", "2026-10-03", earlier="yes"))
    _totals(path)
    assert _bad(_checks(tmp_path, path)) == []


# AC-41
def test_ac41_hours_missing(tmp_path):
    path = _log(tmp_path, "2026-11", _row("WL-001", hours=""), _row("WL-002", hours="", billed="no"))
    _totals(path)
    found = [(r.status, r.message) for r in _checks(tmp_path, path) if r.check_id == "work-log.hours"]
    assert found == [(CheckStatus.UNVERIFIED, "WL-001: no hours yet"),
                     (CheckStatus.PASSED, "WL-002: no hours yet (not billed)")]


# AC-41
@pytest.mark.parametrize("old, new, check_id", [
    ("| Amounts in report | no |", "| Amounts in report | yes |", "work-log.settings"),
    ("inputs: []", "inputs: [missing.md]", "analysis.inputs"),
    ("| Meeting |", "| Meeting at 100 EUR/h |", "estimate.no-rates"),
    ("<!-- section: totals -->", "", "section.totals"),
    ("status: draft", "status: approved", "estimate.frozen"),
])
def test_ac41_other_failing_checks(tmp_path, old, new, check_id):
    path = _log(tmp_path, "2026-11", _row("WL-001"))
    _totals(path)
    _replace(path, old, new)
    assert (check_id, CheckStatus.FAILED) in _bad(_checks(tmp_path, path))


# AC-41
def test_ac41_overlap(tmp_path):
    path = _log(tmp_path, "2026-11")
    _totals(path)
    other = log_path(tmp_path, "2026-11-30--2026-12-10")
    other.write_bytes(_text(path).replace("| Period | 2026-11 |", f"| Period | {other.stem} |").encode("utf-8"))
    assert ("work-log.periods", CheckStatus.FAILED) in _bad(_checks(tmp_path, path))


# AC-41
def test_ac41_stale_totals_and_frozen_refused(tmp_path):
    path = _log(tmp_path, "2026-11", _row("WL-001"))
    _totals(path)
    assert _bad(_checks(tmp_path, path)) == []
    _replace(path, "| SPEC-developer | 1 | yes |", "| SPEC-developer | 2 | yes |")
    assert _bad(_checks(tmp_path, path)) == [("work-log.totals", CheckStatus.FAILED)]
    _close(path)
    before = path.read_bytes()
    assert write_totals(path)[0].status is CheckStatus.FAILED
    assert path.read_bytes() == before


# AC-41
def test_ac41_gate_returns_the_work_log_rows(tmp_path):
    path = _log(tmp_path, "2026-11", _row("WL-001"))
    results = run_b1(tmp_path, [path], None)
    assert ("work-log.totals", CheckStatus.FAILED) in [(r.check_id, r.status) for r in results]
    assert "work-log.entries" in {r.check_id for r in results}
