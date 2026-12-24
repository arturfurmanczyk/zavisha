from __future__ import annotations

from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_changes import compute_changes, write_changes
from zavisha_core.estimate_checks import check_estimate_artifact
from zavisha_core.estimate_spec import load_estimate
from zavisha_core.results import CheckResult, CheckStatus

ITEM_1 = "| WI-001 | Order form | build | first | REQ-001 | S-001 |"
ITEM_2 = "| WI-002 | Reports | testing | later | MVP-002 | S-001 |"
ITEM_3 = "| WI-003 | Export | build | first | REQ-001 | S-001 |"
EFFORT_1 = "| ROLE-001 | WI-001 | 4 / 8 / 12 | depends on form size |  | proposed |  |"
EFFORT_2 = "| ROLE-001 | WI-002 | 2 / 4 / 6 | depends on report count |  | proposed |  |"
EFFORT_3 = "| ROLE-001 | WI-003 | 1 / 2 / 3 | depends on file format |  | proposed |  |"
COST = "| COST-001 | Licence | yearly | first | 10 | 20 | 30 | vendor price page |"
UNKNOWN_COST = "| COST-001 | Licence | yearly | first | no data (Q-001) | no data | no data | vendor |"
FEEDBACK = ["| FB-001 | add export | ROLE-001 | accepted |  |",
            "| FB-002 | drop reports | ROLE-001 | rejected | needed by law |",
            "| FB-003 | faster | ROLE-001 | open |  |"]


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _round(root: Path, number: int, items=(ITEM_1, ITEM_2), effort=(EFFORT_1, EFFORT_2), costs=(COST,),
           feedback=(), meta: str = "") -> Path:
    text = f"---\nartifact: estimate\ninputs: []\n{meta}---\n" + "".join([
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |", list(items)),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |", list(effort)),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source |", list(costs)),
        _table("feedback", "| ID | Feedback | Role | Outcome | Reason |", list(feedback)),
        _table("changes", "| Change | Item | Difference | Unit | Cause |", []),
    ])
    return _write(root / "knowledge" / "estimates" / "demo" / f"estimate-r{number}.md", text)


def _pair(root: Path) -> Path:
    """Round 1 and a round 2 that adds WI-003."""
    _round(root, 1)
    return _round(root, 2, items=(ITEM_1, ITEM_2, ITEM_3), effort=(EFFORT_1, EFFORT_2, EFFORT_3), feedback=FEEDBACK)


def _rows(old: Path, new: Path) -> list[tuple[str, str, str, str]]:
    rows = compute_changes(load_estimate(old), load_estimate(new))
    assert all(r.cause == "" and r.line == 0 for r in rows)
    return [(r.change, r.item, r.difference, r.unit) for r in rows]


def _check(path: Path, root: Path) -> list[CheckResult]:
    results = check_estimate_artifact(parse_artifact(path), root, "en")
    return [r for r in results if r.check_id == "estimate.changes"]


def _statuses(results: list[CheckResult]) -> list[CheckStatus]:
    return [r.status for r in results]


# AC-14
def test_added_removed_and_changed_rows_in_order(tmp_path):
    old = _round(tmp_path, 1)
    new = _round(tmp_path, 2, items=(ITEM_3, ITEM_1),
                 effort=(EFFORT_1.replace("4 / 8 / 12", "12 / 24 / 10"), EFFORT_3),
                 costs=(COST.replace("| 20 |", "| 25 |"),))
    assert _rows(old, new) == [
        ("changed", "WI-001", "+8 / +16 / -2", "h"),
        ("removed", "WI-002", "-2 / -4 / -6", "h"),
        ("added", "WI-003", "+1 / +2 / +3", "h"),
        ("changed", "COST-001", "0 / +5 / 0", "price"),
        ("total", "first", "+9 / +18 / +1", "h"),
        ("total", "all", "+7 / +14 / -5", "h"),
    ]


