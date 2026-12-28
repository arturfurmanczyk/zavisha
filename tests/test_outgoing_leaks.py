"""Leaks an independent review found in the files that leave the company. All names, rates and amounts are made up."""
from __future__ import annotations

import subprocess
import zipfile
from dataclasses import replace
from decimal import Decimal

import docx
import pytest
from docx.enum.style import WD_STYLE_TYPE
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

import test_offer_secrets as offers
import test_rfp_checks as checks
import test_rfp_export as requests
import test_rfp_questions as questions
from test_offer_export import all_passed, code_in, said
from test_offer_leaks import _leaks, _offer
from test_offer_checks import scene
from test_offer_price import private
from test_outgoing_check import _bare, _d, _one, _zip_edit
from test_rfp_totals import price
from zavisha_core import offer_secrets
from zavisha_core import rfp_offers as store
from zavisha_core.offer_export import export_offer, look
from zavisha_core.offer_letterhead import open_document
from zavisha_core.offer_private import Party, private_path
from zavisha_core.offer_secrets import private_leaks
from zavisha_core.outgoing_check import Secrets, file_texts, places_code, search, verdict
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.rfp_offers import Extra, Offer, Offers, Value, Version, known_hours, known_names, known_prices

D = Decimal
FAILED, PASSED, UNVERIFIED = CheckStatus.FAILED, CheckStatus.PASSED, CheckStatus.UNVERIFIED
DELTA = "Wzorcowa Delta Sp. z o.o."


def _vendor(root, name=DELTA, *versions: Version, slug="tender") -> None:
    versions = versions or (Version(1, questions.TODAY, 1, parts={
        "PART-001": Value("price", amount=D(45310), hours=D(412)), "PART-002": Value("price", amount=D(4210))}),)
    text = store._dump(Offers((Offer("OFF-A", name, versions),)))
    offers._write(root / ".zavisha/estimate/rfp" / slug / "offers.yml", text)


def _own_offer(root) -> None:
    """An own offer to another client, and market rates."""
    offers._market(root)
    value = replace(private(reserve="0"), seller=offers.SELLER, client=offers.OTHER, prices={"price.once": D(74110)})
    offers._keep(root, "bakery", 1, value)


# --- 1: what a Word file can hide ------------------------------------------------------------------------

_WATERMARK = ('<w:r {ns}><w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml">'
              '<v:textpath string="for Example Alfa"/>'
              "</v:shape></w:pict></w:r>")


def _table_property(document, tag: str) -> None:
    document.add_table(1, 1)._tbl.tblPr.append(parse_xml(f'<w:{tag} {nsdecls("w")} w:val="Example Alfa"/>'))


@pytest.mark.parametrize("where, build", [
    ("watermark", lambda d: d.sections[0].header.paragraphs[0]._p.append(
        parse_xml(_WATERMARK.format(ns=nsdecls("w"))))),
    ("title of a table", lambda d: _table_property(d, "tblCaption")),
    ("description of a table", lambda d: _table_property(d, "tblDescription")),
    ("name of a style", lambda d: d.styles.add_style("Example Alfa body", WD_STYLE_TYPE.PARAGRAPH)),
    ("comment in the code", lambda d: d.element.body.insert(0, parse_xml("<a><!-- for Example Alfa --></a>")[0])),
])
def test_hidden_texts_of_a_word_file_are_read(tmp_path, where, build):
    document = docx.Document()
    build(document)
    document.save(str(tmp_path / "a.docx"))
    found = search(file_texts(tmp_path / "a.docx"), _bare(refused_words=("Example Alfa",)))
    assert [f.place for f in found if f.refused and where in f.place], found


def test_the_accounts_of_people_are_read_and_not_taken_from_a_letterhead(tmp_path):
    path = tmp_path / "a.docx"
    docx.Document().save(str(path))
    with zipfile.ZipFile(path) as archive:
        links = archive.read("word/_rels/document.xml.rels")
    _zip_edit(path, "word/_rels/document.xml.rels", links.replace(
        b"</Relationships>", b'<Relationship Id="rId900" Type="http://schemas.microsoft.com/office/2011/relationships/'
        b'people" Target="people.xml"/></Relationships>'))
    _zip_edit(path, "word/people.xml", b'<w15:people xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">'
              b'<w15:person w15:author="A"><w15:presenceInfo w15:userId="S::jan@alfa.example::1"/></w15:person>'
              b"</w15:people>")
    assert any("jan@alfa.example" in text for _, text in file_texts(path))
    document, _ = open_document(path)
    document.save(str(path))
    assert not any("jan@alfa.example" in text for _, text in file_texts(path))


