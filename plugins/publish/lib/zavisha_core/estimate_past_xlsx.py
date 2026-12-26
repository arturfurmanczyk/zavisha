"""The first sheet of the workbook of past work: a live summary by specialisation and by kind of work.

`estimate_xlsx.py` writes the other sheets. Formulas use only cell references, `+ - *`, `SUM`, `SUMIFS` and
`IF(ISNUMBER(cell), expression, "text")`, with no numbers in them. `expected_cells` gives what the formulas have to show,
computed without them. No rate or amount goes into an exception message.
"""
from __future__ import annotations

import re
from decimal import Decimal

from .estimate_money import _check_rates
from .estimate_rates import RateSet, rate_of
from .estimate_scenarios import view
from .estimate_spec import KINDS, Estimate
from .estimate_xlsx import (_HOURS_FORMAT, _INPUT_COLOUR, _PROPOSED_COLOUR, _bare, _fill, _header, _layout, _put,
                            _put_text, _quoted, splits_scenarios)

_HEADER_ROW = 10
_HOURS_COLUMNS = ("B", "C", "D")
_AMOUNT_COLUMNS = ("E", "F", "G")
_TITLES = ("group", "hours_low", "hours_likely", "hours_high", "amount_low", "amount_likely", "amount_high",
           "without_rate", "without_price")
_ZERO = Decimal(0)
_PERIOD_RE = re.compile(r"period: (\S+) to (\S+)")  # as the skill `past-work` writes it


def _covered(value: str, t) -> str:
    """The scope in the content language; a text the program does not know stays as written."""
    if value == "everything":
        return t("covered_everything")
    period = _PERIOD_RE.fullmatch(value)
    return t("covered_period").format(first=period[1], last=period[2]) if period else value


def _ids(est: Estimate) -> list[str]:
    return sorted({_bare(e.role) for e in est.effort})


def _kinds_of_rows(est: Estimate) -> list[str]:
    """The kind of the work item of every effort row, in the order of the rows."""
    kinds = {_bare(i.id): _bare(i.kind) for i in est.items}
    return [kinds.get(_bare(e.item), "") for e in est.effort]


def _tables(est: Estimate) -> list[tuple[int, list[str], int]]:
    """(header row, groups, row of the other costs) of the table by id and of the table by kind; `total` follows."""
    est = view(est)
    used = set(_kinds_of_rows(est))
    tables = []
    header = _HEADER_ROW
    for groups in (_ids(est), [k for k in KINDS if k in used]):
        other = header + 1 + len(groups)
        tables.append((header, groups, other))
        header = other + 3  # the total and an empty row
    return tables


def likely_total_cell(est: Estimate) -> str:
    """The likely hours of the total of the table by specialisation."""
    return f"C{_tables(est)[0][2] + 1}"


def _helper(ws, column: str, title: str, values: list) -> None:
    """A hidden column: a header text in row 1 and one number or formula per data row."""
    from openpyxl.utils import column_index_from_string

    index = column_index_from_string(column)
    _put_text(ws, 1, index, title)
    for row, value in enumerate(values, start=2):
        _put(ws, row, index, value)
    ws.column_dimensions[column].hidden = True


def _helpers(hours_ws, costs_ws, est: Estimate, t) -> None:
    rows = range(2, len(est.effort) + 2)
    _helper(hours_ws, "N", t("code"), [])
    for row, effort in zip(rows, est.effort):
        _put_text(hours_ws, row, 14, _bare(effort.role))
    _helper(hours_ws, "O", t("with_rate"), [f'=IF(ISNUMBER(J{r}), G{r}, "")' for r in rows])
    _helper(hours_ws, "P", t("without_rate"), [f"=G{r} - SUM(O{r}:O{r})" for r in rows])
    rows = range(2, len(est.costs) + 2)
    _helper(costs_ws, "I", t("sheet_costs"), [1 for _ in rows])
    _helper(costs_ws, "J", t("amounts"), [f'=IF(ISNUMBER(F{r}), I{r}, "")' for r in rows])
    _helper(costs_ws, "K", t("without_price"), [f"=I{r} - SUM(J{r}:J{r})" for r in rows])


