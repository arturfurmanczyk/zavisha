"""The workbook of past work: a live summary by specialisation and kind of work. Every test here proves AC-34."""
from __future__ import annotations

import datetime as dt
import json
import re
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from zavisha_core.artifact import Artifact
from zavisha_core.estimate_past_xlsx import expected_cells
from zavisha_core.estimate_rates import RateSet
from zavisha_core.estimate_spec import Cost, Effort, Estimate, WorkItem
from zavisha_core.estimate_xlsx import build_workbook
from zavisha_core.estimate_xlsx_check import check_workbook, evaluate
from zavisha_core.i18n import text
from zavisha_core.results import CheckStatus

DEV, AI, OWN = "SPEC-developer", "SPEC-devops", "SPEC-own"


def estimate(tmp_path: Path, costs: tuple[str, ...] = ("10/20/30",), past: bool = True,
             own_name: str = "=1+1") -> Estimate:
    """DEV: 1/2/4 build and 2/3/5 testing hours; AI: 10/20/30 build; OWN: 1/1/1 testing."""
    root = tmp_path / "project"
    (root / ".zavisha").mkdir(parents=True, exist_ok=True)
    config = ("language: en\nestimate:\n  extra_specialisations:\n"
              f"  - id: {OWN}\n    name: {json.dumps(own_name)}\n")
    (root / ".zavisha" / "config.yml").write_bytes(config.encode("utf-8"))
    path = root / "knowledge" / "estimates" / "demo" / "estimate-r1.md"
    items = [WorkItem("WI-001", "Form", "build", "first", (), "done", 1),
             WorkItem("WI-002", "Checks", "testing", "first", (), "done", 1)]
    effort = [Effort(role, item, hours, "reason", hours, "confirmed", "ROLE-002", 1) for role, item, hours in (
        (DEV, "WI-001", "1 / 2 / 4"), (DEV, "WI-002", "2 / 3 / 5"),
        (AI, "WI-001", "10 / 20 / 30"), (OWN, "WI-002", "1 / 1 / 1"))]
    table = []
    for number, amount in enumerate(costs, start=1):
        low, likely, high = amount.split("/") if "/" in amount else (amount,) * 3
        table.append(Cost(f"COST-{number:03}", "licence", "one-off", "first", low, likely, high, "offer", 1))
    context = {"Estimated": "Portal", "Currency": "PLN", "Amounts": "net", "Hours per day": "8"}
    if past:
        context.update({"Basis": "past work", "Covered": "all", "Last commit": "0ab3e6a5"})
    return Estimate(path=path, art=Artifact(path, {"date": "2026-01-02"}, "", {}), context=context, items=items,
                    effort=effort, costs=table, coverage=[], not_estimated=[], feedback=[], changes=[], totals=[])


def rate_set(**rates: str) -> RateSet:
    ids = {"dev": DEV, "ai": AI, "own": OWN}
    return RateSet("base", dt.date(2026, 1, 1), "PLN", "net", {ids[k]: Decimal(v) for k, v in rates.items()})


ALL = {"dev": "100", "ai": "200", "own": "10"}


def saved(tmp_path: Path, est: Estimate, rates: RateSet | None, lang: str = "en"):
    path = tmp_path / "estimate.xlsx"
    build_workbook(est, rates, lang).save(path)
    results = check_workbook(path, est, rates)
    assert [(r.status, r.message) for r in results] == [
        (CheckStatus.PASSED, "the formulas give the totals of the program")]
    return openpyxl.load_workbook(path)


def rows(wb) -> list[dict]:
    """Every row of the two tables of the first sheet, with the values of its formulas."""
    ws = wb.worksheets[0]
    values = evaluate(wb)
    return [{c: values[ws.title, f"{c}{r}"] for c in "ABCDEFGHI" if (ws.title, f"{c}{r}") in values}
            for r in range(11, ws.max_row + 1)]


def row(wb, label: str, occurrence: int = 0) -> list:
    found = [r for r in rows(wb) if r["A"] == label][occurrence]
    return [found.get(c) for c in "BCDEFGHI"]