def test_the_names_of_built_in_styles_are_no_text(tmp_path):
    docx.Document().save(str(tmp_path / "a.docx"))
    assert not [text for place, text in file_texts(tmp_path / "a.docx") if place == "name of a style"]


# --- 2: an offer to a client and the firms that sent offers ----------------------------------------------

def test_prices_of_a_firm_are_refused_and_its_name_is_asked_about(tmp_path):
    offers.secrets_of(tmp_path)
    _vendor(tmp_path)
    secrets = offers.secrets_of(tmp_path)
    assert offers._everywhere(offers.look(tmp_path, secrets, "It is 45 310 PLN."), "other-price", True)
    assert offers._everywhere(offers.look(tmp_path, secrets, "planned 412 hours"), "hours", False)
    for text in ("Built by Wzorcowa Delta Sp. z o.o.", "Built by Wzorcowa Delta", "Built with Delta"):
        found = offers.look(tmp_path, secrets, text)
        assert offers._everywhere(found, "vendor", False) and not any(f.refused for f in found), text
        shown = repr(found) + " ".join(r.message for r in verdict(found, "offer.docx", None))
        assert "Delta" not in shown and "Wzorcowa" not in shown
    assert offers.look(tmp_path, secrets, "It is 1900 PLN, paid within 12 days") == []


def test_a_client_that_also_sent_an_offer_is_no_question(tmp_path):
    offers.secrets_of(tmp_path)
    _vendor(tmp_path, offers.CLIENT.name)
    assert offers.look(tmp_path, offers.secrets_of(tmp_path), offers.CLIENT.name) == []


def test_offers_of_firms_that_cannot_be_read_stop_an_offer(tmp_path):
    offers.secrets_of(tmp_path)
    offers._write(tmp_path / ".zavisha/estimate/rfp/tender/offers.yml", "offers: [")
    assert isinstance(offers.secrets_of(tmp_path), CheckResult)


def test_a_subcontractor_passes_with_the_code(tmp_path):
    root = scene(tmp_path, terms={"subcontractors": "The shop front is built by Wzorcowa Delta for us."})
    _vendor(root)
    asked = look(root, "shop")
    assert "Delta" not in said(asked)
    all_passed(look(root, "shop", confirm=code_in(asked)))
    all_passed(export_offer(root, "shop"))


# --- 3: totals, rounded prices and hours of a firm --------------------------------------------------------

@pytest.fixture
def tender(tmp_path):
    questions.write(tmp_path, questions.fill().replace("status: draft", "status: approved"))
    version = Version(1, questions.TODAY, 1, parts={
        "PART-001": Value("price", amount=D(30100), hours=D(300)),
        "PART-002": Value("price", amount=D(777), hours=D(12))},
        extras=(Extra("Fonts", "one-off", "first", price(2010)),),
        terms={"TQ-001": Value("yes", words="24 months, 5 % a year, then from 640 PLN")})
    _vendor(tmp_path, DELTA, version, slug="portal")
    return tmp_path


def test_totals_and_rounded_prices_of_a_firm_are_known(tender):
    prices = known_prices(tender)["portal", "OFF-A"]
    # first release, yearly for four years, first release and one year, and what a person rounds
    assert prices >= {D(32110), D(32110 + 4 * 777), D(32110 + 777), D(32000), D(30000), D(640)}
    assert not prices & {D(24), D(5), D(0), D(1000)}  # `24 months`, `5 %`, and 777 rounded too far
    assert known_prices(tender, exact=True)["portal", "OFF-A"] >= {D(32110), D(777)}
    assert D(32000) not in known_prices(tender, exact=True)["portal", "OFF-A"]
    assert known_hours(tender)["portal", "OFF-A"] == {D(300), D(12), D(312)}


