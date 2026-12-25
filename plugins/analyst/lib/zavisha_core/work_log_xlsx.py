"""The Excel workbook of the report of one period of a work log, with live formulas, and its check.

Formulas use only the forms `estimate_xlsx_check.evaluate` reads. The workbook shows rates only for a log that shows
amounts, and only those of the specialisations it bills. No rate or amount goes into an exception or check message.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from .estimate_xlsx import _fill, _header, _layout, _put, _put_text, _quoted
from .estimate_xlsx_check import _same, evaluate
from .i18n import text
from .results import CheckResult, CheckStatus
from .work_log_docx import _name, _without_ids
from .work_log_report import Report, Row

_CHECK_ID = "work-log.workbook"
_ZERO = Decimal(0)
_HOURS_FORMAT = "#,##0.00"
_MONEY_FORMAT = "#,##0.00"
_RATE_FORMAT = "#,##0.00##"
_INPUT_COLOUR = "FFF2CC"
_SUMMARY_HEADER_ROW = 3
_FIRST_SPEC_ROW = 4
_ZERO_CELL = "H1"  # hidden; `MAX` needs a second operand that is a cell


@dataclass(frozen=True)
class _Places:
    """Where the parts of the Summary and the columns of the Work sheet stand."""

    last_spec: int
    total: int
    pool: int | None  # the row of the agreed hours; None without a pool
    sentences: int
    amount: str | None  # column letters of the Work sheet
    code: str
    kind_code: str


def _places(report: Report) -> _Places:
    # Without a specialisation one empty row is left, so that `SUM` has a range that is not its own cell.
    last = _FIRST_SPEC_ROW + max(len(report.specs), 1) - 1
    total = last + 1
    pool = None if report.state.agreed is None else total + 6
    amount, code, kind_code = ("G", "H", "I") if report.amounts else (None, "G", "H")
    return _Places(last, total, pool, total + 6 if pool is None else pool + 6, amount, code, kind_code)


def _keys(report: Report) -> list[str]:
    return ["summary", "work"] + (["rates"] if report.amounts else [])


def _titles(report: Report, lang: str) -> dict[str, str]:
    names = {"summary": "estimate.xlsx.sheet_summary", "work": "work_report.sheet_work",
             "rates": "estimate.xlsx.sheet_rates"}
    return {key: text(names[key], lang) for key in _keys(report)}


def _billed_with_hours(row: Row) -> bool:
    return row.kind != "not billed" and row.hours is not None


def _rates_sheet(ws, report: Report, lang: str) -> dict[str, str]:
    """Fill the Rates sheet; returns the address of the rate of every specialisation."""
    _header(ws, 1, [text("work_report.specialisation", lang), text("work_report.rate", lang)])
    cells: dict[str, str] = {}
    for row, spec in enumerate(report.specs, start=2):
        _put_text(ws, row, 1, _name(spec.name, lang))
        if spec.rate is None:
            cell = _put_text(ws, row, 2, text("work_report.no_data", lang))
        else:
            cell = _put(ws, row, 2, spec.rate, _RATE_FORMAT)
        _fill(cell, _INPUT_COLOUR)
        cells[spec.code] = f"B{row}"
    _layout(ws, (32, 16), "A2")
    return cells


def _kind_words(row: Row, lang: str) -> str:
    if row.kind == "correction" or row.corrected_date:
        day = row.corrected_date or text("work_report.no_data", lang)
        words = text("work_report.kind_correction", lang).format(date=day)
        return words if row.kind == "correction" else f"{words} ({text('work_report.not_billed', lang)})"
    key = {"work": "kind_work", "earlier": "from_earlier", "not billed": "not_billed"}[row.kind]
    return text(f"work_report.{key}", lang)


def _work_sheet(ws, report: Report, lang: str, rate_cells: dict[str, str], rates_title: str) -> None:
    places = _places(report)
    no_data = text("work_report.no_data", lang)
    titles = [text(f"work_report.{k}", lang) for k in ("number", "date", "work", "specialisation", "hours")]
    titles.append(text("estimate.xlsx.kind", lang))
    if report.amounts:
        titles.append(text("work_report.amount", lang))
    titles += [text("estimate.xlsx.code", lang), text("work_report.kind_code", lang)]
    _header(ws, 1, titles)
    for line, row in enumerate(report.rows, start=2):
        _put(ws, line, 1, row.number)
        _put_text(ws, line, 2, row.date)
        _put_text(ws, line, 3, _without_ids(row.work))
        _put_text(ws, line, 4, _name(row.name, lang))
        if row.hours is None:
            _put_text(ws, line, 5, no_data)
        else:
            _fill(_put(ws, line, 5, row.hours, _HOURS_FORMAT), _INPUT_COLOUR)
        _put_text(ws, line, 6, _kind_words(row, lang))
        if row.kind == "not billed":
            continue
        _put_text(ws, line, len(titles) - 1, row.code)
        _put_text(ws, line, len(titles), row.kind)
        if report.amounts and row.hours is not None:
            source = f"{_quoted(rates_title)}!{rate_cells[row.code]}"
            _put(ws, line, 7, f'=IF(ISNUMBER({source}), E{line}*{source}, "{no_data}")', _MONEY_FORMAT)
    widths = (8, 14, 60, 24, 12, 28) + ((16,) if report.amounts else ()) + (20, 14)
    _layout(ws, widths, "A2")
    for column in (places.code, places.kind_code):
        ws.column_dimensions[column].hidden = True


def _summary_sheet(ws, report: Report, lang: str, work_title: str) -> None:
    places = _places(report)
    state = report.state
    last_work = max(len(report.rows) + 1, 2)

    def word(key: str) -> str:
        return text(f"work_report.{key}", lang)

    def column(letter: str) -> str:
        return f"{_quoted(work_title)}!{letter}2:{letter}{last_work}"

    def sumifs(values: str, criteria: str, wanted: str) -> str:
        return f'=SUMIFS({column(values)}, {column(criteria)}, "{wanted}")'

    _put_text(ws, 1, 1, word("title").format(period=report.period.name))
    _put(ws, 1, 8, 0)
    head = [word("specialisation"), word("hours")] + ([word("amount")] if report.amounts else [])
    _header(ws, _SUMMARY_HEADER_ROW, head)
    money = f'{_MONEY_FORMAT};-{_MONEY_FORMAT};"{word("no_data")}"'
    for row, spec in enumerate(report.specs, start=_FIRST_SPEC_ROW):
        _put_text(ws, row, 1, _name(spec.name, lang))
        _put(ws, row, 2, sumifs("E", places.code, spec.code), _HOURS_FORMAT)
        if report.amounts:
            _put(ws, row, 3, sumifs(places.amount, places.code, spec.code), money)
    _put_text(ws, places.total, 1, word("total"))
    _put(ws, places.total, 2, f"=SUM(B{_FIRST_SPEC_ROW}:B{places.last_spec})", _HOURS_FORMAT)
    if report.amounts:
        _put(ws, places.total, 3, f"=SUM(C{_FIRST_SPEC_ROW}:C{places.last_spec})", _MONEY_FORMAT)

    split = (("total_hours", "work"), ("earlier_hours", "earlier"), ("corrections_hours", "correction"))
    for row, (key, kind) in enumerate(split, start=places.total + 2):
        _put_text(ws, row, 1, word("kind_work" if kind == "work" else key))
        _put(ws, row, 2, sumifs("E", places.kind_code, kind), _HOURS_FORMAT)

    if places.pool is not None:
        agreed, carried, used = (f"B{places.pool + i}" for i in range(3))
        values = (("agreed", state.agreed), ("carried_over", state.carried), ("used", f"=B{places.total}"),
                  ("left", f"=MAX({agreed} + {carried} - {used}, {_ZERO_CELL})"),
                  ("above_pool", f"=MAX({used} - {agreed} - {carried}, {_ZERO_CELL})"))
        for row, (key, value) in enumerate(values, start=places.pool):
            _put_text(ws, row, 1, word(key))
            _put(ws, row, 2, value, _HOURS_FORMAT)

    sentences = []
    if report.amounts:
        kind = word("gross" if report.net_or_gross == "gross" else "net")
        sentences.append(word("amounts_are").format(kind=kind, currency=report.currency))
    if report.missing:
        sentences.append(word("missing_rate").format(names=", ".join(_name(n, lang) for n in report.missing)))
    for row, sentence in enumerate(sentences, start=places.sentences):
        _put_text(ws, row, 1, sentence)

    _layout(ws, (40, 16, 40), f"A{_FIRST_SPEC_ROW}")
    ws.column_dimensions["H"].hidden = True


def build_workbook(report: Report, lang: str):
    """An `openpyxl.Workbook` of the report; a period that is not closed is marked as a draft."""
    import openpyxl

    titles = _titles(report, lang)
    wb = openpyxl.Workbook()
    wb.active.title = titles["summary"]
    sheets = {"summary": wb.active}
    for key in _keys(report)[1:]:
        sheets[key] = wb.create_sheet(titles[key])

    rate_cells = _rates_sheet(sheets["rates"], report, lang) if report.amounts else {}
    _work_sheet(sheets["work"], report, lang, rate_cells, titles.get("rates", ""))
    _summary_sheet(sheets["summary"], report, lang, titles["work"])
    if not report.closed:
        draft = text("work_report.draft", lang)
        _put_text(sheets["summary"], 1, 3, draft)
        for ws in sheets.values():
            ws.oddHeader.center.text = draft
    wb.calculation.fullCalcOnLoad = True
    return wb


def _expected(report: Report) -> dict[str, Decimal]:
    """What every formula cell of the Summary has to show."""
    places = _places(report)
    expected: dict[str, Decimal] = {}
    for row, spec in enumerate(report.specs, start=_FIRST_SPEC_ROW):
        expected[f"B{row}"] = spec.hours
        if report.amounts:
            expected[f"C{row}"] = _ZERO if spec.amount is None else spec.amount
    expected[f"B{places.total}"] = report.total
    if report.amounts:
        expected[f"C{places.total}"] = report.amount_total
    for row, value in enumerate((report.work, report.earlier, report.corrections), start=places.total + 2):
        expected[f"B{row}"] = value
    if places.pool is not None:
        for row, value in enumerate((report.state.used, report.state.left, report.state.above), start=places.pool + 2):
            expected[f"B{row}"] = value
    return expected


def _problems(workbook, report: Report) -> list[str]:
    for lang in ("en", "pl"):
        titles = _titles(report, lang)
        if workbook.sheetnames[0] == titles["summary"]:
            break
    else:
        return ["the first sheet is not the summary"]
    if workbook.sheetnames != list(titles.values()):
        return ["the sheets are not those of the report"]

    places = _places(report)
    no_data = text("work_report.no_data", lang)
    wanted: list[tuple[str, str, Decimal | str, bool]] = [  # sheet, cell, value, is a formula
        (titles["summary"], cell, value, True) for cell, value in _expected(report).items()]
    if places.pool is not None:
        wanted += [(titles["summary"], f"B{places.pool}", report.state.agreed, False),
                   (titles["summary"], f"B{places.pool + 1}", report.state.carried, False)]
    rates = {spec.code: spec.rate for spec in report.specs}
    for line, row in enumerate(report.rows, start=2):
        wanted.append((titles["work"], f"E{line}", no_data if row.hours is None else row.hours, False))
        if report.amounts and _billed_with_hours(row):
            rate = rates.get(row.code)
            value = no_data if rate is None else row.hours * rate
            wanted.append((titles["work"], f"{places.amount}{line}", value, True))

    values = evaluate(workbook)
    problems = []
    for sheet, cell, value, formula in wanted:
        if formula and ((sheet, cell) not in values or workbook[sheet][cell].data_type != "f"):
            problems.append(f"{sheet}!{cell} holds no formula")
        elif not _same(values.get((sheet, cell)), value):
            problems.append(f"{sheet}!{cell} differs from the report")
    if problems:
        return problems

    # One more hour in a billed row, in memory only: the total has to follow.
    line = next((n for n, row in enumerate(report.rows, start=2) if _billed_with_hours(row)), None)
    if line is None:
        return []
    cell = workbook[titles["work"]][f"E{line}"]
    old = cell.value
    cell.value = Decimal(str(old)) + 1
    try:
        after = evaluate(workbook)
    finally:
        cell.value = old
    total = f"B{places.total}"
    if not _same(after.get((titles["summary"], total)), report.total + 1):
        return [f"{titles['summary']}!{total} does not follow {titles['work']}!E{line}"]
    return []


def check_report_workbook(path: Path, report: Report) -> list[CheckResult]:
    """Load the saved workbook, recalculate it and compare every total with the report."""
    import openpyxl

    def result(status: CheckStatus, message: str) -> CheckResult:
        return CheckResult(_CHECK_ID, status, message, str(path))

    try:
        workbook = openpyxl.load_workbook(path)
    except Exception as exc:  # openpyxl raises many kinds of errors for a damaged file
        return [result(CheckStatus.ERROR, f"the workbook cannot be read ({type(exc).__name__})")]
    try:
        problems = _problems(workbook, report)
    except ValueError as exc:
        problems = [str(exc)]
    if problems:
        return [result(CheckStatus.FAILED, problem) for problem in problems]
    return [result(CheckStatus.PASSED, "the formulas give the totals of the report")]
