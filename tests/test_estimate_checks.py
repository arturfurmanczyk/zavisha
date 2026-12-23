from __future__ import annotations

from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_checks import check_estimate_artifact
from zavisha_core.estimate_spec import KINDS
from zavisha_core.results import CheckResult, CheckStatus

ITEMS = ["| WI-001 | Order form | build | first | REQ-001, NFR-001 | S-001 |",
         "| WI-002 | Reports | testing | later | MVP-002 | S-001 |"]
EFFORT = ["| ROLE-001 | WI-001 | 4 / 8 / 12 | depends on form size | 4 / 8 / 12 | confirmed | ROLE-002 |",
          "| ROLE-001 | WI-002 | 2 / 4 / 6 | depends on report count | 3 / 5 / 7 | confirmed | ROLE-005 |"]
COSTS = ["| COST-001 | Licence | yearly | first | 10 | 20 | 30 | vendor price page |"]
NOT_ESTIMATED = ["| REQ-002 | done by another team |"]


def _coverage(build: str = "WI-001", testing: str = "WI-002") -> list[str]:
    used = {"build": build, "testing": testing}
    return [f"| {k} | {used.get(k, 'none')} | {'' if k in used else 'not needed here'} |" for k in KINDS]


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _project(root: Path, requirements: bool = True) -> None:
    if requirements:
        _write(root / "knowledge" / "analysis" / "requirements.md",
               _table("functional", "| ID | Requirement | Priority |",
                      ["| REQ-001 | a | must |", "| REQ-002 | b | should |", "| REQ-003 | c | wont |",
                       "| REQ-NNN | template | must |"])
               + _table("non-functional", "| ID | Measure |", ["| NFR-001 | 2 s |"]))
    _write(root / "knowledge" / "product.md",
           _table("first-version", "| ID | Capability | Release |",
                  ["| MVP-001 | orders | first |", "| MVP-002 | reports | later |",
                   "| MVP-003 | Example: export | later |"]))


def _estimate(root: Path, check_id: str, *, items=ITEMS, effort=EFFORT, costs=COSTS, coverage=None,
              not_estimated=NOT_ESTIMATED, feedback=(), name: str = "estimate-r1.md",
              requirements: bool = True) -> list[CheckResult]:
    """Write a project with one estimate and return the results of `check_id` only."""
    _project(root, requirements)
    text = "---\nartifact: estimate\ninputs: []\n---\n" + "".join([
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |", list(items)),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |",
               list(effort)),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source |", list(costs)),
        _table("coverage", "| Kind | Items | Reason |", _coverage() if coverage is None else coverage),
        _table("not-estimated", "| Requirement | Reason |", list(not_estimated)),
        _table("feedback", "| ID | Feedback | Role | Outcome | Reason |", list(feedback)),
        _table("open-questions", "| ID | Question |", ["| Q-001 | What is the price? |"]),
    ])
    path = _write(root / "knowledge" / "estimates" / "demo" / name, text)
    results = check_estimate_artifact(parse_artifact(path), root, "en")
    return [r for r in results if r.check_id == check_id]


def _statuses(results: list[CheckResult]) -> list[CheckStatus]:
    return [r.status for r in results]


PASSED = [CheckStatus.PASSED]


# AC-5
@pytest.mark.parametrize("check_id", ["estimate.range", "estimate.reason", "estimate.source",
                                      "estimate.confirmed", "estimate.coverage", "estimate.item-size"])
def test_good_file_passes(tmp_path, check_id):
    assert _statuses(_estimate(tmp_path, check_id)) == PASSED


# AC-5
@pytest.mark.parametrize("proposed", ["", "no data", "-1 / 2 / 3", "5 / 4 / 6", "1 / 2"])
def test_bad_hours_fail(tmp_path, proposed):
    bad = EFFORT[0].replace("| 4 / 8 / 12 | depends", f"| {proposed} | depends")
    assert _statuses(_estimate(tmp_path, "estimate.range", effort=[bad, EFFORT[1]])) == [CheckStatus.FAILED]


# AC-5
def test_bad_confirmed_range_fails_and_two_rows_give_two_results(tmp_path):
    effort = [row.replace("| 4 / 8 / 12 | confirmed", "| 9 / 8 / 12 | confirmed")
              .replace("| 3 / 5 / 7 |", "| no data |") for row in EFFORT]
    assert len(_estimate(tmp_path, "estimate.range", effort=effort)) == 2


