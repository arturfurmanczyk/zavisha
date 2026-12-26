from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_changes import compute_changes, write_changes
from zavisha_core.estimate_checks import check_estimate_artifact
from zavisha_core.estimate_cost_case import computed_sections
from zavisha_core.estimate_new import create_estimate
from zavisha_core.estimate_rounds import next_round, store_covered
from zavisha_core.estimate_spec import load_estimate
from zavisha_core.estimate_tables import replace_rows
from zavisha_core.estimate_xlsx import build_workbook
from zavisha_core.i18n import text as term
from zavisha_core.results import CheckStatus

TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "estimate" / "templates" / "estimate"
ITEM = "| WI-001 | Order form | build | first | REQ-001 | S-001 |"
HAND = "| SPEC-developer | WI-001 | 4 / 8 / 12 | depends on form size |  | proposed |  |"
AI = "| SPEC-developer+ai | WI-001 | 2 / 4 / 6 | depends on form size |  | proposed |  |"
NATIVE = "| SPEC-developer+native | WI-001 | 1 / 2 / 3 | depends on form size |  | proposed |  |"
MAIN = "| main | SPEC-developer | without-ai |"
MAIN_AI = "| main | SPEC-developer | ai |"
BY_HAND = "| by hand | SPEC-developer | without-ai |"
FAST = "| fast | SPEC-developer | ai |"
FAST_NATIVE = "| fast | SPEC-developer | native |"
TOTALS_SAME = [("total", "first", "0 / 0 / 0", "h"), ("total", "all", "0 / 0 / 0", "h")]


def _cost(likely: int = 20, names: str = "") -> str:
    return f"| COST-001 | Licence | yearly | first | 10 | {likely} | 30 | vendor price page | {names} |"


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


def _round(root: Path, number: int, scenarios=(), effort=(HAND, AI, NATIVE), costs=()) -> Path:
    parts = [_table("scenarios", "| Scenario | Specialisation | Mode |", list(scenarios))] if scenarios else []
    parts += [
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |", [ITEM]),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |", list(effort)),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source | Scenarios |",
               list(costs)),
        _table("feedback", "| ID | Feedback | Role | Outcome | Reason |",
               ["| FB-001 | compare ways of working | ROLE-001 | accepted |  |"]),
        _table("changes", "| Change | Item | Difference | Unit | Cause |", []),
    ]
    path = root / "knowledge" / "estimates" / "demo" / f"estimate-r{number}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(("---\nartifact: estimate\ninputs: []\n---\n" + "".join(parts)).encode("utf-8"))
    return path


def _rows(old: Path, new: Path) -> list[tuple[str, str, str, str]]:
    rows = compute_changes(load_estimate(old), load_estimate(new))
    return [(r.change, r.item, r.difference, r.unit) for r in rows]


# AC-64
def test_added_scenario(tmp_path):
    old = _round(tmp_path, 1, (MAIN,))
    new = _round(tmp_path, 2, (MAIN, FAST))
    assert _rows(old, new) == [("added", "scenario:fast", "+2 / +4 / +6", "h"), *TOTALS_SAME]


# AC-64
def test_removed_scenarios_stand_after_the_ones_of_the_new_file(tmp_path):
    old = _round(tmp_path, 1, (MAIN, FAST))
    new = _round(tmp_path, 2, (MAIN, BY_HAND))
    assert _rows(old, new) == [("added", "scenario:by hand", "+4 / +8 / +12", "h"),
                               ("removed", "scenario:fast", "-2 / -4 / -6", "h"), *TOTALS_SAME]


# AC-64
def test_changed_modes(tmp_path):
    old = _round(tmp_path, 1, (MAIN, FAST))
    new = _round(tmp_path, 2, (MAIN, FAST_NATIVE))
    assert _rows(old, new) == [("changed", "scenario:fast", "-1 / -2 / -3", "h"), *TOTALS_SAME]


