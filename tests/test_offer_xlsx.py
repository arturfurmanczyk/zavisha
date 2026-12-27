"""The private workbook of an offer (E1). All names, rates and amounts are made up."""
from dataclasses import replace
from decimal import Decimal

import openpyxl
import pytest

from test_offer_price import build, private, rate_set
from zavisha_core.estimate_xlsx_check import evaluate
from zavisha_core.export_files import mark_draft_excel
from zavisha_core.i18n import text
from zavisha_core.offer_margin import margins
from zavisha_core.offer_price import offer_price
from zavisha_core.offer_xlsx import build_pricing, check_pricing
from zavisha_core.results import CheckStatus

D = Decimal


def word(key, lang="en"):
    return text(f"offer.xlsx.{key}", lang)


def own_set(rates=None):
    return rate_set({"SPEC-developer": "60", "SPEC-tester": "40"} if rates is None else rates, name="own")


def made(tmp_path, settings=None, rates=None, own=None, lang="en", plan=None):
    """(workbook as saved and read, price, margins, path) of the plan's offer, unless `plan` gives another."""
    offer, est = build(tmp_path, **(PLAN if plan is None else plan))
    settings = private(reserve="15", step="100", cost_set="own") if settings is None else settings
    rates = rate_set() if rates is None else rates
    own = own_set() if own is None else own
    price = offer_price(offer, est, settings, rates)
    found = margins(offer, est, settings, price, own)
    path = tmp_path / "offer-pricing-r1.xlsx"
    build_pricing(offer, est, settings, price, found, rates, own, lang).save(path)
    return openpyxl.load_workbook(path), price, found, path


PLAN = dict(effort=(("SPEC-developer", "WI-001", "10 / 10 / 10"),),
            costs=(("COST-001", "one-off", 200, 200, 200),), treatments=(("COST-001", "included", "1"),))

TWO = dict(
    items=(("WI-001", "build"), ("WI-002", "build"), ("WI-003", "maintenance")),
    effort=(("SPEC-developer", "WI-001", "5 / 10 / 20"), ("SPEC-tester", "WI-002", "1 / 3 / 7"),
            ("SPEC-developer", "WI-003", "1 / 2 / 3"), ("ROLE-001", "WI-001", "4 / 4 / 4")),
    costs=(("COST-001", "one-off", 100, 200, 300), ("COST-002", "yearly", 10, 20, 30),
           ("COST-003", "one-off", 5, 7, 9)),
    stages=(("1", "once"), ("2", "yearly"), ("3", "once")),
    results=(("1", "WI-001"), ("3", "WI-002"), ("2", "WI-003")),
    treatments=(("COST-001", "included", "1"), ("COST-002", "included", "2"), ("COST-003", "internal"),
                ("ROLE-001", "client")),
)
RATES = {"SPEC-developer": "100", "SPEC-tester": "80"}


def rows_of(ws, first_text):
    """The numbers of the rows whose first cell is exactly this text."""
    return [row[0].row for row in ws.iter_rows() if row[0].value == first_text]


def column_of(ws, title):
    """The column letter of the first header cell with this title."""
    for row in ws.iter_rows():
        for cell in row:
            if cell.value == title:
                return cell.column_letter
    raise AssertionError(f"no column {title}")


def value(wb, sheet, column, row):
    return evaluate(wb)[sheet, f"{column}{row}"]


def offered(wb, stage):
    ws = wb[word("sheet_price")]
    return value(wb, ws.title, column_of(ws, word("column_offered")), rows_of(ws, stage)[0])


def total(wb, key="sum_once", column="column_offered"):
    ws = wb[word("sheet_price")]
    return value(wb, ws.title, column_of(ws, word(column)), rows_of(ws, word(key))[0])


def input_cell(wb, key):
    ws = wb[word("sheet_price")]
    return ws.cell(rows_of(ws, word(key))[0], 2)


def rate_cell(wb, code, column="column_client_rate"):
    ws = wb[word("sheet_rates")]
    return ws[f"{column_of(ws, word(column))}{rows_of(ws, code)[0]}"]


# OFF-AC-9
def test_the_workbook_gives_the_numbers_of_the_program(tmp_path):
    wb, price, found, path = made(tmp_path, rates=rate_set(RATES), plan=TWO)
    assert [offered(wb, s.number) for s in price.stages] == [s.price for s in price.stages]
    assert total(wb) == price.once
    assert total(wb, "sum_yearly") == price.yearly
    assert [r.status for r in check_pricing(path, price, found)] == [CheckStatus.PASSED]


