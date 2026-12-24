"""The findings of the fourth independent review, each as a group."""
import json
import urllib.parse
import subprocess
import unicodedata
from datetime import date

import pytest

from test_legal_brief import NOW, SLUG, make, project, reword, write
from test_law_text import pdf
from zavisha_core import law_acts, legal_brief, legal_case, legal_export
from zavisha_core.artifact import parse_artifact
from zavisha_core.results import CheckStatus
from zavisha_core.web_fetch import Page

TODAY = date(2026, 12, 23)


def brief(root, body, section="summary", audience="external"):
    path = make(project(root), audience)
    write(path, section, body)
    return path


def listed(root, body, section="summary"):
    path = brief(root, body, section)
    return {t.term for t in legal_brief.candidates(root, path.read_text(encoding="utf-8"))}


# --- names: one definition of a word --------------------------------------------------------------------------

@pytest.mark.parametrize("body,expected", [
    ("Robimy to dla P4 oraz G2A i O2.", {"P4", "G2A", "O2"}),
    ("Kanał Allegro24 i TVN24 oraz web2print.", {"Allegro24", "TVN24", "web2print"}),
    ("Kampania na X trwa.", {"X"}),
    ("Sklepy eMAG i mBank, firmy 4F i x-Kom.", {"eMAG", "mBank", "4F", "x-Kom"}),
    ("Klient Allegro zamawia.", {"Allegro"}),
    ("Robimy to dla Żabki, czyli żabce.", {"Żabki", "żabce"}),
    ("Robimy to dla IKEA. Magazyn ikei stoi.", {"IKEA", "ikei"}),
    ("Firma Kr&oacute;lewska i &Zdot;abka.", {"Królewska", "Żabka"}),
    ("Firma All\u00adegro oraz Bied\u200bronka.", {"Allegro", "Biedronka"}),
    ("Firma **Al**legro sprzedaje.", {"Allegro"}),
    (unicodedata.normalize("NFD", "Dla firmy Żabka."), {"Żabka"}),
    ("Serwis nowakmeble.shop działa.", {"nowakmeble.shop"})])
def test_names_are_listed(tmp_path, body, expected):
    assert expected <= listed(tmp_path, body)


def test_article_numbers_are_no_names(tmp_path):
    assert listed(tmp_path, "tekst o art. 13a i 22b z 2027 r.") == set()


def test_a_users_own_quote_column_is_read(tmp_path):
    body = '| Rola | Quote |\n|---|---|\n| klient | "Orlen chce danych od Lotosu" |'
    assert {"Orlen", "Lotosu"} <= listed(tmp_path, body, "data-and-parties")


def exportable(root):
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / ".gitignore").write_text("exports/\n", encoding="utf-8")


def decide(root, path, replaced):
    legal_brief.refresh_terms(root, path)
    items = [{"term": t.term, "decision": "replace", "replace_with": "podmiot"} if t.term in replaced
             else {"term": t.term, "decision": "keep"} for t in legal_brief.terms(path)]
    assert legal_brief.decide_terms(root, path, items).status is CheckStatus.PASSED


@pytest.mark.parametrize("body", ["Dla Allegro. Konto w superallegro działa.",
                                  "Dla Allegro. Profil AllegroPay i nie-allegrowy."])
def test_a_hidden_name_inside_another_word_stops_the_export(tmp_path, body):
    path = brief(tmp_path, body)
    exportable(tmp_path)
    decide(tmp_path, path, {"Allegro"})
    rows = legal_export.export(tmp_path, SLUG, 1)
    if rows[0].status is CheckStatus.PASSED:
        [saved] = (tmp_path / "exports" / "legal").glob("*.docx")
        text = " ".join(legal_export._texts(saved))
        pytest.fail("exported with the name: " + text) if "allegro" in text.lower() else None
    else:
        assert rows[0].status is CheckStatus.FAILED and "Allegro" in rows[0].message


# --- the reader is part of "keep" -----------------------------------------------------------------------------

