"""The form a firm fills in: built, filled in by the test, read back. All names and numbers are made up."""
from datetime import date, datetime
from decimal import Decimal

import openpyxl
import pytest

from test_rfp_checks import build, rows
from zavisha_core.outgoing_check import file_texts
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.rfp_form import build_form, is_form, read_form
from zavisha_core.rfp_offers import Version
from zavisha_core.rfp_spec import form_code, load_request

SHEETS = ("How to fill in", "Prices", "Requirements", "Terms", "Assumptions and exclusions")
PARTS = ["| PART-001 | Ordering | Screens of orders | one-off | first | REQ-001, REQ-002 |",
         "| PART-002 | Support | Help after start | yearly | first | NFR-001, NFR-002 |",
         "| PART-003 | Reports | Lists of orders | one-off | later | REQ-001 |"]


@pytest.fixture
def made(tmp_path):
    root, path = build(tmp_path)
    rows(path, "parts", PARTS)
    request = load_request(path)
    target = tmp_path / "offer-form-r1.xlsx"
    build_form(request, "en", draft=False).save(target)
    return request, target


def open_form(target):
    return openpyxl.load_workbook(target)


def row_of(sheet, ident):
    return next(cell.row for cell in sheet["A"] if cell.value == ident)


def label_row(sheet, label, column="A"):
    return next(cell.row for cell in sheet[column] if cell.value == label)


def save(book, target):
    book.save(target)
    return target


def read(made, book):
    request, target = made
    return read_form(save(book, target), request)


def refusal(result):
    assert isinstance(result, list), result
    assert all(isinstance(r, CheckResult) and r.status is CheckStatus.FAILED for r in result)
    return " ".join(f"{r.message} {r.location}" for r in result)


def fill_typed(book):
    """The values a firm types: a whole number, a decimal comma, spaces between digits."""
    prices = book["Prices"]
    prices[f"B{label_row(prices, 'Kind of price')}"] = "fixed"
    one, two, three = (row_of(prices, f"PART-00{n}") for n in (1, 2, 3))
    prices[f"E{one}"], prices[f"G{one}"], prices[f"H{one}"] = "yes", 120, 45000
    prices[f"E{two}"], prices[f"H{two}"], prices[f"I{two}"] = "yes", "12 500,50", "per year"
    prices[f"E{three}"], prices[f"F{three}"] = "in another part", "PART-001"
    needs = book["Requirements"]
    needs[f"E{row_of(needs, 'REQ-001')}"] = "yes"
    needs[f"E{row_of(needs, 'REQ-002')}"] = "partly"
    needs[f"F{row_of(needs, 'REQ-002')}"] = "=only the list"
    terms = book["Terms"]
    terms[f"D{row_of(terms, 'TQ-001')}"] = "24 months"
    other = book["Assumptions and exclusions"]
    first = label_row(other, "Assumption or exclusion") + 1
    other[f"A{first}"], other[f"B{first}"], other[f"C{first}"] = "exclusion", "No migration", "PART-002"
    how = book["How to fill in"]
    how[f"B{label_row(how, 'Offer valid until')}"] = datetime(2027, 3, 1)


# RFP-AC-7
def test_the_typed_values_come_back(made):
    book = open_form(made[1])
    fill_typed(book)
    version = read(made, book)
    assert isinstance(version, Version), version
    assert version.round == 1 and version.price_kind == "fixed" and version.valid_until == date(2027, 3, 1)
    assert version.parts["PART-001"].state == "price"
    assert (version.parts["PART-001"].amount, version.parts["PART-001"].hours) == (Decimal(45000), Decimal(120))
    assert version.parts["PART-002"].amount == Decimal("12500.50") and version.parts["PART-002"].words == "per year"
    assert (version.parts["PART-003"].state, version.parts["PART-003"].included_in) == ("included", "PART-001")
    assert version.answers["REQ-001"].state == "yes"
    assert version.answers["REQ-002"].state == "partly" and version.answers["REQ-002"].words == "=only the list"
    assert version.answers["NFR-001"].state == "missing"
    assert (version.terms["TQ-001"].state, version.terms["TQ-001"].words) == ("yes", "24 months")
    assert [(e.kind, e.text, e.part) for e in version.exclusions] == [("exclusion", "No migration", "PART-002")]
    assert set(version.digests) == {"form"}
    assert version.firm_totals == {} and version.unread == ()


# RFP-AC-8
@pytest.mark.parametrize("typed,state,amount", [
    (None, "missing", None), (0, "price", Decimal(0)), ("10 000 PLN", "price", Decimal(10000)),
    ("10 000 zł", "price", Decimal(10000)), ("from 10 000", "unclear", None), ("10000-12000", "unclear", None),
    ("10 000 EUR", "unclear", None), ("1.500", "unclear", None), ("to be agreed", "unclear", None),
    ("=100+20", "unclear", None), (-5, "unclear", None)])