def summary_sheet(sheets: dict, est: Estimate, rates: RateSet | None, titles: dict[str, str], t) -> None:
    """Fill the first sheet and add the hidden helper columns it sums to the sheets of hours and of other costs."""
    if rates is not None:
        _check_rates(est, rates)
    _helpers(sheets["hours"], sheets["costs"], est, t)
    ws = sheets["summary"]
    hours_title, costs_title = _quoted(titles["hours"]), _quoted(titles["costs"])
    money_format = f'#,##0;-#,##0;"{t.no_data}"'

    amounts = _bare(est.context.get("Amounts", "")).lower()
    info = (("estimated", est.context.get("Estimated", "")), ("date", str(est.art.meta.get("date", ""))),
            ("currency", _bare(est.currency)), ("amounts", t(amounts) if amounts in ("net", "gross") else amounts),
            ("covered", _covered(est.context.get("Covered", ""), t)),
            ("last_commit", _bare(est.context.get("Last commit", ""))))
    for row, (key, value) in enumerate(info, start=1):
        _put_text(ws, row, 1, t(key))
        _put_text(ws, row, 2, value)
    for row, key, colour in ((7, "input_note", _INPUT_COLOUR), (8, "proposed_note", _PROPOSED_COLOUR)):
        _fill(_put_text(ws, row, 1, t(key)), colour)

    def put(row: int, column: str, formula: str, number_format: str) -> None:
        _put(ws, row, "ABCDEFGHI".index(column) + 1, f"={formula}", number_format)

    effort_last = max(len(est.effort) + 1, 2)
    costs_last = max(len(est.costs) + 1, 2)

    split = splits_scenarios(est)

    def sumifs(column: str, criterion_column: str, wanted: str) -> str:
        main_only = f', {hours_title}!R2:R{effort_last}, "yes"' if split else ""
        return (f"SUMIFS({hours_title}!{column}2:{column}{effort_last}, "
                f'{hours_title}!{criterion_column}2:{criterion_column}{effort_last}, "{wanted}"{main_only})')

    def costs(column: str) -> str:
        cells = f"{costs_title}!{column}2:{column}{costs_last}"
        return f'SUMIFS({cells}, {costs_title}!M2:M{costs_last}, "yes")' if split else f"SUM({cells})"

    for number, (header, groups, other) in enumerate(_tables(est)):
        _header(ws, header, [t(k) for k in _TITLES])
        first, total = header + 1, other + 1
        for row, group in enumerate(groups, start=first):
            by_id = number == 0
            _put_text(ws, row, 1, t.names.get(group, group) if by_id else t.code(group))
            criterion, wanted = ("N", group) if by_id else ("C", t.code(group))
            for column, source in zip(_HOURS_COLUMNS, "FGH"):
                put(row, column, sumifs(source, criterion, wanted), _HOURS_FORMAT)
            for column, source in zip(_AMOUNT_COLUMNS, "KLM"):
                put(row, column, sumifs(source, criterion, wanted), money_format)
            put(row, "H", sumifs("P", criterion, wanted), "#,##0.00;-#,##0.00;;")

        _put_text(ws, other, 1, t("sheet_costs"))
        for column, source in zip(_AMOUNT_COLUMNS, "EFG"):
            put(other, column, costs(source), money_format)
        put(other, "I", costs("K"), "0;-0;;")

        _put_text(ws, total, 1, t("total_row"))
        # Without any group the range is the row of the other costs, whose cells in these columns are empty.
        last = max(other - 1, first)
        for column in _HOURS_COLUMNS:
            put(total, column, f"SUM({column}{first}:{column}{last})", _HOURS_FORMAT)
        for column in _AMOUNT_COLUMNS:
            put(total, column, f"SUM({column}{first}:{column}{other})", money_format)
        put(total, "H", f"SUM(H{first}:H{last})", "#,##0.00;-#,##0.00;;")
        put(total, "I", f"I{other}", "0;-0;;")
    _layout(ws, (34, 19, 19, 19, 19, 19, 19, 24, 24), f"A{_HEADER_ROW + 1}")


def expected_cells(est: Estimate, rates: RateSet | None) -> dict[str, Decimal]:
    """Address -> value of every formula cell of the summary, computed from the estimate and the rates."""
    if rates is not None:
        _check_rates(est, rates)
    est = view(est)
    rows = []  # (id, kind, hours, rate)
    for effort, kind in zip(est.effort, _kinds_of_rows(est)):
        role = _bare(effort.role)
        hours = effort.hours()
        if hours is None:
            raise ValueError(f"hours of {role} / {_bare(effort.item)} cannot be read")
        rows.append((role, kind, hours, rate_of(rates, role)))
    priced = [amount for amount in (cost.amount() for cost in est.costs) if amount is not None]
    other_amounts = [sum((getattr(a, name) for a in priced), _ZERO) for name in ("low", "likely", "high")]
    unpriced = Decimal(len(est.costs) - len(priced))

    def values(selected: list) -> list[Decimal]:
        """Hours low, likely, high; amount low, likely, high; likely hours without a rate."""
        names = ("low", "likely", "high")
        hours = [sum((getattr(h, n) for _, _, h, _ in selected), _ZERO) for n in names]
        money = [sum((getattr(h, n) * rate for _, _, h, rate in selected if rate is not None), _ZERO) for n in names]
        return [*hours, *money, sum((h.likely for _, _, h, rate in selected if rate is None), _ZERO)]

    columns = (*_HOURS_COLUMNS, *_AMOUNT_COLUMNS, "H")
    expected: dict[str, Decimal] = {}
    for number, (header, groups, other) in enumerate(_tables(est)):
        total = [_ZERO] * len(columns)
        for row, group in enumerate(groups, start=header + 1):
            found = values([r for r in rows if r[number] == group])
            total = [a + b for a, b in zip(total, found)]
            expected.update({f"{column}{row}": value for column, value in zip(columns, found)})
        for index, (column, value) in enumerate(zip(_AMOUNT_COLUMNS, other_amounts)):
            expected[f"{column}{other}"] = value
            total[3 + index] += value
        expected[f"I{other}"] = unpriced
        expected.update({f"{column}{other + 1}": value for column, value in zip(columns, total)})
        expected[f"I{other + 1}"] = unpriced
    return expected