def test_keep_for_a_reader_inside_does_not_count_outside(tmp_path):
    path = brief(tmp_path, "Klient Orlen zamawia.", audience="internal")
    exportable(tmp_path)
    legal_brief.refresh_terms(tmp_path, path)
    legal_brief.decide_terms(tmp_path, path, [{"term": "Orlen", "decision": "keep"}])
    path.write_bytes(path.read_bytes().replace(b"audience: internal", b"audience: external"))
    rows = legal_export.export(tmp_path, SLUG, 1)
    assert rows[0].status is CheckStatus.FAILED
    assert any("Orlen" in r.message for r in rows)


def test_sent_refuses_another_reader_than_the_briefs(tmp_path):
    path = brief(tmp_path, "tekst", audience="internal")
    result = legal_case.apply(tmp_path, SLUG, "sent",
                              {"brief": path.stem, "audience": "external", "recipient_role": "kancelaria"}, NOW)
    assert result.status is CheckStatus.FAILED and "audience" in result.message


# --- law: dates and amendments --------------------------------------------------------------------------------

def pl_get(data, stamp="2026-12-20", others=None):
    body = pdf([stamp, "Art. 1. Tekst."] if stamp else ["Art. 1. Tekst."]).body

    def get(url, accept, language):
        if url.endswith(".pdf"):
            return Page(url, "application/pdf", None, body)
        for act, answer in (others or {}).items():
            if act in url:
                return Page(url, "application/json", None, json.dumps(answer).encode())
        return Page(url, "application/json", None, json.dumps(data).encode())

    return get


def act(**extra):
    return {"inForce": "IN_FORCE", "title": "Ustawa", "changeDate": "2026-12-01T00:00:00",
            "texts": [{"type": "U", "fileName": "D1U.pdf"}], "references": {}, **extra}


def notes(tmp_path, get, value="DU/2026/1"):
    return dict(law_acts.text(tmp_path, law_acts.parse_ref(value), "pl", TODAY, get=get).state.notes)


def test_act_that_applies_later_is_noted(tmp_path):
    assert notes(tmp_path, pl_get(act(entryIntoForce="2027-01-01")))["applies-from"] == "2027-01-01"


def test_staged_articles_are_noted(tmp_path):
    comments = "3) art. 59-68 oraz art. 99 wchodzą w życie z dniem 1 maja 2027 r."
    assert "art. 59-68" in notes(tmp_path, pl_get(act(comments=comments)))["staged"]


def test_past_staging_is_not_noted(tmp_path):
    assert notes(tmp_path, pl_get(act(comments="art. 201 wchodzi w życie z dniem 1 stycznia 2005 r."))) == {}


def test_text_older_than_an_amendment_in_force_is_noted(tmp_path):
    amendments = [{"id": "DU/2026/5", "date": "2026-10-01"}, {"id": "DU/2026/9", "date": "2026-12-19"}]
    data = act(references={"Akty zmieniające": amendments})
    assert notes(tmp_path, pl_get(data, "2026-11-01"))["missing-amendments"] == "DU/2026/9 (2026-12-19)"
    assert notes(tmp_path / "b", pl_get(data, "2026-12-20")) == {}


def test_consolidated_announcement_reads_the_amendments_of_its_base_act(tmp_path):
    data = act(references={"Tekst jednolity dla aktu": [{"id": "DU/2004/2135"}],
                           "Nowelizacje po tekście jednolitym": [{"id": "DU/2025/1", "date": "2027-03-01"}]})
    base = act(references={"Akty zmieniające": [{"id": "DU/2026/1618", "date": "2026-12-19"}]})
    found = law_acts.text(tmp_path, law_acts.parse_ref("DU/2026/1"), "pl", TODAY,
                          get=pl_get(data, "2026-08-03", {"DU/2004/2135": base})).state
    assert dict(found.notes)["missing-amendments"] == "DU/2026/1618 (2026-12-19)"
    assert [u.date for u in found.upcoming] == ["2027-03-01"]


@pytest.mark.parametrize("entries,end,expected", [
    (["2024-12-10", "2027-12-11"], "9999-12-31", {"applies-from": "2027-12-11"}),
    (["2006-06-29"], "2027-01-19", {"ends": "2027-01-19"}),
    (["2016-05-24", "2018-05-25"], "9999-12-31", {})])
