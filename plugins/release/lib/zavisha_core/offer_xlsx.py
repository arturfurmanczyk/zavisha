"""The private workbook of an offer: how the price came about and what is earned on it, with live formulas, and its
check. It is for the owner only and never reaches the client.

Formulas use only the forms `estimate_xlsx_check.evaluate` reads. No text of the project stands in a formula: rows are
told apart by keys of the program in hidden columns. An emptied yellow cell means `no data`, never 0: a chain of flag
cells carries that into every sum, because `SUM` would leave the text out. No rate or amount goes into an exception or
check message.
"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from .estimate_people import display_name
from .estimate_rates import RateSet, rate_of
from .estimate_spec import Estimate, Range
from .estimate_xlsx import _fill, _layout, _put, _put_text, _quoted
from .estimate_xlsx_check import _same, evaluate
from .i18n import languages, text
from .offer_margin import Margin, remarks
from .offer_price import (FIXED_PRICE, ONCE, YEARLY, OfferPrice, StagePrice, cost_kind, cost_rows, placement, rounded,
                          work_rows)
from .offer_private import PrivateOffer
from .offer_spec import Offer
from .results import CheckResult, CheckStatus

_CHECK_ID = "offer.workbook"
_ZERO = Decimal(0)
_NOTHING = Range(_ZERO, _ZERO, _ZERO)
_KINDS = (ONCE, YEARLY)
_CASES = ("low", "likely", "high")
_HOURS_FORMAT = "#,##0.00"
_MONEY_FORMAT = "#,##0.00"
_PERCENT_FORMAT = "0.0"
_INPUT_COLOUR = "FFF2CC"

# Price sheet: the cells above the table, then the table.
_RESERVE_CELL = "B8"
_STEP_CELL = "B9"
_PRICE_HEADER_ROW = 11
_FIRST_PRICE_ROW = _PRICE_HEADER_ROW + 1
# Hours and Rates sheet: the word `confidential` in row 1, the header in row 2.
_FIRST_DATA_ROW = 3
_FIRST_MARGIN_ROW = 3


def _word(key: str, lang: str) -> str:
    return text(f"offer.xlsx.{key}", lang)


def _head(ws, row: int, titles: list[str]) -> None:
    from openpyxl.styles import Alignment, Font

    for column, title in enumerate(titles, start=1):
        cell = _put_text(ws, row, column, title)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="left", vertical="top", indent=1, wrap_text=True)
    ws.row_dimensions[row].height = 48  # three lines


def _confidential(ws, lang: str) -> None:
    from openpyxl.styles import Font

    _put_text(ws, 1, 1, _word("confidential", lang)).font = Font(bold=True, color="C00000")


def _hide(ws, *columns: str) -> None:
    for column in columns:
        ws.column_dimensions[column].hidden = True


def _ordered(price: OfferPrice) -> list[StagePrice]:
    """The stages in the order of the rows: one-off first, so that each sum has one block of rows."""
    return sorted(price.stages, key=lambda stage: stage.kind != ONCE)


def _own_amounts(private: PrivateOffer, stage: StagePrice) -> bool:
    """Whether the offered price of the stage is the owner's and not the computed one."""
    if private.settings.own_total is not None:
        return stage.kind == ONCE
    return stage.number in private.settings.own_stages


def _sum_rows(price: OfferPrice) -> dict[str, int]:
    """Kind -> row of its sum on the Price sheet, for the kinds that have stages or lines."""
    entries = price.stages or price.lines
    present = [kind for kind in _KINDS if any(e.kind == kind for e in entries)]
    first = _FIRST_PRICE_ROW + len(entries)
    return {kind: first + index for index, kind in enumerate(present)}


def _block_of(entries: list, kind: str) -> tuple[int, int]:
    """First and last row of the entries of a kind, which stand together."""
    rows = [_FIRST_PRICE_ROW + i for i, e in enumerate(entries) if e.kind == kind]
    return rows[0], rows[-1]


def _margin_kinds(price: OfferPrice, margins: dict[str, Margin]) -> list[str]:
    entries = price.stages or price.lines
    return [kind for kind in _KINDS
            if any(e.kind == kind for e in entries) or margins[kind].missing or margins[kind].cost != _NOTHING]


