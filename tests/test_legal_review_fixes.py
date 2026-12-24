"""Findings of the branch review and of the live test of the legal module."""
import json
import os
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import pytest
from test_legal_brief import QUOTE, SLUG, ask, failed, make, ok, project, write

from zavisha_core import approval, law_acts, law_text, legal_brief, legal_case, legal_checks, quotes
from zavisha_core.artifact import parse_artifact
from zavisha_core.results import CheckStatus
from zavisha_core.web_address import WebError
from zavisha_core.web_fetch import Page

NOW = date(2026, 3, 1)
REPO = Path(__file__).resolve().parents[1]


# --- wording that is outgoing or not yet in force (finding 1) ---

ARTICLE = ("Art. 12. Trader informs: 8) price; [9) old duty of delivery;] <9) new duty of delivery;\n"
           "<!-- page: 2 -->\n8a) eco options of delivery;> 10) the art. 22[1] rule applies.")


@pytest.mark.parametrize("part", ["old duty of delivery", "new duty of delivery", "eco options of delivery",
                                  "price; [9) old"])
def test_marked_wording_is_not_in_the_unchanged_parts(part):
    assert not any(part in p for p in quotes.unmarked_parts(ARTICLE))


@pytest.mark.parametrize("part", ["Trader informs: 8) price;", "the art. 22[1] rule applies."])
def test_unchanged_wording_and_index_brackets_stay(part):
    assert any(part in p for p in quotes.unmarked_parts(ARTICLE))


def test_marks_cut_by_the_end_of_the_article():
    assert quotes.unmarked_parts("old end;] kept <new start") == [" kept "]


def law_project(root, body):
    project(root)
    (root / "sources" / "S-001" / "S-001.md").write_text(f"<!-- page: 1 -->\n\n{body}\n", encoding="utf-8")


def test_quote_of_a_future_wording_is_refused(tmp_path):
    law_project(tmp_path, f"Art. 5. {QUOTE} <Zgoda musi byc pisemna.>")
    ask(tmp_path, "later", "how?")
    result = legal_case.apply(tmp_path, SLUG, "provision",
                              {"question": "LQ-002", "source": "S-001", "quote": "Zgoda musi byc pisemna."}, NOW)
    assert result.status is CheckStatus.FAILED and "not yet in force" in result.message
    ok(tmp_path, "provision", {"question": "LQ-002", "source": "S-001", "quote": QUOTE})


# --- terms of an external brief (finding 2) ---

def listed(root, body, section="data-and-parties"):
    path = make(project(root), "external")
    write(path, section, body)
    return {t.term for t in legal_brief.candidates(root, path.read_text(encoding="utf-8"))}


def test_names_in_headings_bullets_cells_and_table_headers_are_listed(tmp_path):
    found = listed(tmp_path, "### Zalando integration\n\n- Fakturownia: issues invoices\n\n"
                             "| Partner | Przelewy |\n|---|---|\n| InPost | Acme Logistics |\n\n"
                             "Orlen collects the parcels.")
    text = " ".join(found)
    for name in ("Zalando", "Fakturownia", "InPost", "Acme Logistics", "Przelewy", "Orlen"):
        assert name in text


def test_amounts_in_words_and_ranges_are_listed(tmp_path):
    found = listed(tmp_path, "We pay 50 tysięcy złotych and 10-20 zł.")
    assert {"50 tysięcy złotych", "10-20 zł"} <= found


def test_the_template_and_common_opening_words_are_not_listed(tmp_path):
    path = make(project(tmp_path), "external")
    write(path, "summary", "The shop collects data. Czy form is new? The data is kept, and a form too.")
    found = {t.term for t in legal_brief.candidates(tmp_path, path.read_text(encoding="utf-8"))}
    assert not found & {"The", "Czy", "Questions", "Summary", "Facts", "Flag", "Fact", "Source", "Quote"}


def test_name_in_the_reason_of_a_missing_provision_is_listed(tmp_path):
    project(tmp_path)
    ask(tmp_path, "later", "how?")
    ok(tmp_path, "provision-missing", {"question": "LQ-002", "reason": "nothing about the Zalando contract"})
    path = make(tmp_path, "external")
    assert "Zalando" in {t.term for t in legal_brief.candidates(tmp_path, path.read_text(encoding="utf-8"))}


# --- approval covers one content (finding 3) ---

