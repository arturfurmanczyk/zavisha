"""The live sheet that compares two or three scenarios. Every test here proves AC-66."""
from __future__ import annotations

import datetime as dt
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from zavisha_core.artifact import Artifact
from zavisha_core.estimate_comparison_xlsx import expected_cells
from zavisha_core.estimate_money import options
from zavisha_core.estimate_rates import RateSet
from zavisha_core.estimate_scenarios import view
from zavisha_core.estimate_spec import Cost, Effort, Estimate, ScenarioRow, WorkItem
from zavisha_core.estimate_xlsx import build_workbook
from zavisha_core.estimate_xlsx_check import check_workbook, evaluate
from zavisha_core.i18n import text
from zavisha_core.results import CheckStatus

DEV = "SPEC-developer"
AI = f"{DEV}+ai"
NATIVE = f"{DEV}+native"
SHEET = "Comparison"


def estimate(tmp_path: Path, modes: tuple[str, ...] = ("without-ai", "ai"), past: bool = False,
             incomplete: bool = False) -> Estimate:
    """WI-001 is built, WI-002 is maintenance. `modes` gives one scenario per mode word, the first is the main one."""
    path = tmp_path / "project" / "knowledge" / "estimates" / "demo" / "estimate-r1.md"
    items = [WorkItem("WI-001", "Form", "build", "first", (), "done", 1),
             WorkItem("WI-002", "Care", "maintenance", "first", (), "done", 1)]
    rows = [(DEV, "WI-001", "1 / 2 / 4"), (DEV, "WI-002", "1 / 1 / 1"), (AI, "WI-001", "1 / 1 / 2"),
            (AI, "WI-002", "1 / 1 / 1"), (NATIVE, "WI-001", "1 / 1 / 1"), (NATIVE, "WI-002", "1 / 1 / 1"),
            ("ROLE-001", "WI-001", "2 / 3 / 4")]
    if incomplete:
        rows.remove((AI, "WI-002", "1 / 1 / 1"))
    effort = [Effort(role, item, hours, "reason", hours, "confirmed", "ROLE-001", 1) for role, item, hours in rows]
    costs = [Cost("COST-001", "licence", "one-off", "first", "10", "20", "30", "offer", 1),
             Cost("COST-002", "hosting", "yearly", "first", "100", "200", "300", "offer", 1)]
    context = {"Estimated": "Portal", "Currency": "PLN", "Amounts": "net", "Hours per day": "8"}
    if past:
        context.update({"Basis": "past work", "Covered": "all", "Last commit": "0ab3e6a5"})
    scenario_rows = [ScenarioRow(f"s{n}", DEV, mode, 1) for n, mode in enumerate(modes, start=1)]
    return Estimate(path=path, art=Artifact(path, {"date": "2026-01-02"}, "", {}), context=context, items=items,
                    effort=effort, costs=costs, coverage=[], not_estimated=[], feedback=[], changes=[], totals=[],
                    scenario_rows=scenario_rows)


def rate_set() -> RateSet:
    return RateSet("base", dt.date(2026, 1, 1), "PLN", "net", {DEV: Decimal(100), "ROLE-001": Decimal(10)})


def saved(tmp_path: Path, est: Estimate, rates: RateSet | None, lang: str = "en"):
    path = tmp_path / "estimate.xlsx"
    build_workbook(est, rates, lang).save(path)
    results = check_workbook(path, est, rates)
    assert [(r.status, r.message) for r in results] == [
        (CheckStatus.PASSED, "the formulas give the totals of the program")]
    return openpyxl.load_workbook(path)


def line(wb, row: int, columns: str = "BCDEFG") -> list:
    values = evaluate(wb)
    return [values[SHEET, f"{c}{row}"] for c in columns]


# AC-66
def test_ac66_two_scenarios(tmp_path: Path) -> None:
    est = estimate(tmp_path)
    wb = saved(tmp_path, est, rate_set())
    ws = wb[SHEET]

    assert wb.sheetnames[1] == SHEET
    assert [ws["B1"].value, ws["B2"].value] == ["PLN", "net"]
    assert [ws["B4"].value, ws["E4"].value] == ["s1 (main scenario)", "s2"]
    assert [ws[f"{c}5"].value for c in "ABCD"] == ["Specialisation", "Low", "Likely", "High"]
    # maintenance and the yearly cost count three times
    assert line(wb, 10) == [4, 6, 9, 4, 5, 7]
    assert line(wb, 12) == [310, 620, 930, 310, 620, 930]
    assert line(wb, 14) == [730, 1150, 1670, 730, 1050, 1470]
    for name, columns in (("s1", "BCD"), ("s2", "EFG")):
        total = options(view(est, name), rate_set())["first"]["total"].value
        assert line(wb, 14, columns) == [total.low, total.likely, total.high]
    assert ws["B14"].number_format == '#,##0;-#,##0;"no data"'