def test_without_the_request_the_sum_is_known_and_a_broken_one_stops(tender):
    path = tender / "knowledge/rfps/portal/rfp-r1.md"
    good = path.read_text(encoding="utf-8")
    path.unlink()
    assert D(30100 + 777 + 2010) in known_prices(tender)["portal", "OFF-A"]
    offers._write(path, good.replace("| ID |", "| No |"))
    assert isinstance(known_prices(tender), CheckResult)


# --- 4: files for firms and our own offers ---------------------------------------------------------------

@pytest.fixture
def project(tmp_path, monkeypatch):
    root, path = requests.project(tmp_path, monkeypatch, approved=False)
    _own_offer(root)
    return root, path


@pytest.mark.parametrize("text", ["the client pays 74110 PLN", "a specialist costs 177 PLN per hour",
                                  "it is built for wzorcowa gamma", "it is built for Wzorcowa Gamma",
                                  "call 600 700 804", "ask Jan Testowy"])
def test_a_request_holds_nothing_of_our_own_offers(project, text):
    root, path = project
    checks.replace(path, "- Out: payments", f"- Out: payments\n- {text}")
    message = requests.stopped(requests.export(root))
    assert requests.files(root) == []
    assert not any(word in message.casefold() for word in ("gamma", "testowy", "74110", "177", "600 700"))


def test_the_file_search_refuses_too_when_the_round_is_frozen(project):
    root, path = project
    own = private_path(root, "bakery", 1)
    held = own.read_bytes()
    own.unlink()
    checks.replace(path, "- Out: payments", "- Out: payments\n- it is built for wzorcowa gamma at 74110 PLN")
    requests.do_approve(root, path)
    own.write_bytes(held)
    message = requests.stopped(requests.export(root))
    assert requests.files(root) == [] and "gamma" not in message.casefold() and "74110" not in message


def test_a_client_the_user_decided_to_keep_is_asked_about(project):
    root, path = project
    checks.rows(path, "confidential", [requests.KEPT % word for word in ("Wzorcowa Gamma", "Wzorcowa", "Gamma")])
    checks.replace(path, "- Out: payments", "- Out: payments\n- it is built for Wzorcowa Gamma")
    asked = requests.export(root)
    assert "Gamma" not in requests.stopped(asked)
    assert len(requests.written(requests.export(root, confirm=requests.confirm_all(asked)))) == 2


def test_a_word_like_a_town_of_a_client_is_no_question(project):
    found = search([("p", "Request for proposal, latest tests")], offer_secrets.outgoing_secrets(project[0], ["PLN"]))
    assert not [f for f in found if f.kind.startswith("other-firm")]


def test_our_own_name_may_stand_in_a_request(project):
    root, path = project
    words = ("Example Alfa", "Alfa", "Example", "Out", "Ordering", "Screens", "Pages", "PLN")
    checks.rows(path, "confidential", [requests.KEPT % word for word in words])
    checks.replace(path, "- Out: payments", "- Out: payments\n- it is ordered by Example Alfa")
    results = requests.export(root)
    assert len(requests.written(results)) == 2, [r.message for r in results]


def test_a_missing_private_file_stops_the_export_and_not_the_checks(project):
    root, path = project
    offers._write(root / "knowledge/offers/bakery/offer-r1.md", "---\nartifact: offer\n---\n")
    assert checks.problems(root, path) == {}
    assert any("not searched" in row.message for row in checks.remarks(root, path))
    requests.stopped(requests.export(root))
    assert requests.files(root) == []