# AC-34
def test_ac34_no_rates(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path), None)

    assert [wb["Rates"][f"B{r}"].value for r in (5, 6, 7)] == ["no data"] * 3
    assert row(wb, "developer") == [3, 5, 9, 0, 0, 0, 5, None]
    assert row(wb, "Total") == [14, 26, 40, 10, 20, 30, 26, 0]
    ws = wb["Summary"]
    assert ws["E11"].number_format == '#,##0;-#,##0;"no data"'
    assert ws["H11"].number_format == "#,##0.00;-#,##0.00;;"
    assert ws["I14"].number_format == "0;-0;;"


# AC-34
def test_ac34_some_rates(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path), rate_set(dev="100"))

    assert row(wb, "developer") == [3, 5, 9, 300, 500, 900, 0, None]
    assert row(wb, "Total")[3:] == [310, 520, 930, 21, 0]


# AC-34: a rate deleted in Excel leaves an empty cell; its hours are without a rate again, not free of charge.
def test_ac34_an_emptied_rate_is_a_missing_rate(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path), rate_set(**ALL))
    wb["Rates"]["B5"].value = None  # developer

    assert evaluate(wb)["Hours", "J2"] == "no data"
    assert row(wb, "developer") == [3, 5, 9, 0, 0, 0, 5, None]
    assert row(wb, "Total")[3:] == [2020, 4030, 6040, 5, 0]


# AC-34
def test_ac34_all_rates_layout_and_both_tables(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path), rate_set(**ALL))

    assert wb.sheetnames == ["Summary", "Hours", "Other costs", "Rates"]
    ws = wb["Summary"]
    assert [ws[f"A{r}"].value for r in range(1, 7)] == [
        "What is estimated", "Date", "Currency", "Amounts", "Covered", "Last commit covered"]
    assert [ws[f"B{r}"].value for r in range(1, 7)] == ["Portal", "2026-01-02", "PLN", "net", "all", "0ab3e6a5"]
    assert ws["C1"].value is None
    assert [c.value for c in ws[10]] == [c.value for c in ws[17]]
    assert [ws[f"A{r}"].value for r in range(11, 22)] == [
        "developer", "administrator / DevOps", "=1+1", "Other costs", "Total", None, "Group",
        "build", "testing", "Other costs", "Total"]
    total = [14, 26, 40, 2320, 4530, 6940, 0, 0]
    assert row(wb, "Total") == total and row(wb, "Total", 1) == total
    assert row(wb, "build")[:3] == [11, 22, 34]
    assert row(wb, "testing")[:3] == [3, 4, 6]
    hours, costs = wb["Hours"], wb["Other costs"]
    assert (hours["E2"].value, hours["N2"].value) == ("developer", DEV)
    assert hours["O2"].value == '=IF(ISNUMBER(J2), G2, "")' and hours["P2"].value == "=G2 - SUM(O2:O2)"
    assert costs["I2"].value == 1 and costs["K2"].value == "=I2 - SUM(J2:J2)"
    for sheet, columns in ((hours, "NOP"), (costs, "IJK")):
        assert all(sheet.column_dimensions[c].hidden and sheet[f"{c}1"].value for c in columns)


# AC-34
def test_ac34_codes_are_summed_separately(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path), rate_set(**ALL))

    assert row(wb, "developer")[:3] == [3, 5, 9]
    assert row(wb, "administrator / DevOps")[:3] == [10, 20, 30]


# AC-34
def test_ac34_unpriced_cost(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path, costs=("10/20/30", "no data")), rate_set(**ALL))

    assert row(wb, "Other costs")[3:] == [10, 20, 30, None, 1]
    assert row(wb, "Total")[7] == 1


# AC-34
def test_ac34_no_costs(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path, costs=()), rate_set(**ALL))

    assert row(wb, "Other costs")[3:] == [0, 0, 0, None, 0]