def _margin_rows(price: OfferPrice, margins: dict[str, Margin]) -> dict[str, int]:
    """Kind -> first row of its block on the Margin sheet: the kind, then the header and three cases, or one line that
    says what is missing."""
    found, row = {}, _FIRST_MARGIN_ROW
    for kind in _margin_kinds(price, margins):
        found[kind] = row
        row += 3 if margins[kind].missing else 6
    return found


# --- the rates and the hours ---------------------------------------------------------------------------

def _rates_sheet(ws, codes: list[str], rates: RateSet, own: RateSet | None, with_own: bool, names: dict[str, str],
                 lang: str) -> dict[str, int]:
    """Fill the Rates sheet; returns code -> its row. Column C holds the client's rate, D the own cost."""
    _confidential(ws, lang)
    titles = [_word("column_code", lang), _word("column_name", lang), _word("column_client_rate", lang)]
    _head(ws, 2, titles + ([_word("column_own_rate", lang)] if with_own else []))
    found = {}
    for row, code in enumerate(codes, start=_FIRST_DATA_ROW):
        _put_text(ws, row, 1, code)
        _put_text(ws, row, 2, names[code])
        sets = [(3, rates)] + ([(4, own)] if with_own else [])
        for column, chosen in sets:
            rate = rate_of(chosen, code)
            if rate is None:
                cell = _put_text(ws, row, column, _word("no_data", lang))
            else:
                cell = _put(ws, row, column, rate, _MONEY_FORMAT)
            _fill(cell, _INPUT_COLOUR)
        found[code] = row
    _layout(ws, (28, 34, 22, 22), "A3")
    return found


class _Hours:
    """The sheet of hours: one row per work item and code; the rows that are priced first, by stage."""

    def __init__(self, ws, offer: Offer, est: Estimate, order: list[str], rate_rows: dict[str, int], rates_title: str,
                 with_own: bool, names: dict[str, str], lang: str) -> None:
        no_data = _word("no_data", lang)
        placed = placement(offer, est)
        items = {i.id.strip().strip("*`").strip(): i for i in est.items}
        client = text("offer.docx.client", lang)

        def priced(row) -> bool:
            return not row.client and row.hours != _NOTHING

        rows = sorted(work_rows(offer, est),
                      key=lambda r: (not priced(r), order.index(placed[r.item]), r.item, r.code))
        _confidential(ws, lang)
        titles = [_word(k, lang) for k in ("column_item", "column_name", "column_specialisation", "column_stage",
                                           "column_hours_low", "column_hours", "column_hours_high",
                                           "column_client_rate", "column_labour_low", "column_labour_likely",
                                           "column_labour_high")]
        if with_own:
            titles.append(_word("column_own_rate", lang))
            titles += [f"{_word('column_cost', lang)}, {_word(f'column_{case}', lang).lower()}" for case in _CASES]
        _head(ws, 2, titles)

        self.last = max(_FIRST_DATA_ROW + len(rows) - 1, _FIRST_DATA_ROW)
        self.stage_flags: dict[str, str] = {}  # stage number -> the cell that is a number when every rate is there
        self.kind_flags: dict[str, str] = {}
        ws["T1"] = 0  # the start of both chains
        for line, row in enumerate(rows, start=_FIRST_DATA_ROW):
            item = items[row.item]
            who = names[row.code] if not row.client else f"{names[row.code]} ({client})"
            for column, value in ((1, row.item), (2, item.name), (3, who), (4, placed[row.item])):
                _put_text(ws, line, column, value)
            for column, value in zip((5, 6, 7), (row.hours.low, row.hours.likely, row.hours.high)):
                _put(ws, line, column, value, _HOURS_FORMAT)
            if not priced(row):
                continue
            number = order.index(placed[row.item])
            _put_text(ws, line, 16, f"S{number}")
            _put_text(ws, line, 18, row.kind)
            self._amounts(ws, line, f"{rates_title}!C{rate_rows[row.code]}", "H", ("I", "J", "K"), no_data)
            previous = self.stage_flags.get(placed[row.item], "T1")
            _put(ws, line, 17, f'=IF(ISNUMBER(H{line}), {previous}, "{no_data}")')
            self.stage_flags[placed[row.item]] = f"Q{line}"
            if with_own:
                self._amounts(ws, line, f"{rates_title}!D{rate_rows[row.code]}", "L", ("M", "N", "O"), no_data)
                previous = self.kind_flags.get(row.kind, "T1")
                _put(ws, line, 19, f'=IF(ISNUMBER(L{line}), {previous}, "{no_data}")')
                self.kind_flags[row.kind] = f"S{line}"
        if not rows:
            _put_text(ws, _FIRST_DATA_ROW, 16, "-")  # the ranges of the sums have to exist
        _layout(ws, (12, 40, 28, 9, 14, 16, 14, 14, 16, 18, 16, 14, 16, 18, 16), "A3")
        _hide(ws, "P", "Q", "R", "S", "T")

    @staticmethod
    def _amounts(ws, line: int, source: str, rate_column: str, amount_columns: tuple[str, ...], no_data: str) -> None:
        ws[f"{rate_column}{line}"] = f'=IF(ISNUMBER({source}), {source}, "{no_data}")'
        ws[f"{rate_column}{line}"].number_format = _MONEY_FORMAT
        for column, hours in zip(amount_columns, ("E", "F", "G")):
            cell = ws[f"{column}{line}"]
            cell.value = f'=IF(ISNUMBER({rate_column}{line}), {hours}{line}*{rate_column}{line}, "{no_data}")'
            cell.number_format = _MONEY_FORMAT

    def sumifs(self, title: str, values: str, criteria: str, wanted: str) -> str:
        def column(letter: str) -> str:
            return f"{title}!{letter}{_FIRST_DATA_ROW}:{letter}{self.last}"

        return f'SUMIFS({column(values)}, {column(criteria)}, "{wanted}")'


