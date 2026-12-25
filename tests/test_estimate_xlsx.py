from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest
from openpyxl.utils import column_index_from_string, get_column_letter

from zavisha_core.artifact import Artifact
from zavisha_core.estimate_money import options
from zavisha_core.estimate_rates import RateSet
from zavisha_core.estimate_spec import COST_KINDS, KINDS, RELEASES, Cost, Effort, Estimate, WorkItem
from zavisha_core.estimate_xlsx import build_workbook
from zavisha_core.i18n import EN_TERMS, text

_REF_RE = re.compile(r"(?:'((?:[^']|'')+)'!)?\b([A-Z]+)([0-9]+)(?::([A-Z]+)([0-9]+))?")


def value_of(wb, sheet: str, address: str):
    """A small calculator for the formula forms the workbook may use."""
    value = wb[sheet][address].value
    if wb[sheet][address].data_type != "f":
        return value
    body = value[1:]
    guard = re.fullmatch(r'IF\(ISNUMBER\(([^()]+)\), (.*), "([^"]*)"\)', body)
    if guard:
        name, column, row = _REF_RE.fullmatch(guard[1]).groups()[:3]
        tested = value_of(wb, name or sheet, f"{column}{row}")
        if not isinstance(tested, (int, float)):
            return guard[3]
        body = guard[2]

    def number(item) -> float:
        return item if isinstance(item, (int, float)) else 0

    def sumifs(values, *pairs) -> float:
        return sum(number(v) for i, v in enumerate(values)
                   if all(pairs[p][i] == pairs[p + 1] for p in range(0, len(pairs), 2)))

    def reference(match) -> str:
        name, first_column, first_row, last_column, last_row = match.groups()
        target = (name or sheet).replace("''", "'")
        if last_column is None:
            return f"cell({target!r}, '{first_column}{first_row}')"
        cells = [f"cell({target!r}, '{get_column_letter(c)}{r}')"
                 for c in range(column_index_from_string(first_column), column_index_from_string(last_column) + 1)
                 for r in range(int(first_row), int(last_row) + 1)]
        return f"[{', '.join(cells)}]"

    return eval(_REF_RE.sub(reference, body), {
        "cell": lambda s, a: value_of(wb, s, a), "SUM": lambda v: sum(map(number, v)), "SUMIFS": sumifs})


def item(item_id: str, kind: str, release: str, name: str = "work") -> WorkItem:
    return WorkItem(item_id, name, kind, release, (), "source", 1)


def effort(role: str, item_id: str, hours: str, status: str = "proposed") -> Effort:
    return Effort(role, item_id, hours, "reason", hours if status == "confirmed" else "", status, "", 1)


def cost(cost_id: str, kind: str, release: str, amount: str) -> Cost:
    low, likely, high = amount.split("/") if "/" in amount else (amount,) * 3
    return Cost(cost_id, "licence", kind, release, low, likely, high, "offer", 1)


def estimate(name: str = "work", later: bool = True, unknown_cost: bool = False) -> Estimate:
    items = [item("WI-001", "build", "first", name), item("WI-002", "maintenance", "first"),
             item("WI-003", "business-time", "first")]
    rows = [effort("ROLE-001", "WI-001", "1 / 2 / 4", "confirmed"), effort("ROLE-002", "WI-003", "1 / 1 / 2"),
            effort("ROLE-001", "WI-002", "1 / 1 / 1")]
    costs = [cost("COST-001", "one-off", "first", "10/20/30"), cost("COST-002", "yearly", "first", "1/2/3")]
    if later:
        items.append(item("WI-004", "build", "later"))
        rows.append(effort("ROLE-002", "WI-004", "1 / 2 / 3"))
    if unknown_cost:
        costs.append(cost("COST-003", "one-off", "first", "no data"))
    path = Path("estimate-r2.md")
    context = {"Estimated": "Portal", "Currency": "PLN", "Amounts": "net", "Running years": "2", "Hours per day": "8"}
    return Estimate(path=path, art=Artifact(path, {"date": "2026-01-02"}, "", {}), context=context, items=items,
                    effort=rows, costs=costs, coverage=[], not_estimated=[], feedback=[], changes=[], totals=[])


def rate_set(first: str | None = "100", second: str | None = "200") -> RateSet:
    rates = {"ROLE-001": None if first is None else Decimal(first),
             "ROLE-002": None if second is None else Decimal(second)}
    return RateSet("base", dt.date(2026, 1, 1), "PLN", "net", rates)


def reload(tmp_path: Path, wb):
    wb.save(tmp_path / "estimate.xlsx")
    return openpyxl.load_workbook(tmp_path / "estimate.xlsx")


