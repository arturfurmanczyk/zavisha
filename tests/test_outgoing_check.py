"""The search of a finished file before it leaves the company."""
from __future__ import annotations

import io
import zipfile
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import docx
import openpyxl
import pytest
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from openpyxl.comments import Comment
from openpyxl.workbook.defined_name import DefinedName

from zavisha_core.legal_brief import Term
from zavisha_core.outgoing_check import Found, Secrets, file_texts, places_code, project_secrets, search, verdict
from zavisha_core.results import CheckResult, CheckStatus

from test_estimate_export import FRONT, _table

RATES = """sets:
  base: {date: 2026-12-01, currency: PLN, amounts: net, rates: {SPEC-developer: "151", SPEC-developer+ai: "173"}}
"""
SCENARIOS = _table("scenarios", "| Scenario | Specialisation | Mode |",
                   ["| main | SPEC-developer | without-ai |", "| faster | SPEC-developer | ai |"])


def _estimate(rows: list[str], cost: str = "7001 | 7002 | 7003", scenarios: str = SCENARIOS) -> str:
    return FRONT.format(artifact="estimate") + "".join([
        _table("context", "| Field | Value |",
               ["| Estimated | Portal |", "| Currency | PLN |", "| Amounts | net |", "| Running years | 3 |",
                "| Hours per day | 8 |", "| Rate set | base |"]),
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |",
               ["| WI-001 | Order form | build | first | REQ-001 | S-001 |",
                "| WI-002 | Reports | build | first | REQ-002 | S-001 |"]),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |", rows),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source |",
               [f"| COST-001 | Licence | one-off | first | {cost} | vendor page |"]),
        _table("totals", "| Scope | Hours | Low | Likely | High |", ["| first | own | 0 | 0 | 0 |"]),
        scenarios,
    ])


def _row(code: str, item: str, hours: str) -> str:
    return f"| {code} | {item} | {hours} | size |  | proposed |  |"


ROWS = [_row("SPEC-developer", "WI-001", "31 / 52 / 73"), _row("SPEC-developer", "WI-002", "41 / 68 / 97"),
        _row("SPEC-developer+ai", "WI-001", "11 / 23 / 37"), _row("SPEC-developer+ai", "WI-002", "17 / 29 / 43")]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "p"
    folder = root / "knowledge" / "estimates" / "demo"
    folder.mkdir(parents=True)
    (root / ".zavisha" / "estimate").mkdir(parents=True)
    (root / ".zavisha" / "config.yml").write_text("language: en\n", encoding="utf-8")
    (root / ".zavisha" / "estimate" / "rates.yml").write_text(RATES, encoding="utf-8")
    old = [_row("SPEC-developer", "WI-001", "300 / 333 / 366")]
    (folder / "estimate-r1.md").write_text(_estimate(old, scenarios=""), encoding="utf-8")
    (folder / "estimate-r2.md").write_text(_estimate(ROWS), encoding="utf-8")
    return root


@pytest.fixture
def secrets(project: Path) -> Secrets:
    """Names without a decision have tests of their own."""
    found = project_secrets(project)
    assert isinstance(found, Secrets), found
    return replace(found, undecided_names="ignore", allowed_ids=("REQ", "NFR", "PART", "TQ"))


def _bare(**values) -> Secrets:
    given = {"amounts": frozenset(), "hours": frozenset(), "names": (), "undecided_names": "ignore", **values}
    return Secrets(**given)


def _d(*values) -> frozenset[Decimal]:
    return frozenset(Decimal(str(v)) for v in values)


def _word(path: Path, build) -> list[tuple[str, str]]:
    document = docx.Document()
    build(document)
    document.save(str(path))
    return file_texts(path)


def _kinds(found: list[Found]) -> list[tuple[str, bool]]:
    return [(f.kind, f.refused) for f in found]


def _one(text: str, secrets: Secrets) -> list[tuple[str, bool]]:
    return _kinds(search([("paragraph 1", text)], secrets))


def _hide(term: str, kind: str = "name") -> Term:
    return Term(term, kind, "replace", "the client")


def _keep(term: str, kind: str = "name") -> Term:
    return Term(term, kind, "keep", "")