def test_a_new_decision_withdraws_the_approval(tmp_path):
    path = make(project(tmp_path), "external")
    write(path, "summary", "We work with Allegro daily.")
    assert legal_brief.decide_terms(tmp_path, path, [{"term": "Allegro", "decision": "replace",
                                                      "replace_with": "a marketplace"}]).status is CheckStatus.PASSED
    text = path.read_text(encoding="utf-8").replace("status: draft", "status: approved")
    path.write_bytes(text.encode("utf-8"))
    result = legal_brief.decide_terms(tmp_path, path, [{"term": "Allegro", "decision": "keep"}])
    assert "approval" in result.message
    assert "status: draft" in path.read_text(encoding="utf-8")


# --- a draft follows the case (findings 5 and 6) ---

def test_a_draft_is_rebuilt_and_keeps_what_was_written(tmp_path):
    path = make(project(tmp_path))
    write(path, "summary", "Written by hand.")
    ask(tmp_path, "later", "how long?")
    ok(tmp_path, "provision-missing", {"question": "LQ-002", "reason": "nothing"})
    again, results = legal_brief.create(tmp_path, SLUG, "internal", NOW, rebuild=True)
    assert again == path and not failed(results)
    text = path.read_text(encoding="utf-8")
    assert "Written by hand." in text and "| LQ-002 |" in text and text.count("| LQ-001 |") == 1
    assert not failed(legal_brief.blockers(tmp_path, path))


def test_a_rejected_provision_does_not_block_the_next_brief(tmp_path):
    path = make(project(tmp_path))
    ok(tmp_path, "answer", {"question": "LQ-001", "form": "oral", "by": "lawyer", "answer": "no",
                            "outcome": "needs-more"})
    ok(tmp_path, "provision-verdict", {"question": "LQ-001", "source": "S-001", "state": "rejected",
                                       "answer": "LA-001"})
    again, results = legal_brief.create(tmp_path, SLUG, "internal", NOW, rebuild=True)
    assert again == path and not failed(results)
    assert not failed(legal_brief.blockers(tmp_path, path))


# --- verdicts, sent, the Polish file (findings 7, 8, 10) ---

@pytest.mark.parametrize("phrase", [
    "Formularz jest legalny.", "Zgoda jest nielegalna.", "Nie ma ryzyka prawnego.", "To nie narusza RODO.",
    "Rozwiązanie jest zgodne z przepisami.", "The form is lawful.", "The form is fully legal.",
    "The terms are compliant.", "It is unlawful."])
def test_verdict_forms(phrase):
    assert legal_checks.verdict_phrases(phrase)


@pytest.mark.parametrize("phrase", ["Czy formularz jest legalny?", "Is this lawful?", "Zebrano zgodę na e-maile."])
def test_questions_are_not_verdicts(phrase):
    assert not legal_checks.verdict_phrases(phrase)


@pytest.mark.parametrize("data", [{"brief": "nonexistent-99", "audience": "internal", "recipient_role": "r"},
                                  {"brief": f"{SLUG}-1", "audience": "whatever", "recipient_role": "r"}])
def test_sent_needs_an_existing_brief_and_a_known_audience(tmp_path, data):
    make(project(tmp_path))
    assert legal_case.apply(tmp_path, SLUG, "sent", data, NOW).status is CheckStatus.FAILED


def test_polish_brief_names_areas_in_polish(tmp_path):
    project(tmp_path)
    (tmp_path / ".zavisha").mkdir(exist_ok=True)
    (tmp_path / ".zavisha" / "config.yml").write_text("language: pl\n", encoding="utf-8")
    text = make(tmp_path).read_text(encoding="utf-8")
    section = text.split("<!-- section: not-checked -->")[1].split("<!-- section:")[0]
    assert "- dane osobowe: nie sprawdzono" in section and "not-checked" not in section


def test_approval_stamps_the_text_it_approves(tmp_path):
    path = make(project(tmp_path))
    path.write_bytes(path.read_bytes().replace(b"owner: TBD", b"owner: analyst"))
    results = approval.approve(path, "tester", "", datetime(2026, 3, 1, 12, 0), tmp_path / "knowledge" / "log.md")
    assert not failed(results), results
    art = parse_artifact(path)
    assert art.meta["status"] == "approved" and art.meta["approved_body"] == legal_brief.body_hash(art)


def test_live_shaped_brief_lists_only_names_and_amounts(tmp_path):
    path = make(project(tmp_path), "external")
    write(path, "summary", "Strony są dwie. Dla strony klienta mamy formularz. Sprzedaż idzie przez sklep, "
                           "a dane o sprzedaży zostają. Sklep sprzedaje w KasaPro.")
    found = legal_brief.candidates(tmp_path, path.read_text(encoding="utf-8"))
    assert {t.term for t in found if t.kind != "opener"} == {"KasaPro"}