def test_each_kind_of_price_cell(made, typed, state, amount):
    book = open_form(made[1])
    prices = book["Prices"]
    row = row_of(prices, "PART-001")
    prices[f"E{row}"], prices[f"H{row}"] = "yes", typed
    version = read(made, book)
    value = version.parts["PART-001"]
    assert (value.state, value.amount) == (state, amount)
    if state == "unclear":
        assert str(typed) in value.words


@pytest.mark.parametrize("included,named,price,state", [
    ("no", None, None, "not-offered"), ("no", None, 5, "unclear"), ("in another part", None, None, "unclear"),
    ("in another part", "PART-002", 5, "unclear"), ("in another part", "PART-001", None, "unclear"),
    ("maybe", None, 5, "unclear"), (None, None, 5, "price"), (None, None, None, "missing"),
    ("yes", None, None, "missing")])
def test_included_and_price_together(made, included, named, price, state):
    book = open_form(made[1])
    prices = book["Prices"]
    row = row_of(prices, "PART-001")
    prices[f"E{row}"], prices[f"F{row}"], prices[f"H{row}"] = included, named, price
    assert read(made, book).parts["PART-001"].state == state


def test_extra_costs(made):
    book = open_form(made[1])
    prices = book["Prices"]
    first = label_row(prices, "Cost", "B") + 1
    prices[f"B{first}"], prices[f"C{first}"], prices[f"D{first}"], prices[f"H{first}"] = "Licences", "yearly", "first release", 900
    prices[f"B{first + 1}"], prices[f"H{first + 1}"] = "Travel", "as needed"
    one, two = read(made, book).extras
    assert (one.name, one.kind, one.release, one.value.amount) == ("Licences", "yearly", "first", Decimal(900))
    assert (two.kind, two.release, two.value.state) == ("", "", "unclear")


def test_a_sum_typed_over_and_your_own_total(made):
    book = open_form(made[1])
    prices = book["Prices"]
    prices[f"H{label_row(prices, 'One-off, first release', 'B')}"] = 99
    prices[f"H{label_row(prices, 'Your own total (optional)', 'B')}"] = "1 000"
    version = read(made, book)
    assert version.firm_totals == {"first": Decimal(99), "own": Decimal(1000)}


def test_a_sum_typed_over_with_its_currency(made):
    book = open_form(made[1])
    prices = book["Prices"]
    prices[f"H{label_row(prices, 'One-off, first release', 'B')}"] = "12 500 zł"
    assert read(made, book).firm_totals == {"first": Decimal(12500)}


def test_the_sums_are_live_formulas(made):
    prices = open_form(made[1])["Prices"]
    for label in ("One-off, first release", "One-off, later", "One-off, whole scope", "Yearly", "Total for 3 years"):
        assert str(prices[f"H{label_row(prices, label, 'B')}"].value).startswith("=")


# RFP-AC-7
def test_a_draft_form_is_refused(made, tmp_path):
    request, _ = made
    target = tmp_path / "draft.xlsx"
    build_form(request, "en", draft=True).save(target)
    assert "draft" in refusal(read_form(target, request)).lower()


def test_an_unknown_code_is_refused(made):
    book = open_form(made[1])
    how = book["How to fill in"]
    how[f"B{label_row(how, 'Code of the form')}"] = "0" * 12
    assert "code" in refusal(read(made, book))


@pytest.mark.parametrize("sheet,cell", [("Prices", "B6"), ("Requirements", "B2"), ("Terms", "C2")])
def test_a_changed_fixed_cell_is_named(made, sheet, cell):
    book = open_form(made[1])
    assert book[sheet][cell].value
    book[sheet][cell] = "something else"
    message = refusal(read(made, book))
    assert f"{sheet}!{cell}" in message


def test_a_deleted_row_is_refused(made):
    book = open_form(made[1])
    prices = book["Prices"]
    prices.delete_rows(row_of(prices, "PART-002"))
    assert "Prices!" in refusal(read(made, book))


def test_rows_sorted_by_the_firm_are_refused(made):
    book = open_form(made[1])
    needs = book["Requirements"]
    a, b = row_of(needs, "REQ-001"), row_of(needs, "REQ-002")
    for column in "ABCDEF":
        needs[f"{column}{a}"].value, needs[f"{column}{b}"].value = needs[f"{column}{b}"].value, needs[f"{column}{a}"].value
    assert "Requirements!" in refusal(read(made, book))


def test_a_renamed_sheet_is_refused(made):
    book = open_form(made[1])
    book["Terms"].title = "Conditions"
    assert "Terms" in refusal(read(made, book))


def test_an_added_sheet_and_text_outside_the_yellow_cells_are_refused(made):
    book = open_form(made[1])
    book.create_sheet("Notes")["A1"] = "the price excludes testing"
    assert "Notes" in refusal(read(made, book))
    book = open_form(made[1])
    del book["Notes"]
    book["Prices"]["K3"] = "the price excludes testing"
    assert "Prices!K3" in refusal(read(made, book))