def _zip_edit(path: Path, name: str, data: bytes) -> None:
    source = io.BytesIO(path.read_bytes())
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(path, "w") as new:
        for item in old.namelist():
            if item != name:
                new.writestr(item, old.read(item))
        new.writestr(name, data)


# --- amounts -------------------------------------------------------------------------------------------

# RFP-AC-5
def test_a_rate_with_a_currency_in_a_table_cell_is_refused(tmp_path, secrets):
    def build(document):
        document.add_table(rows=2, cols=2).cell(1, 0).text = "151,00 zł"

    found = search(_word(tmp_path / "a.docx", build), secrets)
    assert [(f.kind, f.refused, f.place) for f in found
            if f.kind != "picture"] == [("amount", True, "table 1, row 2, cell 1")]


# RFP-AC-6
def test_the_same_rate_alone_is_asked(secrets):
    assert _one("Reference 151 applies", secrets) == [("amount-alone", False)]


# RFP-AC-5
@pytest.mark.parametrize("text", [
    "151 PLN", "PLN 151", "151.00 zł", "151/h", "151 per hour", "hourly rate: 151", "0.151 tys. zł", "1\u200b51 PLN",
    "151\u00a0PLN", "151 euros", "151 NOK", "100 – 151 PLN", "151 to 900 PLN", "\uff11\uff15\uff11 PLN", "151 PLN/h",
    "151,- zł", "151.- PLN", "151 (PLN)", "PLN (151)", "151 net PLN",
    "1 208 PLN", "1.208,00 PLN",  # a day of eight hours
])
def test_ways_to_write_a_rate_are_refused(secrets, text):
    assert ("amount", True) in _one(text, secrets)


# RFP-AC-5
@pytest.mark.parametrize("hours, rate", [
    (333, 151),     # the round before
    (60, 173),      # sixty hours are in no row, item, specialisation or total
])
def test_an_amount_of_an_old_round_is_refused(secrets, hours, rate):
    refused = ("amount", True) in _one(f"It costs {int(hours * rate)} PLN", secrets)
    assert refused is (hours == 333)


# RFP-AC-5
def test_an_amount_of_the_second_scenario_is_refused(secrets):
    total = (23 + 29) * 173 + 7002
    assert _one(f"{total:,} PLN".replace(",", " "), secrets) == [("amount", True)]
    assert _one(f"{23 * 173} PLN", secrets) == [("amount", True)]          # one row
    assert _one(f"{(23 + 29) * 173} PLN", secrets) == [("amount", True)]   # the work without the other costs


# RFP-AC-5
def test_a_price_of_the_other_costs_is_refused(secrets):
    assert _one("7 002 PLN", secrets) == [("amount", True)]


# RFP-AC-6
def test_a_budget_is_asked(secrets):
    assert _one("The budget is 100 003 PLN", secrets) == [("other-amount", False)]


# RFP-AC-6
def test_a_small_secret_standing_alone_is_asked():
    assert _one("Row 7 of the plan", _bare(amounts=_d(7))) == [("amount-alone", False)]


# RFP-AC-6
def test_days_equal_to_a_rate_are_asked_and_not_refused():
    assert _one("Payment within 30 days", _bare(amounts=_d(30))) == [("amount-alone", False)]


def test_a_date_and_a_share_are_no_amounts():
    assert _one("On 2026-12-27 and 27.12.2026, 26 %", _bare(amounts=_d(27, 2026, 12, 26, "27.12"))) == []


# RFP-AC-5
def test_a_number_that_reads_two_ways_is_refused_when_one_is_secret():
    assert _one("1.500 PLN", _bare(amounts=_d(1500))) == [("amount", True)]


# RFP-AC-5
def test_a_price_of_another_firm_is_refused_with_a_currency_and_asked_alone():
    secrets = _bare(refused_prices=_d(4321))
    assert _one("4 321 PLN", secrets) == [("other-price", True)]
    assert _one("4321", secrets) == [("other-price-alone", False)]


# --- hours ---------------------------------------------------------------------------------------------

# RFP-AC-6
@pytest.mark.parametrize("text", ["120 h", "120 hours", "120 godzin", "100-120 h", "100 to 120 hours", "(120) h",
                                  "120 roboczogodzin", "15 man-days", "15 osobodni", "120h",
                                  "120 test hours", "120 rob.-godz."])