# AC-64
def test_changed_own_cost(tmp_path):
    old = _round(tmp_path, 1, (MAIN, FAST), costs=(_cost(20, "fast"),))
    new = _round(tmp_path, 2, (MAIN, FAST), costs=(_cost(25, "fast"),))
    assert _rows(old, new) == [("changed", "scenario:fast", "0 / 0 / 0", "h"), *TOTALS_SAME]


# AC-64
def test_cost_that_no_longer_names_a_scenario(tmp_path):
    old = _round(tmp_path, 1, (MAIN, FAST), costs=(_cost(20, "main"),))
    new = _round(tmp_path, 2, (MAIN, FAST), costs=(_cost(20),))
    assert _rows(old, new) == [("changed", "scenario:fast", "0 / 0 / 0", "h"), *TOTALS_SAME]


# AC-64
def test_change_of_a_shared_cost_gives_no_scenario_row(tmp_path):
    old = _round(tmp_path, 1, (MAIN, FAST), costs=(_cost(20),))
    new = _round(tmp_path, 2, (MAIN, FAST), costs=(_cost(25),))
    assert _rows(old, new) == [("changed", "COST-001", "0 / +5 / 0", "price"), *TOTALS_SAME]


# AC-64
def test_promoted_main_scenario_changes_items_and_has_a_row(tmp_path):
    old = _round(tmp_path, 1, (MAIN,))
    new = _round(tmp_path, 2, (FAST, MAIN))
    assert _rows(old, new) == [
        ("changed", "WI-001", "-2 / -4 / -6", "h"),
        ("added", "scenario:fast", "+2 / +4 / +6", "h"),
        ("total", "first", "-2 / -4 / -6", "h"),
        ("total", "all", "-2 / -4 / -6", "h"),
    ]


# AC-64
def test_a_scenario_stands_after_the_costs(tmp_path):
    old = _round(tmp_path, 1, (MAIN,), costs=(_cost(20),))
    new = _round(tmp_path, 2, (MAIN, FAST), costs=(_cost(25),))
    assert [row[1] for row in _rows(old, new)] == ["COST-001", "scenario:fast", "first", "all"]


# AC-64
def test_a_scenario_counts_the_hours_of_later_releases_too(tmp_path):
    later = (HAND.replace("WI-001", "WI-002"), AI.replace("WI-001", "WI-002"))
    paths = [_round(tmp_path, number, rows, effort=(HAND, AI, *later))
             for number, rows in ((1, (MAIN,)), (2, (MAIN, FAST)))]
    for path in paths:
        text = path.read_bytes().decode("utf-8")
        path.write_bytes(text.replace(ITEM, f"{ITEM}\n{ITEM.replace('WI-001', 'WI-002').replace('first', 'later')}")
                         .encode("utf-8"))
    assert _rows(*paths)[0] == ("added", "scenario:fast", "+4 / +8 / +12", "h")


# AC-64
def test_new_order_alone_gives_no_scenario_row(tmp_path):
    old = _round(tmp_path, 1, (MAIN, FAST))
    new = _round(tmp_path, 2, (FAST, MAIN))
    assert [row[1] for row in _rows(old, new)] == ["WI-001", "first", "all"]


# AC-64
def test_old_file_without_the_section_is_one_main_scenario(tmp_path):
    old = _round(tmp_path, 1, effort=(HAND,))
    new = _round(tmp_path, 2, (MAIN, FAST))
    assert _rows(old, new) == [("added", "scenario:fast", "+2 / +4 / +6", "h"), *TOTALS_SAME]
    new = _round(tmp_path, 2, (MAIN_AI,))
    assert ("changed", "scenario:main", "-2 / -4 / -6", "h") in _rows(old, new)


# AC-64
def test_old_base_with_several_modes_has_no_mode(tmp_path):
    old = _round(tmp_path, 1, effort=(HAND, AI))
    new = _round(tmp_path, 2, (MAIN,), effort=(HAND, AI))
    assert ("changed", "scenario:main", "-2 / -4 / -6", "h") in _rows(old, new)


