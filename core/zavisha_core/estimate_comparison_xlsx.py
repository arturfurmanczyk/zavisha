"""The sheet of the workbook that compares two or three scenarios, with live formulas.

`estimate_xlsx.py` writes the other sheets, among them the hidden flag column of every scenario. Formulas use only cell
references, `+ - *`, `SUM`, `SUMIFS` and `IF(ISNUMBER(cell), expression, "text")`, with no numbers in them.
`expected_cells` gives what the cells have to show, computed without them. No rate or amount goes into an exception
message.
"""
from __future__ import annotations

from decimal import Decimal

from .estimate_money import _check_rates, options
from .estimate_past_xlsx import _helper
from .estimate_people import mode_name, split_code
from .estimate_rates import RateSet, rate_of
from .estimate_scenarios import MAX_SCENARIOS, Scenario, missing_rows, scenarios, view
from .estimate_spec import Estimate
from .estimate_xlsx import _HOURS_FORMAT, _bare, _header, _layout, _put, _put_text, _quoted, rate_columns

INCOMPLETE = "incomplete"  # `expected_cells` has no language; the sheet shows the translated word
_NAME_ROW = 4
_HEADER_ROW = 5
_HOURS_FLAGS = ("R", "S", "T")
_COSTS_FLAGS = ("M", "N", "O")
_NAMES = ("low", "likely", "high")
_ZERO = Decimal(0)


def _compared(est: Estimate) -> list[Scenario]:
    """The scenarios of the sheet; none when there is nothing to compare."""
    found = scenarios(est)[:MAX_SCENARIOS]
    return found if len(found) >= 2 else []


def _specialisations(est: Estimate) -> list[str]:
    return [base for base in rate_columns(est)[0] if base.startswith("SPEC-")]


def _rows(est: Estimate) -> tuple[list[tuple[int, str]], dict[str, int]]:
    """(row, base code) of every hours row, and the row of each line below them."""
    first = _HEADER_ROW + len(_specialisations(est)) + 2  # the mode rows and an empty row stand above
    hours = list(enumerate(rate_columns(est)[0], start=first))
    total = first + len(hours)
    keys = ("total_hours", "without_rate", "sheet_costs", "without_price", "total_amount")
    return hours, {key: total + number for number, key in enumerate(keys)}


def _column(scenario: int, part: int) -> str:
    return "BCDEFGHIJ"[3 * scenario + part]


def _incomplete_bases(est: Estimate, name: str) -> set[str]:
    return {split_code(code)[0] for _, code in missing_rows(est, name)}


def without_rate_cells(est: Estimate) -> list[str]:
    """The cells with the likely hours that have no rate, one per scenario."""
    row = _rows(est)[1]["without_rate"]
    return [f"{_column(index, 1)}{row}" for index in range(len(_compared(est)))]


def _helpers(hours_ws, costs_ws, est: Estimate, t) -> None:
    rows = range(2, len(est.effort) + 2)
    _helper(hours_ws, "Q", t("base_code"), [])
    for row, effort in zip(rows, est.effort):
        _put_text(hours_ws, row, 17, split_code(_bare(effort.role))[0])
    _helper(hours_ws, "U", t("with_rate"), [f'=IF(ISNUMBER(J{r}), G{r}, "")' for r in rows])
    _helper(hours_ws, "V", t("without_rate"), [f"=G{r} - SUM(U{r}:U{r})" for r in rows])
    rows = range(2, len(est.costs) + 2)
    _helper(costs_ws, "P", t("sheet_costs"), [1 for _ in rows])
    _helper(costs_ws, "Q", t("amounts"), [f'=IF(ISNUMBER(F{r}), P{r}, "")' for r in rows])
    _helper(costs_ws, "R", t("without_price"), [f"=P{r} - SUM(Q{r}:Q{r})" for r in rows])