def test_eu_dates_are_noted(entries, end, expected):
    celex = "32024R2847"

    def get(url, accept, language):
        rows = [{"celex": {"value": celex}, "force": {"value": "1"}, "end": {"value": end}, "start": {"value": d}}
                for d in entries]
        return Page(url, "application/sparql-results+json", None,
                    json.dumps({"results": {"bindings": rows}}).encode())

    assert dict(law_acts.state(law_acts.parse_ref(celex), "pl", TODAY, get=get).notes) == expected


# --- similar places are shown and confirmed before the Word file is made -------------------------------------

def hidden(tmp_path, body, names):
    path = brief(tmp_path, body)
    exportable(tmp_path)
    for name in names:
        assert legal_brief.decide_terms(tmp_path, path, [{"term": name, "decision": "replace",
                                                          "replace_with": "podmiot"}]).status is CheckStatus.PASSED
    legal_brief.refresh_terms(tmp_path, path)
    items = [{"term": t.term, "decision": "keep"} for t in legal_brief.terms(path) if not t.decision]
    if items:
        legal_brief.decide_terms(tmp_path, path, items)
    for name in names:
        reword(path, name, "podmiot")
    return path


def saved(tmp_path):
    return list((tmp_path / "exports").rglob("*.docx"))


def code_of(rows):
    return rows[0].message.split("--confirm ")[1].split()[0]


@pytest.mark.parametrize("name,word", [("TVN", "tvnowski"), ("IKEA", "ikeowski"), ("Nowa Era", "nowej ery"),
                                       ("Łoś", "łosia"), ("Żabka", "zabkowy"), ("Ceneo", "cenowy")])
def test_a_similar_word_waits_for_a_confirmation(tmp_path, name, word):
    hidden(tmp_path, f"Dla {name} robimy sklep, taki {word} dział.", [name])
    rows = legal_export.export(tmp_path, SLUG, 1)
    assert rows[0].status is CheckStatus.FAILED and saved(tmp_path) == []
    places = [r.message for r in rows if r.check_id == "legal.similar-names"]
    assert any(word.split()[-1] in m for m in places), places
    assert legal_export.export(tmp_path, SLUG, 1, confirm=code_of(rows))[0].status is CheckStatus.PASSED
    assert len(saved(tmp_path)) == 1


@pytest.mark.parametrize("change", ["text", "terms", "audience"])
def test_a_confirmation_holds_only_for_what_was_shown(tmp_path, change):
    path = hidden(tmp_path, "Dla TVN robimy sklep, taki tvnowski dział.", ["TVN"])
    code = code_of(legal_export.export(tmp_path, SLUG, 1))
    if change == "text":
        write(path, "assumptions", "Jeszcze jeden tvnowy dział.")
    elif change == "terms":
        legal_brief.decide_terms(tmp_path, path, [{"term": "TVN", "decision": "replace", "replace_with": "stacja"}])
    else:
        path.write_bytes(path.read_bytes().replace(b"audience: external", b"audience: internal"))
    rows = legal_export.export(tmp_path, SLUG, 1, confirm=code)
    assert rows[0].status is CheckStatus.FAILED and saved(tmp_path) == []


def test_nothing_similar_needs_no_confirmation(tmp_path):
    hidden(tmp_path, "Dla TVN robimy sklep.", ["TVN"])
    assert legal_export.export(tmp_path, SLUG, 1)[0].status is CheckStatus.PASSED


def test_the_replacement_words_themselves_are_not_asked_about(tmp_path):
    path = brief(tmp_path, "Finanse Baltic płaci. Finansowanie jest nasze.")
    exportable(tmp_path)
    legal_brief.decide_terms(tmp_path, path, [{"term": "Finanse Baltic", "decision": "replace",
                                               "replace_with": "finansujący"}])
    legal_brief.refresh_terms(tmp_path, path)
    legal_brief.decide_terms(tmp_path, path, [{"term": t.term, "decision": "keep"}
                                              for t in legal_brief.terms(path) if not t.decision])
    reword(path, "Finanse Baltic", "finansujący")
    rows = legal_export.export(tmp_path, SLUG, 1)
    places = [r.message for r in rows if r.check_id == "legal.similar-names"]
    assert places and not any(m.startswith("'finansujący'") for m in places), [r.message for r in rows]