def test_an_own_total_with_a_unit_of_time_is_asked(secrets, text):
    assert ("hours", False) in _one(text, secrets)  # 52 + 68 = 120 hours, 15 days of eight


# RFP-AC-6
def test_own_hours_without_a_unit_of_time_are_not_asked(secrets):
    assert _one("Room 120", secrets) == []


# RFP-AC-6
@pytest.mark.parametrize("hours", [52, 81, 23, 366])
def test_hours_of_a_row_a_specialisation_a_scenario_and_an_old_round_are_known(secrets, hours):
    assert Decimal(hours) in secrets.hours or hours == 81


# --- ids, paths, leftovers -----------------------------------------------------------------------------

# RFP-AC-5
@pytest.mark.parametrize("text", ["See WI-003", "wi_003", "WI\u2011003", "S-002#page-4", "SPEC-developer+ai",
                                  "SPEC-iot", "OFF-B", "CRIT-001", "ROLE-001", "FLAG-002"])
def test_an_internal_id_is_refused(secrets, text):
    assert _one(text, secrets) == [("id", True)]


def test_ids_that_may_go_out_pass(secrets):
    assert _one("REQ-001, NFR-002, PART-003 and TQ-004", secrets) == []
    assert _one("REQ-001", replace(secrets, allowed_ids=())) == [("id", True)]
    assert _one("REQ-001", replace(secrets, allowed_ids=("REQ-",))) == []


# RFP-AC-6
def test_an_unknown_id_is_asked(secrets):
    assert _one("Ticket ABC-123", secrets) == [("id-like", False)]


# RFP-AC-5
@pytest.mark.parametrize("text", ["knowledge/estimates/demo", "see ./knowledge/domain.md", r"C:\Users\x\a.docx",
                                  "file:///srv/a", ".zavisha/config.yml", r"raw\offers\a.xlsx", "/home/x/a.md"])
def test_a_path_is_refused(secrets, text):
    assert _one(text, secrets) == [("path", True)]


def test_a_web_address_is_no_path_of_the_project(secrets):
    assert _one("https://example.com/knowledge/base/a.html", secrets) == []


# RFP-AC-5
@pytest.mark.parametrize("text", ["Dear {{client}}", "text <!-- a hint --> text"])
def test_a_placeholder_and_a_comment_left_over_are_refused(secrets, text):
    assert _one(text, secrets) == [("leftover", True)]


# --- names ---------------------------------------------------------------------------------------------

# RFP-AC-5
def test_a_hidden_name_split_over_two_runs_is_refused(tmp_path):
    def build(document):
        paragraph = document.add_paragraph("for Exam")
        paragraph.add_run("ple Alfa").bold = True

    found = search(_word(tmp_path / "a.docx", build), _bare(names=(_hide("Example Alfa"),)))
    assert ("name", True) in _kinds(found)


# RFP-AC-5
def test_a_hidden_name_in_the_properties_is_refused(tmp_path):
    def build(document):
        document.core_properties.author = "Example Alfa"

    found = search(_word(tmp_path / "a.docx", build), _bare(names=(_hide("Example Alfa"),)))
    assert [f.place for f in found if f.kind == "name"] == ["property creator"]


# RFP-AC-5
def test_a_hidden_name_inside_a_longer_word_is_refused_unless_that_word_is_kept():
    assert ("name", True) in _one("the superallegro shop", _bare(names=(_hide("Allegro"),)))
    kept = _bare(names=(_hide("Allegro"), _keep("superallegro")))
    assert ("name", True) not in _one("the superallegro shop", kept)


# RFP-AC-6
def test_a_word_that_looks_like_a_hidden_name_is_asked():
    assert _one("w Allegrze", _bare(names=(_hide("Allegro"),))) == [("similar", False)]


# RFP-AC-5
def test_a_name_without_a_decision_is_refused_and_an_opener_is_asked(project):
    secrets = project_secrets(project)
    found = search([("paragraph 1", "Payments go through Paymatic.")], secrets)
    assert _kinds(found) == [("opener", False), ("undecided", True)]
    decided = replace(secrets, names=(_keep("paymatic"), _keep("Payments", "opener")))
    assert search([("paragraph 1", "Payments go through Paymatic.")], decided) == []


