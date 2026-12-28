"""The comparison of offers. All firms, names and numbers are made up."""
import datetime as dt
import subprocess
import zipfile
from dataclasses import replace
from pathlib import Path

import openpyxl
import pytest

from test_rfp_spec import fill, write
from test_rfp_totals import d, offer, part, price, request
from zavisha_core import rfp_compare as compare
from zavisha_core import rfp_offers as store
from zavisha_core.estimate_xlsx_check import evaluate
from zavisha_core.results import CheckStatus
from zavisha_core.rfp_offers import Exclusion, Extra, Offer, Offers, Question, Score, Value, Version

TODAY = dt.date(2027, 3, 1)


def offers(*versions, names=("Example Alfa", "Example Beta", "Example Gamma"), **kwargs) -> Offers:
    made = tuple(Offer(f"OFF-{'ABC'[i]}", names[i], v if isinstance(v, tuple) else (v,))
                 for i, v in enumerate(versions))
    return Offers(made, **kwargs)


ALFA = offer({"PART-001": price(100), "PART-002": price(50), "PART-003": price(30)})
BETA = offer({"PART-001": price(100), "PART-002": price(20), "PART-003": Value("missing")})
WEIGHTS = request(weights=(60, 40))


def saved(tmp_path, workbook) -> Path:
    path = tmp_path / "comparison.xlsx"
    workbook.save(path)
    return path


def opened(path) -> tuple:
    book = openpyxl.load_workbook(path)
    return book, evaluate(book)


def texts(book) -> str:
    found = [sheet.title for sheet in book.worksheets]
    for sheet in book.worksheets:
        found += [str(cell.value) for row in sheet.iter_rows() for cell in row if cell.value is not None]
        found += [sheet.oddHeader.center.text or ""]
    return "\n".join(found)


def summary(book, values, label: str) -> list:
    """The values in the offer columns of the summary row with this label."""
    sheet = book.worksheets[0]
    row = next(r for r in range(1, sheet.max_row + 1) if sheet.cell(r, 1).value == label)
    return [values[sheet.title, sheet.cell(row, c).coordinate] for c in range(2, sheet.max_column + 1)
            if sheet.cell(7, c).value]


def built(tmp_path, offered, req=WEIGHTS, **kwargs):
    path = saved(tmp_path, compare.build_comparison(req, offered, "en", **kwargs))
    return path, *opened(path)


# RFP-AC-17
def test_sheets_totals_and_check(tmp_path):
    offered = offers(ALFA, BETA)
    path, book, values = built(tmp_path, offered)
    assert book.sheetnames == ["Summary", "Prices", "Requirements", "Terms", "Gaps and exclusions", "Points"]
    assert summary(book, values, "Offer") == ["OFF-A", "OFF-B"]
    assert summary(book, values, "Firm") == ["Example Alfa", "Example Beta"]
    assert summary(book, values, "One-off, whole scope") == [d(180), d(120)]
    assert summary(book, values, "Total for 3 years") == [d(180), d(120)]
    assert [r.status for r in compare.check_comparison(path, WEIGHTS, offered)] == [CheckStatus.PASSED]


# RFP-AC-12
def test_a_gap_reads_at_least_with_the_parts(tmp_path):
    _path, book, values = built(tmp_path, offers(ALFA, BETA))
    sheet = book.worksheets[0]
    row = next(r for r in range(1, sheet.max_row + 1) if sheet.cell(r, 1).value == "One-off, whole scope")
    assert "at least" not in sheet.cell(row, 2).number_format
    assert "at least" in sheet.cell(row, 3).number_format
    assert sheet.cell(row, 3).data_type == "f"
    assert sheet.cell(row + 1, 3).value == "without: PART-003" and sheet.cell(row + 1, 2).value is None