@pytest.mark.parametrize("name,kind,text", [("allegro.pl", "address", "Klienci allegro kupują."),
                                            ("Żabka", "name", "Obok stoi dostawca żabek.")])
def test_a_hidden_name_left_elsewhere_is_shown(tmp_path, name, kind, text):
    path = brief(tmp_path, f"Sklep rośnie. {text}")
    exportable(tmp_path)
    legal_brief.decide_terms(tmp_path, path, [{"term": name, "decision": "replace", "replace_with": "podmiot",
                                               "kind": kind}])
    legal_brief.decide_terms(tmp_path, path, [{"term": "Frisco", "decision": "replace",
                                               "replace_with": "dostawca żabek"}])
    legal_brief.refresh_terms(tmp_path, path)
    items = [{"term": t.term, "decision": "keep"} for t in legal_brief.terms(path) if not t.decision]
    if items:
        legal_brief.decide_terms(tmp_path, path, items)
    rows = legal_export.export(tmp_path, SLUG, 1)
    assert rows[0].status is CheckStatus.FAILED and saved(tmp_path) == []
    # listed as a place to look at, or refused because the word is a listed form of the name
    assert any(r.check_id == "legal.similar-names" or "still holds" in r.message for r in rows)


# --- a brief written for the legal department never goes outside ----------------------------------------------

def flip(path):
    path.write_bytes(path.read_bytes().replace(b"audience: internal", b"audience: external"))


def test_an_internal_brief_flipped_by_hand_is_not_exported(tmp_path):
    path = brief(tmp_path, "Dla Orlen robimy sklep.", audience="internal")
    exportable(tmp_path)
    assert legal_export.export(tmp_path, SLUG, 1)[0].status is CheckStatus.PASSED
    flip(path)
    rows = legal_export.export(tmp_path, SLUG, 1, overwrite=True)
    assert rows[0].status is CheckStatus.FAILED
    assert any("new one" in r.message for r in rows), [r.message for r in rows]


@pytest.mark.parametrize("rebuild", [False, True])
def test_a_brief_for_a_law_firm_is_written_anew(tmp_path, rebuild):
    old = brief(tmp_path, "Dla Orlen robimy sklep.", audience="internal")
    new, results = legal_brief.create(tmp_path, SLUG, "external", NOW, rebuild=rebuild)
    assert new != old and results[0].status is not CheckStatus.FAILED, results
    assert "Orlen" not in new.read_text(encoding="utf-8")
    assert legal_brief.terms(new) == []


def test_the_confirmation_covers_header_and_footer(tmp_path):
    path = hidden(tmp_path, "Dla TVN robimy sklep, taki tvnowski dział.", ["TVN"])
    code = code_of(legal_export.export(tmp_path, SLUG, 1))
    path.write_bytes(path.read_bytes().replace(b'version: "0.1"', b'version: "0.7"'))
    rows = legal_export.export(tmp_path, SLUG, 1, confirm=code)
    assert rows[0].status is CheckStatus.FAILED and saved(tmp_path) == []


# --- the three findings of the last reviews --------------------------------------------------------------------

@pytest.mark.parametrize("name", ["x\u2011kom", "x\u2013kom", "x\u2014kom", "x\u2015kom", "x\u2212kom", "x\uff0dkom", "x\ufe63kom",
                                  "e*trade", "Zab\u00adka"])
def test_a_name_written_with_an_odd_character_is_found(tmp_path, name):
    path = brief(tmp_path, f"Sklep {name} działa.")
    exportable(tmp_path)
    legal_brief.decide_terms(tmp_path, path, [{"term": name, "decision": "replace", "replace_with": "podmiot"}])
    legal_brief.refresh_terms(tmp_path, path)
    items = [{"term": t.term, "decision": "keep"} for t in legal_brief.terms(path) if not t.decision]
    if items:
        legal_brief.decide_terms(tmp_path, path, items)
    assert legal_export.export(tmp_path, SLUG, 1)[0].status is CheckStatus.FAILED and saved(tmp_path) == []