# --- the price -----------------------------------------------------------------------------------------

def _price_top(ws, offer: Offer, private: PrivateOffer, price: OfferPrice, lang: str) -> None:
    _confidential(ws, lang)
    _put_text(ws, 2, 1, _word("title", lang))
    _put_text(ws, 3, 1, _word("note_values", lang))
    _put_text(ws, 4, 1, _word("note_yellow", lang))
    if any(_own_amounts(private, stage) for stage in price.stages):
        _put_text(ws, 5, 1, _word("note_own_amounts", lang))
    _put_text(ws, 6, 1, _word("currency", lang))
    _put_text(ws, 6, 2, offer.context.get("Currency", "").strip().strip("*`").strip())
    _put_text(ws, 7, 1, _word("amounts", lang))
    amounts = offer.context.get("Amounts", "").strip().strip("*`").strip().lower()
    _put_text(ws, 7, 2, _word(amounts, lang) if amounts in ("net", "gross") else amounts)
    if offer.settlement == FIXED_PRICE:
        for cell, key, value in ((_RESERVE_CELL, "reserve", private.settings.reserve),
                                 (_STEP_CELL, "step", private.settings.step)):
            _put_text(ws, int(cell[1:]), 1, _word(key, lang))
            ws[cell] = value
            ws[cell].number_format = _MONEY_FORMAT
            _fill(ws[cell], _INPUT_COLOUR)


