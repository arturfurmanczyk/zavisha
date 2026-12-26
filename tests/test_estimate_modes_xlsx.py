"""General and own rates in the workbook, and a first sheet that keeps to the main scenario. Proves AC-65."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from zavisha_core.artifact import Artifact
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


def estimate(tmp_path: Path, codes: tuple[str, ...], modes: tuple[str, ...] = (), past: bool = False,
             second_cost: bool = False) -> Estimate:
    """Row n has the code n and n/2n/4n hours. `modes` gives one scenario per mode word, the first is the main one."""
    path = tmp_path / "project" / "knowledge" / "estimates" / "demo" / "estimate-r1.md"
    items = [WorkItem(f"WI-{n:03}", "Form", "build", "first", (), "done", 1) for n in range(1, len(codes) + 1)]
    effort = []
    for n, code in enumerate(codes, start=1):
        hours = f"{n} / {2 * n} / {4 * n}"
        effort.append(Effort(code, f"WI-{n:03}", hours, "reason", hours, "confirmed", "ROLE-001", 1))
    costs = [Cost("COST-001", "licence", "one-off", "first", "10", "20", "30", "offer", 1)]
    if second_cost:
        costs.append(Cost("COST-002", "tool", "one-off", "first", "1000", "2000", "3000", "offer", 1, ("s2",)))
    context = {"Estimated": "Portal", "Currency": "PLN", "Amounts": "net", "Hours per day": "8"}
    if past:
        context.update({"Basis": "past work", "Covered": "all", "Last commit": "0ab3e6a5"})
    rows = [ScenarioRow(f"s{n}", DEV, mode, 1) for n, mode in enumerate(modes, start=1)]
    return Estimate(path=path, art=Artifact(path, {"date": "2026-01-02"}, "", {}), context=context, items=items,
                    effort=effort, costs=costs, coverage=[], not_estimated=[], feedback=[], changes=[], totals=[],
                    scenario_rows=rows)


def rate_set(rates: dict[str, str | None]) -> RateSet:
    values = {code: None if value is None else Decimal(value) for code, value in rates.items()}
    return RateSet("base", dt.date(2026, 1, 1), "PLN", "net", values)


def saved(tmp_path: Path, est: Estimate, rates: RateSet | None, lang: str = "en"):
    path = tmp_path / "estimate.xlsx"
    build_workbook(est, rates, lang).save(path)
    results = check_workbook(path, est, rates)
    assert [(r.status, r.message) for r in results] == [
        (CheckStatus.PASSED, "the formulas give the totals of the program")]
    return openpyxl.load_workbook(path)


def term(key: str, lang: str = "en") -> str:
    return text(f"estimate.xlsx.{key}", lang)


# AC-65
def test_ac65_general_rate_only(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path, (DEV, AI)), rate_set({DEV: "100"}))

    ws = wb["Rates"]
    assert [ws[f"{c}4"].value for c in "ABC"] == [term("role"), term("rate_general"), term("rate_ai")]
    assert (ws["A5"].value, ws["B5"].value, ws["C5"].value, ws["A6"].value) == ("developer", 100, None, None)
    assert [wb["Hours"][f"E{r}"].value for r in (2, 3)] == ["developer", "developer (with AI's help)"]
    assert evaluate(wb)["Hours", "J3"] == 100


# AC-65
def test_ac65_own_rate(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path, (DEV, NATIVE)), rate_set({DEV: "100", NATIVE: "150"}))

    assert [wb["Rates"][f"{c}4"].value for c in "BC"] == [term("rate_general"), term("rate_native")]
    assert wb["Rates"]["C5"].value == 150
    assert wb["Hours"]["E3"].value == "developer (AI-Native)"
    assert wb["Hours"]["J3"].value == (
        "=IF(ISNUMBER('Rates'!C5), 'Rates'!C5, IF(ISNUMBER('Rates'!B5), 'Rates'!B5, \"no data\"))")
    assert evaluate(wb)["Hours", "J3"] == 150


# AC-65
def test_ac65_own_no_data(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path, (DEV, AI)), rate_set({DEV: "100", AI: None}))

    assert wb["Rates"]["C5"].value is None
    assert evaluate(wb)["Hours", "J3"] == 100


# AC-65
def test_ac65_no_rates_then_numbers_typed_in(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path, (DEV, AI)), None)
    assert evaluate(wb)["Hours", "J3"] == "no data"

    wb["Rates"]["B5"].value = 100
    assert [evaluate(wb)["Hours", f"J{r}"] for r in (2, 3)] == [100, 100]

    wb["Rates"]["C5"].value = 150
    assert [evaluate(wb)["Hours", f"J{r}"] for r in (2, 3)] == [100, 150]


# AC-65
def test_ac65_two_scenarios_of_requirements(tmp_path: Path) -> None:
    est = estimate(tmp_path, (DEV, AI), ("without-ai", "ai"), second_cost=True)
    rates = rate_set({DEV: "100", AI: "150"})
    wb = saved(tmp_path, est, rates)

    total = options(view(est), rates)["first"]["total"].value
    assert [evaluate(wb)["Summary", f"{c}13"] for c in "CDE"] == [total.low, total.likely, total.high]
    assert total.likely == 220
    hours, costs = wb["Hours"], wb["Other costs"]
    assert [hours[f"{c}1"].value for c in "RS"] == [f"{term('in_scenario')} s1", f"{term('in_scenario')} s2"]
    assert [hours[f"{c}{r}"].value for c in "RS" for r in (2, 3)] == ["yes", None, None, "yes"]
    assert [costs[f"{c}{r}"].value for c in "MN" for r in (2, 3)] == ["yes", None, "yes", "yes"]
    assert hours.column_dimensions["R"].hidden and costs.column_dimensions["M"].hidden
    assert hours["E2"].value == "developer (without AI)"


# AC-65
def test_ac65_main_total_follows_only_its_own_rate(tmp_path: Path) -> None:
    est = estimate(tmp_path, (NATIVE, AI), ("ai", "native"))
    est.costs.clear()
    wb = saved(tmp_path, est, None)
    before = evaluate(wb)["Summary", "D13"]

    wb["Rates"]["D5"].value = 100  # the own rate of the second scenario
    assert evaluate(wb)["Summary", "D13"] == before
    wb["Rates"]["C5"].value = 10  # the own rate of the main scenario: 4 likely hours
    assert evaluate(wb)["Summary", "D13"] == 40


# AC-65
def test_ac65_two_scenarios_of_past_work(tmp_path: Path) -> None:
    est = estimate(tmp_path, (DEV, AI), ("ai", "without-ai"), past=True, second_cost=True)
    rates = rate_set({DEV: "100", AI: "150"})
    wb = saved(tmp_path, est, rates)

    ws, values = wb["Summary"], evaluate(wb)
    totals = [r for r in range(11, ws.max_row + 1) if ws[f"A{r}"].value == "Total"]
    total = options(view(est), rates)["first"]["total"].value
    assert len(totals) == 2
    for row in totals:
        assert [values["Summary", f"{c}{row}"] for c in "EFG"] == [total.low, total.likely, total.high]
    assert ws["A11"].value == "developer (with AI's help)"


# AC-65
def test_ac65_no_modes_keeps_the_header(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path, (DEV,)), rate_set({DEV: "100"}))

    assert [c.value for c in wb["Rates"][4]] == [term("role"), "Rate"]
    assert wb["Hours"]["J2"].value == "=IF(ISNUMBER('Rates'!B5), 'Rates'!B5, \"no data\")"
    assert wb["Hours"]["R1"].value is None and wb["Other costs"]["M1"].value is None


# AC-65
def test_ac65_polish(tmp_path: Path) -> None:
    est = estimate(tmp_path, (DEV, AI), ("without-ai", "ai"))
    wb = saved(tmp_path, est, rate_set({DEV: "100"}), "pl")

    ws = wb[term("sheet_rates", "pl")]
    assert [ws[f"{c}4"].value for c in "BC"] == [term("rate_general", "pl"), term("rate_ai", "pl")]
    assert ws["A5"].value == "programista"
    hours = wb[term("sheet_hours", "pl")]
    assert [hours[f"E{r}"].value for r in (2, 3)] == ["programista (bez AI)", "programista (z pomocą AI)"]
    assert hours["R1"].value == f"{term('in_scenario', 'pl')} s1"


# AC-65: a fallback that reads two different cells is not a form the check knows.
@pytest.mark.parametrize("formula", [
    "=IF(ISNUMBER('Rates'!C5), 'Rates'!B5, IF(ISNUMBER('Rates'!B5), 'Rates'!B5, \"no data\"))",
    "=IF(ISNUMBER('Rates'!C5), 'Rates'!C5, IF(ISNUMBER('Rates'!B5), 'Rates'!C5, \"no data\"))",
])
def test_ac65_wrong_fallback_fails(tmp_path: Path, formula: str) -> None:
    est = estimate(tmp_path, (DEV, AI))
    rates = rate_set({DEV: "100", AI: "150"})
    wb = build_workbook(est, rates, "en")
    wb["Hours"]["J3"].value = formula
    wb.save(tmp_path / "estimate.xlsx")

    results = check_workbook(tmp_path / "estimate.xlsx", est, rates)

    assert [r.status for r in results] == [CheckStatus.FAILED]
    assert "Hours!J3" in results[0].message
