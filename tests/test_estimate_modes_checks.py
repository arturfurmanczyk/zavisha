"""Checks and approval of an estimate with scenarios."""
from __future__ import annotations

from pathlib import Path

from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_approval import approval_problems
from zavisha_core.estimate_checks import check_estimate_artifact
from zavisha_core.results import CheckResult, CheckStatus

SCENARIOS = ["| main | SPEC-developer | without-ai |", "| with ai | SPEC-developer | ai |"]
ITEMS = ["| WI-001 | Order form | build | first | REQ-001 | S-001 |"]


def _row(code: str, likely: int = 8, status: str = "confirmed") -> str:
    hours = f"1 / {likely} / 200"
    confirmed, by = (hours, "ROLE-002") if status == "confirmed" else ("", "")
    return f"| {code} | WI-001 | {hours} | depends on form size | {confirmed} | {status} | {by} |"


BOTH = [_row("SPEC-developer"), _row("SPEC-developer+ai")]


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


def _file(root: Path, *, effort=BOTH, scenarios=SCENARIOS, costs=()) -> Path:
    """Write one estimate; `scenarios=None` leaves the section out."""
    text = "---\nartifact: estimate\ninputs: []\n---\n" + "".join([
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |", ITEMS),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |", list(effort)),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source | Scenarios |", list(costs)),
        "" if scenarios is None else _table("scenarios", "| Scenario | Specialisation | Mode |", list(scenarios)),
    ])
    path = root / "knowledge" / "estimates" / "demo" / "estimate-r1.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _results(root: Path, check_id: str, **parts) -> list[CheckResult]:
    path = _file(root, **parts)
    return [r for r in check_estimate_artifact(parse_artifact(path), root, "en") if r.check_id == check_id]


def _line(root: Path, start: str) -> str:
    path = root / "knowledge" / "estimates" / "demo" / "estimate-r1.md"
    lines = path.read_text(encoding="utf-8").splitlines()
    return f"{path}:{next(i for i, text in enumerate(lines, 1) if text.startswith(start))}"


def _refusals(root: Path, **parts) -> list[CheckResult]:
    return approval_problems(parse_artifact(_file(root, **parts)), root)


# AC-62
def test_two_complete_scenarios_pass(tmp_path):
    results = _results(tmp_path, "estimate.scenarios")
    assert [(r.status, r.message) for r in results] == [(CheckStatus.PASSED, "every scenario has its rows")]


# AC-62
def test_structure_problem_fails_at_its_line(tmp_path):
    scenarios = [SCENARIOS[0], "| with ai | SPEC-developer | magic |"]
    results = _results(tmp_path, "estimate.scenarios", effort=[BOTH[0]], scenarios=scenarios)
    bad_mode = next(r for r in results if "Mode must be one of" in r.message)
    assert bad_mode.status is CheckStatus.FAILED
    assert bad_mode.location == _line(tmp_path, "| with ai |")


# AC-62
def test_missing_row_fails(tmp_path):
    results = _results(tmp_path, "estimate.scenarios", effort=[BOTH[0]])
    assert [(r.status, r.message) for r in results] == [
        (CheckStatus.FAILED, "scenario 'with ai' is incomplete: no row for SPEC-developer+ai / WI-001")]


# AC-62
def test_unused_row_fails_at_the_row(tmp_path):
    results = _results(tmp_path, "estimate.scenarios", effort=[*BOTH, _row("SPEC-developer+native")])
    assert [(r.status, r.message) for r in results] == [
        (CheckStatus.FAILED, "SPEC-developer+native / WI-001: no scenario uses this row")]
    assert results[0].location == _line(tmp_path, "| SPEC-developer+native |")


# AC-62
def test_cost_naming_a_scenario_without_the_section_fails(tmp_path):
    cost = "| COST-001 | Licence | yearly | first | 1 | 2 | 3 | vendor | with ai |"
    results = _results(tmp_path, "estimate.scenarios", effort=[BOTH[0]], scenarios=None, costs=[cost])
    assert [r.status for r in results] == [CheckStatus.FAILED]
    assert "unknown scenario 'with ai'" in results[0].message
    assert results[0].location == _line(tmp_path, "| COST-001 |")