def _stage_table(ws, offer: Offer, private: PrivateOffer, price: OfferPrice, hours: _Hours, hours_title: str,
                 order: list[str], lang: str) -> None:
    no_data = _word("no_data", lang)
    _head(ws, _PRICE_HEADER_ROW, [_word(k, lang) for k in (
        "column_stage", "column_name", "column_kind", "column_hours", "column_labour_low", "column_labour_likely",
        "column_labour_high", "column_included", "column_reserve", "column_computed", "column_offered",
        "column_highest")])
    ws["AA1"], ws["AA2"] = 100, 0
    names = {stage.number: stage.name for stage in offer.stages}
    stages = _ordered(price)
    previous: dict[str, tuple[str, str, str]] = {}  # kind -> the last flag of labour, computed and offered
    for row, stage in enumerate(stages, start=_FIRST_PRICE_ROW):
        key = f"S{order.index(stage.number)}"
        _put_text(ws, row, 1, stage.number)
        _put_text(ws, row, 2, names[stage.number])
        _put_text(ws, row, 3, _word(f"kind_{stage.kind}", lang))
        _put(ws, row, 4, f"={hours.sumifs(hours_title, 'F', 'P', key)}", _HOURS_FORMAT)
        flag = hours.stage_flags.get(stage.number)
        flag = f"{hours_title}!{flag}" if flag else "AA2"
        for column, source in ((5, "I"), (6, "J"), (7, "K")):
            _put(ws, row, column, f'=IF(ISNUMBER({flag}), {hours.sumifs(hours_title, source, "P", key)}, "{no_data}")',
                 _MONEY_FORMAT)
        _put(ws, row, 8, stage.included.likely, _MONEY_FORMAT)
        guarded = (("U", _RESERVE_CELL, f"F{row}"),
                   ("I", f"U{row}", f"U{row}*{_RESERVE_CELL}/AA1"),
                   ("V", f"I{row}", f"F{row} + H{row} + I{row}"),
                   ("W", _STEP_CELL, f"V{row}"),
                   ("J", f"W{row}", f"ROUND(W{row}/{_STEP_CELL}, 0)*{_STEP_CELL}"))
        for column, tested, expression in guarded:
            cell = ws[f"{column}{row}"]
            cell.value = f'=IF(ISNUMBER({tested}), {expression}, "{no_data}")'
            cell.number_format = _MONEY_FORMAT
        ws[f"K{row}"] = stage.price if _own_amounts(private, stage) else f"=J{row}"
        ws[f"K{row}"].number_format = _MONEY_FORMAT
        _put(ws, row, 20, stage.included.high, _MONEY_FORMAT)  # T
        _put(ws, row, 12, f'=IF(ISNUMBER(G{row}), G{row} + T{row}, "{no_data}")', _MONEY_FORMAT)
        flags = []
        for column, tested, before in zip(("X", "Y", "Z"), ("F", "J", "K"),
                                          previous.get(stage.kind, ("AA2", "AA2", "AA2"))):
            ws[f"{column}{row}"] = f'=IF(ISNUMBER({tested}{row}), {before}, "{no_data}")'
            flags.append(f"{column}{row}")
        previous[stage.kind] = tuple(flags)

    for kind, row in _sum_rows(price).items():
        first, last = _block_of(stages, kind)
        labour, computed, offered = previous[kind]
        _put_text(ws, row, 1, _word(f"sum_{kind}", lang))
        _put(ws, row, 4, f"=SUM(D{first}:D{last})", _HOURS_FORMAT)
        _put(ws, row, 8, f"=SUM(H{first}:H{last})", _MONEY_FORMAT)
        for column, flag in (("E", labour), ("F", labour), ("G", labour), ("L", labour), ("I", computed),
                             ("J", computed), ("K", offered)):
            cell = ws[f"{column}{row}"]
            cell.value = f'=IF(ISNUMBER({flag}), SUM({column}{first}:{column}{last}), "{no_data}")'
            cell.number_format = _MONEY_FORMAT
    _layout(ws, (20, 34, 14, 17, 16, 19, 16, 18, 14, 18, 18, 18), f"A{_FIRST_PRICE_ROW}")
    _hide(ws, "T", "U", "V", "W", "X", "Y", "Z", "AA")


