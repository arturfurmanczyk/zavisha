"""The Excel workbook of an estimate, with live formulas.

Formulas use only cell references, `+ - *`, `SUM`, `SUMIFS` and `IF(ISNUMBER(cell), expression, "text")`. The workbook
holds rates, so it is confidential. No rate or amount goes into an exception message.
"""
from __future__ import annotations

from decimal import Decimal

from .estimate_changes import TOTAL, compute_changes
from .estimate_money import Amount, cost_names, labour, other_costs, round_change, shown_missing
from .estimate_paths import is_estimate_path
from .estimate_people import specialisations
from .estimate_rates import RateSet
from .estimate_spec import COST_KINDS, KINDS, RELEASES, Estimate, Range, parse_number
from .i18n import text

_FIRST_ROLE_ROW = 5  # Rates: years, hours per day, an empty row and the header stand above
_SUMMARY_HEADER_ROW = 10
_HEADER_HEIGHT = 32  # two lines
_SCOPES = (*RELEASES, "all")
_CODES = frozenset((*KINDS, *COST_KINDS, *RELEASES))
_MEASURES = ("one_off", "yearly", "total", "own_hours", "business_hours", "yearly_hours")
_INPUT_COLOUR = "FFF2CC"
_PROPOSED_COLOUR = "F8CBAD"
_HOURS_FORMAT = "#,##0.00"
_MONEY_FORMAT = "#,##0"
_DEFAULT_HOURS_PER_DAY = Decimal(8)
_ZERO_RANGE = Range(Decimal(0), Decimal(0), Decimal(0))


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _quoted(title: str) -> str:
    return "'" + title.replace("'", "''") + "'"


def _put_text(ws, row: int, column: int, value: str):
    """A text cell. It is always typed as a string, so that text from the project never becomes a formula."""
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Alignment

    cell = ws.cell(row=row, column=column)
    value = ILLEGAL_CHARACTERS_RE.sub("", value)
    if value:
        cell.value = value
        cell.data_type = "s"
        cell.alignment = Alignment(horizontal="left", indent=1)  # kept apart from a number in the column before
    return cell


def _put(ws, row: int, column: int, value, number_format: str | None = None):
    """A number or a formula of the program."""
    cell = ws.cell(row=row, column=column, value=value)
    if number_format:
        cell.number_format = number_format
    return cell


def _fill(cell, colour: str) -> None:
    from openpyxl.styles import PatternFill

    cell.fill = PatternFill(fill_type="solid", start_color=colour, end_color=colour)


def _header(ws, row: int, titles: list[str]) -> None:
    from openpyxl.styles import Alignment, Font

    for column, title in enumerate(titles, start=1):
        cell = _put_text(ws, row, column, title)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="left", vertical="top", indent=1, wrap_text=True)
    ws.row_dimensions[row].height = _HEADER_HEIGHT


def _layout(ws, widths: tuple[int, ...], freeze: str) -> None:
    from openpyxl.utils import get_column_letter

    for column, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(column)].width = width
    ws.freeze_panes = freeze
    ws.page_setup.orientation = "landscape"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


def _rates_sheet(ws, est: Estimate, rates: RateSet | None, t) -> dict[str, str]:
    """Fill the Rates sheet; returns the address of the rate of every role in the effort table."""
    try:
        per_day = parse_number(est.context.get("Hours per day", ""))
    except ValueError:
        per_day = _DEFAULT_HOURS_PER_DAY
    for row, label, value in ((1, t("years"), est.running_years), (2, t("hours_per_day"), per_day)):
        _put_text(ws, row, 1, label)
        _fill(_put(ws, row, 2, value), _INPUT_COLOUR)
    _header(ws, _FIRST_ROLE_ROW - 1, [t("role"), t("rate")])
    cells: dict[str, str] = {}
    for row, role in enumerate(sorted({_bare(e.role) for e in est.effort}), start=_FIRST_ROLE_ROW):
        _put_text(ws, row, 1, t.names.get(role, role))  # the name of a specialisation
        rate = None if rates is None else rates.rates.get(role)
        if rate is None:
            cell = _put_text(ws, row, 2, t.no_data)
        else:
            cell = _put(ws, row, 2, rate, "#,##0.00")
        _fill(cell, _INPUT_COLOUR)
        cells[role] = f"B{row}"
    _layout(ws, (28, 16), f"A{_FIRST_ROLE_ROW}")
    return cells