def test_headings_are_those_of_the_template():
    template = (REPO / "plugins" / "legal" / "templates" / "analysis" / "legal-brief.md").read_text(encoding="utf-8")
    assert [f"# {legal_brief._TITLE}", *(f"## {head}" for _, head in legal_brief._HEADINGS)] == [
        x.strip() for x in template.splitlines() if x.startswith("#")]


@pytest.mark.parametrize("lang", ["pl", "en"])
def test_no_heading_of_the_template_is_a_candidate(tmp_path, lang):
    project(tmp_path)
    (tmp_path / ".zavisha").mkdir(exist_ok=True)
    (tmp_path / ".zavisha" / "config.yml").write_text(f"language: {lang}\n", encoding="utf-8")
    path = make(tmp_path, "external")
    assert legal_brief.candidates(tmp_path, path.read_text(encoding="utf-8")) == []


def test_the_approval_script_of_the_zavisha_plugin_approves_a_brief(tmp_path):
    path = make(project(tmp_path))
    path.write_bytes(path.read_bytes().replace(b"owner: TBD", b"owner: analyst"))
    script = REPO / "plugins" / "zavisha" / "scripts" / "approve.py"
    run = subprocess.run([sys.executable, str(script), str(path), "--by", "tester"], cwd=tmp_path,
                         capture_output=True, text=True, encoding="utf-8", timeout=120,
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert "approval.legal-brief | passed" in run.stdout and "approved_body" in path.read_text(encoding="utf-8"), (
        run.stdout + run.stderr)


# --- second round of the review ---------------------------------------------------------------------------------

def test_marks_open_before_the_article_are_carried_into_it():
    assert law_text.open_marks(["<Chapter 6d", "Art. 1. text [old]", "22[1] > new"]) == ["", "<", "<"]
    assert law_text.open_marks(["a [ b", "c ] d", "e"]) == ["", "[", ""]
    assert law_text.open_marks(["width < 600 mm", "Art. 2.", "<Chapter", "Art. 3. x >", "end"]) == ["", "", "", "<", ""]


def test_a_wholly_marked_article_has_its_own_message(tmp_path):
    law_project(tmp_path, "< Art. 5. Zgoda musi byc pisemna.")
    ask(tmp_path, "later", "how?")
    result = legal_case.apply(tmp_path, SLUG, "provision",
                              {"question": "LQ-002", "source": "S-001", "quote": "Zgoda musi byc pisemna."}, NOW)
    assert result.status is CheckStatus.FAILED and "whole article" in result.message


def test_rebuild_for_an_outside_reader_asks_again(tmp_path):
    path = make(project(tmp_path))
    write(path, "summary", "We sell through Allegro for 15 000 zł.")
    legal_brief.refresh_terms(tmp_path, path)
    assert {t.decision for t in legal_brief.terms(path)} == {"keep-internal"}
    new, _ = legal_brief.create(tmp_path, SLUG, "external", NOW, rebuild=True)
    assert new != path and legal_brief.terms(new) == []  # written anew: no text and no "keep" comes along
    assert "Allegro" not in new.read_text(encoding="utf-8")


def test_the_audience_is_part_of_what_was_approved(tmp_path):
    path = make(project(tmp_path))
    before = legal_brief.body_hash(parse_artifact(path))
    path.write_bytes(path.read_bytes().replace(b"audience: internal", b"audience: external"))
    assert legal_brief.body_hash(parse_artifact(path)) != before


@pytest.mark.parametrize("body,expected", [
    ("Allegro sprzedaje. Na allegro jest konto.", {"Allegro"}),
    ("Żabka odbiera paczki, a żabki są w logo.", {"Żabka"}),
    ("Play obsługuje numery. We play fair.", {"Play"}),
    ("Poczta Polska dostarcza paczki. Kod wysyłamy pocztą.", {"Poczta Polska"}),
    ("May Consulting helps. IT Solutions too.", {"May Consulting", "IT Solutions"}),
    ("Obsługują to eMAG, mBank i 4F.", {"eMAG", "mBank", "4F"})])
def test_names_that_open_a_sentence_are_listed(tmp_path, body, expected):
    assert expected <= listed(tmp_path, body)


def test_opening_words_form_a_group_of_their_own(tmp_path):
    path = make(project(tmp_path), "external")
    write(path, "summary", "Regulamin jest gotowy. Współpracujemy z firmą Orlen.")
    kinds = {t.term: t.kind for t in legal_brief.candidates(tmp_path, path.read_text(encoding="utf-8"))}
    assert kinds == {"Regulamin": "opener", "Współpracujemy": "opener", "Orlen": "name"}


@pytest.mark.parametrize("phrase", ["Nie ma ryzyka utraty danych przy imporcie.", "Klient nie narusza limitu zamówień."])
def test_ordinary_facts_are_not_verdicts(phrase):
    assert not legal_checks.verdict_phrases(phrase)


def test_rebuild_keeps_a_hand_written_bullet_of_not_checked(tmp_path):
    path = make(project(tmp_path))
    text = path.read_text(encoding="utf-8").replace("- ai: not-checked", "- ai: not-checked\n- subcontracts, later")
    path.write_bytes(text.encode("utf-8"))
    legal_brief.create(tmp_path, SLUG, "internal", NOW, rebuild=True)
    after = path.read_text(encoding="utf-8")
    assert "- subcontracts, later" in after and after.count("- ai: not-checked") == 1


@pytest.mark.parametrize("amending,corrections", [(False, False), (False, True), (True, False)])
def test_eu_base_act_stands_in_only_for_an_unamended_one(tmp_path, amending, corrections):
    celex = "32022L2555"

    def get(url, accept, language):
        if "sparql" in url and "amends" in url:
            rows = [{"a": {"value": "x"}}] if amending else []
        elif "sparql" in url and "corrects" in url:
            rows = [{"a": {"value": "x"}}] if corrections else []
        elif "sparql" in url:
            rows = [{"celex": {"value": v}, "force": {"value": "1"}} for v in (celex, "02022L2555-20221227")]
        elif url.endswith("02022L2555-20221227"):
            raise WebError("sources.fetch", "the server answered with status 404")
        else:
            return Page(url, "application/xhtml+xml", None, b"<html/>")
        return Page(url, "application/sparql-results+json", None,
                    json.dumps({"results": {"bindings": rows}}).encode())

    ref = law_acts.parse_ref(celex)
    if amending:
        with pytest.raises(law_acts.LawError):
            law_acts.text(tmp_path, ref, "pl", NOW, get=get)
        return
    found = law_acts.text(tmp_path, ref, "pl", NOW, get=get)
    assert found.state.version == celex and found.state.uncorrected is corrections


# --- third round of the review --------------------------------------------------------------------------------

def test_comparison_signs_are_no_marks():
    rows = ["<Chapter 2", "width < 600 mm and power > 50 kW", "Art. 7 >", "Art. 8."]
    assert law_text.open_marks(rows) == ["", "<", "<", ""]
    assert law_text.open_marks(["a < 600 mm", "Art. 6.", "> 50 kW"]) == ["", "", ""]
    assert law_text.open_marks(["<2) point", "< 2a. unit", "text> >", "end"]) == ["", "<", "<<", ""]
    assert "".join(quotes.unmarked_parts("width < 600 mm stays")) == "width < 600 mm stays"


def test_mark_on_the_heading_row_reaches_the_first_article(tmp_path):
    assert law_text.head_marks("[") == "[" and law_text.head_marks("22[1] < ") == "<"


def test_keep_covers_only_the_term_named(tmp_path):
    path = make(project(tmp_path), "external")
    write(path, "summary", "Kasa jest w sklepie. Zamówienia przyjmuje KasaPro.")
    legal_brief.refresh_terms(tmp_path, path)
    legal_brief.decide_terms(tmp_path, path, [{"term": "KasaPro", "decision": "replace", "replace_with": "the till"}])
    legal_brief.decide_terms(tmp_path, path, [{"term": "Kasa", "decision": "keep"},
                                              {"term": "Zamówienia", "decision": "keep"}])
    rows = {t.term: t.decision for t in legal_brief.terms(path)}
    assert rows["KasaPro"] == "replace" and rows["Kasa"] == "keep"


def test_new_term_does_not_inherit_a_keep(tmp_path):
    path = make(project(tmp_path), "external")
    write(path, "summary", "Kasa jest w sklepie.")
    legal_brief.refresh_terms(tmp_path, path)
    legal_brief.decide_terms(tmp_path, path, [{"term": "Kasa", "decision": "keep"}])
    write(path, "what-we-build", "Obsługuje to KasaPro.")
    legal_brief.refresh_terms(tmp_path, path)
    assert {t.term: t.decision for t in legal_brief.terms(path)}["KasaPro"] == ""


def test_plain_openers_only(tmp_path):
    path = make(project(tmp_path), "external")
    write(path, "summary", "KasaPro działa. PKO obsługuje.")
    kinds = {t.term: t.kind for t in legal_brief.candidates(tmp_path, path.read_text(encoding="utf-8"))}
    assert kinds == {"KasaPro": "name", "PKO": "name"}


def test_names_with_a_lower_case_prefix_are_listed(tmp_path):
    assert {"e-Podróżnik", "x-Kom", "7-Eleven"} <= listed(tmp_path, "Sprzedaje e-Podróżnik, x-Kom i 7-Eleven.")