# RFP-AC-12
def test_yearly_extras_and_included(tmp_path):
    req = request([part("PART-001"), part("PART-002", release="later"), part("PART-003", payment="yearly")])
    one = offer({"PART-001": price(100), "PART-002": price(20), "PART-003": price(10)},
                extras=(Extra("Licence", "yearly", "first", price(2)), Extra("Setup", "", "first", price(7))))
    path, book, values = built(tmp_path, offers(one), req)
    assert summary(book, values, "One-off, first release") == [d(100)]
    assert summary(book, values, "One-off, whole scope") == [d(120)]
    assert summary(book, values, "Yearly") == [d(12)]
    assert summary(book, values, "Total for 3 years") == [d(156)]
    assert compare.check_comparison(path, req, offers(one))[0].status is CheckStatus.PASSED


# RFP-AC-17
def test_check_fails_when_a_price_cell_is_changed(tmp_path):
    offered = offers(ALFA)
    path, book, _values = built(tmp_path, offered)
    cell = next(c for row in book["Prices"].iter_rows() for c in row if c.value == 100)
    cell.value = 101
    book.save(path)
    results = compare.check_comparison(path, WEIGHTS, offered)
    assert {r.status for r in results} == {CheckStatus.FAILED}
    assert "101" not in " ".join(r.message for r in results)


# RFP-AC-13
def test_older_round_has_no_totals(tmp_path):
    req = request(round_number=2)
    offered = offers(replace(ALFA, round=1))
    path, book, values = built(tmp_path, offered, req)
    assert summary(book, values, "One-off, whole scope") == ["no totals, the firm is asked for the new form"]
    assert summary(book, values, "Round of the request") == ["answers round 1"]
    assert compare.check_comparison(path, req, offered)[0].status is CheckStatus.PASSED


# RFP-AC-14
def test_weighted_points_live_and_incomplete(tmp_path):
    scores = (Score("OFF-A", 1, "CRIT-001", d(5), "ROLE-001", TODAY),
              Score("OFF-A", 1, "CRIT-002", d("2.5"), "ROLE-001", TODAY),
              Score("OFF-B", 1, "CRIT-001", d(5), "ROLE-001", TODAY))
    offered = offers(ALFA, BETA, scores=scores)
    path, book, values = built(tmp_path, offered)
    assert summary(book, values, "Weighted points (at most 100)") == [d(80), "incomplete"]
    assert "given by: ROLE-001, 2027-03-01" in texts(book)
    assert compare.check_comparison(path, WEIGHTS, offered)[0].status is CheckStatus.PASSED
    # typing the missing point into the yellow cell makes the sum
    points = book["Points"]
    empty = next(points.cell(r, c) for r in range(3, 5) for c in (6,) if points.cell(r, c).value is None)
    empty.value = 5
    assert summary(book, evaluate(book), "Weighted points (at most 100)") == [d(80), d(100)]


def test_no_points_sheet_without_weights(tmp_path):
    req = request(weights=(None, None))
    _path, book, _values = built(tmp_path, offers(ALFA), req)
    assert "Points" not in book.sheetnames
    assert "Weighted points (at most 100)" not in texts(book)


def test_offers_stand_by_letter_and_no_cell_marks_a_winner(tmp_path):
    offered = Offers((Offer("OFF-AA", "Example Omega", (ALFA,)), Offer("OFF-B", "Example Beta", (BETA,)),
                      Offer("OFF-A", "Example Alfa", (ALFA,)), Offer("OFF-C", "Example Empty")))
    _path, book, values = built(tmp_path, offered)
    assert summary(book, values, "Offer") == ["OFF-A", "OFF-B", "OFF-AA"]
    for sheet in book.worksheets:
        colours = {cell.fill.start_color.rgb for row in sheet.iter_rows() for cell in row if cell.fill.fill_type}
        assert colours <= {"00FFF2CC"}
        assert not sheet.conditional_formatting._cf_rules
    lowered = texts(book).lower()
    assert not any(word in lowered for word in ("best", "cheapest", "winner", "recommend"))


