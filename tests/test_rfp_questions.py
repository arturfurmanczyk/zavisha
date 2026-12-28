"""Questions for one firm. All firms, names and prices are made up."""
import subprocess
from pathlib import Path

import docx
import pytest

from test_rfp_compare import TODAY, offers
from test_rfp_spec import fill, write
from test_rfp_totals import price, request
from zavisha_core import rfp_offers as store
from zavisha_core import rfp_questions as q
from zavisha_core.outgoing_check import file_texts
from zavisha_core.results import CheckStatus
from zavisha_core.rfp_offers import Extra, Value, Version
from zavisha_core.rfp_spec import load_request

FULL = {"REQ-001": Value("yes"), "NFR-001": Value("yes")}
TERMS = {"TQ-001": Value("yes", words="given"), "TQ-002": Value("yes", words="given")}


def version(parts=None, **kwargs) -> Version:
    kwargs.setdefault("answers", FULL)
    kwargs.setdefault("terms", TERMS)
    kwargs.setdefault("price_kind", "fixed")
    return Version(1, TODAY, kwargs.pop("round", 1),
                   parts=parts or {"PART-001": price(555), "PART-002": Value("missing")}, **kwargs)


def make(req, one, offer_id="OFF-A"):
    return q.make_questions(req, offers(one), offer_id, "en")


# RFP-AC-16
def test_one_question_per_gap_after_the_form():
    req = request()
    req.parts = req.parts[:2]
    req.requirements = req.requirements[:1]
    req.terms = []
    found = make(req, version({"PART-001": price(0)}, answers={"REQ-001": Value("partly")},
                              extras=(Extra("Fonts", "", "first", price(5)),), price_kind="missing",
                              unread=("picture 1",)))
    assert [x.about for x in found] == ["FORM", "PART-001:zero", "PART-002:missing", "REQ-001:partly-no-remark",
                                        "EXTRA-1:extra-no-release-or-kind", "picture 1:unread",
                                        "price-kind:no-price-kind"]
    assert found[0].text == "Please fill in the whole form again with your answers and send it back."
    assert "PART-001" in found[1].text and "zero" in found[1].text
    assert "Fonts" in found[4].text and "EXTRA" not in found[4].text
    assert all(x.offer == "OFF-A" and x.version == 1 and not x.own and not x.removed for x in found)


@pytest.mark.parametrize("target, why", [("price-kind", "differs"), ("price-kind", "unclear"),
                                         ("valid-until", "differs"), ("valid-until", "unclear")])
def test_version_readings_that_differ_or_are_unclear(target, why):
    value = Value("unclear", words="form: yes, fixed | document: yes, estimate", origin="document",
                  status="proposed", differs=why == "differs", quote="about 555 for now")
    field = "price_kind_read" if target == "price-kind" else "valid_until_read"
    found = make(request(), version({"PART-001": price(1)}, price_kind="missing" if target == "price-kind" else "fixed",
                                    **{field: value}))
    one = next(x for x in found if x.about == f"{target}:{why}")
    label = "Kind of price" if target == "price-kind" else "Valid until"
    assert one.text.startswith(label) and "about 555 for now" in one.text
    assert "form:" not in one.text


def test_an_older_round_gets_only_the_form_and_the_round():
    req = request(round_number=2)
    assert [x.about for x in make(req, version(round=1))] == ["FORM", "OLDER"]


def test_stored_edits_and_removals_show():
    req = request()
    base = make(req, version())
    stored = (store.Question("OFF-A", 1, base[1].about, "My own words?", True, False),
              store.Question("OFF-A", 1, base[0].about, "", False, True),
              store.Question("OFF-A", 1, "OWN-1", "When can you start?", True, False),
              store.Question("OFF-A", 2, "PART-001:zero", "Old version", True, False))
    found = q.make_questions(req, offers(version(), questions=stored), "OFF-A", "en")
    assert [x.about for x in found if not x.removed][:1] == [base[1].about]
    assert found[1].text == "My own words?" and found[0].removed
    assert found[-1].about == "OWN-1"
    assert "Old version" not in [x.text for x in found]


def test_an_offer_without_a_version_has_no_questions():
    from zavisha_core.rfp_offers import Offer, Offers
    assert q.make_questions(request(), Offers((Offer("OFF-A", "Example Alfa"),)), "OFF-A", "en") == []
    assert q.make_questions(request(), Offers(), "OFF-A", "en") == []


# --- the file ---------------------------------------------------------------------------------------------------

@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_bytes(b".zavisha/estimate/\nexports/\n")
    write(tmp_path, fill().replace("status: draft", "status: approved"))
    one = version({"PART-001": price(555), "PART-002": Value("unclear", words="to be agreed, maybe 888")})
    two = version({"PART-001": price(555), "PART-002": price(777)})
    saved = store.save_offers(tmp_path, "portal", offers(one, two))
    assert saved.status is CheckStatus.PASSED, saved.message
    return tmp_path


def out(root, letter="A", name="questions-1.docx") -> Path:
    return root / "exports" / "estimates" / "rfp" / "portal" / "to-send" / letter / name


def passed(results) -> bool:
    return bool(results) and all(r.status is CheckStatus.PASSED for r in results)


