from __future__ import annotations

import datetime as dt
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from zavisha_core.estimate_calc import hour_totals, widest
from zavisha_core.estimate_changes import compute_changes
from zavisha_core.estimate_money import _unknown_costs, labour, options, other_costs
from zavisha_core.estimate_rates import RateSet
from zavisha_core.estimate_scenarios import (Scenario, missing_rows, scenarios, structure_problems, unused_rows,
                                             valid_name, view)
from zavisha_core.estimate_spec import load_estimate
from zavisha_core.results import CheckResult

ITEMS = ["| WI-001 | Order form | build | first | REQ-001 | S-001 |",
         "| WI-002 | Reports | testing | later | MVP-002 | S-001 |"]
NATIVE = "| SPEC-developer+native | WI-001 | 1 / 2 / 3 | native reason |  | proposed |  |"
BY_HAND = "| SPEC-developer | WI-001 | 10 / 20 / 30 | hand reason |  | proposed |  |"
SHARED = "| SPEC-analyst | WI-001 | 2 / 2 / 2 | shared |  | proposed |  |"
ROLE = "| ROLE-001 | WI-001 | 1 / 1 / 1 | role |  | proposed |  |"
EFFORT = [NATIVE, BY_HAND, SHARED, ROLE]
COSTS = ["| COST-001 | Hosting | one-off | first | 5 | 5 | 5 | price |  |",
         "| COST-002 | Agents | one-off | first | 100 | 100 | 100 | price | main |",
         "| COST-003 | Manual | one-off | first | 7 | 7 | 7 | price | by hand |"]
SCENARIOS = ["| main | SPEC-developer | native |",
             "| main | SPEC-analyst | without-ai |",
             "| by hand | SPEC-developer | without-ai |",
             "| by hand | SPEC-analyst | Without-AI |"]
RATES = RateSet("base", dt.date(2026, 1, 1), "PLN", "net", {
    key: Decimal("10") for key in ("SPEC-developer", "SPEC-developer+native", "SPEC-analyst", "ROLE-001")})


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


def _load(root: Path, number: int = 1, effort=tuple(EFFORT), costs=tuple(COSTS), rows=tuple(SCENARIOS),
          header: str = "| Scenario | Specialisation | Mode |"):
    text = "---\nartifact: estimate\ninputs: []\n---\n" + "".join([
        _table("context", "| Field | Value |", ["| Currency | PLN |", "| Amounts | net |"]),
        _table("scenarios", header, list(rows)) if rows else "",
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |", ITEMS),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |", list(effort)),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source | **Scenarios** |",
               list(costs)),
    ])
    path = root / "knowledge" / "estimates" / "demo" / f"estimate-r{number}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return load_estimate(path)


def _likely(est, scope: str = "first") -> Decimal:
    return next(v.likely for s, hours, v in hour_totals(est) if (s, hours) == (scope, "own"))


# AC-57
def test_ac_57_file_without_the_section(tmp_path):
    est = _load(tmp_path, rows=())
    assert est.scenario_rows == [] and scenarios(est) == []
    assert view(est) is est and view(est, "main") is est
    assert _likely(est) == Decimal(25)
    assert options(est, RATES)["first"]["one-off"].value.likely == Decimal(362)
    assert missing_rows(est) == [] and unused_rows(est) == []
    with pytest.raises(ValueError, match="there is no scenario 'by hand'"):
        view(est, "by hand")


# AC-57
def test_ac_57_rows_and_costs_of_one_scenario(tmp_path):
    est = _load(tmp_path)
    assert scenarios(est) == [Scenario("main", {"SPEC-developer": "native", "SPEC-analyst": ""}),
                              Scenario("by hand", {"SPEC-developer": "", "SPEC-analyst": ""})]
    assert [c.scenarios for c in est.costs] == [(), ("main",), ("by hand",)]
    main, hand = view(est), view(est, "by hand")
    assert [r.role for r in main.effort] == ["SPEC-developer+native", "SPEC-analyst", "ROLE-001"]
    assert [r.role for r in hand.effort] == ["SPEC-developer", "SPEC-analyst", "ROLE-001"]
    assert [c.id for c in main.costs] == ["COST-001", "COST-002"]
    assert [c.id for c in hand.costs] == ["COST-001", "COST-003"]
    assert view(hand) == hand
    with pytest.raises(ValueError, match="there is no scenario 'other'"):
        view(est, "other")


# AC-57
def test_ac_57_totals_work_on_the_main_scenario_or_the_given_view(tmp_path):
    est = _load(tmp_path)
    main, hand = view(est, "main"), view(est, "by hand")
    assert (_likely(est), _likely(hand)) == (Decimal(5), Decimal(23))
    assert hour_totals(est) == hour_totals(main) != hour_totals(hand)
    assert widest(est) == widest(main) != widest(hand)
    assert options(est, RATES) == options(main, RATES) != options(hand, RATES)
    assert options(est, RATES)["first"]["one-off"].value.likely == Decimal(155)
    assert options(hand, RATES)["first"]["one-off"].value.likely == Decimal(242)
    assert labour(est, RATES, "all", False) == labour(main, RATES, "all", False)
    assert other_costs(est, "all", False).value.likely == Decimal(105)
    assert other_costs(hand, "all", False).value.likely == Decimal(12)