def _hours_sheet(ws, est: Estimate, rates: RateSet | None, rate_cells: dict[str, str], rates_title: str,
                 t) -> dict[tuple[str, bool], list[str]]:
    """One row per effort row; returns the cost cells without a rate, per (release, yearly)."""
    _header(ws, 1, [t(k) for k in ("id", "name", "kind", "release", "role", "hours_low", "hours_likely",
                                   "hours_high", "status", "rate", "cost_low", "cost_likely", "cost_high")])
    items = {_bare(i.id): i for i in est.items}
    unknown: dict[tuple[str, bool], list[str]] = {}
    for row, effort in enumerate(est.effort, start=2):
        role, item_id = _bare(effort.role), _bare(effort.item)
        hours = effort.hours()
        if hours is None:
            raise ValueError(f"hours of {role} / {item_id} cannot be read")
        item = items.get(item_id)
        kind, release = (_bare(item.kind), _bare(item.release)) if item else ("", "")
        confirmed = _bare(effort.status) == "confirmed"
        for column, value in ((1, item_id), (2, item.name if item else ""), (3, t.code(kind)),
                              (4, t.code(release)), (5, t.names.get(role, role)),
                              (9, t("confirmed" if confirmed else "proposed"))):
            _put_text(ws, row, column, value)
        for column, value in zip((6, 7, 8), (hours.low, hours.likely, hours.high)):
            _fill(_put(ws, row, column, value, _HOURS_FORMAT), _INPUT_COLOUR)
        source = f"{rates_title}!{rate_cells[role]}"
        # The guard is needed: a plain reference to an emptied cell is 0 in Excel, as if the work were free.
        _put(ws, row, 10, f'=IF(ISNUMBER({source}), {source}, "{t.no_data}")', "#,##0.00")
        for column, hours_column in zip((11, 12, 13), ("F", "G", "H")):
            _put(ws, row, column, f'=IF(ISNUMBER(J{row}), {hours_column}{row}*J{row}, "{t.no_data}")', _MONEY_FORMAT)
        if not confirmed:
            for column in (1, 2, 3, 4, 5, 9, 10, 11, 12, 13):
                _fill(ws.cell(row=row, column=column), _PROPOSED_COLOUR)
        if item and (rates is None or rates.rates.get(role) is None) and hours != _ZERO_RANGE:
            unknown.setdefault((release, kind == "maintenance"), []).append(f"K{row}")
    _layout(ws, (10, 40, 16, 12, 12, 19, 19, 19, 34, 12, 19, 19, 19), "A2")
    return unknown


def _costs_sheet(ws, est: Estimate, t) -> dict[tuple[str, bool], list[str]]:
    """The cost table; returns the cells of costs without an amount, per (release, yearly)."""
    _header(ws, 1, [t(k) for k in ("id", "name", "kind", "release", "low", "likely", "high", "source")])
    unknown: dict[tuple[str, bool], list[str]] = {}
    for row, cost in enumerate(est.costs, start=2):
        kind, release = _bare(cost.kind), _bare(cost.release)
        for column, value in ((1, _bare(cost.id)), (2, cost.name), (3, t.code(kind)), (4, t.code(release)),
                              (8, cost.source)):
            _put_text(ws, row, column, value)
        amount = cost.amount()
        for column, name in zip((5, 6, 7), ("low", "likely", "high")):
            if amount is None:
                cell = _put_text(ws, row, column, t.no_data)
            else:
                cell = _put(ws, row, column, getattr(amount, name), _MONEY_FORMAT)
            _fill(cell, _INPUT_COLOUR)
        if amount is None:
            unknown.setdefault((release, kind == "yearly"), []).append(f"E{row}")
    _layout(ws, (12, 40, 12, 12, 14, 19, 14, 40), "A2")
    return unknown


class _Terms:
    """The terms of the workbook in the content language."""

    def __init__(self, lang: str, names: dict[str, str]) -> None:
        self.lang = lang
        self.names = names
        self.no_data = text("estimate.no_data", lang)

    def __call__(self, key: str) -> str:
        return text(f"estimate.xlsx.{key}", self.lang)

    def code(self, value: str) -> str:
        """A kind or release as the sheets show it; SUMIFS criteria must use the same word."""
        return self(f"code_{value}") if value in _CODES else value

    def missing(self, ids: tuple[str, ...], difference: bool = False) -> str:
        bound = "" if difference else f"{self('at_least')}, "
        return f"{bound}{self('without')}: {shown_missing(ids, self.names)}"