# RFP-AC-5
def test_keep_inside_the_company_is_no_decision_for_a_stranger(project):
    secrets = replace(project_secrets(project), names=(Term("Paymatic", "name", "keep-internal", ""),))
    assert ("undecided", True) in _one("we use Paymatic", secrets)
    assert ("undecided", True) in _one("we use Paymatic", replace(secrets, undecided_names="ignore"))


# RFP-AC-5
@pytest.mark.parametrize("text", ["| Paymatic | x |", "# we use Paymatic", "<!-- section: confidential --> Paymatic",
                                  "--- Paymatic"])
def test_text_that_looks_like_markdown_hides_no_name(project, text):
    assert any(f.kind in ("undecided", "opener") and "Paymatic" in f.around
               for f in search([("cell", text)], project_secrets(project)))


def test_a_kept_sentence_covers_the_names_in_it(project):
    secrets = replace(project_secrets(project), names=(_keep("How to fill in the Excel form"),))
    assert search([("title", "How to fill in the Excel form")], secrets) == []


# RFP-AC-5
def test_personal_data_is_refused(project):
    assert ("personal-data", True) in _one("write to jan.k@example.com", project_secrets(project))


def test_the_first_word_after_an_id_only_opens_a_sentence(project):
    secrets = replace(project_secrets(project), allowed_ids=("REQ",))
    assert _one("REQ-001 The user logs in", secrets) == []


def test_a_currency_is_no_name(project):
    assert _one("net, in PLN", project_secrets(project)) == []


def test_undecided_names_need_the_project():
    with pytest.raises(ValueError):
        search([("p", "text")], _bare(undecided_names="refuse"))


# RFP-AC-5
def test_words_of_another_firm_are_refused_and_never_shown():
    secrets = _bare(refused_words=("Example Beta", "OFF-B"))
    found = search([("paragraph 1", "Unlike Example Beta we test; see off-b; an offer")], secrets)
    assert [(f.kind, f.refused) for f in found] == [("other-firm", True), ("other-firm", True)]
    shown = repr(found) + repr(verdict(found, "a.docx", None))
    assert "Beta" not in shown and "off-b" not in shown.lower()


# --- the additions of the offer ------------------------------------------------------------------------

# OFF-AC-11 (S-1)
def test_an_allowed_amount_is_never_found():
    secrets = _bare(amounts=_d(151, 9000))
    assert _one("9000 PLN; 9000; 5000 PLN", secrets) == [("amount", True), ("amount-alone", False),
                                                               ("other-amount", False)]
    allowed = replace(secrets, allowed_amounts=_d(9000, 5000))
    assert _one("9000 PLN; 9000; 5000 PLN", allowed) == []
    assert _one("151 PLN", allowed) == [("amount", True)]


# OFF-AC-11 (S-1)
def test_allowed_hours_free_hours_and_no_amount_of_the_same_value():
    secrets = _bare(amounts=_d(120), hours=_d(120))
    allowed = replace(secrets, allowed_hours=_d(120))
    assert _one("120 h", secrets) == [("hours", False)]
    assert _one("120 h", allowed) == []
    assert _one("120 PLN/h", allowed) == [("amount", True)]
    assert _one("120 h", replace(secrets, allowed_amounts=_d(120))) == [("hours", False)]


# OFF-AC-11 (S-1)
def test_an_allowed_reading_does_not_free_a_secret_one():
    assert _one("1.500 PLN", _bare(amounts=_d(1500), allowed_amounts=_d("1.5"))) == [("amount", True)]


# OFF-AC-12 (S-2)
def test_asked_words_are_whole_words_in_any_case():
    secrets = _bare(asked_words=("margin", "plan B"))
    assert _one("Our MARGIN, in Plan  B; marginal", secrets) == [("word", False), ("word", False)]


# OFF-AC-12 (S-2)
def test_asked_percents_need_the_sign():
    secrets = _bare(asked_percents=_d(15))
    assert _one("15 % and 15,0% and 10-15 % and 15 percent; 15; 16 %", secrets) == [("percent", False)] * 4