def summary(wb, scope: str, measure: str, lang: str = "en") -> tuple[list, str | None]:
    """(values of low, likely, high; note) of one row of the first sheet."""
    name = wb.sheetnames[0]
    wanted = (text(f"estimate.xlsx.{scope}", lang), text(f"estimate.xlsx.{measure}", lang))
    for row in range(11, wb[name].max_row + 1):
        if (wb[name][f"A{row}"].value, wb[name][f"B{row}"].value) == wanted:
            return [value_of(wb, name, f"{c}{row}") for c in "CDE"], wb[name][f"F{row}"].value
    raise AssertionError(f"no row {wanted}")


@pytest.mark.parametrize("lang, titles", [
    ("en", ["Summary", "Hours", "Other costs", "Rates"]),
    ("pl", ["Podsumowanie", "Godziny", "Inne koszty", "Stawki"]),
])
# AC-17
def test_ac_17_sheets_and_totals(tmp_path: Path, lang: str, titles: list[str]) -> None:
    est = estimate()
    wb = reload(tmp_path, build_workbook(est, rate_set(), lang))

    assert wb.sheetnames == titles
    assert wb.calculation.fullCalcOnLoad
    expected = options(est, rate_set())
    for scope in ("first", "all"):
        for measure, key in (("one_off", "one-off"), ("yearly", "yearly"), ("total", "total")):
            value = expected[scope][key].value
            assert summary(wb, scope, measure, lang) == ([value.low, value.likely, value.high], None)
    assert summary(wb, "first", "own_hours", lang)[0] == [1, 2, 4]
    assert summary(wb, "first", "business_hours", lang)[0] == [1, 1, 2]
    assert summary(wb, "all", "yearly_hours", lang)[0] == [1, 1, 1]
    hours = wb[titles[1]]
    no_data = text("estimate.no_data", lang)
    assert hours["J2"].value == f"=IF(ISNUMBER('{titles[3]}'!B5), '{titles[3]}'!B5, \"{no_data}\")"
    assert hours["K2"].value.startswith("=IF(ISNUMBER(J2), F2*J2, ")
    assert hours["I2"].value == text("estimate.xlsx.confirmed", lang)
    assert hours["I3"].value == text("estimate.xlsx.proposed", lang)
    assert hours["F2"].fill.start_color.rgb == wb[titles[3]]["B1"].fill.start_color.rgb
    assert hours["A3"].fill.start_color.rgb != hours["A2"].fill.start_color.rgb
    for ws in wb.worksheets:
        assert ws.freeze_panes
        assert ws.page_setup.orientation == "landscape"
        assert ws.page_setup.fitToWidth == 1


# AC-17: a changed rate reaches the totals.
def test_ac_17_formulas_follow_an_input(tmp_path: Path) -> None:
    wb = reload(tmp_path, build_workbook(estimate(), rate_set(), "en"))
    before = summary(wb, "all", "total")[0]
    wb["Rates"]["B5"].value = 101
    # ROLE-001: build 1/2/4 hours once and 1/1/1 hours in each of 2 years.
    assert [a - b for a, b in zip(summary(wb, "all", "total")[0], before)] == [3, 4, 6]


# AC-17
def test_ac_17_no_rates(tmp_path: Path) -> None:
    wb = reload(tmp_path, build_workbook(estimate(), None, "en"))

    assert wb["Rates"]["B5"].value == "no data"
    assert value_of(wb, "Hours", "K2") == "no data"
    # COST-001 is known, so the one-off cost is a lower bound.
    assert summary(wb, "first", "one_off") == ([10, 20, 30], "at least, without: ROLE-001, ROLE-002")
    assert summary(wb, "later", "one_off") == (["no data"] * 3, "at least, without: ROLE-002")
    assert summary(wb, "later", "total")[0] == ["no data"] * 3
    assert summary(wb, "all", "total")[0] == [12, 24, 36]


# AC-17
def test_ac_17_one_missing_rate(tmp_path: Path) -> None:
    wb = reload(tmp_path, build_workbook(estimate(), rate_set(second=None), "pl"))

    assert wb["Stawki"]["B6"].value == "brak danych"
    assert summary(wb, "later", "one_off", "pl") == (["brak danych"] * 3, "co najmniej, bez: ROLE-002")
    assert summary(wb, "all", "total", "pl") == ([312, 424, 636], "co najmniej, bez: ROLE-002")


# AC-17: Excel reads a plain reference to an empty cell as 0, so a deleted rate would look like a rate of 0.
def test_ac_17_an_emptied_rate_is_no_data(tmp_path: Path) -> None:
    wb = reload(tmp_path, build_workbook(estimate(), rate_set(), "en"))
    wb["Rates"]["B6"].value = None

    assert value_of(wb, "Hours", "J3") == "no data"
    assert value_of(wb, "Hours", "K3") == "no data"
    assert summary(wb, "later", "one_off")[0] == ["no data"] * 3