def _summary_sheet(ws, est: Estimate, rates: RateSet | None, titles: dict[str, str],
                   unknown_hours: dict[tuple[str, bool], list[str]],
                   unknown_costs: dict[tuple[str, bool], list[str]], t) -> None:
    from openpyxl.styles import Alignment

    hours_title, costs_title = _quoted(titles["hours"]), _quoted(titles["costs"])
    years_cell = f"{_quoted(titles['rates'])}!B1"
    amounts = _bare(est.context.get("Amounts", "")).lower()
    info = (("estimated", est.context.get("Estimated", "")), ("round", est.round),
            ("date", str(est.art.meta.get("date", ""))), ("currency", _bare(est.currency)),
            ("amounts", t(amounts) if amounts in ("net", "gross") else amounts), ("years", f"={years_cell}"))
    for row, (key, value) in enumerate(info, start=1):
        _put_text(ws, row, 1, t(key))
        if key in ("round", "years"):
            _put(ws, row, 2, value).alignment = Alignment(horizontal="left", indent=1)
        else:
            _put_text(ws, row, 2, value)
    for row, key, colour in ((7, "input_note", _INPUT_COLOUR), (8, "proposed_note", _PROPOSED_COLOUR)):
        _fill(_put_text(ws, row, 1, t(key)), colour)
    _header(ws, _SUMMARY_HEADER_ROW, [t(k) for k in ("scope", "measure", "low", "likely", "high", "note")])

    def row_of(scope: str, measure: str) -> int:
        return _SUMMARY_HEADER_ROW + 1 + _SCOPES.index(scope) * len(_MEASURES) + _MEASURES.index(measure)

    def sumifs(sheet: str, column: str, count: int, criteria: list[tuple[str, str]]) -> str:
        last = max(count + 1, 2)
        parts = [f"{sheet}!{column}2:{column}{last}"]
        parts += [f'{sheet}!{where}2:{where}{last}, "{wanted}"' for where, wanted in criteria]
        return f"SUMIFS({', '.join(parts)})"

    def hours(column: str, release: str, kind: str | None = None) -> str:
        criteria = [("D", t.code(release))] + ([("C", t.code(kind))] if kind else [])
        return sumifs(hours_title, column, len(est.effort), criteria)

    def formula(scope: str, measure: str, index: int) -> str:
        column = "CDE"[index]
        if measure == "total":
            one_off, yearly = (f"{column}{row_of(scope, m)}" for m in ("one_off", "yearly"))
            # SUM reads a `no data` cell as nothing, where `+` would give an error.
            return f"SUM({one_off}:{one_off}) + SUM({yearly}:{yearly})*{years_cell}"
        if scope == "all":
            return " + ".join(f"SUM({column}{row_of(r, measure)}:{column}{row_of(r, measure)})" for r in RELEASES)
        cost, hour, price = "KLM"[index], "FGH"[index], "EFG"[index]
        if measure in ("one_off", "yearly"):
            other = sumifs(costs_title, price, len(est.costs),
                           [("D", t.code(scope)), ("C", t.code("yearly" if measure == "yearly" else "one-off"))])
            if measure == "yearly":
                return f"{hours(cost, scope, 'maintenance')} + {other}"
            return f"{hours(cost, scope)} - {hours(cost, scope, 'maintenance')} + {other}"
        if measure == "own_hours":
            return (f"{hours(hour, scope)} - {hours(hour, scope, 'maintenance')}"
                    f" - {hours(hour, scope, 'business-time')}")
        return hours(hour, scope, "maintenance" if measure == "yearly_hours" else "business-time")

    def money(scope: str, yearly: bool) -> Amount:
        return labour(est, rates, scope, yearly) + other_costs(est, scope, yearly)

    def without_value(scope: str, measure: str) -> list[str]:
        """The cells behind the missing values of one total."""
        releases = RELEASES if scope == "all" else (scope,)
        kinds = (False, True) if measure == "total" else (measure == "yearly",)
        found: list[str] = []
        for title, cells in ((hours_title, unknown_hours), (costs_title, unknown_costs)):
            found += [f"{title}!{c}" for r in releases for y in kinds for c in cells.get((r, y), [])]
        return found

    for scope in _SCOPES:
        for measure in _MEASURES:
            row = row_of(scope, measure)
            _put_text(ws, row, 1, t(scope))
            _put_text(ws, row, 2, t(measure))
            amount = None
            if measure == "total":
                one_off, yearly = money(scope, False), money(scope, True)
                years = est.running_years
                running = Range(yearly.value.low * years, yearly.value.likely * years, yearly.value.high * years)
                amount = one_off + Amount(running, yearly.missing)
            elif measure in ("one_off", "yearly"):
                amount = money(scope, measure == "yearly")
            for index in range(3):
                expression = formula(scope, measure, index)
                # A total with nothing known shows `no data`, not 0, until one of its values is filled in.
                if amount is not None and amount.missing and amount.value == _ZERO_RANGE:
                    cells = without_value(scope, measure)
                    expression = f'IF(ISNUMBER({cells[0]}), {expression}, "{t.no_data}")'
                _put(ws, row, 3 + index, f"={expression}", _HOURS_FORMAT if amount is None else _MONEY_FORMAT)
            if amount is not None and amount.missing:
                _put_text(ws, row, 6, t.missing(amount.missing))
    _layout(ws, (28, 38, 16, 19, 16, 60), f"A{_SUMMARY_HEADER_ROW + 1}")