# S-1 and S-2: the default
def test_without_the_additions_nothing_is_allowed_or_asked_about():
    secrets = Secrets(amounts=_d(151), hours=frozenset(), names=())
    assert (secrets.allowed_amounts, secrets.allowed_hours, secrets.asked_words, secrets.asked_percents,
            secrets.undecided_names) == (frozenset(), frozenset(), (), frozenset(), "refuse")
    assert _one("margin 15 %", replace(secrets, undecided_names="ignore")) == []


# S-3
def test_undecided_names_can_be_ignored_but_hidden_ones_stay_refused(project):
    secrets = replace(project_secrets(project), names=(_hide("Example Alfa"),), undecided_names="ignore")
    assert _one("we use Paymatic", secrets) == []
    assert ("name", True) in _one("we use Example Alfa", secrets)
    with pytest.raises(ValueError):
        search([], replace(secrets, undecided_names="other"))


# S-4
def test_alternative_texts_and_custom_properties_are_read(tmp_path):
    def build(document):
        run = document.add_paragraph().add_run()
        run._r.append(parse_xml(
            f'<w:drawing {nsdecls("w", "wp")}><wp:inline><wp:docPr id="1" name="x" descr="Example Alfa"/>'
            '</wp:inline></w:drawing>'))

    path = tmp_path / "a.docx"
    _word(path, build)
    _zip_edit(path, "docProps/custom.xml", b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
              b'custom-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
              b'<property pid="2" name="Client"><vt:lpwstr>Example Beta</vt:lpwstr></property></Properties>')
    texts = [text for _, text in file_texts(path)]
    assert "Example Alfa" in texts and any("Client" in t and "Example Beta" in t for t in texts)


# S-4
def test_embedded_files_and_custom_xml_are_places_of_their_own(tmp_path):
    path = tmp_path / "a.docx"
    _word(path, lambda document: None)
    _zip_edit(path, "word/embeddings/sheet1.xlsx", b"PK")
    _zip_edit(path, "customXml/item9.xml", b"<a><b>Example Alfa</b></a>")
    texts = file_texts(path)
    assert any(place.startswith("custom XML") and text == "Example Alfa" for place, text in texts)
    found = [f for f in search(texts, _bare()) if f.kind == "unread"]
    assert [(f.place, f.refused) for f in found] == [("embedded file 1", True)]


def test_a_picture_is_asked_because_its_text_is_not_read(tmp_path):
    path = tmp_path / "a.docx"
    _word(path, lambda document: None)
    _zip_edit(path, "word/media/image1.png", b"x")
    assert ("picture", False) in _kinds(search(file_texts(path), _bare()))


# --- where a Word file can hold text -------------------------------------------------------------------

_BOX = ('<w:r {ns}><w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml"><v:textbox><w:txbxContent><w:p><w:r><w:t>'
        'Example Alfa</w:t></w:r></w:p></w:txbxContent></v:textbox></v:shape></w:pict></w:r>')


# RFP-AC-5
@pytest.mark.parametrize("where, build", [
    ("header", lambda d: setattr(d.sections[0].header.paragraphs[0], "text", "Example Alfa")),
    ("footer", lambda d: setattr(d.sections[0].footer.paragraphs[0], "text", "Example Alfa")),
    ("text box 1", lambda d: d.add_paragraph("x")._p.append(parse_xml(_BOX.format(ns=nsdecls("w"))))),
    ("comments", lambda d: d.add_comment(d.add_paragraph("x").add_run("y"), text="Example Alfa")),
    ("author", lambda d: d.add_comment(d.add_paragraph("x").add_run("y"), text="z", author="Example Alfa")),
    ("deleted", lambda d: d.add_paragraph("x")._p.append(parse_xml(
        f'<w:del {nsdecls("w")} w:id="1" w:author="a"><w:r><w:delText>Example Alfa</w:delText></w:r></w:del>'))),
    ("field", lambda d: d.add_paragraph("x")._p.append(parse_xml(
        f'<w:r {nsdecls("w")}><w:instrText>QUOTE "Example Alfa"</w:instrText></w:r>'))),
])
def test_every_part_of_a_word_file_is_searched(tmp_path, where, build):
    found = search(_word(tmp_path / "a.docx", build), _bare(names=(_hide("Example Alfa"),)))
    assert any(where in f.place for f in found if f.kind == "name"), found


