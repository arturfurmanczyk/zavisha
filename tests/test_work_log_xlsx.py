"""The Excel report of one period (AC-50): saved, reopened, recalculated from its formulas and checked."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from zavisha_core.estimate_rates import RateSet
from zavisha_core.estimate_xlsx_check import evaluate
from zavisha_core.results import CheckStatus
from zavisha_core.work_log_report import report_data
from zavisha_core.work_log_spec import WorkLog, load_work_log
from zavisha_core.work_log_xlsx import build_workbook, check_report_workbook

DRAFT = {"en": "DRAFT, the period is not closed", "pl": "WERSJA ROBOCZA, okres niezamknięty"}
NO_DATA = {"en": "no data", "pl": "brak danych"}
SHEETS = {"en": ["Summary", "Work", "Rates"], "pl": ["Podsumowanie", "Prace", "Stawki"]}

ENTRIES = [
    ("WL-002", "2026-12-03", "Second task", "SPEC-developer", "2.5", "yes", "", ""),
    ("WL-001", "2026-12-01", "First task (WL-099, ROLE-001)", "SPEC-tester", "1.5", "yes", "", ""),
    ("WL-003", "2026-11-20", "Old task", "SPEC-developer", "3", "yes", "", "yes"),
    ("WL-004", "2026-12-05", "Fix of hours", "SPEC-developer", "-1", "yes", "WL-010", ""),
    ("WL-005", "2026-12-02", "Internal talk", "SPEC-developer", "4", "no", "", ""),
]


def _log(root: Path, name: str = "2026-12", entries=ENTRIES, amounts: str = "no", pool: str = "none",
         closed: bool = False, totals: str = "") -> WorkLog:
    path = root / "knowledge" / "work-log" / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    settings = {"Period": name, "Pool hours": pool, "Warn at": "80", "Step": "0.5", "Carry over": "yes",
                "Currency": "PLN", "Amounts in report": amounts, "Rate set": "client",
                "Client rates confirmed": "yes", "Last commit covered": "none"}
    status = "approved" if closed else "draft"
    body = (f"---\nartifact: work-log\nstatus: {status}\n---\n# Work log\n\n"
            "<!-- section: settings -->\n## Settings\n\n| Field | Value |\n|---|---|\n"
            + "".join(f"| {k} | {v} |\n" for k, v in settings.items())
            + "\n<!-- section: entries -->\n## Entries\n\n"
            "| ID | Date | Work | Specialisation | Hours | Billed | Corrects | Earlier | Evidence |\n"
            "|---|---|---|---|---|---|---|---|---|\n"
            + "".join("| " + " | ".join(e) + " | proof |\n" for e in entries)
            + "\n<!-- section: totals -->\n## Totals\n\n| Line | Specialisation | Hours |\n|---|---|---|\n" + totals)
    path.write_bytes(body.encode("utf-8"))
    log = load_work_log(path)
    assert isinstance(log, WorkLog), log
    return log


def _previous(root: Path) -> WorkLog:
    entries = [("WL-010", "2026-11-10", "Earlier work", "SPEC-developer", "6", "yes", "", "")]
    return _log(root, "2026-11", entries, pool="10", closed=True,
                totals="| carried over | | 0 |\n| used | | 6 |\n")


def _rates(**rates: str) -> RateSet:
    return RateSet("client", dt.date(2026, 1, 1), "PLN", "net",
                   {f"SPEC-{k}": Decimal(v) for k, v in rates.items()})


def _saved(report, lang: str, tmp_path: Path) -> Path:
    path = tmp_path / "report.xlsx"
    build_workbook(report, lang).save(path)
    return path


def _passed(path: Path, report) -> None:
    results = check_report_workbook(path, report)
    assert [(r.check_id, r.status) for r in results] == [("work-log.workbook", CheckStatus.PASSED)], results


def _row(ws, label: str) -> int:
    return next(r for r in range(1, ws.max_row + 1) if ws.cell(row=r, column=1).value == label)


# AC-50
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac50_rows_and_sums_without_amounts(tmp_path, lang):
    previous = _previous(tmp_path)
    log = _log(tmp_path)
    report = report_data(tmp_path, log, [previous, log], None, lang)
    path = _saved(report, lang, tmp_path)
    _passed(path, report)

    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == SHEETS[lang][:2]
    summary, work = wb.worksheets
    assert summary["C1"].value == DRAFT[lang]
    assert summary.oddHeader.center.text == DRAFT[lang]
    assert summary["H1"].value == 0 and summary.column_dimensions["H"].hidden
    assert [work.cell(row=r, column=5).value for r in range(2, 6)] == [3, 1.5, 2.5, -1]
    assert [work.cell(row=r, column=8).value for r in range(2, 6)] == ["earlier", "work", "work", "correction"]
    assert work.column_dimensions["G"].hidden and work.column_dimensions["H"].hidden
    assert work["G1"].value and work["H1"].value
    assert "2026-11-10" in work["F5"].value
    values = evaluate(wb)
    total = _row(summary, {"en": "Total", "pl": "Razem"}[lang])
    assert summary[f"B{total}"].data_type == "f"
    assert values[summary.title, f"B{total}"] == Decimal("6")
    assert [values[summary.title, f"B{total + i}"] for i in (2, 3, 4)] == [4, 3, -1]
    assert summary.max_row == total + 4  # no pool rows


# AC-50
def test_ac50_not_billed_rows_are_listed_and_never_counted(tmp_path):
    log = _log(tmp_path)
    report = report_data(tmp_path, log, [log], None, "en", include_not_billed=True)
    path = _saved(report, "en", tmp_path)
    _passed(path, report)

    work = openpyxl.load_workbook(path)["Work"]
    assert work["C4"].value == "Internal talk"
    assert work["F4"].value == "not billed"
    assert work["G4"].value is None and work["H4"].value is None


# AC-50
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac50_amounts_are_live_formulas(tmp_path, lang):
    log = _log(tmp_path, amounts="yes")
    report = report_data(tmp_path, log, [log], _rates(developer="100", tester="200"), lang)
    path = _saved(report, lang, tmp_path)
    _passed(path, report)

    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == SHEETS[lang]
    summary, work, _ = wb.worksheets
    title = SHEETS[lang][2]
    assert work["G2"].value == f'=IF(ISNUMBER(\'{title}\'!B2), E2*\'{title}\'!B2, "{NO_DATA[lang]}")'
    total = _row(summary, {"en": "Total", "pl": "Razem"}[lang])
    assert summary[f"C{total}"].value == f"=SUM(C4:C{total - 1})"
    assert summary["B4"].value.startswith("=SUMIFS(")
    assert NO_DATA[lang] in summary["C4"].number_format
    assert evaluate(wb)[summary.title, f"C{total}"] == Decimal("750")


# AC-50
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac50_missing_rate_gives_no_data_and_a_partial_sum(tmp_path, lang):
    log = _log(tmp_path, amounts="yes")
    report = report_data(tmp_path, log, [log], _rates(developer="100"), lang)
    path = _saved(report, lang, tmp_path)
    _passed(path, report)

    wb = openpyxl.load_workbook(path)
    summary = wb.worksheets[0]
    values = evaluate(wb)
    total = _row(summary, {"en": "Total", "pl": "Razem"}[lang])
    assert values[summary.title, f"C{total}"] == Decimal("450")
    assert values[SHEETS[lang][1], "G3"] == NO_DATA[lang]
    sentence = {"en": "There is no rate for: tester.", "pl": "Brak stawki dla: tester."}[lang]
    assert any(str(summary.cell(row=r, column=1).value).startswith(sentence)
               for r in range(1, summary.max_row + 1))


# AC-50
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac50_pool_with_carry_over_and_hours_above_it(tmp_path, lang):
    previous = _previous(tmp_path)
    entries = [("WL-011", "2026-12-01", "Big task", "SPEC-developer", "15", "yes", "", "")]
    log = _log(tmp_path, entries=entries, pool="10", amounts="yes")
    report = report_data(tmp_path, log, [previous, log], _rates(developer="10"), lang)
    path = _saved(report, lang, tmp_path)
    _passed(path, report)

    wb = openpyxl.load_workbook(path)
    summary = wb.worksheets[0]
    row = _row(summary, {"en": "Agreed", "pl": "Uzgodnione"}[lang])
    assert (summary[f"B{row}"].value, summary[f"B{row + 1}"].value) == (10, 4)
    assert summary[f"B{row + 3}"].value == f"=MAX(B{row} + B{row + 1} - B{row + 2}, H1)"
    assert summary[f"B{row + 4}"].value == f"=MAX(B{row + 2} - B{row} - B{row + 1}, H1)"
    values = evaluate(wb)
    assert [values[summary.title, f"B{row + i}"] for i in (2, 3, 4)] == [15, 0, 1]


# AC-50
def test_ac50_closed_period_has_no_draft_mark(tmp_path):
    log = _log(tmp_path, closed=True, totals="| carried over | | 0 |\n")
    report = report_data(tmp_path, log, [log], None, "en")
    path = _saved(report, "en", tmp_path)
    _passed(path, report)

    summary = openpyxl.load_workbook(path)["Summary"]
    assert summary["C1"].value is None
    assert not summary.oddHeader.center.text


# AC-50
def test_ac50_period_without_entries(tmp_path):
    log = _log(tmp_path, entries=[], amounts="yes")
    report = report_data(tmp_path, log, [log], _rates(), "en")
    _passed(_saved(report, "en", tmp_path), report)


# AC-50
@pytest.mark.parametrize("cell, damaged", [("B6", "=SUM(B4:B4)"), ("B6", 6), ("B4", "=SUM(H1:H1)"),
                                           ("B6", "=UNKNOWN(B4)")])
def test_ac50_checker_fails_on_a_damaged_formula(tmp_path, cell, damaged):
    log = _log(tmp_path)
    report = report_data(tmp_path, log, [log], None, "en")
    path = _saved(report, "en", tmp_path)
    wb = openpyxl.load_workbook(path)
    wb["Summary"][cell].value = damaged
    wb.save(path)

    results = check_report_workbook(path, report)

    assert results and all(r.status == CheckStatus.FAILED and r.check_id == "work-log.workbook" for r in results)


# AC-50
def test_ac50_checker_reports_an_unreadable_file(tmp_path):
    log = _log(tmp_path)
    report = report_data(tmp_path, log, [log], None, "en")
    path = tmp_path / "report.xlsx"
    path.write_bytes(b"not a workbook")

    assert [r.status for r in check_report_workbook(path, report)] == [CheckStatus.ERROR]


# AC-50
def test_ac50_only_the_clients_set_reaches_the_workbook(tmp_path):
    log = _log(tmp_path, amounts="yes")
    rates = _rates(developer="100", analyst="999", architect="888")
    report = report_data(tmp_path, log, [log], rates, "en")
    wb = openpyxl.load_workbook(_saved(report, "en", tmp_path))

    assert [[c.value for c in row] for row in wb["Rates"].iter_rows()] == [
        ["Specialisation", "Rate"], ["developer", 100], ["tester", "no data"]]
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                shown = str(cell.value)
                for forbidden in ("999", "888", "analyst", "architect"):
                    assert forbidden not in shown, f"{ws.title}!{cell.coordinate}"


# AC-50
def test_ac50_a_description_starting_with_equals_stays_text(tmp_path):
    entries = [("WL-001", "2026-12-01", "=1+1", "SPEC-developer", "1", "yes", "", "")]
    log = _log(tmp_path, entries=entries)
    report = report_data(tmp_path, log, [log], None, "en")
    path = _saved(report, "en", tmp_path)
    _passed(path, report)

    cell = openpyxl.load_workbook(path)["Work"]["C2"]
    assert (cell.value, cell.data_type) == ("=1+1", "s")


# AC-50
def test_ac50_evaluator_reads_max_of_two_expressions_only():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append([5, 3, 1, 0])
    ws["A2"] = "=MAX(A1 + B1 - C1, D1)"
    ws["B2"] = "=MAX(C1 - A1, D1)"
    values = evaluate(wb)
    assert (values[ws.title, "A2"], values[ws.title, "B2"]) == (7, 0)

    for refused in ("=MAX(A1:B1)", "=MAX(A1)", "=MAX(A1, B1, C1)", "=MAX(A1,B1)"):
        ws["A2"] = refused
        with pytest.raises(ValueError):
            evaluate(wb)


# AC-50
def test_ac50_ids_in_a_description_stay_out_and_an_entry_without_hours_is_no_data(tmp_path):
    entries = [ENTRIES[1], ("WL-006", "2026-12-04", "Not counted yet", "SPEC-developer", "", "yes", "", "")]
    log = _log(tmp_path, entries=entries, amounts="yes")
    report = report_data(tmp_path, log, [log], _rates(developer="100", tester="200"), "en")
    path = _saved(report, "en", tmp_path)
    _passed(path, report)

    work = openpyxl.load_workbook(path)["Work"]
    assert [work[f"C{r}"].value for r in (2, 3)] == ["First task", "Not counted yet"]
    assert (work["E3"].value, work["G3"].value) == ("no data", None)


# AC-50
def test_ac50_a_correction_that_is_not_billed_keeps_its_date(tmp_path):
    previous = _previous(tmp_path)
    entries = [("WL-011", "2026-12-01", "Fix", "SPEC-developer", "-1", "no", "WL-010", "")]
    log = _log(tmp_path, entries=entries)
    report = report_data(tmp_path, log, [previous, log], None, "en", include_not_billed=True)
    work = openpyxl.load_workbook(_saved(report, "en", tmp_path))["Work"]
    assert work["F2"].value == "correction of 2026-11-10 (not billed)"


# AC-50: the total is right, but it does not follow the hours.
def test_ac50_checker_fails_on_a_total_that_does_not_follow_the_hours(tmp_path):
    log = _log(tmp_path)
    report = report_data(tmp_path, log, [log], None, "en")
    path = _saved(report, "en", tmp_path)
    wb = openpyxl.load_workbook(path)
    wb["Summary"]["J1"].value = 6
    wb["Summary"]["B6"].value = "=SUM(J1:J1)"
    wb.save(path)

    assert ["does not follow" in r.message for r in check_report_workbook(path, report)] == [True]