def export(root, confirm=None, **kwargs):
    """Export; where the check only asks, answer with its code."""
    results = q.export_questions(root, "portal", "OFF-A", confirm=confirm, **kwargs)
    asked = [r for r in results if "code " in r.message]
    if asked and confirm is None:
        return export(root, confirm=asked[0].message.rsplit("code ", 1)[1], **kwargs)
    return results


def words_of(path) -> str:
    return "\n".join(text for _place, text in file_texts(path))


# RFP-AC-16
def test_export_holds_this_firm_only_and_records_the_questions(project):
    results = export(project)
    assert passed(results), results
    found = words_of(out(project))
    assert "Questions about your offer" in found and "PART-002" in found
    assert "OFF-" not in found and "Example Beta" not in found and "777" not in found
    assert "portal" not in out(project).name
    properties = docx.Document(out(project)).core_properties
    assert properties.author == "" and properties.title == ""
    kept = store.load_offers(project, "portal")
    assert {x.about for x in kept.questions if x.offer == "OFF-A"} == {"FORM", "PART-002:unclear"}
    again = q.export_questions(project, "portal", "OFF-A")
    assert not passed(again)


def test_two_firms_with_one_equal_price_pass(project):
    assert q.add_question(project, "portal", "OFF-A", "Does 555 PLN include testing?").status is CheckStatus.PASSED
    results = export(project)
    assert passed(results), results


# RFP-AC-16
@pytest.mark.parametrize("text", ["We expect about 777 PLN. Can you meet it?", "Example Beta offers less. Why?",
                                  "Is OFF-B cheaper?"])
def test_a_question_with_another_firm_is_refused_and_nothing_is_written(project, text):
    assert q.add_question(project, "portal", "OFF-A", text).status is CheckStatus.PASSED
    results = export(project, overwrite=True)
    assert any(r.status is CheckStatus.FAILED for r in results), results
    assert not out(project).exists()
    joined = " ".join(r.message for r in results)
    assert "another firm" in joined and "777" not in joined and "Beta" not in joined


def test_the_program_passes_a_hint_without_name_or_price(project):
    q.add_question(project, "portal", "OFF-A", "Another firm offers less. Can you lower your price?")
    assert passed(export(project))


def test_an_own_amount_is_refused(project):
    (project / ".zavisha" / "estimate").mkdir(parents=True, exist_ok=True)
    (project / ".zavisha" / "estimate" / "rates.yml").write_bytes(
        b'sets:\n  base: {date: 2026-12-01, currency: PLN, amounts: net, rates: {ROLE-001: "987.65"}}\n')
    q.add_question(project, "portal", "OFF-A", "Our rate is 987.65 PLN. Can you match it?")
    results = export(project)
    assert any(r.status is CheckStatus.FAILED for r in results) and not out(project).exists()


def test_a_broken_offers_file_stops(project):
    path = project / ".zavisha" / "estimate" / "rfp" / "portal" / "offers.yml"
    path.write_bytes(b"offers: [")
    assert not passed(q.export_questions(project, "portal", "OFF-A"))


def test_another_request_with_a_broken_file_stops_too(project):
    other = project / ".zavisha" / "estimate" / "rfp" / "shop" / "offers.yml"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"offers: [")
    assert not passed(q.export_questions(project, "portal", "OFF-A"))
    assert not out(project).exists()


def test_draft_while_a_value_is_proposed(project):
    one = version({"PART-001": price(555, origin="document", status="proposed", place="p 1", quote="555 PLN"),
                   "PART-002": Value("missing")})
    store.save_offers(project, "portal", offers(one))
    results = export(project)
    assert passed(results), results
    assert out(project, name="DRAFT-questions-1.docx").exists()
    assert "DRAFT" in words_of(out(project, name="DRAFT-questions-1.docx"))


def test_edit_add_and_remove(project):
    assert q.add_question(project, "portal", "OFF-A", "  ").status is not CheckStatus.PASSED
    first = q.add_question(project, "portal", "OFF-A", "One?")
    second = q.add_question(project, "portal", "OFF-A", "Two?")
    assert "OWN-1" in first.message and "OWN-2" in second.message
    assert q.edit_question(project, "portal", "OFF-A", "OWN-1", text="First?").status is CheckStatus.PASSED
    assert q.edit_question(project, "portal", "OFF-A", "FORM", remove=True).status is CheckStatus.PASSED
    assert q.edit_question(project, "portal", "OFF-A", "PART-009:missing", text="x").status is not CheckStatus.PASSED
    assert q.edit_question(project, "portal", "OFF-Z", "FORM", text="x").status is not CheckStatus.PASSED
    req = load_request(project / "knowledge" / "rfps" / "portal" / "rfp-r1.md")
    found = q.make_questions(req, store.load_offers(project, "portal"), "OFF-A", "en")
    shown = [x.text for x in found if not x.removed]
    assert "First?" in shown and "Two?" in shown and not any(x.startswith("Please fill") for x in shown)


def test_polish_file(project):
    (project / ".zavisha").mkdir(exist_ok=True)
    (project / ".zavisha" / "config.yml").write_text("work_model: ai-native\nlanguage: pl\n", encoding="utf-8")
    results = export(project)
    assert passed(results), results
    assert out(project).exists()


def test_replace_needs_overwrite(project):
    assert passed(export(project))
    assert passed(export(project, overwrite=True))
