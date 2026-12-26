"""The sheet of market rates in the workbook of an estimate (MR-AC-8, 9, 10)."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from zavisha_core.artifact import Artifact
from zavisha_core.estimate_market import Market, Observation, Taken
from zavisha_core.estimate_people import code_names
from zavisha_core.estimate_rates import RateSet
from zavisha_core.estimate_spec import Cost, Effort, Estimate, ScenarioRow, WorkItem
from zavisha_core.estimate_xlsx import build_workbook
from zavisha_core.estimate_xlsx_check import check_workbook, evaluate
from zavisha_core.i18n import text
from zavisha_core.results import CheckStatus

TODAY = dt.date(2026, 12, 26)
DEV, TESTER, ANALYST = "SPEC-developer", "SPEC-tester", "SPEC-analyst"
SHEET = {"en": "Market rates", "pl": "Stawki rynkowe"}


def item(item_id: str, kind: str, release: str = "first") -> WorkItem:
    return WorkItem(item_id, "work", kind, release, (), "source", 1)


def effort(role: str, item_id: str, likely: str, status: str = "proposed") -> Effort:
    hours = f"{likely} / {likely} / {likely}"
    return Effort(role, item_id, hours, "reason", hours if status == "confirmed" else "", status, "", 1)


def cost(cost_id: str, kind: str, likely: str, scenarios: tuple[str, ...] = ()) -> Cost:
    made = Cost(cost_id, "licence", kind, "first", likely, likely, likely, "offer", 1)
    if scenarios:
        made = Cost(cost_id, "licence", kind, "first", likely, likely, likely, "offer", 1, scenarios=scenarios)
    return made


def estimate(rows: list[Effort] | None = None, scenario_rows: list | None = None, past: bool = False,
             costs: list[Cost] | None = None) -> Estimate:
    items = [item("WI-001", "build"), item("WI-002", "maintenance")]
    if rows is None:
        rows = [effort(DEV, "WI-001", "10"), effort(DEV, "WI-002", "5"), effort(TESTER, "WI-001", "4"),
                effort(ANALYST, "WI-001", "3")]
    if costs is None:
        costs = [cost("COST-001", "one-off", "20"), cost("COST-002", "yearly", "2")]
    path = Path("estimate-r1.md")
    context = {"Estimated": "Portal", "Currency": "PLN", "Amounts": "net", "Running years": "2", "Hours per day": "8"}
    if past:
        context["Basis"] = "past work"
    return Estimate(path=path, art=Artifact(path, {"date": "2026-01-02"}, "", {}), context=context, items=items,
                    effort=rows, costs=costs, coverage=[], not_estimated=[], feedback=[], changes=[], totals=[],
                    scenario_rows=scenario_rows or [])


def rate_set(**rates: str) -> RateSet:
    named = {code.replace("_", "-").replace("-AI", "+ai"): Decimal(value) for code, value in rates.items()}
    return RateSet("base", dt.date(2026, 1, 1), "PLN", "net", named)


RATES = rate_set(SPEC_tester="50")


def seen(number: int, code: str = DEV, typical: str | None = "200", low: str | None = None, high: str | None = None,
         kind: str = "client-price", country: str = "PL", currency: str = "PLN", amounts: str = "net",
         publisher: str | None = None, url: str | None = None, place: str = "table", published: str = "2026-06"):
    return Observation(f"MR-{number:03d}", code, kind, *(None if v is None else Decimal(v) for v in (low, typical, high)),
                       "hour", currency, amounts, country, "report", publisher or f"Publisher {number}",
                       url or f"https://example.com/{number}", published, dt.date(2026, 12, 20), place)


def three(code: str = DEV, start: int = 1, **options) -> tuple[Observation, ...]:
    """Lowest 80, typical 200, highest 400, mean 200."""
    return (seen(start, code, "100", low="80", **options), seen(start + 1, code, "200", **options),
            seen(start + 2, code, "300", high="400", **options))


def market(*observations: Observation, **options) -> Market:
    return Market(observations or three(), **options)


def build(tmp_path: Path, est: Estimate, rates: RateSet | None = RATES, found: Market | None = None,
          lang: str = "en"):
    path = tmp_path / "estimate.xlsx"
    build_workbook(est, rates, lang, market=found, today=TODAY).save(path)
    return path, openpyxl.load_workbook(path)


def passes(path: Path, est: Estimate, rates: RateSet | None, found: Market | None) -> None:
    results = check_workbook(path, est, rates, found, today=TODAY)
    assert [r.status for r in results] == [CheckStatus.PASSED], [r.message for r in results]


def name_of(code: str, lang: str = "en", scenarios: bool = False) -> str:
    return code_names([code], None, lang, scenarios=scenarios)[code]


def rows_of(wb, lang: str = "en") -> list[tuple[int, list]]:
    """(row number, the computed values of the row) of the market sheet."""
    title = SHEET[lang]
    values = evaluate(wb)
    ws = wb[title]
    return [(r, [values.get((title, ws.cell(r, c).coordinate)) for c in range(1, 11)])
            for r in range(1, ws.max_row + 1)]


def block(wb, lang: str = "en", number: int = 0) -> dict[str, list]:
    """The rows of one amounts table, by their first cell."""
    rows = rows_of(wb, lang)
    headers = [index for index, (_, v) in enumerate(rows) if v[6] == text("estimate.xlsx.amount_at_lowest", lang)]
    start = headers[number] + 1
    found: dict[str, list] = {}
    for _, values in rows[start:]:
        if values[0] is None:
            break
        found[values[0]] = values
    return found


def rates_table(wb, lang: str = "en") -> list[list]:
    rows = rows_of(wb, lang)
    start = next(i for i, (_, v) in enumerate(rows) if v[2] == text("estimate.xlsx.market_lowest", lang)) + 1
    found = []
    for _, values in rows[start:]:
        if values[0] is None:
            break
        found.append(values)
    return found


def amounts(row: list) -> list:
    return row[6:9]


def d(*values: int) -> list[Decimal]:
    return [Decimal(v) for v in values]


# MR-AC-8
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_the_sheet_gives_the_amounts_of_the_program(tmp_path, lang):
    est, found = estimate(), market()
    path, wb = build(tmp_path, est, found=found, lang=lang)

    assert SHEET[lang] in wb.sheetnames
    passes(path, est, RATES, found)
    client = text("estimate.xlsx.market_kind_client-price", lang)
    table = {row[0]: row for row in rates_table(wb, lang)}
    assert table[name_of(DEV, lang)][1:8] == [client, *d(80, 200, 400, 200), Decimal(3), "2026-06"]
    assert table[name_of(TESTER, lang)][2:6] == [text("estimate.no_data", lang)] * 4

    rows = block(wb, lang)
    developer = rows[name_of(DEV, lang)]
    assert developer[1:3] == d(15, 20)  # the maintenance hours count for two years
    assert amounts(developer) == d(1600, 4000, 8000)
    assert amounts(rows[name_of(TESTER, lang)]) == d(200, 200, 200)
    assert rows[name_of(TESTER, lang)][9] == text("estimate.xlsx.market_own_rate", lang)
    assert rows[name_of(DEV, lang)][9] == text("estimate.xlsx.market_market_rate", lang)
    assert rows[name_of(ANALYST, lang)][9] in ("", None)
    assert amounts(rows[name_of(ANALYST, lang)]) == [text("estimate.no_data", lang)] * 3
    assert amounts(rows[text("estimate.xlsx.sheet_costs", lang)]) == d(24, 24, 24)
    assert amounts(rows[text("estimate.xlsx.total_amount", lang)]) == d(1824, 4224, 8224)
    assert rows[text("estimate.xlsx.without_rate", lang)][1] == Decimal(3)
    assert rows[text("estimate.xlsx.without_price", lang)][1] == Decimal(0)


def test_a_general_rate_is_not_named_without_ai(tmp_path):
    scenario_rows = [ScenarioRow(name, DEV, mode, 1) for name, mode in (("plain", "without-ai"), ("helped", "ai"))]
    est = estimate([effort(DEV, "WI-001", "10"), effort(f"{DEV}+ai", "WI-001", "6")], scenario_rows)
    _, wb = build(tmp_path, est, None, market())
    ws = wb["Market rates"]
    sources = [ws.cell(r, 1).value for r in range(1, ws.max_row + 1) if ws.cell(r, 3).value == "Publisher 1"]
    assert sources == [name_of(DEV)]
    assert [row[8] for row in rates_table(wb)] == [None, f"uses the rate of {name_of(DEV)}"]
    assert ws["C10"].alignment.horizontal == "right"  # a number and `no data` stand in line


def test_the_heading_names_kind_and_country(tmp_path):
    _, wb = build(tmp_path, estimate(), found=market())
    cells = [c.value for row in wb["Market rates"].iter_rows(max_row=7) for c in row]

    assert "client price" in cells and "PL" in cells and "PLN" in cells


# MR-AC-8
def test_an_own_rate_typed_later_wins_and_an_emptied_one_counts_as_none(tmp_path):
    est, found = estimate(), market()
    _, wb = build(tmp_path, est, found=found)
    rates = wb["Rates"]
    cell = {rates.cell(r, 1).value: rates.cell(r, 2) for r in range(5, rates.max_row + 1)}
    cell[name_of(DEV)].value = 10
    cell[name_of(TESTER)].value = None

    rows = block(wb)

    developer = rows[name_of(DEV)]
    assert amounts(developer) == d(200, 200, 200) and developer[9] == "own rate"
    tester = rows[name_of(TESTER)]
    assert amounts(tester) == ["no data"] * 3 and tester[9] in ("", None)
    assert amounts(rows["Total amount"]) == d(224, 224, 224)
    assert rows["Hours still without a rate"][1] == Decimal(7)


def _mode_estimate() -> Estimate:
    return estimate([effort(f"{DEV}+ai", "WI-001", "10"), effort(TESTER, "WI-001", "4")], costs=[])


# MR-AC-8
@pytest.mark.parametrize("rates, wanted", [
    (rate_set(SPEC_developer="10", SPEC_developer_AI="20"), d(200, 200, 200)),  # own rate of the mode
    (rate_set(SPEC_developer="10"), d(100, 100, 100)),  # own rate of the base code
])
def test_own_rates_come_before_market_rates_of_the_mode(tmp_path, rates, wanted):
    est, found = _mode_estimate(), market(*three(), *three(f"{DEV}+ai", start=4))
    path, wb = build(tmp_path, est, rates, found)

    passes(path, est, rates, found)
    row = block(wb)[name_of(f"{DEV}+ai")]
    assert amounts(row) == wanted and row[9] == "own rate"


def test_the_market_rate_of_the_mode_comes_before_that_of_the_base_code(tmp_path):
    mode = (seen(4, f"{DEV}+ai", "10"), seen(5, f"{DEV}+ai", "20"), seen(6, f"{DEV}+ai", "30"))
    est, found = _mode_estimate(), market(*three(), *mode)
    path, wb = build(tmp_path, est, None, found)

    passes(path, est, None, found)
    assert amounts(block(wb)[name_of(f"{DEV}+ai")]) == d(100, 200, 300)


def test_a_mode_without_a_group_of_its_own_uses_the_base_code_and_says_so(tmp_path):
    est, found = _mode_estimate(), market()
    path, wb = build(tmp_path, est, None, found)

    passes(path, est, None, found)
    row = next(r for r in rates_table(wb) if r[0] == name_of(f"{DEV}+ai"))
    assert row[2:5] == d(80, 200, 400)
    assert name_of(DEV) in row[8]
    assert amounts(block(wb)[name_of(f"{DEV}+ai")]) == d(800, 2000, 4000)


def test_a_group_of_the_mode_without_data_does_not_fall_back_to_the_base_code(tmp_path):
    est, found = _mode_estimate(), market(*three(), seen(4, f"{DEV}+ai", "10"))
    path, wb = build(tmp_path, est, None, found)

    passes(path, est, None, found)
    assert amounts(block(wb)[name_of(f"{DEV}+ai")]) == ["no data"] * 3


# MR-AC-8
def test_every_scenario_has_its_amounts_and_missing_rows_read_incomplete(tmp_path):
    scenario_rows = [ScenarioRow(name, DEV, mode, 1) for name, mode in
                     (("plain", "without-ai"), ("helped", "ai"), ("native", "native"))]
    rows = [effort(DEV, "WI-001", "10"), effort(f"{DEV}+ai", "WI-001", "6")]
    est = estimate(rows, scenario_rows, costs=[cost("COST-001", "one-off", "20"),
                                               cost("COST-002", "one-off", "1", ("helped",))])
    found = market()
    path, wb = build(tmp_path, est, None, found)

    passes(path, est, None, found)
    assert amounts(block(wb, number=0)["Total amount"]) == d(820, 2020, 4020)
    assert amounts(block(wb, number=1)["Total amount"]) == d(501, 1221, 2421)
    native = block(wb, number=2)
    assert amounts(native["Total amount"]) == ["incomplete"] * 3
    assert amounts(native[name_of(f"{DEV}+native", scenarios=True)]) == ["incomplete"] * 3


# MR-AC-8
def test_past_work_counts_the_hours_as_they_were_worked(tmp_path):
    est, found = estimate(past=True), market()
    path, wb = build(tmp_path, est, found=found)

    passes(path, est, RATES, found)
    developer = block(wb)[name_of(DEV)]
    assert developer[1:3] == d(15, 15) and amounts(developer) == d(1200, 3000, 6000)
    assert amounts(block(wb)["Total amount"]) == d(1422, 3222, 6222)


def test_only_other_kinds_leave_the_client_price_without_data(tmp_path):
    est, found = estimate(), market(*three(kind="b2b"))
    path, wb = build(tmp_path, est, found=found)

    passes(path, est, RATES, found)
    by_kind = {(r[0], r[1]): r for r in rates_table(wb)}
    assert by_kind[name_of(DEV), "client price"][2:6] == ["no data"] * 4
    assert by_kind[name_of(DEV), "B2B"][2:6] == d(80, 200, 400, 200)
    assert amounts(block(wb)[name_of(DEV)]) == ["no data"] * 3


# MR-AC-10
def test_texts_of_the_sources_are_plain_text(tmp_path):
    hostile = (seen(1, publisher="+cmd|' /C calc'!A0", place="=1+1", url="https://example.com/=x"),
               seen(2, publisher="@SUM(A1)", place="-2+3"), seen(3, published="2020"))
    _, wb = build(tmp_path, estimate(), found=market(*hostile))
    ws = wb["Market rates"]

    texts = {c.value: c.data_type for row in ws.iter_rows() for c in row if isinstance(c.value, str)}
    for value in ("+cmd|' /C calc'!A0", "=1+1", "@SUM(A1)", "-2+3", "https://example.com/=x"):
        assert texts[value] == "s"
    assert "not counted" in texts  # published in 2020
    assert all(c.hyperlink is None for row in ws.iter_rows() for c in row)


def _cells(wb) -> dict:
    """Every sheet and cell, with what a person sees of it."""
    found: dict = {"sheets": wb.sheetnames}
    for ws in wb.worksheets:
        found[ws.title] = (
            {c.coordinate: (c.value, c.data_type, c.number_format, repr(c.fill), repr(c.font), repr(c.alignment),
                            repr(c.border)) for row in ws.iter_rows() for c in row},
            {k: (v.width, v.hidden) for k, v in ws.column_dimensions.items()},
            {k: v.height for k, v in ws.row_dimensions.items()}, ws.freeze_panes, ws.oddHeader.center.text)
    return found


# MR-AC-9
@pytest.mark.parametrize("found", [
    Market(),
    market(seen(1, "SPEC-designer")),
    market(*three(currency="EUR")),
    market(*three(amounts="gross")),
    market(*three(), shown_country="DE"),
    market(*three(), seen(4, country="DE")),  # several countries and none chosen
])
def test_without_market_rates_the_workbook_is_as_before(tmp_path, found):
    scenario_rows = [ScenarioRow(n, DEV, m, 1) for n, m in (("plain", "without-ai"), ("helped", "ai"))]
    for est in (estimate(), estimate(past=True),
                estimate([effort(DEV, "WI-001", "1"), effort(f"{DEV}+ai", "WI-001", "1")], scenario_rows)):
        plain = build_workbook(est, RATES, "en")
        with_market = build_workbook(est, RATES, "en", market=found, today=TODAY)
        assert _cells(with_market) == _cells(plain)


def test_the_check_wants_the_sheet_and_its_amounts(tmp_path):
    est, found = estimate(), market()
    path, _ = build(tmp_path, est, found=None)
    assert [r.status for r in check_workbook(path, est, RATES, found, today=TODAY)] == [CheckStatus.FAILED]

    path, wb = build(tmp_path, est, found=found)
    ws = wb["Market rates"]
    total = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == "Total amount")
    ws.cell(total, 8).value = "=1"  # any other formula
    wb.save(path)
    assert any(r.status is CheckStatus.FAILED for r in check_workbook(path, est, RATES, found, today=TODAY))

    path, _ = build(tmp_path, est, found=found)
    assert any(r.status is CheckStatus.FAILED for r in check_workbook(path, est, RATES, None, today=TODAY))


def test_a_wrong_market_rate_on_the_sheet_fails_the_check(tmp_path):
    est, found = estimate(), market()
    path, wb = build(tmp_path, est, found=found)
    ws = wb["Market rates"]
    row = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == name_of(DEV))
    ws.cell(row, 4).value = 999
    wb.save(path)

    assert any(r.status is CheckStatus.FAILED for r in check_workbook(path, est, RATES, found, today=TODAY))


def _total_row(wb, label: str = "Total amount") -> int:
    ws = wb["Market rates"]
    return next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == label)


def test_a_total_without_some_hours_or_costs_says_at_least(tmp_path):
    est, found = estimate(costs=[cost("COST-001", "one-off", "20"), cost("COST-002", "one-off", "no data")]), market()
    path, wb = build(tmp_path, est, found=found)
    ws = wb["Market rates"]
    total, other = _total_row(wb), _total_row(wb, text("estimate.xlsx.sheet_costs", "en"))

    passes(path, est, RATES, found)
    values = evaluate(wb)
    assert values["Market rates", f"J{total}"] == Decimal(3) and values["Market rates", f"J{other}"] == Decimal(1)
    for row in (total, other):
        shown, negative, zero = ws[f"J{row}"].number_format.split(";")
        assert ws[f"J{row}"].alignment.horizontal == "left"
        assert "at least" in shown and negative == zero == ""  # nothing is shown when nothing is missing


def test_no_other_costs_read_zero_and_unknown_ones_no_data(tmp_path):
    for costs, wanted in (([], False), ([cost("COST-001", "one-off", "no data")], True)):
        _, wb = build(tmp_path, estimate(costs=costs), found=market())
        ws = wb["Market rates"]
        row = _total_row(wb, text("estimate.xlsx.sheet_costs", "en"))
        assert ("no data" in ws.cell(row, 7).number_format) is wanted


def test_the_note_says_that_totals_hold_own_rates(tmp_path):
    for lang, words in (("en", "own rate"), ("pl", "stawka własna")):
        _, wb = build(tmp_path, estimate(), found=market(), lang=lang)
        assert words in wb[SHEET[lang]]["A6"].value


def test_the_check_types_a_rate_for_the_mode_too(tmp_path):
    est, found = _mode_estimate(), market()
    path, wb = build(tmp_path, est, rates=None, found=found)
    passes(path, est, None, found)
    ws = wb["Market rates"]
    for row in range(1, ws.max_row + 1):
        cell = ws.cell(row, 11)  # the own rate, read from the rate of the mode, else from the general one
        if isinstance(cell.value, str) and "!C" in cell.value:
            cell.value = '=IF(ISNUMBER(\'Rates\'!B5), \'Rates\'!B5, "")'
    wb.save(path)
    assert any(r.status is CheckStatus.FAILED for r in check_workbook(path, est, None, found, today=TODAY))


def took(*codes: str, name: str = "base", kind: str = "client-price", replaced: bool = False) -> tuple[Taken, ...]:
    return tuple(Taken(name, code, kind, "typical", TODAY, replaced) for code in codes)


# MR-AC-14
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_a_rate_taken_from_the_market_keeps_its_range(tmp_path, lang):
    est, rates = estimate(costs=[]), rate_set(SPEC_developer="200", SPEC_tester="50")
    found = Market(three(), taken=took(DEV))
    path, wb = build(tmp_path, est, rates, found, lang)

    passes(path, est, rates, found)
    rows = block(wb, lang)
    developer, tester = rows[name_of(DEV, lang)], rows[name_of(TESTER, lang)]
    assert amounts(developer) == d(1600, 4000, 8000)  # 20 hours at 80, 200 and 400
    assert developer[9] == text("estimate.xlsx.market_market_rate", lang)
    assert amounts(tester) == d(200, 200, 200) and tester[9] == text("estimate.xlsx.market_own_rate", lang)


# MR-AC-14
@pytest.mark.parametrize("typed, wanted, source", [
    (10, d(200, 200, 200), "own rate"), (None, d(1600, 4000, 8000), "market rate"),
    ("no data", d(1600, 4000, 8000), "market rate"), (200, d(1600, 4000, 8000), "market rate")])
def test_a_number_typed_over_a_taken_rate_wins(tmp_path, typed, wanted, source):
    est, found = estimate(costs=[]), Market(three(), taken=took(DEV))
    _, wb = build(tmp_path, est, rate_set(SPEC_developer="200"), found)
    sheet = wb["Rates"]
    next(sheet.cell(r, 2) for r in range(5, sheet.max_row + 1) if sheet.cell(r, 1).value == name_of(DEV)).value = typed
    row = block(wb)[name_of(DEV)]
    assert amounts(row) == wanted and row[9] == source


# MR-AC-14
def test_a_mode_priced_by_a_taken_general_rate_keeps_the_range(tmp_path):
    est, rates, found = _mode_estimate(), rate_set(SPEC_developer="200"), Market(three(), taken=took(DEV))
    path, wb = build(tmp_path, est, rates, found)
    passes(path, est, rates, found)
    row = block(wb)[name_of(f"{DEV}+ai")]
    assert amounts(row) == d(800, 2000, 4000) and row[9] == "market rate"


# MR-AC-14
@pytest.mark.parametrize("observations, taken", [
    (three(), took(DEV, replaced=True)), (three(), took(DEV, name="other")), (three(), took(DEV, kind="b2b")),
    ((*three()[:2], *three(TESTER, start=4)), took(DEV))])  # the last: no data any more
def test_other_rates_of_the_set_count_as_own(tmp_path, observations, taken):
    est, rates, found = estimate(costs=[]), rate_set(SPEC_developer="200"), Market(observations, taken=taken)
    path, wb = build(tmp_path, est, rates, found)
    passes(path, est, rates, found)
    row = block(wb)[name_of(DEV)]
    assert amounts(row) == d(4000, 4000, 4000) and row[9] == "own rate"


# MR-AC-14
def test_the_check_refuses_a_range_lost_for_a_taken_rate(tmp_path):
    est, rates, found = estimate(), rate_set(SPEC_developer="200"), Market(three(), taken=took(DEV))
    path, wb = build(tmp_path, est, rates, found)
    ws = wb["Market rates"]
    cell = next(ws.cell(r, 11) for r in range(1, ws.max_row + 1) if "=P" in str(ws.cell(r, 11).value))
    cell.value = f"=O{cell.row}"
    wb.save(path)
    assert any(r.status is CheckStatus.FAILED for r in check_workbook(path, est, rates, found, today=TODAY))


# MR-AC-15
def test_staff_leasing_is_shown_apart_from_the_client_price(tmp_path):
    est = estimate()
    found = market(*three()[:2], seen(3, kind="staff-leasing", typical="120"))
    path, wb = build(tmp_path, est, found=found)
    passes(path, est, RATES, found)
    kinds = [row[1:3] for row in rates_table(wb) if row[0] == name_of(DEV)]
    assert kinds == [["client price", "no data"], ["staff leasing", "no data"]]
