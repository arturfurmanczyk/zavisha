"""The Word file of a request: what goes out, section by section. All names and numbers are made up."""
import pytest

from test_rfp_checks import build, replace, rows
from zavisha_core.outgoing_check import file_texts
from zavisha_core.rfp_docx import build_request_document
from zavisha_core.rfp_spec import load_request


def request_of(path):
    return load_request(path)


def filled(tmp_path, **kwargs):
    root, path = build(tmp_path, **kwargs)
    rows(path, "our-side", ["| testing | our side | because SECRETREASON |", "| training | not needed | nobody |",
                            "| build | PART-001 | |"])
    rows(path, "work-mapping", ["| PART-001 | WI-001 | COST-001 |"])
    rows(path, "confidential", ["| HiddenFirm | name | replace | the shop |"])
    rows(path, "criteria", ["| CRIT-001 | price of the offer | 37 | yes |", "| CRIT-002 | hidden criterion | 63 | no |"])
    rows(path, "open-questions", ["| Q-001 | secretquestion | TBD | open |"])
    return root, path


def all_text(tmp_path, document):
    target = tmp_path / "out.docx"
    document.save(target)
    return "\n".join(text for _place, text in file_texts(target))


# RFP-AC-4
def test_every_section_that_goes_out_is_there(tmp_path):
    root, path = filled(tmp_path)
    text = all_text(tmp_path, build_request_document(request_of(path), "en", draft=False))
    for wanted in ("Request for proposal", "the shop takes orders by phone", "taking orders", "payments", "PART-001",
                   "Ordering", "REQ-001", "A buyer places an order", "NFR-001", "what warranty do you give?",
                   "12 months", "price of the offer", "testing", "training", "Testing", "Send the answer",
                   "The offer must hold for"):
        assert wanted.lower() in text.lower(), wanted


# RFP-AC-4, RFP-AC-7
def test_nothing_of_the_other_sections_is_there(tmp_path):
    root, path = filled(tmp_path)
    text = all_text(tmp_path, build_request_document(request_of(path), "en", draft=False))
    for unwanted in ("SECRETREASON", "nobody", "WI-001", "COST-001", "HiddenFirm", "hidden criterion",
                     "secretquestion", "CRIT-", "37", "63", "What is in and out of the order", "DRAFT"):
        assert unwanted not in text, unwanted


def test_a_draft_is_marked(tmp_path):
    root, path = filled(tmp_path)
    text = all_text(tmp_path, build_request_document(request_of(path), "en", draft=True))
    assert "DRAFT, not approved" in text


def test_changes_go_out_from_round_two(tmp_path):
    root, path = filled(tmp_path)
    second = path.with_name("rfp-r2.md")
    second.write_bytes(path.read_bytes())
    with second.open("a", encoding="utf-8", newline="") as handle:
        handle.write("\n<!-- section: changes -->\n## Changes\n\n| Change | Item |\n|--------|------|\n"
                     "| added | PART-001 |\n")
    text = all_text(tmp_path, build_request_document(request_of(second), "en", draft=False))
    assert "added" in text and "Changes since the previous round" in text


def test_the_content_language_is_used(tmp_path):
    root, path = filled(tmp_path)
    text = all_text(tmp_path, build_request_document(request_of(path), "pl", draft=False))
    assert "Zapytanie ofertowe" in text and "Jak odpowiedzieć" in text


def test_the_properties_are_empty(tmp_path):
    root, path = filled(tmp_path)
    document = build_request_document(request_of(path), "en", draft=False)
    core = document.core_properties
    assert not (core.author or core.last_modified_by or core.title or core.comments)