# AC-64
def test_without_scenario_rows_there_is_no_scenario_row(tmp_path):
    old = _round(tmp_path, 1, effort=(HAND,))
    new = _round(tmp_path, 2, effort=(AI,))
    assert not [row for row in _rows(old, new) if row[1].startswith("scenario:")]


# AC-64
def test_cause_of_a_scenario_is_written_and_shown(tmp_path):
    old = _round(tmp_path, 1, (MAIN,))
    path = _round(tmp_path, 2, (MAIN, BY_HAND))

    def statuses() -> list[CheckStatus]:
        results = check_estimate_artifact(parse_artifact(path), tmp_path, "en")
        return [r.status for r in results if r.check_id == "estimate.changes"]

    assert write_changes(path, {})[0].status is CheckStatus.PASSED
    assert statuses() == [CheckStatus.FAILED]
    assert write_changes(path, {"scenario:by hand": "FB-001"})[0].status is CheckStatus.PASSED
    assert statuses() == [CheckStatus.PASSED]
    est = load_estimate(path)
    assert [(r.item, r.cause) for r in est.changes if r.change == "added"] == [("scenario:by hand", "FB-001")]

    shown = f"{term('estimate.scenario', 'en')} by hand"
    assert f"| {shown} |" in computed_sections(est, "en")["round-changes"]
    book = build_workbook(est, None, "en", (load_estimate(old), None))
    sheet = book[term("estimate.xlsx.sheet_changes", "en")]
    assert shown in [row[1] for row in sheet.iter_rows(values_only=True)]


def _section(path: Path, name: str) -> bytes:
    content = path.read_bytes()
    start = content.index(f"<!-- section: {name} -->".encode())
    return content[start:content.index(b"<!-- section:", start + 1)]


# AC-64
def test_next_round_keeps_scenarios_and_the_cost_column(tmp_path):
    requirements = tmp_path / "knowledge" / "analysis" / "requirements.md"
    requirements.parent.mkdir(parents=True)
    requirements.write_bytes(b"---\nstatus: approved\n---\n<!-- section: functional -->\n"
                             b"| ID | Requirement | Priority |\n|---|---|---|\n| REQ-001 | Order form | must |\n")
    path, _ = create_estimate(tmp_path, "demo", TEMPLATES, date(2026, 1, 1), estimated="Orders", currency="EUR")
    content = path.read_bytes().decode("utf-8")
    content = replace_rows(content, "work-items", [
        {"ID": "WI-001", "Work item": "Form", "Kind": "build", "Release": "first", "Covers": "REQ-001", "Source": "s"}])
    content = replace_rows(content, "effort", [
        {"Role": role, "Work item": "WI-001", "Proposed": "1 / 2 / 3", "Reason": "depends on size",
         "Confirmed": "4 / 5 / 6", "Status": "confirmed", "Confirmed by": "ROLE-002"}
        for role in ("SPEC-developer", "SPEC-developer+ai")])
    marker = "<!-- section: work-items -->"
    content = content.replace(marker, _table("scenarios", "| Scenario | Specialisation | Mode |",
                                             [MAIN, FAST]) + "\n" + marker)
    start = content.index("<!-- section: other-costs -->")
    end = content.index("<!-- section: coverage -->")
    content = content[:start] + _table("other-costs",
                                       "| ID | Cost | Kind | Release | Low | Likely | High | Source | Scenarios |",
                                       [_cost(20, "fast")]) + "\n" + content[end:]
    path.write_bytes(content.encode("utf-8"))
    assert store_covered(path, tmp_path)[0].status is CheckStatus.PASSED
    before = [_section(path, name) for name in ("scenarios", "other-costs")]

    new, results = next_round(tmp_path, "demo", datetime(2026, 3, 1, 12, 0), TEMPLATES, sent=True)
    assert new.name == "estimate-r2.md", results
    assert [_section(new, name) for name in ("scenarios", "other-costs")] == before
    assert load_estimate(new).costs[0].scenarios == ("fast",)