# AC-14
def test_confirmation_without_a_new_number_is_no_change(tmp_path):
    old = _round(tmp_path, 1)
    confirmed = EFFORT_1.replace("|  | proposed |  |", "| 4 / 8 / 12 | confirmed | ROLE-002 |")
    new = _round(tmp_path, 2, effort=(confirmed, EFFORT_2))
    assert _rows(old, new) == [("total", "first", "0 / 0 / 0", "h"), ("total", "all", "0 / 0 / 0", "h")]


# AC-14
@pytest.mark.parametrize("before, after", [(COST, UNKNOWN_COST), (UNKNOWN_COST, COST)])
def test_cost_from_or_to_no_data(tmp_path, before, after):
    old = _round(tmp_path, 1, costs=(before,))
    new = _round(tmp_path, 2, costs=(after,))
    assert _rows(old, new)[0] == ("changed", "COST-001", "no data", "price")


# AC-14
def test_causes_are_written_and_kept(tmp_path):
    path = _pair(tmp_path)
    assert _statuses(write_changes(path, {"WI-003": "FB-001"})) == [CheckStatus.PASSED]
    assert _statuses(write_changes(path, {})) == [CheckStatus.PASSED]
    assert [r.cause for r in load_estimate(path).changes] == ["FB-001", "", ""]
    assert _statuses(_check(path, tmp_path)) == [CheckStatus.PASSED]


# AC-14
@pytest.mark.parametrize("meta, causes", [("", {"WI-009": "FB-001"}), ("status: approved\n", {"WI-003": "FB-001"})])
def test_unknown_id_and_frozen_file_write_nothing(tmp_path, meta, causes):
    _round(tmp_path, 1)
    path = _round(tmp_path, 2, items=(ITEM_1, ITEM_2, ITEM_3), effort=(EFFORT_1, EFFORT_2, EFFORT_3), meta=meta)
    before = path.read_bytes()
    assert _statuses(write_changes(path, causes)) == [CheckStatus.FAILED]
    assert path.read_bytes() == before


# AC-14
@pytest.mark.parametrize("cause, status", [
    ("FB-001", CheckStatus.PASSED),
    ("the sponsor asked", CheckStatus.PASSED),
    ("", CheckStatus.FAILED),
    ("asked twice", CheckStatus.FAILED),
    ("FB-002", CheckStatus.FAILED),
    ("FB-003", CheckStatus.FAILED),
    ("FB-009 the sponsor asked", CheckStatus.FAILED),
    ("REQ-009", CheckStatus.FAILED),
])
def test_each_change_needs_a_cause(tmp_path, cause, status):
    path = _pair(tmp_path)
    write_changes(path, {"WI-003": cause})
    assert _statuses(_check(path, tmp_path)) == [status]


# AC-14
def test_changed_requirement_is_a_cause_and_older_rounds_are_not_compared(tmp_path):
    # Round 1 stores a fingerprint of a requirement that is gone today, so it is listed as removed.
    _round(tmp_path, 1, meta='covered: {"REQ-001": {"name": "a", "sha": "0"}}\n')
    path = _round(tmp_path, 2, items=(ITEM_1, ITEM_2, ITEM_3), effort=(EFFORT_1, EFFORT_2, EFFORT_3))
    write_changes(path, {"WI-003": "REQ-001"})
    assert _statuses(_check(path, tmp_path)) == [CheckStatus.PASSED]
    write_changes(path, {"WI-003": "REQ-009"})
    assert _statuses(_check(path, tmp_path)) == [CheckStatus.FAILED]
    _round(tmp_path, 3)
    assert _statuses(_check(path, tmp_path)) == [CheckStatus.PASSED]


# AC-14
def test_stale_table_fails(tmp_path):
    path = _pair(tmp_path)
    results = _check(path, tmp_path)
    assert _statuses(results) == [CheckStatus.FAILED]
    assert "run estimate.py changes" in results[0].message


# AC-14
def test_first_round_is_skipped_and_missing_previous_is_unverified(tmp_path):
    first = _round(tmp_path, 1)
    assert _statuses(_check(first, tmp_path)) == [CheckStatus.SKIPPED]
    third = _round(tmp_path, 3)
    assert _statuses(_check(third, tmp_path)) == [CheckStatus.UNVERIFIED]