# AC-57
def test_ac_57_changes_compare_one_scenario(tmp_path):
    old = _load(tmp_path)
    new = _load(tmp_path, 2, effort=(NATIVE.replace("1 / 2 / 3", "4 / 5 / 6"), BY_HAND, SHARED, ROLE))
    full = compute_changes(old, new)
    assert full == compute_changes(view(old, "main"), view(new, "main"))
    assert full != compute_changes(view(old, "by hand"), view(new, "by hand"))


# AC-57
def test_ac_57_changes_of_another_scenario_stay_out_of_items_costs_and_totals(tmp_path):
    old = _load(tmp_path)
    new = _load(tmp_path, 2, effort=(NATIVE, BY_HAND.replace("10 / 20 / 30", "40 / 50 / 60"), SHARED, ROLE),
                costs=(*COSTS[:2], COSTS[2].replace("7 | 7 | 7", "9 | 9 | 9")))
    changes = compute_changes(old, new)
    assert [row.item for row in changes if row.change != "total"] == ["scenario:by hand"]  # its own row only
    assert [row for row in changes if row.change == "total"] == compute_changes(old, old)
    listed = {row.item for row in compute_changes(view(old, "by hand"), view(new, "by hand"))}
    assert {"WI-001", "COST-003"} <= {item.split()[0] for item in listed}


# AC-57
def test_ac_57_cost_of_another_scenario_decides_nothing_in_the_main_one(tmp_path):
    later = "| COST-003 | Manual | one-off | later | no data | no data | no data | price | by hand |"
    est = _load(tmp_path, costs=(*COSTS[:2], later))
    est = replace(est, items=est.items[:1])
    assert set(options(est, RATES)) == {"first"}
    assert set(options(view(est, "by hand"), RATES)) == {"first", "all"}
    assert _unknown_costs(est) == {}
    assert set(_unknown_costs(view(est, "by hand"))) == {"COST-003"}


# AC-57
def test_ac_57_missing_and_unused_rows(tmp_path):
    later = "| SPEC-developer | WI-002 | 1 / 1 / 1 | later |  | proposed |  |"
    helped = "| SPEC-developer+ai | WI-001 | 1 / 1 / 1 | helped |  | proposed |  |"
    est = _load(tmp_path, effort=(*EFFORT, later, later, helped))
    assert missing_rows(est) == [("WI-002", "SPEC-developer+native")]
    assert missing_rows(est, "main") == [("WI-002", "SPEC-developer+native")]
    assert missing_rows(est, "by hand") == []
    assert [r.role for r in unused_rows(est)] == ["SPEC-developer+ai"]


# AC-57
def test_ac_57_no_structure_problem(tmp_path):
    assert structure_problems(_load(tmp_path), tmp_path) == []


# AC-57
def test_ac_57_structure_messages(tmp_path):
    long_name = "x" * 31
    est = _load(tmp_path, rows=(
        "| main | SPEC-developer | native |",
        "| main | SPEC-developer | ai |",
        "| main | SPEC-developer+ai | ai |",
        "| second | ROLE-001 | fast |",
        "| third | SPEC-developer | ai |",
        f"| {long_name} | SPEC-developer | ai |",
    ), costs=("| COST-001 | Hosting | one-off | first | 5 | 5 | 5 | price | main, gone |",))
    lines = {row.scenario: row.line for row in reversed(est.scenario_rows)}
    messages = [message for _, message in structure_problems(est, tmp_path)]
    assert messages == [
        "main / SPEC-developer: listed more than once",
        "main / SPEC-developer+ai: Specialisation must be a known SPEC- code without an ending",
        "second / ROLE-001: Specialisation must be a known SPEC- code without an ending",
        "second / ROLE-001: Mode must be one of without-ai | ai | native",
        f"'{long_name}': a scenario name has 1 to 30 characters without '|' and ','",
        "at most 3 scenarios, this file has 4",
        "scenario 'main': SPEC-analyst has no mode",
        "scenario 'second': SPEC-analyst has no mode",
        "scenario 'second': SPEC-developer has no mode",
        "scenario 'third': SPEC-analyst has no mode",
        f"scenario '{long_name}': SPEC-analyst has no mode",
        "COST-001: unknown scenario 'gone'",
    ]
    problems = dict((message, line) for line, message in structure_problems(est, tmp_path))
    assert problems["at most 3 scenarios, this file has 4"] is None
    assert problems["scenario 'second': SPEC-developer has no mode"] == lines["second"]
    assert problems["COST-001: unknown scenario 'gone'"] == est.costs[0].line


# AC-57
def test_ac_57_cost_names_a_scenario_without_the_section(tmp_path):
    est = _load(tmp_path, rows=())
    assert [message for _, message in structure_problems(est, tmp_path)] == [
        "COST-002: unknown scenario 'main'", "COST-003: unknown scenario 'by hand'"]


# AC-57
def test_ac_57_scenarios_table_without_a_column(tmp_path):
    result = _load(tmp_path, rows=("| main | SPEC-developer |",), header="| Scenario | Specialisation |")
    assert isinstance(result, CheckResult) and result.check_id == "estimate.format"


# AC-57
@pytest.mark.parametrize("name, valid", [("main", True), ("by hand", True), ("x" * 30, True), ("", False),
                                         (" main", False), ("a,b", False), ("a|b", False), ("x" * 31, False)])
def test_ac_57_valid_name(name, valid):
    assert valid_name(name) is valid