def comparison_sheet(sheets: dict, est: Estimate, rates: RateSet | None, titles: dict[str, str], t) -> None:
    """Fill the comparison sheet and add the hidden helper columns it sums to the sheets of hours and of other costs."""
    if rates is not None:
        _check_rates(est, rates)
    _helpers(sheets["hours"], sheets["costs"], est, t)
    ws = sheets["comparison"]
    compared = _compared(est)
    hours_title, costs_title = _quoted(titles["hours"]), _quoted(titles["costs"])
    years = f"{_quoted(titles['rates'])}!B1"
    money_format = f'#,##0;-#,##0;"{t.no_data}"'
    effort_last = max(len(est.effort) + 1, 2)
    costs_last = max(len(est.costs) + 1, 2)

    amounts = _bare(est.context.get("Amounts", "")).lower()
    for row, key, value in ((1, "currency", _bare(est.currency)),
                            (2, "amounts", t(amounts) if amounts in ("net", "gross") else amounts)):
        _put_text(ws, row, 1, t(key))
        _put_text(ws, row, 2, value)

    _header(ws, _HEADER_ROW, [t("base_code"), *(t(name) for _ in compared for name in _NAMES)])
    for index, scenario in enumerate(compared):
        name = scenario.name if index else f"{scenario.name} ({t('is_main')})"
        _put_text(ws, _NAME_ROW, 2 + 3 * index, name)

    for row, base in enumerate(_specialisations(est), start=_HEADER_ROW + 1):
        _put_text(ws, row, 1, t.plain.get(base, base))
        for index, scenario in enumerate(compared):
            if base in scenario.modes:
                _put_text(ws, row, 2 + 3 * index, mode_name(scenario.modes[base], t.lang))

    hours_rows, lines = _rows(est)
    for row, base in hours_rows:
        _put_text(ws, row, 1, t.plain.get(base, base))
    for key, row in lines.items():
        _put_text(ws, row, 1, t(key))

    def put(row: int, scenario: int, part: int, formula: str, number_format: str) -> None:
        _put(ws, row, 2 + 3 * scenario + part, f"={formula}", number_format)

    total = lines["total_hours"]
    # Without any hours row the sum is that of the empty row above.
    first = hours_rows[0][0] if hours_rows else total - 1

    for index, scenario in enumerate(compared):
        hours_flag, costs_flag = _HOURS_FLAGS[index], _COSTS_FLAGS[index]

        def hours(column: str, *criteria: tuple[str, str]) -> str:
            parts = [f"{hours_title}!{column}2:{column}{effort_last}"]
            parts += [f'{hours_title}!{where}2:{where}{effort_last}, "{wanted}"'
                      for where, wanted in ((hours_flag, "yes"), *criteria)]
            return f"SUMIFS({', '.join(parts)})"

        def costs(column: str, *criteria: tuple[str, str]) -> str:
            parts = [f"{costs_title}!{column}2:{column}{costs_last}"]
            parts += [f'{costs_title}!{where}2:{where}{costs_last}, "{wanted}"'
                      for where, wanted in ((costs_flag, "yes"), *criteria)]
            return f"SUMIFS({', '.join(parts)})"

        def over_years(sums, column: str, kind: str) -> str:
            repeated = sums(column, ("C", t.code(kind)))
            return f"{sums(column)} - {repeated} + {repeated}*{years}"

        incomplete = _incomplete_bases(est, scenario.name)
        for part in range(3):
            column = _column(index, part)
            for row, base in hours_rows:
                if base in incomplete:
                    _put_text(ws, row, 2 + 3 * index + part, t(INCOMPLETE))
                else:
                    put(row, index, part, hours("FGH"[part], ("Q", base)), _HOURS_FORMAT)
            cost_amount = over_years(costs, "EFG"[part], "yearly")
            put(lines["sheet_costs"], index, part, cost_amount, money_format)
            if incomplete:
                for key in ("total_hours", "total_amount"):
                    _put_text(ws, lines[key], 2 + 3 * index + part, t(INCOMPLETE))
            else:
                put(total, index, part, f"SUM({column}{first}:{column}{total - 1})", _HOURS_FORMAT)
                amount = f"{over_years(hours, 'KLM'[part], 'maintenance')} + {cost_amount}"
                put(lines["total_amount"], index, part, amount, money_format)
        put(lines["without_rate"], index, 1, hours("V"), _HOURS_FORMAT)
        put(lines["without_price"], index, 1, costs("R"), "0")

    _put_text(ws, hours_rows[0][0] - 1 if hours_rows else total - 1, 1, t("sheet_hours"))
    _layout(ws, (34, *(19 for _ in range(3 * len(compared)))), f"B{_HEADER_ROW + 1}")
    _style(ws, len(compared), first, lines)


def _style(ws, count: int, first: int, lines: dict[str, int]) -> None:
    """Looks only: a line before every scenario, bold names and totals, and titles and words above their numbers."""
    from openpyxl.styles import Alignment, Border, Font, Side

    side = Side(style="thin")
    for index in range(count):
        for row in range(_NAME_ROW, lines["total_amount"] + 1):
            ws.cell(row=row, column=2 + 3 * index).border = Border(left=side)
    for row in (_NAME_ROW, first - 1, lines["total_hours"], lines["total_amount"]):
        for column in range(1, 3 * count + 2):
            ws.cell(row=row, column=column).font = Font(bold=True)
    for row in (_HEADER_ROW, *range(first, lines["total_amount"] + 1)):
        for column in range(2, 3 * count + 2):
            ws.cell(row=row, column=column).alignment = Alignment(horizontal="right", vertical="top")


def expected_cells(est: Estimate, rates: RateSet | None) -> dict[str, Decimal | str]:
    """Address -> value of every formula cell, and `incomplete` for every cell that has to say so.

    Empty with fewer than two scenarios."""
    compared = _compared(est)
    if not compared:
        return {}
    if rates is not None:
        _check_rates(est, rates)
    hours_rows, lines = _rows(est)
    expected: dict[str, Decimal | str] = {}
    for index, scenario in enumerate(compared):
        chosen = view(est, scenario.name)
        rows = []  # (base code, hours, rate)
        for effort in chosen.effort:
            role = _bare(effort.role)
            hours = effort.hours()
            if hours is None:
                raise ValueError(f"hours of {role} / {_bare(effort.item)} cannot be read")
            rows.append((split_code(role)[0], hours, rate_of(rates, role)))
        costs = [(_bare(cost.kind), cost.amount()) for cost in chosen.costs]
        money = list(options(chosen, rates).values())[-1]["total"].value
        incomplete = _incomplete_bases(est, scenario.name)
        for part, name in enumerate(_NAMES):
            column = _column(index, part)
            for row, base in hours_rows:
                found = sum((getattr(h, name) for b, h, _ in rows if b == base), _ZERO)
                expected[f"{column}{row}"] = INCOMPLETE if base in incomplete else found
            expected[f"{column}{lines['sheet_costs']}"] = sum(
                (getattr(a, name) * (chosen.running_years if kind == "yearly" else 1)
                 for kind, a in costs if a is not None), _ZERO)
            total = sum((getattr(h, name) for _, h, _ in rows), _ZERO)
            expected[f"{column}{lines['total_hours']}"] = INCOMPLETE if incomplete else total
            expected[f"{column}{lines['total_amount']}"] = INCOMPLETE if incomplete else getattr(money, name)
        middle = _column(index, 1)
        expected[f"{middle}{lines['without_rate']}"] = sum((h.likely for _, h, rate in rows if rate is None), _ZERO)
        expected[f"{middle}{lines['without_price']}"] = Decimal(sum(1 for _, a in costs if a is None))
    return expected