def _changes_sheet(ws, est: Estimate, rates: RateSet | None, previous: tuple[Estimate, RateSet | None], t) -> None:
    old, old_rates = previous

    def term(key: str) -> str:
        return text(f"estimate.{key}", t.lang)

    _header(ws, 1, [term("change"), term("item_or_cost"), term("difference"), term("unit"), term("cause")])
    causes = {(_bare(c.change), _bare(c.item)): c.cause for c in est.changes}
    row = 1
    for row, change in enumerate(compute_changes(old, est), start=2):
        item = t(change.item) if change.change == TOTAL else change.item
        difference = t.no_data if change.difference == "no data" else change.difference
        unit = term("unit_hours" if change.unit == "h" else "unit_price")
        cause = causes.get((change.change, change.item), "")
        for column, value in enumerate((term(change.change), item, difference, unit, cause), start=1):
            _put_text(ws, row, column, value)

    split = round_change(old, old_rates, est, rates)
    _header(ws, row + 2, ["", t("low"), t("likely"), t("high"), t("note")])
    for line, key in enumerate(("scope", "rates"), start=row + 3):
        amount = split[key]
        _put_text(ws, line, 1, term(f"change_{key}"))
        unknown = bool(amount.missing) and amount.value == _ZERO_RANGE
        for column, value in enumerate((amount.value.low, amount.value.likely, amount.value.high), start=2):
            if unknown:
                _put_text(ws, line, column, t.no_data)
            else:
                _put(ws, line, column, value, _MONEY_FORMAT)
        note = t("by_program")
        if amount.missing:
            note = f"{note}; {t.missing(amount.missing, difference=True)}"
        _put_text(ws, line, 5, note)
    _layout(ws, (40, 18, 22, 16, 60), "A2")


def build_workbook(est: Estimate, rates: RateSet | None, lang: str,
                   previous: tuple[Estimate, RateSet | None] | None = None):
    """An `openpyxl.Workbook` of one round; `previous` adds the sheet of changes since that round.

    Past work has its own first sheet and no sheet of changes.
    Raises ValueError when hours cannot be read or a rate set does not fit the estimate."""
    import openpyxl

    from . import estimate_past_xlsx  # it imports the helpers of this module

    if est.past_work:
        previous = None
    estimates = [est] + ([previous[0]] if previous else [])
    path = est.path.resolve()
    root = path.parents[3] if is_estimate_path(path) else None
    t = _Terms(lang, {**specialisations(root, lang), **cost_names(*estimates)})
    keys = ["summary", "hours", "costs", "rates"] + (["changes"] if previous else [])
    titles = {key: t(f"sheet_{key}") for key in keys}
    wb = openpyxl.Workbook()
    wb.active.title = titles["summary"]
    sheets = {"summary": wb.active}
    for key in keys[1:]:
        sheets[key] = wb.create_sheet(titles[key])

    rate_cells = _rates_sheet(sheets["rates"], est, rates, t)
    unknown_hours = _hours_sheet(sheets["hours"], est, rates, rate_cells, _quoted(titles["rates"]), t)
    unknown_costs = _costs_sheet(sheets["costs"], est, t)
    if est.past_work:
        estimate_past_xlsx.summary_sheet(sheets, est, rates, titles, t)
    else:
        _summary_sheet(sheets["summary"], est, rates, titles, unknown_hours, unknown_costs, t)
    if previous:
        _changes_sheet(sheets["changes"], est, rates, previous, t)
    wb.calculation.fullCalcOnLoad = True
    return wb