# AC-17
def test_ac_17_one_missing_cost(tmp_path: Path) -> None:
    wb = reload(tmp_path, build_workbook(estimate(unknown_cost=True), rate_set(), "en"))

    assert [wb["Other costs"][f"{c}4"].value for c in "EFG"] == ["no data"] * 3
    assert summary(wb, "first", "one_off") == ([310, 420, 830], "at least, without: COST-003 (licence)")
    assert summary(wb, "first", "yearly")[1] is None


# AC-17
def test_ac_17_no_later_items(tmp_path: Path) -> None:
    wb = reload(tmp_path, build_workbook(estimate(later=False), rate_set(), "en"))

    assert summary(wb, "later", "total") == ([0, 0, 0], None)
    assert summary(wb, "all", "total") == summary(wb, "first", "total")


# AC-17
@pytest.mark.parametrize("name", ["=1+1", "+1", "-1", "@SUM(A1)"])
def test_ac_17_text_is_never_a_formula(tmp_path: Path, name: str) -> None:
    wb = reload(tmp_path, build_workbook(estimate(name=name), rate_set(), "en"))

    cell = wb["Hours"]["B2"]
    assert (cell.value, cell.data_type) == (name, "s")


# AC-17
def test_ac_17_changes_sheet(tmp_path: Path) -> None:
    new = estimate()
    new.effort[0] = effort("ROLE-001", "WI-001", "2 / 3 / 5", "confirmed")
    wb = reload(tmp_path, build_workbook(new, rate_set("110"), "en", (estimate(), rate_set())))

    assert wb.sheetnames[-1] == "Changes"
    ws = wb["Changes"]
    assert (ws["A2"].value, ws["B2"].value, ws["C2"].value) == ("changed", "WI-001", "+1 / +1 / +1")
    assert ws["C2"].data_type == "s"
    rows = {ws[f"A{r}"].value: [ws.cell(r, c).value for c in range(2, 6)] for r in range(3, ws.max_row + 1)}
    assert rows["Change of the total from scope"] == [100, 100, 100, "calculated by the program"]
    # ROLE-001 over one-off and 2 years: 4/5/7 hours, at 10 more per hour.
    assert rows["Change of the total from rates"] == [40, 50, 70, "calculated by the program"]


# AC-17
def test_ac_17_sheet_titles_fit() -> None:
    titles = [key for key in EN_TERMS if key.startswith("estimate.xlsx.sheet_")]
    assert len(titles) == 5
    assert all(len(text(key, lang)) <= 31 for key in titles for lang in ("en", "pl"))


def test_polish_workbook_shows_words_and_gives_the_english_totals(tmp_path: Path) -> None:
    est = estimate()
    est.items.append(item("WI-005", "unknown-kind", "first"))
    books = {lang: reload(tmp_path, build_workbook(est, rate_set(), lang)) for lang in ("en", "pl")}
    for scope in ("first", "later", "all"):
        for measure in ("one_off", "yearly", "total", "own_hours", "business_hours", "yearly_hours"):
            assert summary(books["pl"], scope, measure, "pl")[0] == summary(books["en"], scope, measure)[0]
    hours, costs = books["pl"]["Godziny"], books["pl"]["Inne koszty"]
    assert [hours[f"C{r}"].value for r in (2, 3, 4)] == ["budowa", "czas biznesu", "utrzymanie"]
    assert [hours[f"D{r}"].value for r in (2, 5)] == ["pierwsze wydanie", "później"]
    assert [costs[f"C{r}"].value for r in (2, 3)] == ["jednorazowy", "roczny"]
    assert books["en"]["Hours"]["C2"].value == "build" and books["en"]["Other costs"]["D2"].value == "first"


def test_every_code_has_its_own_word_and_unknown_codes_stay() -> None:
    codes = [k.removeprefix("estimate.xlsx.code_") for k in EN_TERMS if k.startswith("estimate.xlsx.code_")]
    assert sorted(codes) == sorted((*KINDS, *COST_KINDS, *RELEASES))
    for column in (KINDS, COST_KINDS, RELEASES):
        words = [text(f"estimate.xlsx.code_{code}", "pl").casefold() for code in column]
        assert len(set(words)) == len(column) and not any(set("*?~<>=") & set(word) for word in words)
    est = estimate()
    est.items[0] = item("WI-001", "odd", "first")
    assert build_workbook(est, rate_set(), "pl")["Godziny"]["C2"].value == "odd"


@pytest.mark.parametrize("lang, note", [("en", "calculated by the program; without: "),
                                        ("pl", "obliczone przez program; bez: ")])
def test_changes_note_names_costs_and_has_no_lower_bound(tmp_path: Path, lang: str, note: str) -> None:
    new = estimate(unknown_cost=True)
    new.effort[0] = effort("ROLE-001", "WI-001", "2 / 3 / 5", "confirmed")
    wb = reload(tmp_path, build_workbook(new, rate_set(), lang, (estimate(), rate_set())))
    notes = [c.value for c in wb.worksheets[-1]["E"] if c.value and "COST-003" in c.value]
    assert notes == [note + "COST-003 (licence)"]