def test_sheets_and_confidential_on_each(tmp_path):
    wb, *_ = made(tmp_path)
    assert wb.sheetnames == [word(f"sheet_{k}") for k in ("price", "margin", "hours", "rates")]
    for ws in wb.worksheets:
        assert ws["A1"].value == word("confidential")


def test_without_an_own_set_there_is_no_margin_sheet_and_no_own_rate(tmp_path):
    wb, price, found, path = made(tmp_path, settings=private(reserve="15", step="100"))
    assert found is None and word("sheet_margin") not in wb.sheetnames
    values = [c.value for ws in wb.worksheets for row in ws.iter_rows() for c in row]
    assert word("column_own_rate") not in values
    assert check_pricing(path, price, found)[0].status == CheckStatus.PASSED


def test_first_sheet_says_that_values_do_not_reach_the_offer(tmp_path):
    wb, *_ = made(tmp_path)
    cells = [c.value for row in wb[word("sheet_price")].iter_rows() for c in row]
    assert word("note_values") in cells and word("note_own_amounts") not in cells


def test_yellow_cells_are_reserve_step_and_both_rates(tmp_path):
    wb, *_ = made(tmp_path)
    for cell in (input_cell(wb, "reserve"), input_cell(wb, "step"), rate_cell(wb, "SPEC-developer"),
                 rate_cell(wb, "SPEC-developer", "column_own_rate")):
        assert cell.fill.start_color.rgb.endswith("FFF2CC")


# OFF-AC-9
def test_changed_reserve_and_rate_give_what_the_program_gives(tmp_path):
    wb, *_ = made(tmp_path, rates=rate_set(RATES), plan=TWO)
    input_cell(wb, "reserve").value = 20
    rate_cell(wb, "SPEC-developer").value = 117
    offer, est = build(tmp_path, **TWO)
    wanted = offer_price(offer, est, private(reserve="20", step="100"),
                         rate_set({**RATES, "SPEC-developer": "117"}))
    assert [offered(wb, s.number) for s in wanted.stages] == [s.price for s in wanted.stages]
    assert (total(wb), total(wb, "sum_yearly")) == (wanted.once, wanted.yearly)


def test_a_result_exactly_on_a_half_rounds_as_the_program(tmp_path):
    plan = dict(effort=(("SPEC-developer", "WI-001", "1 / 1 / 1"),))
    wb, price, found, path = made(tmp_path, settings=private(reserve="0", step="100"),
                                  rates=rate_set({"SPEC-developer": "150"}), plan=plan)
    assert offered(wb, "1") == price.stages[0].price == 200


@pytest.mark.parametrize("key", ["reserve", "step"])
def test_an_emptied_yellow_cell_means_no_data(tmp_path, key):
    wb, *_ = made(tmp_path)
    input_cell(wb, key).value = None
    assert offered(wb, "1") == word("no_data")
    assert total(wb) == word("no_data")
    assert total(wb, column="column_computed") == word("no_data")


def test_an_emptied_rate_gives_no_data_not_a_smaller_sum(tmp_path):
    wb, *_ = made(tmp_path, rates=rate_set(RATES), plan=TWO)
    rate_cell(wb, "SPEC-tester").value = None
    assert offered(wb, "3") == word("no_data")
    assert total(wb) == word("no_data")
    assert total(wb, column="column_labour_likely") == word("no_data")
    assert offered(wb, "1") == 1400  # not touched: 10 h at 100, reserve 150, cost 200, rounded to 100
    assert total(wb, "sum_yearly") != word("no_data")


def test_own_total_stays_when_the_reserve_changes(tmp_path):
    settings = private(reserve="15", step="100", own_total="2000", cost_set="own")
    wb, price, found, path = made(tmp_path, settings=settings, rates=rate_set(RATES), plan=TWO)
    assert check_pricing(path, price, found)[0].status == CheckStatus.PASSED
    before = [offered(wb, "1"), offered(wb, "3")]
    assert sum(before) == 2000
    input_cell(wb, "reserve").value = 50
    assert [offered(wb, "1"), offered(wb, "3")] == before
    assert total(wb, column="column_computed") > 2000
    cells = [c.value for row in wb[word("sheet_price")].iter_rows() for c in row]
    assert word("note_own_amounts") in cells