# AC-5
def test_no_data_cost_with_defined_question_passes(tmp_path):
    cost = "| COST-001 | Licence | yearly | first | no data (Q-001) | no data | no data | vendor |"
    assert _statuses(_estimate(tmp_path, "estimate.range", costs=[cost])) == PASSED


# AC-5
@pytest.mark.parametrize("cells", ["no data | no data | no data", "no data (Q-009) | no data | no data",
                                   "no data (Q-001) | 2 | 3", " | 2 | 3", "-1 | 2 | 3", "3 | 2 | 4"])
def test_bad_cost_numbers_fail(tmp_path, cells):
    cost = f"| COST-001 | Licence | yearly | first | {cells} | vendor |"
    assert _statuses(_estimate(tmp_path, "estimate.range", costs=[cost])) == [CheckStatus.FAILED]


# AC-5
@pytest.mark.parametrize("change", [
    {"items": [ITEMS[0].replace("| build |", "| coding |"), ITEMS[1]]},
    {"items": [ITEMS[0].replace("| first |", "| soon |"), ITEMS[1]]},
    {"items": [*ITEMS, "| WI-003 | Extra | build | first | REQ-001 | S-001 |"]},
    {"costs": [COSTS[0].replace("| yearly |", "| monthly |")]},
    {"feedback": ["| FB-001 | too high | ROLE-001 | maybe | later |"]},
    {"effort": [*EFFORT, EFFORT[0]]},
    {"effort": [*EFFORT, EFFORT[0].replace("WI-001", "WI-009")]},
    {"effort": [EFFORT[0].replace("| ROLE-001 |", "| developer |"), EFFORT[1]]},
])
def test_bad_structure_fails(tmp_path, change):
    assert _statuses(_estimate(tmp_path, "estimate.range", **change)) == [CheckStatus.FAILED]


# AC-5
def test_short_reason_fails(tmp_path):
    effort = [EFFORT[0].replace("depends on form size", "form size"),
              EFFORT[1].replace("depends on report count", "")]
    assert _statuses(_estimate(tmp_path, "estimate.reason", effort=effort)) == [CheckStatus.FAILED] * 2


# AC-5
def test_missing_source_fails(tmp_path):
    results = _estimate(tmp_path, "estimate.source", items=[ITEMS[0].replace("| S-001 |", "|  |"), ITEMS[1]],
                        costs=[COSTS[0].replace("vendor price page", "")])
    assert _statuses(results) == [CheckStatus.FAILED] * 2


# AC-5
def test_confirmed_message_counts_ranges_and_people(tmp_path):
    results = _estimate(tmp_path, "estimate.confirmed")
    assert results[0].message == "2 ranges confirmed: 1 as proposed, 1 corrected; by ROLE-002 (1), ROLE-005 (1)"


# AC-5
def test_proposed_row_is_unverified(tmp_path):
    effort = [EFFORT[0].replace("| confirmed | ROLE-002 |", "| proposed |  |"), EFFORT[1]]
    results = _estimate(tmp_path, "estimate.confirmed", effort=effort)
    assert _statuses(results) == [CheckStatus.UNVERIFIED]
    assert "ROLE-001" in results[0].message and "WI-001" in results[0].message


# AC-5
@pytest.mark.parametrize("old, new", [("| 4 / 8 / 12 | confirmed", "|  | confirmed"), ("ROLE-002", ""),
                                      ("ROLE-002", "ROLE-002, ROLE-003"), ("| confirmed |", "| accepted |")])
def test_bad_confirmation_fails(tmp_path, old, new):
    effort = [EFFORT[0].replace(old, new), EFFORT[1]]
    assert _statuses(_estimate(tmp_path, "estimate.confirmed", effort=effort)) == [CheckStatus.FAILED]