def _line_table(ws, offer: Offer, est: Estimate, price: OfferPrice, rate_rows: dict[str, int], rates_title: str,
                names: dict[str, str], lang: str) -> None:
    """Hours worked: a line per code. The likely amount, which the client does not see, stands in a hidden column."""
    no_data = _word("no_data", lang)
    _head(ws, _PRICE_HEADER_ROW, [_word(k, lang) for k in (
        "column_specialisation", "column_kind", "column_rate", "column_hours_low", "column_hours_high",
        "column_amount_low", "column_amount_high")])
    ws["AA2"] = 0
    likely: dict[tuple[str, str], Decimal] = {}
    for row in work_rows(offer, est):
        if not row.client:
            likely[row.code, row.kind] = likely.get((row.code, row.kind), _ZERO) + row.hours.likely
    flags: dict[str, str] = {}
    for row, line in enumerate(price.lines, start=_FIRST_PRICE_ROW):
        _put_text(ws, row, 1, names[line.code])
        _put_text(ws, row, 2, _word(f"kind_{line.kind}", lang))
        source = f"{rates_title}!C{rate_rows[line.code]}"
        ws[f"C{row}"] = f'=IF(ISNUMBER({source}), {source}, "{no_data}")'
        ws[f"C{row}"].number_format = _MONEY_FORMAT
        _put(ws, row, 4, line.low_hours, _HOURS_FORMAT)
        _put(ws, row, 5, line.high_hours, _HOURS_FORMAT)
        _put(ws, row, 21, likely[line.code, line.kind], _HOURS_FORMAT)  # U
        for column, hours in (("F", "D"), ("G", "E"), ("V", "U")):
            ws[f"{column}{row}"] = f'=IF(ISNUMBER(C{row}), ROUND({hours}{row}*C{row}, 0), "{no_data}")'
            ws[f"{column}{row}"].number_format = _MONEY_FORMAT
        ws[f"X{row}"] = f'=IF(ISNUMBER(C{row}), {flags.get(line.kind, "AA2")}, "{no_data}")'
        flags[line.kind] = f"X{row}"

    for kind, row in _sum_rows(price).items():
        first, last = _block_of(list(price.lines), kind)
        _put_text(ws, row, 1, _word(f"sum_{kind}", lang))
        for column in ("D", "E"):
            ws[f"{column}{row}"] = f"=SUM({column}{first}:{column}{last})"
            ws[f"{column}{row}"].number_format = _HOURS_FORMAT
        for column in ("F", "G", "V"):
            ws[f"{column}{row}"] = f'=IF(ISNUMBER({flags[kind]}), SUM({column}{first}:{column}{last}), "{no_data}")'
            ws[f"{column}{row}"].number_format = _MONEY_FORMAT
    _layout(ws, (34, 20, 16, 14, 14, 18, 18), f"A{_FIRST_PRICE_ROW}")
    _hide(ws, "U", "V", "X", "AA")


def _remarks(ws, found: list[str], price: OfferPrice, lang: str) -> None:
    if not found:
        return
    row = max([_FIRST_PRICE_ROW + len(price.stages or price.lines) - 1, *_sum_rows(price).values()]) + 2
    _put_text(ws, row, 1, _word("remarks", lang))
    for line, key in enumerate(found, start=row + 1):
        name, _, number = key.partition(":")
        _put_text(ws, line, 1, text(f"offer.remark.{name}", lang).format(number=number))


# --- the margin ----------------------------------------------------------------------------------------