def test_own_amount_of_one_stage_is_a_value_and_the_others_follow(tmp_path):
    settings = private(reserve="15", step="100", own_stages={"3": "777"})
    wb, price, found, path = made(tmp_path, settings=settings, rates=rate_set(RATES), plan=TWO)
    assert check_pricing(path, price, found)[0].status == CheckStatus.PASSED
    input_cell(wb, "reserve").value = 100
    assert offered(wb, "3") == 777
    assert offered(wb, "1") == 2200  # 1000 + 1000 + 200


def margin_row(wb, case, block=0):
    ws = wb[word("sheet_margin")]
    row = rows_of(ws, word(case))[block]
    columns = [column_of(ws, word(k)) for k in ("column_price", "column_cost", "column_margin", "column_percent")]
    return [value(wb, ws.title, c, row) for c in columns]


# OFF-AC-8
def test_margin_sheet(tmp_path):
    wb, price, found, path = made(tmp_path)
    assert margin_row(wb, "column_likely") == [1400, 800, 600, D("42.9")]
    assert check_pricing(path, price, found)[0].status == CheckStatus.PASSED


def test_margin_follows_reserve_and_own_rate(tmp_path):
    wb, *_ = made(tmp_path)
    input_cell(wb, "reserve").value = 25  # 1000 + 250 + 200, to 1500 by 100
    rate_cell(wb, "SPEC-developer", "column_own_rate").value = 70
    assert margin_row(wb, "column_likely") == [1500, 900, 600, D("40")]
    rate_cell(wb, "SPEC-developer", "column_own_rate").value = None
    assert margin_row(wb, "column_likely")[1:] == [word("no_data")] * 3
    input_cell(wb, "reserve").value = None
    assert margin_row(wb, "column_low")[0] == word("no_data")


def test_margin_of_both_kinds_matches_the_program(tmp_path):
    wb, price, found, path = made(tmp_path, rates=rate_set(RATES), plan=TWO)
    for block, kind in enumerate(("once", "yearly")):
        for case in ("low", "likely", "high"):
            price_, cost, margin, percent = margin_row(wb, f"column_{case}", block)
            one = found[kind]
            assert (cost, margin, percent) == (getattr(one.cost, case), getattr(one.margin, case),
                                               getattr(one.percent, case))


# OFF-AC-8
def test_missing_own_rate_shows_names_and_no_figure(tmp_path):
    wb, price, found, path = made(tmp_path, own=own_set({"SPEC-other": "1"}))
    ws = wb[word("sheet_margin")]
    cells = [c.value for row in ws.iter_rows() for c in row if c.value is not None]
    assert word("missing").format(names="developer") in cells
    assert not rows_of(ws, word("column_likely"))
    assert check_pricing(path, price, found)[0].status == CheckStatus.PASSED


HOURS = dict(settlement="time-and-material", items=(("WI-001", "build"), ("WI-002", "maintenance")),
             effort=(("SPEC-developer", "WI-001", "10 / 15 / 20"), ("SPEC-developer", "WI-002", "1 / 2 / 3")),
             stages=(("1", "once"), ("2", "yearly")), results=(("1", "WI-001"), ("2", "WI-002")))


def test_hours_worked_lines_and_margin(tmp_path):
    wb, price, found, path = made(tmp_path, settings=private(reserve=None, cost_set="own"),
                                  rates=rate_set({"SPEC-developer": "99.99"}), plan=HOURS)
    ws = wb[word("sheet_price")]
    once, yearly = rows_of(ws, "developer")
    low, high = (column_of(ws, word(f"column_amount_{k}")) for k in ("low", "high"))
    assert (value(wb, ws.title, low, once), value(wb, ws.title, high, once)) == (1000, 2000)
    assert total(wb, "sum_yearly", "column_amount_high") == price.lines[1].high
    assert margin_row(wb, "column_likely")[2] == found["once"].margin.likely
    assert check_pricing(path, price, found)[0].status == CheckStatus.PASSED
    assert not rows_of(ws, word("reserve")) and not rows_of(ws, word("step"))
    rate_cell(wb, "SPEC-developer").value = None
    assert total(wb, column="column_amount_low") == word("no_data")
    assert margin_row(wb, "column_likely")[0] == word("no_data")


