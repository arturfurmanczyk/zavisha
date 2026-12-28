"""The topics a request asks about and an offer answers."""
from __future__ import annotations

import re

import pytest

from zavisha_core.commercial_terms import TOPICS, topics

ASKED = ["payment", "dates", "warranty", "maintenance", "acceptance", "code-rights", "subcontractors",
         "personal-data", "ai", "change-rate"]


# S-7: the default is what a request asks
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_a_request_asks_about_ten_topics(lang):
    assert [t.key for t in topics(lang)] == ASKED


# OFF-AC-17 (S-7)
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_an_offer_answers_two_more(lang):
    assert [t.key for t in topics(lang, request=False)] == [*ASKED, "confidentiality", "liability"]
    assert [t.key for t in TOPICS if not t.in_request] == ["confidentiality", "liability"]


def test_names_and_questions_are_filled_in_both_languages_and_state_no_number():
    for topic in TOPICS:
        texts = (topic.name_en, topic.name_pl, topic.question_en, topic.question_pl)
        assert all(text.strip() == text and text for text in texts), topic.key
        assert topic.question_en.endswith("?") and topic.question_pl.endswith("?"), topic.key
        assert topic.question_en != topic.question_pl and not re.search(r"\d", "".join(texts)), topic.key
        assert re.fullmatch(r"[a-z]+(-[a-z]+)*", topic.key)


def test_the_language_chooses_the_texts_and_another_one_reads_english():
    first = TOPICS[0]
    assert topics("pl")[0] == (first.key, first.name_pl, first.question_pl)
    assert topics("en")[0] == topics("de")[0] == (first.key, first.name_en, first.question_en)
    assert topics("pl")[0].question == first.question_pl