def _margin_sheet(ws, offer: Offer, est: Estimate, price: OfferPrice, margins: dict[str, Margin], hours: _Hours,
                  price_title: str, hours_title: str, names: dict[str, str], lang: str) -> None:
    no_data = _word("no_data", lang)
    _confidential(ws, lang)
    ws["H1"], ws["H2"] = 100, 0
    costs = [(cost, cost.amount()) for cost, answer in cost_rows(offer, est)
             if answer.treatment in ("included", "internal") and cost.amount() is not None]
    blocks = _margin_rows(price, margins)
    end = max([_FIRST_MARGIN_ROW, *(row + (3 if margins[k].missing else 6) for k, row in blocks.items())])
    header = end
    last_cost = header + len(costs)
    sums = _sum_rows(price)
    fixed = offer.settlement == FIXED_PRICE

    for kind, top in blocks.items():
        _put_text(ws, top, 1, _word(f"kind_{kind}", lang))
        one = margins[kind]
        if one.missing:
            shown = ", ".join(names.get(name, name) for name in one.missing)
            _put_text(ws, top + 1, 1, _word("missing", lang).format(names=shown))
            continue
        _head(ws, top + 1, [_word(f"column_{k}", lang) for k in ("case", "price", "cost", "margin", "percent")])
        flag = hours.kind_flags.get(kind)
        flag = f"{hours_title}!{flag}" if flag else "H2"
        sources = ("K", "K", "K") if fixed else ("F", "V", "G")
        for row, (case, source, hours_column) in enumerate(zip(_CASES, sources, ("M", "N", "O")), start=top + 2):
            _put_text(ws, row, 1, _word(f"column_{case}", lang))
            asked = f"={price_title}!{source}{sums[kind]}" if kind in sums else "=H2"
            _put(ws, row, 2, asked, _MONEY_FORMAT)
            cost = hours.sumifs(hours_title, hours_column, "R", kind)
            if costs:
                column = "BCD"[_CASES.index(case)]
                cost += (f' + SUMIFS({column}{header + 1}:{column}{last_cost}, '
                         f'G{header + 1}:G{last_cost}, "{kind}")')
            _put(ws, row, 3, f'=IF(ISNUMBER({flag}), {cost}, "{no_data}")', _MONEY_FORMAT)
            _put(ws, row, 6, f'=IF(ISNUMBER(B{row}), C{row}, "{no_data}")', _MONEY_FORMAT)  # F
            _put(ws, row, 4, f'=IF(ISNUMBER(F{row}), B{row} - F{row}, "{no_data}")', _MONEY_FORMAT)
            if one.percent is None:
                _put_text(ws, row, 5, no_data)
            else:
                _put(ws, row, 9, f'=IF(ISNUMBER(D{row}), B{row}, "{no_data}")', _MONEY_FORMAT)  # I
                _put(ws, row, 10, f'=IF(I{row}=H2, "", I{row})', _MONEY_FORMAT)  # J: a price of zero has no percent
                _put(ws, row, 5, f'=IF(ISNUMBER(J{row}), ROUND(D{row}*H1/J{row}, 1), "{no_data}")', _PERCENT_FORMAT)

    if costs:
        _head(ws, header, [_word(k, lang) for k in ("column_name", "column_low", "column_likely", "column_high",
                                                     "column_kind")])
        for row, (cost, amount) in enumerate(costs, start=header + 1):
            _put_text(ws, row, 1, cost.name)
            for column, case in enumerate(_CASES, start=2):
                _put(ws, row, column, getattr(amount, case), _MONEY_FORMAT)
            _put_text(ws, row, 5, _word(f"kind_{cost_kind(cost)}", lang))
            _put_text(ws, row, 7, cost_kind(cost))
    _layout(ws, (40, 18, 18, 18, 24), "A2")
    _hide(ws, "F", "G", "H", "I", "J")


# --- the workbook --------------------------------------------------------------------------------------

def build_pricing(offer: Offer, est: Estimate, private: PrivateOffer, price: OfferPrice,
                  margins: dict[str, Margin] | None, rates: RateSet, own: RateSet | None, lang: str):
    """An `openpyxl.Workbook` for the owner: the price, the margin when a set with own costs is named, the hours and
    the rates. `price`, `margins`, `rates` and `own` are those of `offer_price` and `margins`."""
    import openpyxl

    root = offer.path.resolve().parents[3]
    keys = ["price", *(["margin"] if margins is not None else []), "hours", "rates"]
    titles = {key: _word(f"sheet_{key}", lang) for key in keys}
    wb = openpyxl.Workbook()
    wb.active.title = titles["price"]
    sheets = {"price": wb.active}
    for key in keys[1:]:
        sheets[key] = wb.create_sheet(titles[key])

    rows = work_rows(offer, est)
    names = {row.code: display_name(row.code, root, lang) for row in rows}
    priced = sorted({row.code for row in rows if not row.client and row.hours != _NOTHING})
    order = [stage.number for stage in sorted(offer.stages, key=lambda stage: stage.kind != ONCE)]
    with_own = margins is not None
    rate_rows = _rates_sheet(sheets["rates"], priced, rates, own, with_own, names, lang)
    rates_title, hours_title = _quoted(titles["rates"]), _quoted(titles["hours"])
    hours = _Hours(sheets["hours"], offer, est, order, rate_rows, rates_title, with_own, names, lang)

    ws = sheets["price"]
    _price_top(ws, offer, private, price, lang)
    if offer.settlement == FIXED_PRICE:
        _stage_table(ws, offer, private, price, hours, hours_title, order, lang)
    else:
        _line_table(ws, offer, est, price, rate_rows, rates_title, names, lang)
    _remarks(ws, remarks(offer, est, private, price, own), price, lang)
    if margins is not None:
        _margin_sheet(sheets["margin"], offer, est, price, margins, hours, _quoted(titles["price"]), hours_title,
                      names, lang)
    wb.calculation.fullCalcOnLoad = True
    return wb