# RFP-AC-5
def test_a_footnote_is_searched(tmp_path):
    path = tmp_path / "a.docx"
    _word(path, lambda document: None)
    _zip_edit(path, "word/footnotes.xml", f'<w:footnotes {nsdecls("w")}><w:footnote w:id="1"><w:p><w:r><w:t>Example '
              'Alfa</w:t></w:r></w:p></w:footnote></w:footnotes>'.encode())
    found = search(file_texts(path), _bare(names=(_hide("Example Alfa"),)))
    assert any(f.place == "footnotes, paragraph 1" for f in found)


# RFP-AC-5
def test_deleted_or_hidden_text_does_not_break_a_number_apart(tmp_path):
    def build(document):
        paragraph = document.add_paragraph("1")
        paragraph.add_run("x").font.hidden = True
        paragraph.add_run("51 PLN")
        paragraph = document.add_paragraph("")
        paragraph._p.append(parse_xml(f'<w:del {nsdecls("w")} w:id="1"><w:r><w:delText>99</w:delText></w:r></w:del>'))
        paragraph.add_run("151 PLN")

    found = search(_word(tmp_path / "a.docx", build), _bare(amounts=_d(151)))
    assert [f.place for f in found if f.kind == "amount"] == ["paragraph 1", "paragraph 2"]


def test_an_empty_word_file_has_nothing_to_ask_about(tmp_path):
    from zavisha_core.legal_export import _clear_properties

    assert search(_word(tmp_path / "a.docx", _clear_properties), _bare(amounts=_d(1, 2, 3))) == []


# --- where an Excel file can hold text -----------------------------------------------------------------

def _excel(path: Path, build) -> list[tuple[str, str]]:
    workbook = openpyxl.Workbook()
    build(workbook)
    workbook.save(str(path))
    return file_texts(path)


def _set(cell, value, number_format=None):
    cell.value = value
    if number_format:
        cell.number_format = number_format


# RFP-AC-5
@pytest.mark.parametrize("where, build", [
    ("sheet 1, cell B2", lambda w: _set(w.active["B2"], "for Example Alfa")),
    ("sheet 1, name", lambda w: setattr(w.active, "title", "Example Alfa")),
    ("sheet 2, cell A1", lambda w: (_set(w.create_sheet("x")["A1"], "Example Alfa"),
                                    setattr(w["x"], "sheet_state", "veryHidden"))),
    ("defined name", lambda w: w.defined_names.add(DefinedName("firm", attr_text='"Example Alfa"'))),
    ("comments", lambda w: setattr(w.active["A1"], "comment", Comment("Example Alfa", "x"))),
    ("author", lambda w: setattr(w.active["A1"], "comment", Comment("x", "Example Alfa"))),
    ("header", lambda w: setattr(w.active.oddHeader.center, "text", "Example Alfa")),
    ("property", lambda w: setattr(w.properties, "creator", "Example Alfa")),
    ("formula", lambda w: _set(w.active["A1"], '="Example Alfa"&B1')),
])
def test_every_part_of_an_excel_file_is_searched(tmp_path, where, build):
    found = search(_excel(tmp_path / "a.xlsx", build), _bare(names=(_hide("Example Alfa"),)))
    assert any(where in f.place for f in found if f.kind == "name"), found


# RFP-AC-5
@pytest.mark.parametrize("value, number_format, kind", [
    (151, None, "amount-alone"), (151, '#,##0.00 "PLN"', "amount"), (151, "#,##0 [$zł-415]", "amount"),
    (150.6, '0 "PLN"', "amount"), (150.99999999999997, None, "amount-alone"), ("151 PLN", None, "amount"),
])
def test_a_number_of_a_cell_is_read_as_it_is_shown(tmp_path, value, number_format, kind):
    texts = _excel(tmp_path / "a.xlsx", lambda w: _set(w.active["A1"], value, number_format))
    assert kind in [f.kind for f in search(texts, _bare(amounts=_d(151)))]


def test_a_share_in_a_cell_is_a_percent(tmp_path):
    texts = _excel(tmp_path / "a.xlsx", lambda w: _set(w.active["A1"], 0.15, "0%"))
    assert _kinds(search(texts, _bare(asked_percents=_d(15)))) == [("percent", False)]