# AC-34
def test_ac34_polish(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path), None, "pl")

    assert wb.sheetnames == ["Podsumowanie", "Godziny", "Inne koszty", "Stawki"]
    assert wb["Podsumowanie"]["A10"].value == "Pozycja"
    assert wb["Podsumowanie"]["E11"].number_format.endswith('"brak danych"')
    assert row(wb, "programista")[:3] == [3, 5, 9]
    assert row(wb, "budowa")[:3] == [11, 22, 34]
    assert row(wb, "Razem")[6] == 26
    assert text("estimate.xlsx.past_draft", "pl") == "ROBOCZE, godziny niepotwierdzone"


# AC-34
@pytest.mark.parametrize("covered, lang, shown", [
    ("everything", "pl", "całość"),
    ("everything", "en", "everything"),
    ("folder: src/portal", "pl", "folder: src/portal"),
    ("period: 2026-01-01 to 2026-03-31", "pl", "okres: 2026-01-01 do 2026-03-31"),
    ("period: 2026-01-01 to 2026-03-31", "en", "period: 2026-01-01 to 2026-03-31"),
    ("the order form", "pl", "the order form"),
    ("everything but the reports", "pl", "everything but the reports"),
    ("period: spring to the end of May", "pl", "period: spring to the end of May"),
])
def test_ac34_covered_scope_is_in_the_language_of_the_file(tmp_path: Path, covered: str, lang: str,
                                                           shown: str) -> None:
    est = estimate(tmp_path)
    est.context["Covered"] = covered

    wb = saved(tmp_path, est, None, lang)

    assert wb.worksheets[0]["B5"].value == shown
    assert est.context["Covered"] == covered


# AC-34
@pytest.mark.parametrize("name", ["=SUM(A1)", 'the "best" one'])
def test_ac34_own_specialisation_name_is_text(tmp_path: Path, name: str) -> None:
    wb = saved(tmp_path, estimate(tmp_path, own_name=name), rate_set(**ALL))

    for cell in (wb["Summary"]["A13"], wb["Rates"]["A7"], wb["Hours"]["E5"]):
        assert (cell.value, cell.data_type) == (name, "s")


# AC-34
def test_ac34_names_in_an_estimate_of_requirements(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path, past=False), rate_set(ai="200", own="10"))

    assert (wb["Rates"]["A5"].value, wb["Hours"]["E2"].value) == ("developer", "developer")
    assert wb["Hours"]["N1"].value is None
    notes = [c.value for c in wb["Summary"]["F"] if c.value]
    assert "at least, without: SPEC-developer (developer)" in notes


# AC-34
def test_ac34_expected_cells(tmp_path: Path) -> None:
    cells = expected_cells(estimate(tmp_path), rate_set(dev="100"))

    assert (cells["C11"], cells["F11"], cells["H11"], cells["H12"]) == (5, 500, 0, 20)


# AC-34
def test_ac34_rate_filled_in_later_is_followed(tmp_path: Path) -> None:
    wb = saved(tmp_path, estimate(tmp_path), None)
    wb["Rates"]["B5"].value = 100

    assert row(wb, "developer")[3:7] == [300, 500, 900, 0]


# AC-34
@pytest.mark.parametrize("sheet, address, value", [
    ("Summary", "B11", '=SUMIFS(\'Hours\'!F2:F5, \'Hours\'!N2:N5, "SPEC-devops")'),
    ("Summary", "C15", 26),
    ("Summary", "H11", "=B11"),
    ("Hours", "P2", "=G2"),
    ("Other costs", "K2", "=I2"),
])
def test_ac34_broken_formula_fails(tmp_path: Path, sheet: str, address: str, value) -> None:
    est = estimate(tmp_path, costs=("no data",))
    wb = build_workbook(est, None, "en")
    wb[sheet][address].value = value
    wb.save(tmp_path / "estimate.xlsx")

    results = check_workbook(tmp_path / "estimate.xlsx", est, None)

    assert results and all(r.status is CheckStatus.FAILED for r in results)
    assert any("Summary!" in r.message for r in results)
    assert not any(re.search(r"\b[0-9]{3,}\b", r.message) for r in results)