# RFP-AC-12
def test_exclusions_price_kind_and_differing_readings(tmp_path):
    form = Value("yes", words="fixed")
    differing = Value("unclear", words="form: yes, fixed | document: yes, estimate", origin="document",
                      status="proposed", differs=True, form=form)
    one = replace(ALFA, price_kind="missing", price_kind_read=differing, valid_until_read=replace(differing),
                  exclusions=(Exclusion("no tests", "PART-001"), Exclusion("we get access", "", "assumption")))
    two = replace(BETA, price_kind="time and materials")
    _path, book, values = built(tmp_path, offers(one, two))
    assert summary(book, values, "Kind of price")[0].startswith("the form and the document differ: form: yes")
    assert summary(book, values, "Valid until")[0].startswith("the form and the document differ")
    assert "with exclusions: 1" in texts(book)
    assert "not a fixed price" in texts(book)
    assert "kind of price not given" not in texts(book)
    assert "no tests" in texts(book) and "we get access" in texts(book)


def test_origin_confirmation_carried_and_draft(tmp_path):
    proposed_value = price(100, origin="document", status="proposed", place="page 2", quote="100 PLN")
    confirmed = price(50, origin="document", status="confirmed", by="ROLE-001", day=TODAY)
    carried = price(30, origin="carried", carried_from=1)
    first = replace(ALFA, number=1, parts={**ALFA.parts, "PART-002": price(40)})
    second = replace(ALFA, number=2, parts={"PART-001": proposed_value, "PART-002": confirmed, "PART-003": carried})
    path, book, values = built(tmp_path, offers((first, second)))
    found = texts(book)
    assert "proposed, not confirmed" in found and "confirmed: ROLE-001, 2027-03-01" in found
    assert "from version 1" in found
    assert "DRAFT" in found
    assert "Values confirmed by a person: 1" in found
    assert summary(book, values, "Changed since the previous version") == ["PART-002"]
    assert "DRAFT" not in texts(built(tmp_path, offers(ALFA))[1])


def test_words_of_a_firm_never_become_formulas(tmp_path):
    one = offer({"PART-001": Value("unclear", words="=1+1")}, answers={"REQ-001": Value("partly", words="=cmd")})
    _path, book, _values = built(tmp_path, offers(one))
    for sheet in book.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                assert not (cell.data_type == "f" and ("cmd" in str(cell.value) or "1+1" in str(cell.value)))


def test_must_requirements_with_a_problem_come_first(tmp_path):
    one = offer(answers={"REQ-001": Value("yes"), "REQ-002": Value("no")})
    _path, book, _values = built(tmp_path, offers(one))
    ids = [book["Requirements"].cell(r, 1).value for r in range(3, 5)]
    assert ids == ["REQ-002", "REQ-001"]


def test_gap_rows_say_whether_a_question_was_written(tmp_path):
    offered = offers(BETA, questions=(Question("OFF-A", 1, "PART-003:missing", "Why?"),))
    _path, book, _values = built(tmp_path, offered)
    sheet = book["Gaps and exclusions"]
    row = next(r for r in sheet.iter_rows(values_only=True) if r[1] and r[1].startswith("PART-003"))
    assert row[2] == "nothing is said" and row[-1] == "yes"


# RFP-AC-15
def test_no_trace_of_the_estimate_without_own(tmp_path):
    with_name = request()
    with_name.context["Estimate"] = "portal r2"
    one = texts(built(tmp_path, offers(ALFA), with_name)[1])
    none = texts(built(tmp_path, offers(ALFA), request())[1])
    assert one == none
    assert "portal r2" not in one


# --- export ---------------------------------------------------------------------------------------------------

@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_bytes(b".zavisha/estimate/\nexports/\n")
    write(tmp_path, fill().replace("status: draft", "status: approved"))
    one = Version(1, TODAY, 1, parts={"PART-001": price(100), "PART-002": price(10)}, price_kind="fixed")
    assert store.save_offers(tmp_path, "portal", offers(one)).status is CheckStatus.PASSED
    return tmp_path


