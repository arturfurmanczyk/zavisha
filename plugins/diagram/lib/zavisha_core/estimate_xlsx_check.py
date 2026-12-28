"""Recalculate the workbook of an estimate from its formulas and compare it with the totals of the program.

Only the forms that the workbooks of this package write are read: cell references, `+ - * /`, `SUM`, `SUMIFS`,
`MAX(expression, expression)`, `ROUND(expression, digits)` with digits written as a whole number (half away from zero,
as in Excel), `IF(a=b, "", a)`, `IF(ISNUMBER(cell), expression, "text")` and
`IF(ISNUMBER(a), a, IF(ISNUMBER(b), b, "text"))`. Nothing is passed to `eval`. A message names a sheet and a cell, never
an amount.
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from . import estimate_comparison_xlsx as comparison
from . import estimate_market_xlsx as market_rates
from .estimate_calc import hour_totals
from .estimate_market import Market
from .estimate_money import Amount, labour, options, other_costs
from .estimate_past_xlsx import expected_cells, likely_total_cell
from .estimate_people import split_code
from .estimate_rates import RateSet, rate_of
from .estimate_scenarios import scenarios, view
from .estimate_spec import RELEASES, Estimate, Range
from .estimate_xlsx import rate_columns
from .i18n import text
from .results import CheckResult, CheckStatus

_CHECK_ID = "estimate.workbook"
_TOLERANCE = Decimal("0.005")
_ZERO = Decimal(0)

_REF = r"(?:'(?P<sheet>(?:[^']|'')+)'!)?(?P<column>[A-Z]{1,3})(?P<row>[1-9][0-9]*)"
_REF_RE = re.compile(_REF)
_END_RE = re.compile(r":(?P<column>[A-Z]{1,3})(?P<row>[1-9][0-9]*)")
_GUARD_RE = re.compile(r'IF\(ISNUMBER\((?P<cell>[^()"]+)\), (?P<body>.*), "(?P<text>[^"]*)"\)')
_FALLBACK_RE = re.compile(r'IF\(ISNUMBER\((?P<a>[^()"]+)\), (?P<a_again>[^()",]+), '
                          r'IF\(ISNUMBER\((?P<b>[^()"]+)\), (?P<b_again>[^()",]+), "(?P<text>[^"]*)"\)\)')
# Words from two cells of the same sheet, by which number is there. Not for a rate: that has to be the tested cell.
_WORDS_RE = re.compile(r'IF\(ISNUMBER\(([A-Z]{1,3}[0-9]+)\), ([A-Z]{1,3}[0-9]+), '
                       r'IF\(ISNUMBER\(([A-Z]{1,3}[0-9]+)\), ([A-Z]{1,3}[0-9]+), "([^"]*)"\)\)')
# A number from a cell of the same sheet, unless it is the one in the other cell.
_UNLESS_RE = re.compile(r'IF\(([A-Z]{1,3}[0-9]+)=([A-Z]{1,3}[0-9]+), "", ([A-Z]{1,3}[0-9]+)\)')
_STRING_RE = re.compile(r'"([^"]*)"')
_DIGITS_RE = re.compile(r"[0-9]+")
_SPACE_RE = re.compile(r" *")

# The layout of the Summary and of the Hours sheet, as `estimate_xlsx.py` writes it.
_SCOPES = (*RELEASES, "all")
_MEASURES = ("one_off", "yearly", "total", "own_hours", "business_hours", "yearly_hours")
_FIRST_SUMMARY_ROW = 11
_FIRST_HOURS_ROW = 2
_FIRST_ROLE_ROW = 5
_COLUMNS = (("C", "low"), ("D", "likely"), ("E", "high"))

Value = Decimal | str | None


class _Evaluator:
    def __init__(self, workbook) -> None:
        self.sheets = {ws.title: ws for ws in workbook.worksheets}
        # Taken before any cell is read: reading a cell through openpyxl may create it.
        self.bounds = {title: (ws.max_row, ws.max_column) for title, ws in self.sheets.items()}
        self.values: dict[tuple[str, str], Value] = {}
        self.active: set[tuple[str, str]] = set()

    def value(self, title: str, address: str) -> Value:
        key = (title, address)
        if key in self.values:
            return self.values[key]
        if key in self.active:
            raise ValueError(f"circular reference at {title}!{address}")
        cell = self.sheets[title][address]
        raw = cell.value
        if cell.data_type == "f":
            self.active.add(key)
            result = self._formula(title, address, raw)
            self.active.discard(key)
        elif raw is None or isinstance(raw, str):
            result = raw
        elif isinstance(raw, (int, float, Decimal)) and not isinstance(raw, bool):
            result = Decimal(str(raw))
        else:
            raise ValueError(f"unknown kind of value at {title}!{address}")
        self.values[key] = result
        return result

    def _formula(self, title: str, address: str, formula) -> Value:
        where = f"{title}!{address}"
        if not isinstance(formula, str) or not formula.startswith("="):
            raise ValueError(f"unknown formula form at {where}")
        body = formula[1:]
        unless = _UNLESS_RE.fullmatch(body)
        if unless:
            if unless[1] != unless[3]:
                raise ValueError(f"unknown formula form at {where}")
            found, other = (self._single(title, where, _REF_RE.fullmatch(unless[number])) for number in (1, 2))
            return "" if found == other else found
        words = _WORDS_RE.fullmatch(body)
        if words:
            shown = [self.sheets[title][words[number]] for number in (2, 4)]
            if all(cell.data_type == "s" for cell in shown):
                for number in (1, 3):
                    if isinstance(self.value(title, words[number]), Decimal):
                        return self.value(title, words[number + 1])
                return words[5]
        fallback = _FALLBACK_RE.fullmatch(body)
        if fallback:
            first, second = _REF_RE.fullmatch(fallback["a"]), _REF_RE.fullmatch(fallback["b"])
            if not (first and second and fallback["a"] == fallback["a_again"] and fallback["b"] == fallback["b_again"]):
                raise ValueError(f"unknown formula form at {where}")
            for match in (first, second):
                found = self._single(title, where, match)
                if isinstance(found, Decimal):
                    return found
            return fallback["text"]
        guard = _GUARD_RE.fullmatch(body)
        if guard:
            tested = _REF_RE.fullmatch(guard["cell"])
            if not tested:
                raise ValueError(f"unknown formula form at {where}")
            if not isinstance(self._single(title, where, tested), Decimal):
                return guard["text"]
            body = guard["body"]
        result, end = self._sum_of_products(title, where, body, 0)
        if end != len(body):
            raise ValueError(f"unknown formula form at {where}")
        return _ZERO if result is None else result

    def _sum_of_products(self, title: str, where: str, body: str, at: int) -> tuple[Value, int]:
        result, at = self._product(title, where, body, at)
        while body[at:at + 1] in ("+", "-"):
            sign = body[at]
            right, at = self._product(title, where, body, at + 1)
            left, right = _number(result, where), _number(right, where)
            result = left + right if sign == "+" else left - right
        return result, at

    def _product(self, title: str, where: str, body: str, at: int) -> tuple[Value, int]:
        result, at = self._operand(title, where, body, at)
        while body[at:at + 1] in ("*", "/"):
            sign = body[at]
            right, at = self._operand(title, where, body, at + 1)
            left, right = _number(result, where), _number(right, where)
            if sign == "/" and not right:
                raise ValueError(f"division by zero at {where}")
            result = left * right if sign == "*" else left / right
        return result, at

    def _operand(self, title: str, where: str, body: str, at: int) -> tuple[Value, int]:
        """One operand and the position of what follows it, spaces skipped."""
        at = _SPACE_RE.match(body, at).end()
        if body.startswith("SUMIFS(", at):
            result, at = self._sumifs(title, where, body, at + len("SUMIFS("))
        elif body.startswith("SUM(", at):
            values, at = self._range(title, where, body, at + len("SUM("))
            result = sum((v for v in values if isinstance(v, Decimal)), _ZERO)
            at = _expect(body, at, ")", where)
        elif body.startswith("MAX(", at):
            first, at = self._sum_of_products(title, where, body, at + len("MAX("))
            second, at = self._sum_of_products(title, where, body, _expect(body, at, ", ", where))
            result = max(_number(first, where), _number(second, where))
            at = _expect(body, at, ")", where)
        elif body.startswith("ROUND(", at):
            inner, at = self._sum_of_products(title, where, body, at + len("ROUND("))
            digits = _DIGITS_RE.match(body, _expect(body, at, ", ", where))
            if not digits:
                raise ValueError(f"unknown formula form at {where}")
            result = _round(_number(inner, where), int(digits[0]))
            at = _expect(body, digits.end(), ")", where)
        else:
            match = _REF_RE.match(body, at)
            if not match:
                raise ValueError(f"unknown formula form at {where}")
            result, at = self._single(title, where, match), match.end()
        return result, _SPACE_RE.match(body, at).end()

    def _sumifs(self, title: str, where: str, body: str, at: int) -> tuple[Decimal, int]:
        values, at = self._range(title, where, body, at)
        keep = [True] * len(values)
        criteria = 0
        while body.startswith(", ", at):
            tested, at = self._range(title, where, body, at + 2)
            at = _expect(body, at, ", ", where)
            wanted = _STRING_RE.match(body, at)
            if not wanted or len(tested) != len(values):
                raise ValueError(f"unknown formula form at {where}")
            at = wanted.end()
            criteria += 1
            # Excel compares criterion text without regard to case.
            keep = [k and isinstance(v, str) and v.casefold() == wanted[1].casefold() for k, v in zip(keep, tested)]
        if not criteria:
            raise ValueError(f"unknown formula form at {where}")
        at = _expect(body, at, ")", where)
        return sum((v for v, k in zip(values, keep) if k and isinstance(v, Decimal)), _ZERO), at

    def _target(self, title: str, where: str, match: re.Match) -> str:
        name = title if match["sheet"] is None else match["sheet"].replace("''", "'")
        if name not in self.sheets:
            raise ValueError(f"reference to an unknown sheet at {where}")
        return name

    def _single(self, title: str, where: str, match: re.Match) -> Value:
        from openpyxl.utils import column_index_from_string

        name = self._target(title, where, match)
        rows, columns = self.bounds[name]
        if int(match["row"]) > rows or column_index_from_string(match["column"]) > columns:
            raise ValueError(f"reference outside the used cells at {where}")
        return self.value(name, f"{match['column']}{match['row']}")

    def _range(self, title: str, where: str, body: str, at: int) -> tuple[list[Value], int]:
        from openpyxl.utils import column_index_from_string, get_column_letter

        start = _REF_RE.match(body, at)
        if not start:
            raise ValueError(f"unknown formula form at {where}")
        end = _END_RE.match(body, start.end())
        if not end:
            return [self._single(title, where, start)], start.end()
        name = self._target(title, where, start)
        rows, columns = self.bounds[name]
        first_column, last_column = (column_index_from_string(m["column"]) for m in (start, end))
        first_row, last_row = int(start["row"]), int(end["row"])
        # A table without rows is still summed over its row 2, below the header.
        if (first_row > last_row or first_column > last_column or last_row > max(rows, _FIRST_HOURS_ROW)
                or last_column > columns):
            raise ValueError(f"reference outside the used cells at {where}")
        values = [self.value(name, f"{get_column_letter(c)}{r}")
                  for r in range(first_row, last_row + 1) for c in range(first_column, last_column + 1)]
        return values, end.end()


def _number(value: Value, where: str) -> Decimal:
    """An empty cell counts as 0, like in Excel; text does not."""
    if value is None:
        return _ZERO
    if isinstance(value, str):
        raise ValueError(f"arithmetic with text at {where}")
    return value


def _round(value: Decimal, digits: int) -> Decimal:
    """Half away from zero. A number with no more places than asked for stays, so `quantize` cannot overflow."""
    if -value.as_tuple().exponent <= digits:
        return value
    return value.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def _expect(body: str, at: int, wanted: str, where: str) -> int:
    if not body.startswith(wanted, at):
        raise ValueError(f"unknown formula form at {where}")
    return at + len(wanted)


def evaluate(workbook) -> dict[tuple[str, str], Decimal | str | None]:
    """The value of every used cell, by sheet title and cell address. Raises ValueError naming the cell."""
    evaluator = _Evaluator(workbook)
    result: dict[tuple[str, str], Decimal | str | None] = {}
    for title, ws in evaluator.sheets.items():
        rows, columns = evaluator.bounds[title]
        for row in ws.iter_rows(min_row=1, max_row=rows, min_col=1, max_col=columns):
            for cell in row:
                result[title, cell.coordinate] = evaluator.value(title, cell.coordinate)
    return result


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _summary_row(scope: str, measure: str) -> int:
    return _FIRST_SUMMARY_ROW + _SCOPES.index(scope) * len(_MEASURES) + _MEASURES.index(measure)


def _expected(est: Estimate, rates: RateSet | None, no_data: str) -> dict[str, Decimal | str]:
    """What every total cell of the Summary has to show."""
    by_option = options(est, rates)
    expected: dict[str, Decimal | str] = {}
    for scope in _SCOPES:
        if scope in by_option:
            money = by_option[scope]
        else:  # `options` has no `later`, and no `all` when nothing is left for later
            one_off, yearly = (labour(est, rates, scope, y) + other_costs(est, scope, y) for y in (False, True))
            running = Range(*(getattr(yearly.value, name) * est.running_years for _, name in _COLUMNS))
            money = {"one-off": one_off, "yearly": yearly, "total": one_off + Amount(running, yearly.missing)}
        for measure, key in (("one_off", "one-off"), ("yearly", "yearly"), ("total", "total")):
            amount = money[key]
            unknown = amount.missing and all(getattr(amount.value, name) == 0 for _, name in _COLUMNS)
            for column, name in _COLUMNS:
                cell = f"{column}{_summary_row(scope, measure)}"
                expected[cell] = no_data if unknown else getattr(amount.value, name)
    for scope, hours, value in hour_totals(est):
        for column, name in _COLUMNS:
            expected[f"{column}{_summary_row(scope, f'{hours}_hours')}"] = getattr(value, name)
    return expected


def _same(found: Decimal | str | None, wanted: Decimal | str) -> bool:
    if isinstance(wanted, str):
        return found == wanted
    return isinstance(found, Decimal) and abs(found - wanted) < _TOLERANCE


def _moves(workbook, before: dict, sheet: str, address: str, expected: dict[str, Decimal]) -> list[str]:
    """Add 1 to one input cell, in memory only; returns the Summary cells that do not move as expected."""
    cell = workbook[sheet][address]
    old = cell.value
    if cell.data_type == "f" or not isinstance(old, (int, float, Decimal)):
        return [f"{sheet}!{address} is not a number to fill in"]
    cell.value = Decimal(str(old)) + 1
    try:
        after = evaluate(workbook)
    finally:
        cell.value = old
    summary = workbook.sheetnames[0]
    problems = []
    for total, difference in expected.items():
        was, now = before.get((summary, total)), after.get((summary, total))
        if not isinstance(was, Decimal):  # `no data` does not move
            continue
        if not isinstance(now, Decimal) or abs(now - was - difference) >= _TOLERANCE:
            problems.append(f"{summary}!{total} does not follow {sheet}!{address}")
    return problems


def _live(workbook, est: Estimate, rates: RateSet | None, values: dict, titles: dict[str, str]) -> list[str]:
    """Change one hours cell and one rate cell and see that the totals of scope `all` follow."""
    items = {_bare(i.id): i for i in est.items}
    in_main = {id(e) for e in view(est).effort}
    used = []  # (row of the Hours sheet, role, item, likely hours)
    for row, effort in enumerate(est.effort, start=_FIRST_HOURS_ROW):
        item = items.get(_bare(effort.item))
        if id(effort) in in_main and item is not None and _bare(item.release) in RELEASES:
            used.append((row, _bare(effort.role), item, effort.hours().likely))
    if not used:
        return []

    def times(item) -> int:
        return est.running_years if _bare(item.kind) == "maintenance" else 1

    total = f"D{_summary_row('all', 'total')}"
    row, role, item, _ = next((u for u in used if rate_of(rates, u[1]) is not None), used[0])
    measure = {"business-time": "business_hours", "maintenance": "yearly_hours"}.get(_bare(item.kind), "own_hours")
    expected = {f"D{_summary_row('all', measure)}": Decimal(1)}
    rate = rate_of(rates, role)
    if rate is not None:
        expected[total] = rate * times(item)
    problems = _moves(workbook, values, titles["hours"], f"G{row}", expected)

    bases, columns = rate_columns(est)
    taken: dict[tuple[int, str], Decimal] = {}  # (row, column) of a rate cell -> hours that take their rate from it
    for _, code, item, likely in used:
        if rate_of(rates, code) is None:
            continue
        base, mode = split_code(code)
        column = columns[mode] if mode and rates.rates.get(code) is not None else "B"
        cell = (_FIRST_ROLE_ROW + bases.index(base), column)
        taken[cell] = taken.get(cell, _ZERO) + likely * times(item)
    for (number, column), hours in sorted(taken.items()):
        if hours:
            problems += _moves(workbook, values, titles["rates"], f"{column}{number}", {total: hours})
            break
    return problems


def _past_problems(workbook, est: Estimate, rates: RateSet | None, titles: dict[str, str]) -> list[str]:
    """The summary of past work: its values, then that it follows what is filled in later."""
    expected = expected_cells(est, rates)
    summary = workbook[titles["summary"]]
    values = evaluate(workbook)
    problems = [f"{summary.title}!{cell} holds no formula" for cell in expected
                if (summary.title, cell) not in values or summary[cell].data_type != "f"]
    problems += [f"{summary.title}!{cell} differs from the total of the program" for cell, wanted in expected.items()
                 if not _same(values.get((summary.title, cell)), wanted)]
    if problems:
        return problems

    # Every missing rate and price is filled in, in memory only: nothing may be left without one.
    rates_ws, costs_ws = workbook[titles["rates"]], workbook[titles["costs"]]
    inputs = [rates_ws.cell(row=r, column=2) for r in range(_FIRST_ROLE_ROW, rates_ws.max_row + 1)]
    inputs += [costs_ws.cell(row=r, column=c) for r in range(2, len(est.costs) + 2) for c in (5, 6, 7)]
    filled = [(cell, cell.value) for cell in inputs if cell.data_type != "f" and isinstance(cell.value, str)]
    for cell, _ in filled:
        cell.value = 1
    try:
        after = evaluate(workbook)
    finally:
        for cell, old in filled:
            cell.value = old
    problems = [f"{summary.title}!{cell} is not 0 when everything has a rate and a price" for cell in expected
                if cell[0] in "HI" and not _same(after.get((summary.title, cell)), _ZERO)]
    in_main = {id(e) for e in view(est).effort}
    first = next((row for row, e in enumerate(est.effort, start=_FIRST_HOURS_ROW) if id(e) in in_main), None)
    if first is not None:
        problems += _moves(workbook, values, titles["hours"], f"G{first}", {likely_total_cell(est): Decimal(1)})
    return problems


def _comparison_problems(workbook, est: Estimate, rates: RateSet | None, lang: str) -> list[str]:
    """The sheet that compares scenarios: there with two or more, its values, then that rates reach every hour."""
    title = text("estimate.xlsx.sheet_comparison", lang)
    wanted_sheet = len(scenarios(est)) >= 2
    if wanted_sheet != (title in workbook.sheetnames):
        return [f"sheet {title} is missing" if wanted_sheet else f"sheet {title} should not be there"]
    if not wanted_sheet:
        return []
    expected = comparison.expected_cells(est, rates)
    ws = workbook[title]
    values = evaluate(workbook)
    problems = []
    for cell, wanted in expected.items():
        found = values.get((title, cell))
        if isinstance(wanted, str):
            if found != text(f"estimate.xlsx.{wanted}", lang) or ws[cell].data_type == "f":
                problems.append(f"{title}!{cell} does not say that the scenario is incomplete")
        elif found is None or ws[cell].data_type != "f":
            problems.append(f"{title}!{cell} holds no formula")
        elif not _same(found, wanted):
            problems.append(f"{title}!{cell} differs from the total of the program")
    if problems:
        return problems

    # Every missing rate is filled in, in memory only: no hours may be left without one.
    rates_ws = workbook[text("estimate.xlsx.sheet_rates", lang)]
    inputs = [rates_ws.cell(row=r, column=2) for r in range(_FIRST_ROLE_ROW, rates_ws.max_row + 1)]
    filled = [(cell, cell.value) for cell in inputs if cell.data_type != "f" and isinstance(cell.value, str)]
    for cell, _ in filled:
        cell.value = 1
    try:
        after = evaluate(workbook)
    finally:
        for cell, old in filled:
            cell.value = old
    return [f"{title}!{cell} is not 0 when everything has a rate" for cell in comparison.without_rate_cells(est)
            if not _same(after.get((title, cell)), _ZERO)]


def _market_problems(workbook, est: Estimate, rates: RateSet | None, market: Market | None, today: dt.date,
                     lang: str) -> list[str]:
    """The sheet of market rates: there when the market has rates for the estimate, its values, then that an own rate
    typed in later reaches every row."""
    title = text("estimate.xlsx.sheet_market", lang)
    data = market_rates.market_data(est, market, today)
    if (data is not None) != (title in workbook.sheetnames):
        return [f"sheet {title} is missing" if data is not None else f"sheet {title} should not be there"]
    if data is None:
        return []
    words = {"no data": text("estimate.no_data", lang), market_rates.INCOMPLETE: text("estimate.xlsx.incomplete", lang),
             "own rate": text("estimate.xlsx.market_own_rate", lang),
             "market rate": text("estimate.xlsx.market_market_rate", lang), "": ""}
    ws = workbook[title]
    values = evaluate(workbook)
    problems = []
    for cell, (wanted, formula) in market_rates.expected_cells(est, rates, data).items():
        if isinstance(wanted, str):
            wanted = words[wanted]
        if formula != (ws[cell].data_type == "f"):
            problems.append(f"{title}!{cell} {'holds no formula' if formula else 'should not be a formula'}")
        elif not _same(values.get((title, cell)), wanted):
            problems.append(f"{title}!{cell} differs from the total of the program")
    if problems:
        return problems

    # Every missing rate of the user is filled in, in memory only: the rows that had none have to use it. First the
    # general rates, then those of the modes, which come before the general ones.
    rates_ws = workbook[text("estimate.xlsx.sheet_rates", lang)]
    bases, columns = rate_columns(est)
    codes = {_bare(e.role) for e in est.effort}
    general = [rates_ws.cell(row=r, column=2) for r in range(_FIRST_ROLE_ROW, rates_ws.max_row + 1)]
    of_modes = [rates_ws[f"{column}{row}"] for row, base in enumerate(bases, start=_FIRST_ROLE_ROW)
                for mode, column in columns.items() if f"{base}+{mode}" in codes]
    for inputs, price, modes in ((general, 1, False), (of_modes, 2, True)):
        cells = market_rates.rate_cells_to_check(est, rates, data, modes)
        filled = [(cell, cell.value) for cell in inputs if cell.value is None or cell.data_type == "s"]
        if not cells:
            continue
        for cell, _ in filled:
            cell.value = price
        try:
            after = evaluate(workbook)
        finally:
            for cell, old in filled:
                cell.value = old
        problems += [f"{title}!{cell} does not take a rate typed in later" for cell in cells
                     if not _same(after.get((title, cell)), Decimal(price))]
    return problems


def _problems(workbook, est: Estimate, rates: RateSet | None, market: Market | None, today: dt.date) -> list[str]:
    for lang in ("en", "pl"):
        titles = {key: text(f"estimate.xlsx.sheet_{key}", lang) for key in ("summary", "hours", "costs", "rates")}
        if workbook.sheetnames[0] == titles["summary"]:
            break
    else:
        return ["the first sheet is not the summary"]
    absent = [title for title in titles.values() if title not in workbook.sheetnames]
    if absent:
        return [f"sheet {title} is missing" for title in absent]
    if est.past_work:
        found = _past_problems(workbook, est, rates, titles)
    else:
        found = _summary_problems(workbook, est, rates, titles, lang)
    found += _comparison_problems(workbook, est, rates, lang)
    return found + _market_problems(workbook, est, rates, market, today, lang)


def _summary_problems(workbook, est: Estimate, rates: RateSet | None, titles: dict[str, str], lang: str) -> list[str]:
    """The Summary of requirements: its values, then that it follows what is filled in later."""
    expected = _expected(est, rates, text("estimate.no_data", lang))
    summary, hours = workbook[titles["summary"]], workbook[titles["hours"]]
    formulas = [(summary, cell) for cell in expected]
    formulas += [(hours, f"{c}{r}") for r in range(_FIRST_HOURS_ROW, _FIRST_HOURS_ROW + len(est.effort))
                 for c in "JKLM"]
    values = evaluate(workbook)
    problems = [f"{ws.title}!{cell} holds no formula" for ws, cell in formulas
                if (ws.title, cell) not in values or ws[cell].data_type != "f"]
    problems += [f"{summary.title}!{cell} differs from the total of the program" for cell, wanted in expected.items()
                 if not _same(values.get((summary.title, cell)), wanted)]
    return problems or _live(workbook, est, rates, values, titles)


def check_workbook(path: Path, est: Estimate, rates: RateSet | None, market: Market | None = None,
                   today: dt.date | None = None) -> list[CheckResult]:
    """Load the saved workbook, recalculate it and compare every total of the Summary with the program.

    `market` and `today` must be the ones the workbook was built with."""
    import openpyxl

    def result(status: CheckStatus, message: str) -> CheckResult:
        return CheckResult(_CHECK_ID, status, message, str(path))

    try:
        workbook = openpyxl.load_workbook(path)
    except Exception as exc:  # openpyxl raises many kinds of errors for a damaged file
        return [result(CheckStatus.ERROR, f"the workbook cannot be read ({type(exc).__name__})")]
    try:
        problems = _problems(workbook, est, rates, market, today or dt.date.today())
    except ValueError as exc:
        problems = [str(exc)]
    if problems:
        return [result(CheckStatus.FAILED, problem) for problem in problems]
    return [result(CheckStatus.PASSED, "the formulas give the totals of the program")]