# AC-66
def test_ac66_three_scenarios_name_the_modes(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path, ("without-ai", "ai", "native")), rate_set())
    ws = wb[SHEET]

    assert ws["A6"].value == "developer"
    assert [ws[f"{c}6"].value for c in "BEH"] == ["without AI", "with AI's help", "AI-Native"]
    assert line(wb, 10, "HIJ") == [4, 5, 6]


# AC-66
def test_ac66_a_rate_typed_in_later_moves_the_amounts(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path), None)
    assert line(wb, 11, "CF") == [6, 5]
    assert line(wb, 14) == [310, 620, 930, 310, 620, 930]

    wb["Rates"]["B5"].value = 10  # ROLE-001
    wb["Rates"]["B6"].value = 100  # developer

    assert line(wb, 11, "CF") == [0, 0]
    assert line(wb, 14) == [730, 1150, 1670, 730, 1050, 1470]


# AC-66
def test_ac66_incomplete_scenario(tmp_path: Path) -> None:
    est = estimate(tmp_path, incomplete=True)
    wb = saved(tmp_path, est, rate_set())
    ws = wb[SHEET]

    for row in (9, 10, 14):
        assert [ws[f"{c}{row}"].value for c in "EFG"] == ["incomplete"] * 3
    assert line(wb, 8, "EFG") == [2, 3, 4]
    assert line(wb, 14, "BCD") == [730, 1150, 1670]
    assert expected_cells(est, rate_set())["F14"] == "incomplete"


# AC-66
def test_ac66_one_scenario_has_no_sheet(tmp_path: Path) -> None:
    est = estimate(tmp_path, ("without-ai",))
    wb = saved(tmp_path, est, rate_set())

    assert SHEET not in wb.sheetnames
    assert expected_cells(est, rate_set()) == {}


# AC-66
def test_ac66_past_work(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path, past=True), rate_set())

    assert wb.sheetnames[1] == SHEET
    assert line(wb, 14) == [730, 1150, 1670, 730, 1050, 1470]


# AC-66
def test_ac66_polish(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path), rate_set(), "pl")

    title = text("estimate.xlsx.sheet_comparison", "pl")
    assert wb.sheetnames[1] == title
    assert wb[title]["B6"].value == "bez AI"


# AC-66
def test_ac66_costs_of_one_scenario_and_without_a_price(tmp_path: Path) -> None:
    est = estimate(tmp_path)
    est.costs[0] = replace(est.costs[0], scenarios=("s2",))
    est.costs.append(Cost("COST-003", "agents", "one-off", "first", "no data", "no data", "no data", "offer", 1,
                          ("s2",)))
    wb = saved(tmp_path, est, rate_set())

    assert line(wb, 12) == [300, 600, 900, 310, 620, 930]
    assert line(wb, 13, "CF") == [0, 1]
    assert line(wb, 14, "BCD") == [720, 1130, 1640]


# AC-66
def test_ac66_hours_that_no_rate_reaches_fail_the_check(tmp_path: Path) -> None:
    est = estimate(tmp_path)
    wb = build_workbook(est, None, "en")
    wb["Hours"]["V2"].value = "=G2"  # right while nothing has a rate, wrong afterwards
    wb.save(tmp_path / "estimate.xlsx")

    messages = [r.message for r in check_workbook(tmp_path / "estimate.xlsx", est, None)]

    assert any(f"{SHEET}!C11 is not 0 when everything has a rate" in m for m in messages)


def broken_formula(wb) -> None:
    wb[SHEET]["C14"].value = "=SUM(C12:C12)"


def number_for_incomplete(wb) -> None:
    wb[SHEET]["F14"].value = 1050


def no_sheet(wb) -> None:
    del wb[SHEET]


# AC-66
@pytest.mark.parametrize("damage, incomplete, named", [
    (broken_formula, False, f"{SHEET}!C14"),
    (number_for_incomplete, True, f"{SHEET}!F14"),
    (no_sheet, False, f"sheet {SHEET} is missing"),
])
def test_ac66_damaged_workbook_fails(tmp_path: Path, damage, incomplete: bool, named: str) -> None:
    est = estimate(tmp_path, incomplete=incomplete)
    wb = build_workbook(est, rate_set(), "en")
    damage(wb)
    wb.save(tmp_path / "estimate.xlsx")

    results = check_workbook(tmp_path / "estimate.xlsx", est, rate_set())

    assert results and all(r.status is CheckStatus.FAILED for r in results)
    assert any(named in r.message for r in results)