def test_hours_sheet_has_a_row_per_item_and_code_with_its_stage(tmp_path):
    wb, *_ = made(tmp_path, rates=rate_set(RATES), plan=TWO)
    ws = wb[word("sheet_hours")]
    stage = column_of(ws, word("column_stage"))
    rows = {(ws[f"A{r}"].value, ws[f"C{r}"].value): ws[f"{stage}{r}"].value
            for r in range(3, ws.max_row + 1) if ws[f"A{r}"].value}
    client = f"ROLE-001 ({text('offer.docx.client', 'en')})"
    assert rows == {("WI-001", "developer"): "1", ("WI-002", "tester"): "3", ("WI-003", "developer"): "2",
                    ("WI-001", client): "1"}


def test_remarks_stand_in_words(tmp_path):
    wb, *_ = made(tmp_path, settings=private(own_total="1", cost_set="own"))
    cells = [c.value for row in wb[word("sheet_price")].iter_rows() for c in row]
    assert word("remarks") in cells
    for key in ("below-highest", "below-likely", "below-own-cost"):
        assert text(f"offer.remark.{key}", "en") in cells


def test_no_text_of_the_project_becomes_a_formula(tmp_path):
    offer, est = build(tmp_path, **PLAN)
    offer.stages[0] = type(offer.stages[0])("1", "=1+1", "once", 1)
    est.items[0] = replace(est.items[0], name='=HYPERLINK("x")')
    settings = private(reserve="0", cost_set="own")
    price = offer_price(offer, est, settings, rate_set())
    wb = build_pricing(offer, est, settings, price, margins(offer, est, settings, price, own_set()), rate_set(),
                       own_set(), "en")
    found = [c for ws in wb.worksheets for row in ws.iter_rows() for c in row
             if str(c.value) in ("=1+1", '=HYPERLINK("x")')]
    assert len(found) == 2 and all(c.data_type == "s" for c in found)


def test_polish(tmp_path):
    wb, price, found, path = made(tmp_path, lang="pl")
    assert wb.sheetnames[0] == word("sheet_price", "pl")
    assert check_pricing(path, price, found)[0].status == CheckStatus.PASSED


def test_check_passes_after_the_draft_mark(tmp_path):
    wb, price, found, path = made(tmp_path)
    mark_draft_excel(wb, word("draft"))
    wb.save(path)
    assert wb.worksheets[0]["C1"].value == word("draft")
    assert check_pricing(path, price, found)[0].status == CheckStatus.PASSED


@pytest.mark.parametrize("sheet, column", [("sheet_price", "column_offered"), ("sheet_margin", "column_margin")])
def test_check_finds_a_wrong_number_and_names_no_amount(tmp_path, sheet, column):
    wb, price, found, path = made(tmp_path)
    ws = wb[word(sheet)]
    row = rows_of(ws, "1" if sheet == "sheet_price" else word("column_likely"))[0]
    ws[f"{column_of(ws, word(column))}{row}"] = 123456
    wb.save(path)
    results = check_pricing(path, price, found)
    assert results and all(r.status == CheckStatus.FAILED for r in results)
    assert all("123456" not in r.message and "1400" not in r.message for r in results)


def test_check_of_a_damaged_file(tmp_path):
    _, price, found, path = made(tmp_path)
    path.write_bytes(b"not a workbook")
    assert check_pricing(path, price, found)[0].status == CheckStatus.ERROR


# OFF-AC-9
def test_the_highest_case_holds_the_highest_costs_in_the_price(tmp_path):
    wb, price, *_ = made(tmp_path, rates=rate_set(RATES), plan=TWO)
    wanted = {kind: sum(s.labour.high + s.included.high for s in price.stages if s.kind == kind)
              for kind in ("once", "yearly")}
    assert total(wb, column="column_highest") == wanted["once"]
    assert total(wb, "sum_yearly", "column_highest") == wanted["yearly"]


def test_a_price_rounded_to_zero_has_no_percent(tmp_path):
    wb, *_ = made(tmp_path)
    input_cell(wb, "step").value = 1000000
    assert offered(wb, "1") == 0
    ws = wb[word("sheet_margin")]
    row = rows_of(ws, word("column_likely"))[0]
    assert value(wb, ws.title, column_of(ws, word("column_percent")), row) == word("no_data")