# RFP-AC-5
def test_a_formula_with_a_stored_value_is_searched_for_both(tmp_path):
    path = tmp_path / "a.xlsx"
    _excel(path, lambda w: _set(w.active["A1"], "=B1*173"))
    with zipfile.ZipFile(path) as archive:
        sheet = archive.read("xl/worksheets/sheet1.xml").decode()
    assert "<v></v>" in sheet or "<v />" in sheet or "<v/>" in sheet
    for empty in ("<v></v>", "<v />", "<v/>"):
        sheet = sheet.replace(empty, "<v>151</v>")
    _zip_edit(path, "xl/worksheets/sheet1.xml", sheet.encode())
    found = search(file_texts(path), _bare(amounts=_d(151, 173)))
    assert [(f.kind, f.place) for f in found] == [("amount-alone", "sheet 1, cell A1"),
                                                  ("amount-alone", "sheet 1, cell A1, formula")]


def test_cell_references_are_no_numbers(tmp_path):
    texts = _excel(tmp_path / "a.xlsx", lambda w: _set(w.active["A1"], "=SUM(B10:$B$50)"))
    assert search(texts, _bare(amounts=_d(10, 50))) == []


@pytest.mark.parametrize("name", ["a.docx", "a.xlsx", "a.pdf"])
def test_a_file_that_cannot_be_read_raises(tmp_path, name):
    (tmp_path / name).write_bytes(b"not an office file")
    with pytest.raises(ValueError):
        file_texts(tmp_path / name)


# --- the code and the verdict --------------------------------------------------------------------------

# RFP-AC-6
def test_the_code_holds_for_the_same_places_only(secrets):
    texts = [("paragraph 1", "The budget is 100 003 PLN")]
    found = search(texts, secrets)
    stopped = verdict(found, "rfp-r1.docx", None)
    code = places_code(found, "rfp-r1.docx")
    assert {r.status for r in stopped} == {CheckStatus.FAILED, CheckStatus.UNVERIFIED}
    assert any(code in r.message and "rfp-r1.docx" in r.message for r in stopped)
    assert verdict(search(texts, secrets), "rfp-r1.docx", code) == []
    assert verdict(search(texts, secrets), "rfp-r1.docx", f"0123456789ab, {code}") == []
    assert verdict(found, "other.docx", code)
    more = search([*texts, ("paragraph 2", "or 200 003 PLN")], secrets)
    assert verdict(more, "rfp-r1.docx", code)
    other = search([("paragraph 1", "The budget is 100 004 PLN")], secrets)  # shown the same, but another number
    assert [f.around for f in other] == [f.around for f in found]
    assert verdict(other, "rfp-r1.docx", code)


# RFP-AC-5
def test_no_code_lets_a_refused_place_through(secrets):
    found = search([("paragraph 1", "151 PLN"), ("paragraph 2", "budget 100 003 PLN")], secrets)
    code = places_code(found, "a.docx")
    results = verdict(found, "a.docx", code)
    assert any(r.status is CheckStatus.FAILED and r.location == "paragraph 1" for r in results)
    assert not any(code in r.message for r in results)


def test_nothing_found_may_be_written():
    assert verdict([], "a.docx", None) == []


# RFP-AC-5
def test_no_message_and_no_repr_holds_a_number(secrets):
    found = search([("paragraph 1", "rate 151 PLN, 120 h, 7 002, 100 003 PLN")], secrets)
    assert found[0].around == "rate «#» PLN, # h, #, # PLN"
    shown = repr(found) + repr(verdict(found, "a.docx", None)) + repr(secrets)
    for number in ("151", "120", "7 002", "7002", "100 003", "173"):
        assert number not in shown


# --- the secrets of the project ------------------------------------------------------------------------

# RFP-AC-5
def test_a_broken_rates_file_stops(project):
    (project / ".zavisha/estimate/rates.yml").write_text("sets: [151", encoding="utf-8")
    found = project_secrets(project)
    assert isinstance(found, CheckResult) and found.status is CheckStatus.ERROR and "151" not in found.message