# --- the check -----------------------------------------------------------------------------------------

def _price_cells(price: OfferPrice, step: Decimal | None) -> dict[str, Decimal]:
    """What the formulas of the Price sheet have to show. `step` is the one written in the sheet."""
    expected: dict[str, Decimal] = {}
    entries = _ordered(price) if price.stages else list(price.lines)

    def values(entry) -> dict[str, Decimal]:
        if price.stages:
            return {"E": entry.labour.low, "F": entry.labour.likely, "G": entry.labour.high,
                    "H": entry.included.likely, "I": entry.reserve, "J": rounded(entry.computed, step),
                    "K": entry.price, "L": entry.labour.high + entry.included.high}
        return {"C": entry.rate, "F": entry.low, "G": entry.high}

    for row, entry in enumerate(entries, start=_FIRST_PRICE_ROW):
        expected.update({f"{column}{row}": value for column, value in values(entry).items()})
    for kind, row in _sum_rows(price).items():
        chosen = [values(entry) for entry in entries if entry.kind == kind]
        for column in chosen[0]:
            if column != "C":
                expected[f"{column}{row}"] = sum((v[column] for v in chosen), _ZERO)
    return expected


def _margin_cells(price: OfferPrice, margins: dict[str, Margin]) -> dict[str, Decimal]:
    expected: dict[str, Decimal] = {}
    for kind, top in _margin_rows(price, margins).items():
        one = margins[kind]
        if one.missing:
            continue
        for row, case in enumerate(_CASES, start=top + 2):
            cost, margin = getattr(one.cost, case), getattr(one.margin, case)
            expected.update({f"B{row}": cost + margin, f"C{row}": cost, f"D{row}": margin})
            if one.percent is not None:
                expected[f"E{row}"] = getattr(one.percent, case)
    return expected


def _problems(workbook, price: OfferPrice, margins: dict[str, Margin] | None) -> list[str]:
    keys = ["price", *(["margin"] if margins is not None else []), "hours", "rates"]
    for lang in languages():
        titles = {key: _word(f"sheet_{key}", lang) for key in keys}
        if workbook.sheetnames[0] == titles["price"]:
            break
    else:
        return ["the first sheet is not the price"]
    if workbook.sheetnames != list(titles.values()):
        return ["the sheets are not those of the offer"]

    step = None
    if price.stages:
        step = workbook[titles["price"]][_STEP_CELL].value
        if not isinstance(step, (int, float, Decimal)) or step <= 0:
            return [f"{titles['price']}!{_STEP_CELL} is not a step"]
        step = Decimal(str(step))
    wanted = {(titles["price"], cell): value for cell, value in _price_cells(price, step).items()}
    if margins is not None:
        wanted.update({(titles["margin"], cell): value for cell, value in _margin_cells(price, margins).items()})

    values = evaluate(workbook)
    problems = []
    for (sheet, cell), value in wanted.items():
        # An amount of the owner and the cost of an included cost are written as numbers.
        written = sheet == titles["price"] and bool(price.stages) and cell[0] in "HK"
        if not written and ((sheet, cell) not in values or workbook[sheet][cell].data_type != "f"):
            problems.append(f"{sheet}!{cell} holds no formula")
        elif not _same(values.get((sheet, cell)), value):
            problems.append(f"{sheet}!{cell} differs from the program")
    return problems


def check_pricing(path: Path, price: OfferPrice, margins: dict[str, Margin] | None) -> list[CheckResult]:
    """Load the saved workbook, recalculate it and compare the price and the margin with the program."""
    import openpyxl

    def result(status: CheckStatus, message: str) -> CheckResult:
        return CheckResult(_CHECK_ID, status, message, str(path))

    try:
        workbook = openpyxl.load_workbook(path)
    except Exception as exc:  # openpyxl raises many kinds of errors for a damaged file
        return [result(CheckStatus.ERROR, f"the workbook cannot be read ({type(exc).__name__})")]
    try:
        problems = _problems(workbook, price, margins)
    except ValueError as exc:
        problems = [str(exc)]
    if problems:
        return [result(CheckStatus.FAILED, problem) for problem in problems]
    return [result(CheckStatus.PASSED, "the formulas give the numbers of the program")]