@pytest.mark.parametrize("name", [" newsletter-1", "newsletter-1 "])
def test_spaces_do_not_let_an_internal_brief_be_recorded_as_sent_outside(tmp_path, name):
    brief(tmp_path, "Dla Orlen robimy sklep.", audience="internal")
    result = legal_case.apply(tmp_path, SLUG, "sent",
                              {"brief": name, "audience": "external", "recipient_role": "law firm"}, NOW)
    assert result.status is CheckStatus.FAILED and "audience" in result.message


def eu_get(celex, repealers):
    def get(url, accept, language):
        query = urllib.parse.unquote(url)
        if "resource_legal_repeals_resource_legal" in query:
            rows = [{"amender": {"value": act}, "day": {"value": day}} for act, day in repealers]
        elif "resource_legal_amends_resource_legal" in query:
            rows = []
        else:
            rows = [{"celex": {"value": celex}, "force": {"value": "1"}, "end": {"value": end}}
                    for end in ("2026-11-19", "9999-12-31")]
        return Page(url, "application/sparql-results+json", None, json.dumps({"results": {"bindings": rows}}).encode())
    return get


def test_an_act_another_act_repeals_is_noted(tmp_path):
    get = eu_get("32008L0048", [("32023L2225", "2023-11-19")])
    notes = dict(law_acts.state(law_acts.parse_ref("32008L0048"), "pl", TODAY, get=get).notes)
    assert "32023L2225" in notes["repealed"] and "2026-11-19" in notes["repealed"]


def test_an_old_end_date_without_a_repealing_act_is_not_noted(tmp_path):
    get = eu_get("32005L0029", [])
    assert law_acts.state(law_acts.parse_ref("32005L0029"), "pl", TODAY, get=get).notes == ()


def keep_pending(tmp_path, path):
    legal_brief.refresh_terms(tmp_path, path)
    items = [{"term": t.term, "decision": "keep"} for t in legal_brief.terms(path) if not t.decision]
    if items:
        legal_brief.decide_terms(tmp_path, path, items)


# --- a blocked export says which word and what to do; the limits are said when the file is written ------------

def test_a_blocked_export_names_the_word_the_place_and_the_way_out(tmp_path):
    path = hidden(tmp_path, "Dla TVN robimy sklep.", ["TVN"])
    write(path, "assumptions", "Stacja TVN nadaje, a superTVN też.")
    keep_pending(tmp_path, path)
    message = legal_export.export(tmp_path, SLUG, 1)[0].message
    assert "'TVN'" in message and "Stacja TVN nadaje" in message and "keep" in message and "podmiot" in message
    assert "whole file" in message


def test_a_word_around_a_hidden_name_can_be_kept(tmp_path):
    path = hidden(tmp_path, "Dla Uprze robimy sklep.", ["Uprze"])
    write(path, "assumptions", "Wymaga uprzedniej zgody.")
    keep_pending(tmp_path, path)
    message = legal_export.export(tmp_path, SLUG, 1)[0].message
    assert "inside 'uprzedniej'" in message and "record 'uprzedniej' as keep" in message


def test_the_limits_are_said_when_the_file_is_written(tmp_path):
    hidden(tmp_path, "Dla TVN robimy sklep.", ["TVN"])
    rows = legal_export.export(tmp_path, SLUG, 1)
    said = " ".join(r.message for r in rows if r.check_id == "legal.limits")
    assert "recheck" in said and "decision or an announcement" in said and rows[-1].check_id == "legal.names"
    # what the model writes itself may hold something nobody gave: said at the moment of the export, with the places
    assert "role or a source nobody gave" in said and "'Described as'" in said
    for place in ("Summary", "What we build", "Data and parties", "Assumptions", "Decision", "Attachments"):
        assert place in said