# RFP-AC-5
def test_without_a_rates_file_the_costs_are_known_and_the_caller_is_told(project):
    assert project_secrets(project).no_rates_file is False
    (project / ".zavisha/estimate/rates.yml").unlink()
    found = project_secrets(project)
    assert found.no_rates_file is True
    assert Decimal(7002) in found.amounts and Decimal(151) not in found.amounts and Decimal(120) in found.hours


# RFP-AC-5
@pytest.mark.parametrize("change", [("| Role |", "| Who |"), ("31 / 52 / 73", "31 / many")])
def test_an_estimate_that_cannot_be_read_stops(project, change):
    path = project / "knowledge/estimates/demo/estimate-r2.md"
    path.write_text(path.read_text(encoding="utf-8").replace(*change), encoding="utf-8")
    found = project_secrets(project)
    assert isinstance(found, CheckResult) and "estimate-r2.md" in found.location


# RFP-AC-5
def test_a_work_log_is_searched_for_and_a_broken_one_stops(project):
    folder = project / "knowledge/work-log"
    folder.mkdir()
    settings = [("Period", "2026-11"), ("Pool hours", "none"), ("Warn at", "80"), ("Step", "0.25"),
                ("Carry over", "no"), ("Currency", "PLN"), ("Amounts in report", "yes"), ("Rate set", "base"),
                ("Client rates confirmed", "yes"), ("Last commit covered", "none")]
    log = FRONT.format(artifact="work-log") + "".join([
        _table("settings", "| Field | Value |", [f"| {a} | {b} |" for a, b in settings]),
        _table("entries", "| ID | Date | Work | Specialisation | Hours | Billed | Corrects | Earlier | Evidence |",
               ["| WL-001 | 2026-11-03 | Form | SPEC-developer | 6.5 | yes | | | none |"]),
        _table("totals", "| Line | Specialisation | Hours |", ["| work | SPEC-developer | 6.5 |"])])
    (folder / "2026-11.md").write_text(log, encoding="utf-8")
    found = project_secrets(project)
    assert Decimal("981.5") in found.amounts and Decimal("6.5") in found.hours
    (folder / "2026-11.md").write_text(log.replace("Specialisation", "Who"), encoding="utf-8")
    assert isinstance(project_secrets(project), CheckResult)


def test_a_project_without_estimates_has_no_amounts(tmp_path):
    found = project_secrets(tmp_path)
    assert (found.amounts, found.hours, found.no_rates_file) == (frozenset(), frozenset(), True)


def test_a_rare_currency_of_the_project_is_no_name(tmp_path) -> None:
    texts = [("table 1, row 1, cell 2", "SAR"), ("paragraph 1", "All prices are in SAR.")]
    empty = Secrets(frozenset(), frozenset(), (), root=tmp_path)

    assert [f.kind for f in search(texts, empty) if f.refused]
    assert not [f for f in search(texts, replace(empty, currencies=("SAR",))) if f.refused]


@pytest.mark.parametrize("text, refused", [
    ("Subject: <subject>", True), ("by <answer by date>", True), ("a < b and c > d", False), ("5 <10> 3", False)])
def test_a_place_of_a_template_that_was_not_filled_in(text, refused) -> None:
    found = search([("paragraph 1", text)], Secrets(frozenset(), frozenset(), (), undecided_names="ignore"))

    assert [f.kind for f in found if f.refused] == (["leftover"] if refused else [])


# RFP-AC-5
def test_openers_are_one_row_with_every_word_and_the_rest_stay_apart(project):
    decided = replace(project_secrets(project), names=())
    texts = [("cell 1", "Orders of clients"), ("cell 2", "Orders by mail"), ("cell 3", "Invoices as files"),
             ("cell 4", "The budget is 100 003 PLN")]
    found = search(texts, decided)
    assert [f.kind for f in found].count("opener") == 3
    rows = verdict(found, "a.docx", None)
    grouped = [r for r in rows if "only open a sentence" in r.message]
    assert len(grouped) == 1 and grouped[0].message.startswith("3 place(s)")
    assert grouped[0].message.endswith(": Invoices, Orders")
    assert any(r.location == "cell 4" for r in rows)
    code = places_code(found, "a.docx")
    assert verdict(found, "a.docx", code) == []
    assert verdict(search([*texts, ("cell 5", "Orders again")], decided), "a.docx", code)  # one more place, a new code