# AC-5
@pytest.mark.parametrize("change, word", [
    ({"not_estimated": []}, "REQ-002"),
    ({"not_estimated": ["| REQ-002 |  |"]}, "reason"),
    ({"not_estimated": [*NOT_ESTIMATED, "| REQ-001 | twice |"]}, "both"),
    ({"items": [ITEMS[0], ITEMS[1].replace("MVP-002", "MVP-002, REQ-003")]}, "REQ-003"),
    ({"items": [ITEMS[0].replace("NFR-001", "NFR-001, scope"), ITEMS[1]]}, "scope"),
    ({"items": [ITEMS[0], ITEMS[1].replace("| later |", "| first |")]}, "later"),
    ({"coverage": _coverage()[1:]}, "build"),
    ({"coverage": [*_coverage(), _coverage()[0]]}, "more than once"),
    ({"coverage": _coverage(build="none")}, "reason"),
    ({"coverage": _coverage(testing="WI-002, WI-001")}, "testing"),
])
def test_coverage_problems_fail(tmp_path, change, word):
    results = _estimate(tmp_path, "estimate.coverage", **change)
    assert results and set(_statuses(results)) == {CheckStatus.FAILED}
    assert any(word in r.message for r in results)


# AC-5
def test_scope_is_allowed_for_whole_scope_kinds(tmp_path):
    items = [ITEMS[0], ITEMS[1], "| WI-003 | Steering | management | first | scope | S-001 |"]
    coverage = [r if not r.startswith("| management ") else "| management | WI-003 |  |" for r in _coverage()]
    assert _statuses(_estimate(tmp_path, "estimate.coverage", items=items, coverage=coverage)) == PASSED


# AC-5
def test_missing_requirements_file_names_the_skill(tmp_path):
    results = _estimate(tmp_path, "estimate.coverage", requirements=False)
    assert _statuses(results) == [CheckStatus.FAILED]
    assert "/analyst:requirements-spec" in results[0].message


# AC-5
def test_older_round_skips_coverage(tmp_path):
    _write(tmp_path / "knowledge" / "estimates" / "demo" / "estimate-r2.md", "newer")
    results = _estimate(tmp_path, "estimate.coverage", not_estimated=[])
    assert _statuses(results) == [CheckStatus.SKIPPED]


# AC-5
@pytest.mark.parametrize("likely, status", [("40", CheckStatus.PASSED), ("41", CheckStatus.UNVERIFIED)])
def test_item_size_sums_likely_hours_over_roles(tmp_path, likely, status):
    first = "| ROLE-001 | WI-001 | 1 / 40 / 90 | depends on form size | 1 / 40 / 90 | confirmed | ROLE-002 |"
    second = f"| ROLE-003 | WI-001 | 1 / {likely} / 90 | depends on form size |  | proposed |  |"
    results = _estimate(tmp_path, "estimate.item-size", effort=[first, second, EFFORT[1]])
    assert _statuses(results) == [status]
    if status is CheckStatus.UNVERIFIED:
        assert "consider splitting" in results[0].message


# AC-5
def test_round_two_requires_round_sections(tmp_path):
    results = _estimate(tmp_path, "section.changes", name="estimate-r2.md")
    assert _statuses(results) == [CheckStatus.FAILED]
    assert _estimate(tmp_path, "section.changes") == []


# AC-5
def test_cost_case_and_other_types(tmp_path):
    path = _write(tmp_path / "knowledge" / "estimates" / "demo" / "cost-case-r1.md",
                  "---\nartifact: cost-case\ninputs: [missing.md]\n---\n")
    results = check_estimate_artifact(parse_artifact(path), tmp_path, "en")
    assert _statuses([r for r in results if r.check_id == "analysis.inputs"]) == [CheckStatus.FAILED]
    assert _statuses([r for r in results if r.check_id == "section.decision"]) == [CheckStatus.FAILED]
    assert [r for r in results if r.check_id.startswith("estimate.")] == []
    other = _write(tmp_path / "other.md", "---\nartifact: gaps\n---\n")
    assert check_estimate_artifact(parse_artifact(other), tmp_path, "en") == []


# AC-5: a marked-up status is still `confirmed`, so an empty Confirmed cell may not fall back to Proposed
def test_marked_up_status_needs_a_confirmed_range(tmp_path):
    effort = [EFFORT[0].replace("| 4 / 8 / 12 | confirmed |", "|  | `confirmed` |"), EFFORT[1]]
    assert _statuses(_estimate(tmp_path, "estimate.confirmed", effort=effort)) == [CheckStatus.FAILED]


# AC-5
def test_unreadable_proposed_range_is_not_counted_as_corrected(tmp_path):
    effort = [EFFORT[0].replace("| 4 / 8 / 12 | depends", "| about 8 | depends"), EFFORT[1]]
    message = _estimate(tmp_path, "estimate.confirmed", effort=effort)[0].message
    assert "0 as proposed, 1 corrected" in message