# AC-62
def test_file_without_the_section_is_as_before(tmp_path):
    effort = [_row("SPEC-developer", 50), _row("ROLE-001", 40)]
    assert _results(tmp_path, "estimate.scenarios", effort=effort, scenarios=None) == []
    size = _results(tmp_path, "estimate.item-size", effort=effort, scenarios=None)
    assert [r.status for r in size] == [CheckStatus.UNVERIFIED]
    assert "90 likely hours" in size[0].message
    assert "estimate.scenarios" not in {r.check_id for r in _refusals(tmp_path, effort=effort, scenarios=None)}


# AC-62
def test_approval_is_refused_for_a_missing_row(tmp_path):
    refusals = _refusals(tmp_path, effort=[BOTH[0]])
    found = [r for r in refusals if r.check_id == "estimate.scenarios"]
    assert [r.status for r in found] == [CheckStatus.FAILED]
    assert "SPEC-developer+ai / WI-001" in found[0].message


# AC-62
def test_approval_is_refused_for_a_proposed_row_of_the_second_scenario(tmp_path):
    refusals = _refusals(tmp_path, effort=[BOTH[0], _row("SPEC-developer+ai", status="proposed")])
    found = [r for r in refusals if r.check_id == "estimate.confirmed"]
    assert [r.status for r in found] == [CheckStatus.FAILED]
    assert "SPEC-developer+ai / WI-001" in found[0].message


# AC-62
def test_item_size_counts_the_main_scenario_only(tmp_path):
    effort = [_row("SPEC-developer", 50), _row("SPEC-developer+ai", 40)]
    assert [r.status for r in _results(tmp_path, "estimate.item-size", effort=effort)] == [CheckStatus.PASSED]
    effort = [_row("SPEC-developer", 90), _row("SPEC-developer+ai", 40)]
    results = _results(tmp_path, "estimate.item-size", effort=effort)
    assert [r.status for r in results] == [CheckStatus.UNVERIFIED]
    assert "90 likely hours" in results[0].message


def _pairs(ratios, first: int = 100, status: str = "proposed") -> list[str]:
    rows = []
    for number, ratio in enumerate(ratios, 1):
        for code, likely in (("SPEC-developer", first), ("SPEC-developer+ai", ratio)):
            rows.append(_row(code, likely, status).replace("WI-001", f"WI-{number:03}"))
    return rows


# AC-73
def test_ac_73_an_even_ratio_of_two_modes_is_a_remark(tmp_path):
    results = _results(tmp_path, "estimate.mode-ratio", effort=_pairs([28, 30, 33, 38]))
    assert [r.status for r in results] == [CheckStatus.UNVERIFIED]
    assert results[0].message.startswith("SPEC-developer: in 4 items the likely hours of the modes without-ai and ai")


# AC-73
def test_ac_73_different_ratios_pass(tmp_path):
    results = _results(tmp_path, "estimate.mode-ratio", effort=_pairs([20, 45, 70, 110]))
    assert [r.status for r in results] == [CheckStatus.PASSED]


# AC-73
def test_ac_73_few_items_one_mode_or_confirmed_hours_say_nothing(tmp_path):
    assert _results(tmp_path, "estimate.mode-ratio", effort=_pairs([30, 30, 30])) == []
    assert _results(tmp_path, "estimate.mode-ratio", effort=_pairs([30] * 5)[::2]) == []
    assert _results(tmp_path, "estimate.mode-ratio", effort=_pairs([30] * 5, status="confirmed")) == []


# AC-73
def test_ac_73_the_remark_does_not_refuse_approval(tmp_path):
    refusals = _refusals(tmp_path, effort=_pairs([30] * 5))
    assert "estimate.mode-ratio" not in {r.check_id for r in refusals}