def target(root, name="comparison-r1.xlsx") -> Path:
    return root / "exports" / "estimates" / "rfp" / "portal" / "confidential" / name


def test_export_writes_the_file_and_keeps_an_old_one(project):
    results = compare.export_comparison(project, "portal")
    assert [r.status for r in results] == [CheckStatus.PASSED], results
    book = openpyxl.load_workbook(target(project))
    with zipfile.ZipFile(target(project)) as archive:
        assert b"creator>" not in archive.read("docProps/core.xml")
    assert all("CONFIDENTIAL" in (s.oddHeader.center.text or "") for s in book.worksheets)
    again = compare.export_comparison(project, "portal")
    assert any(r.status is not CheckStatus.PASSED for r in again)
    assert compare.export_comparison(project, "portal", overwrite=True)[0].status is CheckStatus.PASSED


# RFP-AC-9
def test_export_refuses_without_offers_or_ignore(project):
    (project / ".gitignore").write_bytes(b".zavisha/estimate/\n")
    results = compare.export_comparison(project, "portal")
    assert any(r.status is not CheckStatus.PASSED for r in results) and not target(project).exists()
    assert not any("Alfa" in r.message or "100" in r.message for r in results)
    assert any(r.status is not CheckStatus.PASSED for r in compare.export_comparison(project, "other"))


def test_export_needs_an_approved_round(project):
    write(project, fill())
    results = compare.export_comparison(project, "portal")
    assert [r.status for r in results] == [CheckStatus.FAILED]


def test_weights_changed_after_offers_were_read(project):
    second = fill().replace("status: draft", "status: approved").replace("| 60 | yes |", "| 50 | yes |") \
        .replace("| 40 | no |", "| 50 | no |").replace("| Round | 1 |", "| Round | 2 |")
    write(project, second, round_number=2)
    assert compare.export_comparison(project, "portal")[0].status is CheckStatus.PASSED
    book = openpyxl.load_workbook(target(project, "comparison-r2.xlsx"))
    assert "The weights changed after offers of an earlier round had been read." in texts(book)


# RFP-AC-17
def test_polish_workbook_recalculates(tmp_path):
    offered = offers(ALFA, BETA)
    path = saved(tmp_path, compare.build_comparison(WEIGHTS, offered, "pl"))
    assert compare.check_comparison(path, WEIGHTS, offered)[0].status is CheckStatus.PASSED
    assert "co najmniej" in " ".join(c.number_format for row in openpyxl.load_workbook(path).worksheets[0].iter_rows()
                                    for c in row)


# RFP-AC-12
def test_a_total_without_any_price_shows_words_and_not_zero(tmp_path):
    none = offer({"PART-001": Value("unclear", words="from 9 000"), "PART-002": Value("missing")})
    free = offer({"PART-001": price(0), "PART-002": Value("missing")})
    offered = offers(none, free)
    path, book, _values = built(tmp_path, offered)
    sheet = book.worksheets[0]
    row = next(r for r in range(1, sheet.max_row + 1) if sheet.cell(r, 1).value == "One-off, whole scope")
    assert sheet.cell(row, 2).number_format == '"no price";"no price";"no price"'
    assert "PART-001" in sheet.cell(row + 1, 2).value
    assert "at least" in sheet.cell(row, 3).number_format  # a price of zero is a price
    assert compare.check_comparison(path, WEIGHTS, offered)[0].status is CheckStatus.PASSED


# RFP-AC-17
def test_a_computed_price_says_how_it_was_computed(tmp_path):
    computed = Value("price", amount=d(300), calc="100 + 200", origin="document", status="proposed")
    _path, book, _values = built(tmp_path, offers(offer({"PART-001": computed})))
    assert "computed: 100 + 200" in texts(book)