@pytest.fixture
def asked_firm(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_bytes(b".zavisha/estimate/\nexports/\n")
    questions.write(tmp_path, questions.fill().replace("status: draft", "status: approved"))
    one = questions.version({"PART-001": price(555), "PART-002": Value("price", amount=D(177), hours=D(90))})
    two = questions.version({"PART-001": price(30100), "PART-002": Value("price", amount=D(15200), hours=D(412))})
    assert store.save_offers(tmp_path, "portal", questions.offers(one, two)).status is PASSED
    _own_offer(tmp_path)
    return tmp_path


@pytest.mark.parametrize("text, refused", [
    ("Can you go below 45 300 PLN with one year?", True), ("Can you go below 30 000 PLN?", True),
    ("Another client pays 74110 PLN. Why do you ask more?", True), ("Do you know Wzorcowa Gamma?", True),
    ("Can you do it in 412 hours?", False)])
def test_questions_hold_nothing_of_other_firms_or_our_offers(asked_firm, text, refused):
    questions.q.add_question(asked_firm, "portal", "OFF-A", text)
    results = questions.q.export_questions(asked_firm, "portal", "OFF-A")
    assert not questions.passed(results) and not questions.out(asked_firm).exists()
    message = " ".join(r.message for r in results)
    assert "Gamma" not in message and "Wzorcowa" not in message
    assert ("code " in message) is not refused


def test_the_firm_may_read_its_own_numbers(asked_firm):
    """177 is also a market rate, and 1263 its own total for all four years."""
    text = "You gave 555 PLN, 177 PLN a year and 90 hours, so 1263 PLN in all. Is it right?"
    questions.q.add_question(asked_firm, "portal", "OFF-A", text)
    results = questions.q.export_questions(asked_firm, "portal", "OFF-A")
    assert questions.passed(results), [r.message for r in results]


# --- 5: codes -----------------------------------------------------------------------------------------------

def test_the_code_of_a_picture_holds_for_its_bytes(tmp_path):
    codes = []
    for data in (b"one", b"two", b"one"):
        path = tmp_path / "a.docx"
        docx.Document().save(str(path))
        _zip_edit(path, "word/media/image1.png", data)
        codes.append(places_code(search(file_texts(path), _bare()), "a.docx"))
    assert codes[0] == codes[2] != codes[1]


def test_a_code_holds_for_one_offer_or_request():
    found = search([("paragraph 1", "a budget of 5000 PLN")], _bare())
    code = places_code(found, "offer-r1.docx", "shop")
    assert verdict(found, "offer-r1.docx", code, "shop") == []
    assert verdict(found, "offer-r1.docx", code, "bakery")


# --- 6: parties in knowledge/offers -----------------------------------------------------------------------

PERSON = replace(offers.CLIENT, contact="Anna Nowakowska, anna@beta.example, +48 600 700 805; Project Manager")


@pytest.mark.parametrize("text", ["ask Anna Nowakowska", "write to anna@beta.example", "call 600 700 805",
                                  "at ul. Druga 2", "00-002 Miasto", "at ul. Testowa 1"])
def test_data_of_a_party_in_the_text_fails(tmp_path, text):
    _, results = _leaks(tmp_path, text, client=PERSON)
    assert [r.status for r in results] == [FAILED] and "Anna" not in results[0].message


@pytest.mark.parametrize("text", ["Shops in Nowy Targ", "The project manager of {{client}} decides"])
def test_a_town_and_a_post_are_ordinary_words(tmp_path, text):
    _, results = _leaks(tmp_path, text, client=replace(PERSON, address="ul. Druga 2, Nowy Targ"))
    assert [r.status for r in results] == [PASSED]


@pytest.mark.parametrize("text", ["As for Wzorcowa Gamma", "ask Jan Testowy", "gamma@example.test", "600 700 804",
                                  "NIP 345-678-90-12"])
def test_a_party_of_another_offer_in_the_text_fails(tmp_path, text):
    offer = _offer(tmp_path, text)
    offers.other_offer(tmp_path)
    value = replace(private(), seller=offers.SELLER, client=offers.CLIENT)
    results = private_leaks(offer, value)
    assert [r.status for r in results] == [FAILED] and "another offer" in results[0].message
    assert "Gamma" not in results[0].message


def test_a_broken_private_file_of_another_offer_is_told(tmp_path):
    offer = _offer(tmp_path)
    offers._write(private_path(tmp_path, "bakery", 1), "prices: [1")
    assert [r.status for r in private_leaks(offer, private())] == [UNVERIFIED]


# --- 7: own hours without a unit behind the number --------------------------------------------------------

@pytest.mark.parametrize("text", ["in hours: 63", "Effort in hours 63", "Hours: 63", "Hours in total: 63",
                                  "the hours are 63", "Pracochłonność w godzinach: 63", "liczba dni: 63",
                                  "effort in hours: 12, tests: 63."])
def test_own_hours_after_their_unit_are_asked(text):
    assert ("hours", False) in _one(text, _bare(hours=_d(63)))


@pytest.mark.parametrize("text", ["Room 63", "within 48 hours 63 people answer",
                                  "We answer in hours. There are 63 shops"])
def test_a_number_that_counts_no_hours_passes(text):
    assert _one(text, _bare(hours=_d(63))) == []


def _cell(row: int, column: int, table: int = 1) -> str:
    return f"table {table}, row {row}, cell {column}"


def test_own_hours_in_a_table_are_asked():
    texts = [(_cell(1, 1), "Work"), (_cell(1, 2), "Hours"), (_cell(1, 3), "Rate per hour"), (_cell(2, 1), "63"),
             (_cell(2, 2), "63"), (_cell(2, 3), "63"), (_cell(1, 1, 2), "Effort (h)"), (_cell(1, 2, 2), "50 to 63"),
             ("sheet 1, cell B2", "Godziny"), ("sheet 1, cell B9", "63"), ("sheet 1, cell C9", "63")]
    found = search(texts, _bare(hours=_d(63)))
    assert {f.kind for f in found} == {"hours"} and not any(f.refused for f in found)
    assert [f.place for f in found] == [_cell(2, 2), _cell(1, 2, 2), "sheet 1, cell B9"]
    assert search(texts, _bare(hours=_d(63), allowed_hours=_d(63))) == []


# --- 8: texts of offers without the offers file -----------------------------------------------------------

def test_texts_of_offers_without_the_offers_file_stop(tmp_path):
    folder = tmp_path / ".zavisha/estimate/rfp/portal"
    folder.mkdir(parents=True)
    assert known_names(tmp_path) == {}
    (folder / "OFF-A-v1.md").write_text("offer of Wzorcowa Delta: 45310", encoding="utf-8")
    for result in (known_names(tmp_path), known_prices(tmp_path), known_hours(tmp_path)):
        assert isinstance(result, CheckResult) and result.status is CheckStatus.ERROR
        assert "Delta" not in result.message


# --- 9: words of another client ---------------------------------------------------------------------------

def test_a_word_of_the_contact_or_address_of_another_client_is_not_shown(tmp_path):
    offers.secrets_of(tmp_path, others=False)
    offers.other_offer(tmp_path, Party("Wzorcowa Gamma", "Lipowa, Osada", contact="Nowakowska"))
    secrets = offers.secrets_of(tmp_path, others=False)
    found = offers.look(tmp_path, secrets, "Questions go to Nowakowska, Lipowa.")
    assert offers._everywhere(found, "other-firm-part", False)
    message = repr(found) + " ".join(r.message for r in verdict(found, "offer.docx", None))
    assert "***" in message and "Nowakowska" not in message and "Lipowa" not in message


# --- 10: ways to write an amount --------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["1099, PLN", "1099 = PLN", "1099:PLN", "PLN - 1099", "1099/PLN", "1099 net. PLN",
                                  "1099 .00 PLN", "1_099 PLN", "1·099 PLN", "83 p/h", "83 an hour", "83 a day",
                                  "1 099, zł", "€ – 1099"])
def test_more_ways_to_write_an_amount_are_refused(text):
    found = search([("p", text)], _bare(amounts=_d(83, 1099)))
    assert "amount" in [f.kind for f in found if f.refused] and not any("1099" in f.around for f in found)


@pytest.mark.parametrize("text", ["100 PLN - 83 shops", "Prices are in PLN, 83 shops", "It has 83 parts, PLN 500"])
def test_a_number_beside_an_amount_is_not_refused(text):
    assert not any(f.refused for f in search([("p", text)], _bare(amounts=_d(83))))


@pytest.mark.parametrize("text", ["500 a day", "In 2027, PLN is used", "8 hours a day"])
def test_odd_joins_ask_about_no_ordinary_number(text):
    assert search([("p", text)], Secrets(_d(83), frozenset(), (), undecided_names="ignore")) == []
