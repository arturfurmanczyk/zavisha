"""The sheet of the workbook that holds the market rates, with live amounts per scenario.

`estimate_xlsx.py` writes the other sheets, among them the rates of the user and the hidden flag column of every
scenario. Three tables: the rates of the market, computed by `estimate_market.py` and written as numbers; for every
scenario the likely hours at the lowest, typical and highest rate; and the sources. An own rate is read by formula from
the sheet of rates, so it wins also when it is typed later. A rate that was taken from the market and not changed since
keeps its range. Formulas use only cell references, `+ - *`, `SUM`, `SUMIFS`, `IF(ISNUMBER(cell), expression, "text")`
and `IF(a=b, "", a)`. `expected_cells` gives what the cells have to show, computed without them.
Texts of the sources are written as plain text. No rate or amount goes into an exception message.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from .estimate_market import KINDS, Group, Market, group_for, groups, shown
from .estimate_money import _check_rates
from .estimate_people import code_names, display_name, split_code
from .estimate_rates import RateSet, rate_of
from .estimate_scenarios import MAX_SCENARIOS, missing_rows, scenarios, view
from .estimate_spec import Estimate
from .estimate_xlsx import (_HOURS_FORMAT, _MONEY_FORMAT, _bare, _header, _layout, _put, _put_text, _quoted,
                            splits_scenarios)

INCOMPLETE = "incomplete"  # `expected_cells` has no language; the sheet shows the translated word
_HEADER_ROW = 8  # the heading stands above
_HOURS_FLAGS = ("R", "S", "T")
_COSTS_FLAGS = ("M", "N", "O")
_LEVELS = ("lowest", "typical", "highest")
_RATE_COLUMNS = ("D", "E", "F")
_AMOUNT_COLUMNS = ("G", "H", "I")
_MARKET_COLUMNS = ("C", "D", "E")  # of the first table: lowest, typical, highest
_TOTAL_KEYS = ("sheet_costs", "total_amount", "without_rate", "without_price")
_LEGEND = "L1"  # the words of the source of a rate stand here, so that the formulas hold no translated text
_MARKET_LEGEND = "L2"
_GROUP_NAME = "market:"  # prefix in the names: a rate of the base code is general, not one "without AI"
_RATE_FORMAT = "#,##0.00"
_ZERO = Decimal(0)


@dataclass(frozen=True)
class _Line:
    """One row of the first table."""
    code: str
    kind: str
    group: Group | None


@dataclass(frozen=True)
class MarketData:
    kind: str
    country: str
    currency: str
    amounts: str
    lines: tuple[_Line, ...]
    taken: frozenset[tuple[str, str]] = frozenset()  # (rate set, code) of rates copied from the market as they are


@dataclass(frozen=True)
class _Block:
    """The rows of one amounts table."""
    index: int
    name: str | None  # of the scenario; None without scenarios
    title_row: int
    codes: tuple[tuple[int, str], ...]  # (row, code)
    rows: dict[str, int]  # of _TOTAL_KEYS
    incomplete: frozenset[str]  # base codes


def _codes(est: Estimate) -> list[str]:
    return sorted({_bare(e.role) for e in est.effort})


def _wanted(est: Estimate) -> tuple[str, str]:
    return _bare(est.currency), _bare(est.context.get("Amounts", "")).lower()


def market_data(est: Estimate, market: Market | None, today: dt.date) -> MarketData | None:
    """What the sheet shows; None, and so no sheet, without a country or without a group for a code of the estimate in
    its currency, net or gross, and the country."""
    if market is None:
        return None
    kind, country = shown(market)
    if country is None:
        return None
    currency, amounts = _wanted(est)
    found = groups(market, today)
    lines: list[_Line] = []
    for code in _codes(est):
        for other in KINDS:
            group = group_for(found, code, other, currency, amounts, country)
            if group is not None or other == kind:
                lines.append(_Line(code, other, group))
    if all(line.group is None for line in lines):
        return None
    taken = frozenset((t.set_name, t.code) for t in market.taken if t.kind == kind and not t.replaced)
    return MarketData(kind, country, currency, amounts, tuple(lines), taken)


def _taken_rate(rates: RateSet | None, data: MarketData, code: str) -> Decimal | None:
    """The rate of the set for `code` when it came from the market and the market still has data for the code. The
    range of the market is shown for it. Without data the rate of the set is all there is, as an own rate."""
    if rates is None:
        return None
    source = code if rates.rates.get(code) is not None else split_code(code)[0]
    group = next((line.group for line in data.lines if line.code == code and line.kind == data.kind), None)
    if (rates.name, source) not in data.taken or group is None or group.typical is None:
        return None
    return rate_of(rates, code)


def needs_country(est: Estimate, market: Market | None) -> bool:
    """Whether there are market rates for this estimate that no country was chosen for."""
    if market is None or shown(market)[1] is not None:
        return False
    codes = {part for code in _codes(est) for part in (code, split_code(code)[0])}
    wanted = _wanted(est)
    return any(seen.code in codes and (seen.currency, seen.amounts) == wanted for seen in market.observations)


def missing_codes(est: Estimate) -> list[str]:
    """The codes that a scenario needs and has no rows of."""
    return sorted({code for _, code in missing_rows(est)})


def _blocks(est: Estimate, data: MarketData) -> tuple[list[_Block], int]:
    """The amounts tables and the row of the header of the sources."""
    found = scenarios(est)[:MAX_SCENARIOS]
    row = _HEADER_ROW + len(data.lines) + 2
    blocks: list[_Block] = []
    for index, name in enumerate([s.name for s in found] or [None]):
        chosen = view(est, name)
        gone = [code for _, code in missing_rows(est, name)] if name is not None else []
        incomplete = frozenset(split_code(code)[0] for code in gone)
        codes = sorted({_bare(e.role) for e in chosen.effort} | set(gone))
        first = row + 2  # the name of the scenario and the header of the table stand above
        rows = {key: first + len(codes) + number for number, key in enumerate(_TOTAL_KEYS)}
        blocks.append(_Block(index, name, row, tuple(enumerate(codes, start=first)), rows, incomplete))
        row = rows["without_price"] + 2
    return blocks, row


def _market_cells(data: MarketData) -> dict[str, int]:
    """code -> the row of its line of the shown kind."""
    return {line.code: row for row, line in enumerate(data.lines, start=_HEADER_ROW + 1) if line.kind == data.kind}


def _helpers(hours_ws, costs_ws, est: Estimate, t) -> None:
    """Hidden columns: the code of every hours row, and the other costs that have no price."""
    _put_text(hours_ws, 1, 23, t("code"))  # W
    for row, effort in enumerate(est.effort, start=2):
        _put_text(hours_ws, row, 23, _bare(effort.role))
    hours_ws.column_dimensions["W"].hidden = True
    for column, title in ((19, "sheet_costs"), (20, "amounts"), (21, "without_price")):  # S, T, U
        _put_text(costs_ws, 1, column, t(title))
    for row in range(2, len(est.costs) + 2):
        _put(costs_ws, row, 19, 1)
        _put(costs_ws, row, 20, f'=IF(ISNUMBER(F{row}), S{row}, "")')
        _put(costs_ws, row, 21, f"=S{row} - SUM(T{row}:T{row})")
    for column in "STU":
        costs_ws.column_dimensions[column].hidden = True


def _group_name(code: str, t) -> str:
    return t.names.get(_GROUP_NAME + code, code)


def _to_the_right(ws, row: int, columns) -> None:
    """`no data` stands where the number would stand."""
    from openpyxl.styles import Alignment

    for column in columns:
        ws[f"{column}{row}"].alignment = Alignment(horizontal="right")


def _rates_table(ws, data: MarketData, t) -> None:
    _header(ws, _HEADER_ROW, [t(key) for key in ("base_code", "market_kind", "market_lowest", "market_typical",
                                                 "market_highest", "market_mean", "market_publishers",
                                                 "market_oldest", "note")])
    for row, line in enumerate(data.lines, start=_HEADER_ROW + 1):
        group = line.group
        _put_text(ws, row, 1, t.names.get(line.code, line.code))
        _put_text(ws, row, 2, t(f"market_kind_{line.kind}"))
        numbers = (None,) * 4 if group is None else (group.lowest, group.typical, group.highest, group.mean)
        for column, number in enumerate(numbers, start=3):
            if number is None:
                _put_text(ws, row, column, t.no_data)
            else:
                _put(ws, row, column, number, _RATE_FORMAT)
        _to_the_right(ws, row, "CDEF")
        if group is None:
            continue
        _put(ws, row, 7, group.publishers)
        _put_text(ws, row, 8, group.oldest or "")
        if group.code != line.code:
            _put_text(ws, row, 9, t("market_of_base").format(code=_group_name(group.code, t)))


def _amounts_table(ws, block: _Block, est: Estimate, rates: RateSet | None, data: MarketData, rate_cells: dict,
                   titles: dict[str, str], t) -> None:
    from openpyxl.styles import Alignment, Font

    hours_title, costs_title, rates_title = (_quoted(titles[key]) for key in ("hours", "costs", "rates"))
    years = f"{rates_title}!B1"
    money_format = f'#,##0;-#,##0;"{t.no_data}"'
    effort_last = max(len(est.effort) + 1, 2)
    costs_last = max(len(est.costs) + 1, 2)
    split = splits_scenarios(est)
    market_rows = _market_cells(data)

    if block.name is None:
        name = t("amounts")
    else:
        name = block.name if block.index else f"{block.name} ({t('is_main')})"
    _put_text(ws, block.title_row, 1, name).font = Font(bold=True)
    _header(ws, block.title_row + 1, [t(key) for key in (
        "base_code", "hours_likely", "market_priced_hours", "rate_at_lowest", "rate_at_typical", "rate_at_highest",
        "amount_at_lowest", "amount_at_typical", "amount_at_highest", "market_rate_from")])

    def hours(column: str, *criteria: tuple[str, str]) -> str:
        if split:
            criteria = ((_HOURS_FLAGS[block.index], "yes"), *criteria)
        parts = [f"{hours_title}!{column}2:{column}{effort_last}"]
        parts += [f'{hours_title}!{where}2:{where}{effort_last}, "{wanted}"' for where, wanted in criteria]
        return f"SUMIFS({', '.join(parts)})"

    def costs(column: str, *criteria: tuple[str, str]) -> str:
        if split:
            criteria = ((_COSTS_FLAGS[block.index], "yes"), *criteria)
        cells = f"{costs_title}!{column}2:{column}{costs_last}"
        if not criteria:
            return f"SUM({cells})"
        parts = [cells] + [f'{costs_title}!{where}2:{where}{costs_last}, "{wanted}"' for where, wanted in criteria]
        return f"SUMIFS({', '.join(parts)})"

    def put(row: int, column: str, formula: str, number_format: str | None) -> None:
        _put(ws, row, "ABCDEFGHIJKLMNOP".index(column) + 1, f"={formula}", number_format)

    def words(row: int, columns: str, word: str) -> None:
        for column in columns:
            _put_text(ws, row, "ABCDEFGHIJ".index(column) + 1, word)

    for row, code in block.codes:
        base, mode = split_code(code)
        _put_text(ws, row, 1, t.names.get(code, code))
        if base in block.incomplete:
            words(row, "BCDEFGHI", t(INCOMPLETE))
            continue
        worked = hours("G", ("W", code))
        put(row, "B", worked, _HOURS_FORMAT)
        if est.past_work:  # the work was done once, as the first sheet counts it
            put(row, "C", f"B{row}", _HOURS_FORMAT)
        else:
            repeated = hours("G", ("W", code), ("C", t.code("maintenance")))
            put(row, "C", f"{worked} - {repeated} + {repeated}*{years}", _HOURS_FORMAT)

        own, general = rate_cells[code]
        general = f"{rates_title}!{general}"
        formula = f'IF(ISNUMBER({general}), {general}, "")'
        if own:
            own = f"{rates_title}!{own}"
            formula = f'IF(ISNUMBER({own}), {own}, {formula})'
        taken = _taken_rate(rates, data, code)
        if taken is None:
            put(row, "K", formula, _RATE_FORMAT)
        else:  # as long as the sheet of rates holds the taken number, the row keeps the range of the market
            put(row, "O", formula, _RATE_FORMAT)
            _put(ws, row, 16, taken, _RATE_FORMAT)  # P
            put(row, "K", f'IF(O{row}=P{row}, "", O{row})', _RATE_FORMAT)
        for rate, amount, market in zip(_RATE_COLUMNS, _AMOUNT_COLUMNS, _MARKET_COLUMNS):
            found = f"{market}{market_rows[code]}"
            put(row, rate, f'IF(ISNUMBER(K{row}), K{row}, IF(ISNUMBER({found}), {found}, "{t.no_data}"))',
                _RATE_FORMAT)
            put(row, amount, f'IF(ISNUMBER({rate}{row}), C{row}*{rate}{row}, "{t.no_data}")', money_format)
        _to_the_right(ws, row, (*_RATE_COLUMNS, *_AMOUNT_COLUMNS))
        put(row, "J", f'IF(ISNUMBER(K{row}), {_LEGEND}, IF(ISNUMBER(E{row}), {_MARKET_LEGEND}, ""))', None)
        put(row, "M", f'IF(ISNUMBER(E{row}), B{row}, "")', _HOURS_FORMAT)
        put(row, "N", f"B{row} - SUM(M{row}:M{row})", _HOURS_FORMAT)

    for key in _TOTAL_KEYS:
        _put_text(ws, block.rows[key], 1, t(key))
    other, total = block.rows["sheet_costs"], block.rows["total_amount"]
    unpriced = any(cost.amount() is None for cost in view(est, block.name).costs)
    costs_format = money_format if unpriced else _MONEY_FORMAT  # without an unknown price, 0 is a true amount
    first = block.codes[0][0] if block.codes else other
    last = block.codes[-1][0] if block.codes else other
    for column in _AMOUNT_COLUMNS:
        if est.past_work:
            put(other, column, costs("F"), costs_format)
        else:
            repeated = costs("F", ("C", t.code("yearly")))
            put(other, column, f"{costs('F')} - {repeated} + {repeated}*{years}", costs_format)
        if block.incomplete:
            words(total, column, t(INCOMPLETE))
        else:
            put(total, column, f"SUM({column}{first}:{column}{other})", money_format)
    put(block.rows["without_rate"], "B", f"SUM(N{first}:N{last})", _HOURS_FORMAT)
    put(block.rows["without_price"], "B", costs("U"), "0")
    for column in range(1, 11):
        ws.cell(row=total, column=column).font = Font(bold=True)
    # A number whose format holds the words, and shows nothing for 0: the note follows a rate typed in later.
    note = f'"{t("at_least")}, {{}}: "{{}};;'
    put(other, "J", f"B{block.rows['without_price']}", note.format(t("market_unpriced"), "0"))
    if not block.incomplete:
        put(total, "J", f"B{block.rows['without_rate']}", note.format(t("market_unrated"), _HOURS_FORMAT))
    for row in (*(row for row, _ in block.codes), other, total):  # kept apart from the amount before it
        ws.cell(row=row, column=10).alignment = Alignment(horizontal="left", indent=1)


def _sources(ws, row: int, data: MarketData, t) -> None:
    _header(ws, row, [t(key) for key in ("base_code", "market_kind", "market_publisher", "market_link",
                                         "market_published", "market_read", "market_place", "note")])
    listed: set[str] = set()
    for line in data.lines:
        if line.group is None:
            continue
        unused = [seen for seen, _ in line.group.unused]
        for seen in (*line.group.used, *unused):
            if seen.id in listed:
                continue
            listed.add(seen.id)
            row += 1
            note = t("market_not_counted") if seen in unused else ""
            for column, value in enumerate((_group_name(seen.code, t), t(f"market_kind_{seen.kind}"),
                                            seen.publisher, seen.url, seen.published, seen.read.isoformat(),
                                            seen.place, note), start=1):
                _put_text(ws, row, column, value)


def market_sheet(sheets: dict, est: Estimate, rates: RateSet | None, data: MarketData, rate_cells: dict,
                 titles: dict[str, str], t) -> None:
    """Fill the sheet of market rates and add the hidden columns it sums to the sheets of hours and of other costs."""
    from openpyxl.styles import Font

    if rates is not None:
        _check_rates(est, rates)
    _helpers(sheets["hours"], sheets["costs"], est, t)
    ws = sheets["market"]
    _put_text(ws, 1, 1, t("sheet_market")).font = Font(bold=True, size=14)
    _put_text(ws, 1, 12, t("market_own_rate"))  # L1 and L2, read by the note of an amounts row
    _put_text(ws, 2, 12, t("market_market_rate"))
    amounts = t(data.amounts) if data.amounts in ("net", "gross") else data.amounts
    for row, key, value in ((2, "market_kind_used", t(f"market_kind_{data.kind}")), (3, "market_country", data.country),
                            (4, "currency", data.currency), (5, "amounts", amounts)):
        _put_text(ws, row, 1, t(key))
        _put_text(ws, row, 2, value)
    _put_text(ws, 6, 1, t("market_note"))

    _rates_table(ws, data, t)
    blocks, sources_row = _blocks(est, data)
    for block in blocks:
        _amounts_table(ws, block, est, rates, data, rate_cells, titles, t)
    _sources(ws, sources_row, data, t)
    _layout(ws, (34, 24, 19, 24, 16, 16, 19, 19, 19, 50, 14, 14, 14, 14, 14, 14), "B1")
    for column in "KLMNOP":
        ws.column_dimensions[column].hidden = True


def add_names(names: dict[str, str], est: Estimate, data: MarketData, root, lang: str) -> None:
    """The names of the codes that only the sheet of market rates shows."""
    names.update(code_names(missing_codes(est), root, lang, scenarios=True))
    names.update({_GROUP_NAME + code: display_name(code, root, lang)
                  for code in {line.group.code for line in data.lines if line.group is not None}})


def expected_cells(est: Estimate, rates: RateSet | None, data: MarketData) -> dict[str, tuple[object, bool]]:
    """Address -> (value, whether a formula gives it); `incomplete` for a cell that has to say so, `no data` for
    a missing number and `own rate`, `market rate` or "" in the column of the source of a rate."""
    if rates is not None:
        _check_rates(est, rates)
    expected: dict[str, tuple[object, bool]] = {}
    for row, line in enumerate(data.lines, start=_HEADER_ROW + 1):
        group = line.group
        numbers = (None,) * 4 if group is None else (group.lowest, group.typical, group.highest, group.mean)
        for column, number in zip("CDEF", numbers):
            expected[f"{column}{row}"] = ("no data" if number is None else number, False)

    shown_lines = {line.code: line.group for line in data.lines if line.kind == data.kind}
    for block in _blocks(est, data)[0]:
        chosen = view(est, block.name)
        totals = [_ZERO] * 3
        unrated = _ZERO
        for row, code in block.codes:
            if split_code(code)[0] in block.incomplete:
                expected.update({f"{c}{row}": (INCOMPLETE, False) for c in "BCDEFGHI"})
                continue
            worked = counted = _ZERO
            for effort in chosen.effort:
                if _bare(effort.role) != code:
                    continue
                hours = effort.hours()
                if hours is None:
                    raise ValueError(f"hours of {code} / {_bare(effort.item)} cannot be read")
                kind = next((_bare(i.kind) for i in est.items if _bare(i.id) == _bare(effort.item)), "")
                worked += hours.likely
                counted += hours.likely * (chosen.running_years if kind == "maintenance" and not est.past_work else 1)
            expected[f"B{row}"], expected[f"C{row}"] = (worked, True), (counted, True)
            own = rate_of(rates, code) if _taken_rate(rates, data, code) is None else None
            group = shown_lines[code]
            for index, level in enumerate(_LEVELS):
                price = own if own is not None else (None if group is None else getattr(group, level))
                expected[f"{_RATE_COLUMNS[index]}{row}"] = ("no data" if price is None else price, True)
                amount = "no data" if price is None else counted * price
                expected[f"{_AMOUNT_COLUMNS[index]}{row}"] = (amount, True)
                if price is not None:
                    totals[index] += amount
                elif level == "typical":
                    unrated += worked
            source = "own rate" if own is not None else ""
            if own is None and group is not None and group.typical is not None:
                source = "market rate"
            expected[f"J{row}"] = (source, True)

        amounts = [(_bare(cost.kind), cost.amount()) for cost in chosen.costs]
        other = sum((a.likely * (chosen.running_years if kind == "yearly" and not est.past_work else 1)
                     for kind, a in amounts if a is not None), _ZERO)
        for index, column in enumerate(_AMOUNT_COLUMNS):
            expected[f"{column}{block.rows['sheet_costs']}"] = (other, True)
            total = (INCOMPLETE, False) if block.incomplete else (totals[index] + other, True)
            expected[f"{column}{block.rows['total_amount']}"] = total
        expected[f"B{block.rows['without_rate']}"] = (unrated, True)
        without_price = Decimal(sum(1 for _, a in amounts if a is None))
        expected[f"B{block.rows['without_price']}"] = (without_price, True)
        expected[f"J{block.rows['sheet_costs']}"] = (without_price, True)
        if not block.incomplete:
            expected[f"J{block.rows['total_amount']}"] = (unrated, True)
    return expected


def rate_cells_to_check(est: Estimate, rates: RateSet | None, data: MarketData, modes: bool = False) -> list[str]:
    """The cells of rates that hold no own rate, so that a rate typed in later has to reach them; with `modes` those
    of the codes with a mode that have no own rate of that mode, whatever the general one is."""
    given = {} if rates is None else rates.rates

    def missing(code: str) -> bool:
        return bool(split_code(code)[1]) and code not in given if modes else rate_of(rates, code) is None

    return [f"{column}{row}" for block in _blocks(est, data)[0] for row, code in block.codes
            if split_code(code)[0] not in block.incomplete and missing(code) for column in _RATE_COLUMNS]
