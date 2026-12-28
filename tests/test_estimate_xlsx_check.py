from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from zavisha_core.artifact import Artifact
from zavisha_core.estimate_rates import RateSet
from zavisha_core.estimate_spec import Cost, Effort, Estimate, WorkItem
from zavisha_core.estimate_xlsx import build_workbook
from zavisha_core.estimate_xlsx_check import check_workbook, evaluate
from zavisha_core.results import CheckStatus


def item(item_id: str, kind: str, release: str) -> WorkItem:
    return WorkItem(item_id, "work", kind, release, (), "source", 1)


def effort(role: str, item_id: str, hours: str) -> Effort:
    return Effort(role, item_id, hours, "reason", "", "proposed", "", 1)


def cost(cost_id: str, kind: str, amount: str) -> Cost:
    low, likely, high = amount.split("/") if "/" in amount else (amount,) * 3
    return Cost(cost_id, "licence", kind, "first", low, likely, high, "offer", 1)


def estimate(later: bool = True, costs: bool = True, unknown_cost: bool = False) -> Estimate:
    items = [item("WI-001", "build", "first"), item("WI-002", "maintenance", "first"),
             item("WI-003", "business-time", "first")]
    rows = [effort("ROLE-001", "WI-001", "1 / 2 / 4"), effort("ROLE-002", "WI-003", "1 / 1 / 2"),
            effort("ROLE-001", "WI-002", "1 / 1 / 1")]
    table = [cost("COST-001", "one-off", "10/20/30"), cost("COST-002", "yearly", "1/2/3")] if costs else []
    if later:
        items.append(item("WI-004", "build", "later"))
        rows.append(effort("ROLE-002", "WI-004", "1 / 2 / 3"))
    if unknown_cost:
        table.append(cost("COST-003", "one-off", "no data"))
    path = Path("estimate-r1.md")
    context = {"Estimated": "Portal", "Currency": "PLN", "Amounts": "net", "Running years": "2", "Hours per day": "8"}
    return Estimate(path=path, art=Artifact(path, {"date": "2026-01-02"}, "", {}), context=context, items=items,
                    effort=rows, costs=table, coverage=[], not_estimated=[], feedback=[], changes=[], totals=[])


def rate_set(first: str | None = "100", second: str | None = "200") -> RateSet:
    rates = {"ROLE-001": None if first is None else Decimal(first),
             "ROLE-002": None if second is None else Decimal(second)}
    return RateSet("base", dt.date(2026, 1, 1), "PLN", "net", rates)


def saved(tmp_path: Path, est: Estimate, rates: RateSet | None, lang: str = "en", damage=None) -> Path:
    path = tmp_path / "estimate.xlsx"
    build_workbook(est, rates, lang).save(path)
    if damage:
        wb = openpyxl.load_workbook(path)
        damage(wb)
        wb.save(path)
    return path


# AC-17
@pytest.mark.parametrize("lang", ["en", "pl"])
@pytest.mark.parametrize("est, rates", [
    (estimate(), rate_set()),
    (estimate(later=False), rate_set()),
    (estimate(costs=False), rate_set()),
    (estimate(unknown_cost=True), rate_set(second=None)),
    (estimate(), None),
])
def test_ac_17_good_workbook_passes(tmp_path: Path, lang: str, est: Estimate, rates: RateSet | None) -> None:
    results = check_workbook(saved(tmp_path, est, rates, lang), est, rates)

    assert [(r.check_id, r.status) for r in results] == [("estimate.workbook", CheckStatus.PASSED)]


def shifted_rate(wb) -> None:
    wb["Hours"]["J2"].value = "='Rates'!B6"


def shifted_row(wb) -> None:
    wb["Hours"]["L2"].value = '=IF(ISNUMBER(J3), G3*J3, "no data")'


def short_range(wb) -> None:
    for row in wb["Summary"].iter_rows(min_row=11, min_col=3, max_col=5):
        for cell in row:
            cell.value = re.sub(r":([CDFGHKLM])5\b", r":\g<1>4", cell.value)


def number_for_total(wb) -> None:
    wb["Summary"]["C11"].value = 310


def number_for_rate(wb) -> None:
    wb["Hours"]["J2"].value = 100


def wrong_criterion(wb) -> None:
    cell = wb["Summary"]["C11"]
    cell.value = cell.value.replace('"first"', '"frist"')


# AC-17
@pytest.mark.parametrize("damage, named", [
    (shifted_rate, "Summary!"),
    (shifted_row, "Summary!"),
    (short_range, "Summary!"),
    (number_for_total, "Summary!C11"),
    (number_for_rate, "Hours!J2"),
    (wrong_criterion, "Summary!C11"),
])
def test_ac_17_damaged_workbook_fails(tmp_path: Path, damage, named: str) -> None:
    results = check_workbook(saved(tmp_path, estimate(), rate_set(), damage=damage), estimate(), rate_set())

    assert results and all(r.status is CheckStatus.FAILED for r in results)
    assert any(named in r.message for r in results)
    # A message names cells, never an amount.
    assert not any(re.search(r"\b[0-9]{3,}\b", r.message) for r in results)


# AC-17
def test_ac_17_unreadable_file(tmp_path: Path) -> None:
    path = tmp_path / "estimate.xlsx"
    path.write_bytes(b"not a workbook")

    assert [r.status for r in check_workbook(path, estimate(), rate_set())] == [CheckStatus.ERROR]


def book(**cells):
    wb = openpyxl.Workbook()
    wb.active.title = "S"
    for address, value in cells.items():
        wb.active[address] = value
    return wb


# AC-17
def test_ac_17_evaluate_forms() -> None:
    wb = book(A1=2, A2="x", A3=3, B1="=SUM(A1:A3)", B2="=A1 + A3*A1 - A1", B3='=IF(ISNUMBER(A2), A2*A1, "none")',
              B4='=SUMIFS(\'S\'!A1:A3, \'S\'!C1:C3, "yes")', C1="Yes", C3="no")

    values = evaluate(wb)

    assert [values["S", f"B{r}"] for r in range(1, 5)] == [5, 6, "none", 2]
    assert values["S", "C2"] is None


# AC-17
@pytest.mark.parametrize("formula", [
    "=A1^A1", "=A2/A1", "=A1/A2", "=1+1", "=MAX(A1:A2)", "=A1+A2", "=A1*A2", "=A2-A1",
    "=A9", "=SUM(A1:A9)", "=Z1", "=B1", "='T'!A1",
    "=SUMIFS(A1:A2)", "=A1 A1",
])
def test_ac_17_evaluate_refuses(formula: str) -> None:
    with pytest.raises(ValueError, match="S!B1"):
        evaluate(book(A1=1, A2="x", B1=formula))