def test_a_comment_is_named_as_unread(made):
    book = open_form(made[1])
    book["Prices"]["H6"].comment = openpyxl.comments.Comment("excludes testing", "x")
    assert any("Prices!H6" in item for item in read(made, book).unread)


def test_the_form_of_another_round_is_read_with_its_own_request(made):
    request, target = made
    second = request.path.with_name("rfp-r2.md")
    second.write_bytes(request.path.read_bytes().replace(b"| Round | 1 |", b"| Round | 2 |"))
    assert "code" in refusal(read_form(target, load_request(second)))
    assert isinstance(read_form(target, request), Version)


def bare_copy(source, target):
    """The values alone, as some programs save a form: no styles, no lists, no protection."""
    old = openpyxl.load_workbook(source)
    new = openpyxl.Workbook()
    new.remove(new.active)
    for sheet in old:
        copy = new.create_sheet(sheet.title)
        for line in sheet.iter_rows():
            for cell in line:
                if cell.value is not None:
                    copy[cell.coordinate] = cell.value
    new.save(target)


# RFP-AC-7
def test_a_form_saved_without_styles_and_lists(made, tmp_path):
    request, target = made
    book = open_form(target)
    fill_typed(book)
    book.save(target)
    bare = tmp_path / "bare.xlsx"
    bare_copy(target, bare)
    assert is_form(bare)
    version = read_form(bare, request)
    assert isinstance(version, Version), version
    assert version.parts["PART-001"].amount == Decimal(45000)


def test_is_form(made, tmp_path):
    other = tmp_path / "other.xlsx"
    book = openpyxl.Workbook()
    book.active["A1"] = "our price list"
    book.save(other)
    assert is_form(made[1])
    assert not is_form(other)
    assert not is_form(tmp_path / "missing.xlsx")
    broken = tmp_path / "broken.xlsx"
    broken.write_bytes(b"not a file")
    assert not is_form(broken)
    assert "cannot be read" in refusal(read_form(broken, made[0]))


def test_a_project_text_never_becomes_a_formula(tmp_path):
    root, path = build(tmp_path)
    rows(path, "parts", ["| PART-001 | =1+1 | =SUM(A1) | one-off | first | REQ-001 |"])
    book = build_form(load_request(path), "en", draft=False)
    cells = [c for c in book["Prices"]["B"] if c.value == "=1+1"]
    assert cells and cells[0].data_type == "s"


# RFP-AC-4
def test_nothing_internal_is_in_the_form(made, tmp_path):
    request, target = made
    rows(request.path, "work-mapping", ["| PART-001 | WI-001 | COST-001 |"])
    rows(request.path, "confidential", ["| HiddenFirm | name | replace | the shop |"])
    rows(request.path, "criteria", ["| CRIT-001 | secret criterion | 100 | yes |"])
    rows(request.path, "our-side", ["| testing | our side | SECRETREASON |"])
    rows(request.path, "open-questions", ["| Q-001 | secretquestion | TBD | open |"])
    other = tmp_path / "f.xlsx"
    build_form(load_request(request.path), "en", draft=False).save(other)
    text = "\n".join(t for _place, t in file_texts(other))
    for unwanted in ("WI-001", "COST-001", "HiddenFirm", "secret criterion", "CRIT-", "SECRETREASON",
                     "secretquestion", "openpyxl"):
        assert unwanted not in text, unwanted


def test_the_code_says_nothing_of_the_project(made):
    how = open_form(made[1])["How to fill in"]
    assert how[f"B{label_row(how, 'Code of the form')}"].value == form_code(made[0])


def test_only_yellow_cells_are_open_and_there_is_no_password(made):
    book = open_form(made[1])
    for sheet in book:
        assert sheet.protection.sheet and not sheet.protection.password
    prices = book["Prices"]
    row = row_of(prices, "PART-001")
    assert not prices[f"H{row}"].protection.locked and prices[f"B{row}"].protection.locked
    assert prices[f"H{row}"].fill.start_color.rgb.endswith("FFF2CC")
    assert book["Prices"].data_validations.dataValidation


def test_polish_form_round_trip(tmp_path):
    root, path = build(tmp_path)
    request = load_request(path)
    target = tmp_path / "f.xlsx"
    build_form(request, "pl", draft=False).save(target)
    book = openpyxl.load_workbook(target)
    prices = book["Ceny"]
    row = row_of(prices, "PART-001")
    prices[f"E{row}"], prices[f"H{row}"] = "tak", 5
    prices[f"B{label_row(prices, 'Rodzaj ceny')}"] = "szacunkowa"
    book.save(target)
    version = read_form(target, request)
    assert version.parts["PART-001"].amount == Decimal(5) and version.price_kind == "estimate"
    assert is_form(target)
