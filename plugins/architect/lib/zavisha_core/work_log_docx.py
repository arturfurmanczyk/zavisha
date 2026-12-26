"""The Word file of the report of one period of a work log.

The document holds no id, evidence, hash or file path. It shows rates only for a log that shows amounts.
"""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

from .estimate_docx import _MARKDOWN_RE, _clean, _mark_draft, _space_after_tables, _table
from .estimate_spec import format_number
from .i18n import text
from .work_log_report import Report, Row

if TYPE_CHECKING:
    import docx.document

_CENT = Decimal("0.01")
_NBSP = "\u00a0"
_ID_RE = re.compile(r"\b(?:(?:WL|ROLE|STK)-[0-9]+|SPEC-[a-z][a-z0-9-]*)")
_EMPTY_BRACKETS_RE = re.compile(r"\(\s*[,;/]*\s*\)|\[\s*[,;/]*\s*\]")


def _without_ids(value: str) -> str:
    """A text a person wrote, with the ids taken out."""
    if not _ID_RE.search(value):
        return value
    value = _EMPTY_BRACKETS_RE.sub("", _ID_RE.sub("", value))
    return " ".join(value.split())


def _hours(value: Decimal | None, lang: str) -> str:
    if value is None:
        return text("work_report.no_data", lang)
    shown = format_number(value)
    return shown.replace(".", ",") if lang == "pl" else shown


def _money(value: Decimal | None, lang: str, exact: bool = False) -> str:
    """An amount with two decimals; an `exact` one keeps all it has beyond them, so that a rate multiplies out."""
    if value is None:
        return text("work_report.no_data", lang)
    rounded = value.quantize(_CENT, rounding=ROUND_HALF_UP)
    if exact and rounded != value:
        rounded = value.normalize()
    if rounded == 0:
        rounded = abs(rounded)  # no -0.00
    shown = f"{rounded:,f}".replace(",", _NBSP)
    return shown.replace(".", ",") if lang == "pl" else shown


def _name(name: str, lang: str) -> str:
    """The name of a specialisation; a code without a name is not shown."""
    return text("work_report.no_data", lang) if _ID_RE.fullmatch(name) else name


def _cell(value: str) -> str:
    """A value that is not Markdown, for `_table`, which reads Markdown."""
    return _MARKDOWN_RE.sub(r"\\\g<0>", value)


def _work(row: Row, lang: str) -> str:
    work = _without_ids(row.work)
    if row.corrected_date or row.kind == "correction":
        day = row.corrected_date or text("work_report.no_data", lang)
        work = text("work_report.correction_of", lang).format(date=day, work=work)
    if row.kind == "earlier":
        work = f"{work} ({text('work_report.from_earlier', lang)})"
    elif row.kind == "not billed":
        work = f"{work} ({text('work_report.not_billed', lang)})"
    return work


def _shape(document, widths: tuple[float, ...], numbers: int, total: bool = False) -> None:
    """Give the last table its column widths in centimetres, numbers on the right in the last `numbers` columns, and a
    bold last row when it is a total."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm

    table = document.tables[-1]
    table.autofit = False
    for column, width in zip(table.columns, widths):
        column.width = Cm(width)
    for row in table.rows:
        for index, (cell, width) in enumerate(zip(row.cells, widths)):
            cell.width = Cm(width)
            if index >= len(widths) - numbers:
                cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
    if total:
        for cell in table.rows[-1].cells:
            for run in cell.paragraphs[0].runs:
                run.bold = True


def build_document(report: Report, lang: str) -> docx.document.Document:
    """The report as a Word document; a period that is not closed is marked as a draft."""
    import docx

    def word(key: str) -> str:
        return text(f"work_report.{key}", lang)

    document = docx.Document()

    def line(key: str, value: str) -> None:
        document.add_paragraph(_clean(f"{word(key)}: {value}"))

    title = word("title").format(period=report.period.name)
    document.add_heading(title, level=0)

    line("total_hours", _hours(report.total, lang))
    if report.earlier:
        line("earlier_hours", _hours(report.earlier, lang))
    if report.corrections:
        line("corrections_hours", _hours(report.corrections, lang))

    document.add_heading(word("work_done"), level=1)
    rows = [[word("number"), word("date"), word("work"), word("specialisation"), word("hours")]]
    rows += [[str(r.number), _cell(r.date), _work(r, lang), _cell(_name(r.name, lang)), _hours(r.hours, lang)]
             for r in report.rows]
    _table(document, rows)
    _shape(document, (1.1, 2.4, 6.9, 3.1, 1.9), 1)

    document.add_heading(word("per_specialisation"), level=1)
    head = [word("specialisation"), word("hours")]
    total = [word("total"), _hours(report.total, lang)]
    if report.amounts:
        head += [word("rate"), word("amount")]
        total += ["", _money(report.amount_total, lang)]
    rows = [head]
    for spec in report.specs:
        cells = [_cell(_name(spec.name, lang)), _hours(spec.hours, lang)]
        if report.amounts:
            cells += [_money(spec.rate, lang, exact=True), _money(spec.amount, lang)]
        rows.append(cells)
    _table(document, [*rows, total])
    _shape(document, (6.4, 2.6, 3.2, 3.2) if report.amounts else (6.4, 2.6), len(head) - 1, total=True)
    if report.amounts:
        kind = word("gross" if report.net_or_gross == "gross" else "net")
        document.add_paragraph(word("amounts_are").format(kind=kind, currency=report.currency))
    if report.missing:
        names = ", ".join(_name(name, lang) for name in report.missing)
        document.add_paragraph(_clean(word("missing_rate").format(names=names)))

    state = report.state
    if state.agreed is not None:
        document.add_heading(word("pool"), level=1)
        line("agreed", _hours(state.agreed, lang))
        line("carried_over", _hours(state.carried, lang))
        line("used", _hours(state.used, lang))
        line("above_pool", _hours(state.above, lang))

    _space_after_tables(document)
    if not report.closed:
        _mark_draft(document, word("draft"))

    properties = document.core_properties
    properties.title = title
    for name in ("author", "last_modified_by", "subject", "keywords", "comments", "category", "content_status",
                 "identifier", "language", "version"):
        setattr(properties, name, "")
    return document
