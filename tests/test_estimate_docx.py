"""The Word file of a cost case (AC-18): saved, reopened and read back."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

import docx
import pytest

from zavisha_core.artifact import parse_text
from zavisha_core.estimate_cost_case import PLACEHOLDERS
from zavisha_core.estimate_docx import build_document
from zavisha_core.estimate_docx_words import TEMPLATE_INSTRUCTIONS
from zavisha_core.estimate_rates import RateSet
from zavisha_core.estimate_spec import Cost, Effort, Estimate, WorkItem
from zavisha_core.i18n import localize_template, template_paragraphs, with_translations

TEMPLATE = Path(__file__).resolve().parents[1] / "plugins" / "estimate" / "templates" / "estimate" / "cost-case.md"
NBSP = "\u00a0"
DRAFT = {"en": "DRAFT, not approved", "pl": "WERSJA ROBOCZA, niezatwierdzona"}
NO_DATA = {"en": "no data", "pl": "brak danych"}

BODY = """
# Cost case

Status: draft. Agents write drafts only; a human approves.

<!-- section: decision -->
## Decision

A **bold**, an *italic*, a `code_text` and a [link text](https://example.invalid/page).
<!-- a comment
over two lines -->

- first bullet
- second bullet

1. step one
2. step two

| Option | Cost |
|---|---|
| First | {{ money.first.total }} |
| All | {{money.all.one-off}} |

Change: {{money.change.total}}
"""


def _estimate(tmp_path: Path, hours: str = "10 / 20 / 30", number: int = 2) -> Estimate:
    path = tmp_path / f"estimate-r{number}.md"
    art = parse_text("---\nartifact: estimate\n---\n", path)
    return Estimate(
        path=path, art=art, context={"Currency": "PLN", "Amounts": "net"},
        items=[WorkItem("WI-001", "Form", "build", "first", ("REQ-001",), "REQ-001", 1)],
        effort=[Effort("ROLE-001", "WI-001", hours, "depends on the form", "", "proposed", "", 1)],
        costs=[Cost("COST-001", "Licence", "one-off", "first", "1000", "1000", "1000", "offer", 1)],
        coverage=[], not_estimated=[], feedback=[], changes=[], totals=[])


def _rates() -> RateSet:
    return RateSet("base", dt.date(2026, 1, 1), "PLN", "net", {"ROLE-001": Decimal("150")})


def _case(tmp_path: Path, body: str = BODY, meta: str = 'version: "0.2"\ndate: 2026-02-03\nstatus: draft\n'):
    return parse_text(f"---\nartifact: cost-case\nowner: ROLE-001\n{meta}---\n{body}", tmp_path / "cost-case-r2.md")


def _reopen(document, tmp_path: Path):
    path = tmp_path / "out.docx"
    document.save(str(path))
    return docx.Document(str(path))


def _texts(document) -> list[str]:
    return [p.text for p in document.paragraphs]


def _cells(document) -> list[list[str]]:
    return [[c.text for c in row.cells] for table in document.tables for row in table.rows]


def _money(*values: str) -> str:
    return " / ".join(v.replace(" ", NBSP) for v in values) + " PLN"


# AC-18
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac18_markdown_becomes_word_with_amounts(tmp_path, lang):
    previous = (_estimate(tmp_path, "5 / 10 / 15", 1), _rates())
    built = build_document(_case(tmp_path), _estimate(tmp_path), _rates(), lang, previous=previous, draft=False)
    document = _reopen(built, tmp_path)

    styles = {p.text: p.style.name for p in document.paragraphs}
    assert styles["Cost case"] == "Title"
    assert styles["Decision"] == "Heading 1"
    assert styles["first bullet"] == styles["second bullet"] == "List Bullet"
    assert styles["step one"] == styles["step two"] == "List Number"
    sentence = "A bold, an italic, a code_text and a link text."
    runs = {r.text: r for p in document.paragraphs if p.text == sentence for r in p.runs}
    assert runs["bold"].bold and runs["italic"].italic
    assert runs["code_text"].font.name == "Consolas"

    status = {"en": "Round 2, date 2026-02-03, version 0.2, status draft.",
              "pl": "Runda 2, data 2026-02-03, wersja 0.2, status szkic."}[lang]
    assert status in _texts(document)
    assert f"Change: {_money('750', '1 500', '2 250')}" in _texts(document)
    assert _cells(document) == [["Option", "Cost"], ["First", _money("2 500", "4 000", "5 500")],
                                ["All", _money("2 500", "4 000", "5 500")]]
    table = document.tables[0]
    assert table.style.name == "Table Grid"
    assert table.rows[0]._tr.xpath("./w:trPr/w:tblHeader")
    assert not table.rows[1]._tr.xpath("./w:trPr/w:tblHeader")

    everything = "\n".join(_texts(document))
    for gone in ("{{", "<!--", "section:", "comment", "artifact", "Agents write", "https", "**", "DRAFT", "ROBOCZA"):
        assert gone not in everything
    assert not any(p.text for s in document.sections for p in s.header.paragraphs)
    properties = document.core_properties
    assert properties.title == "Cost case"
    assert properties.author == "" and properties.last_modified_by == ""
    assert properties.comments == ""


# AC-18
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac18_draft_is_marked_on_the_first_line_and_in_the_header(tmp_path, lang):
    built = build_document(_case(tmp_path), _estimate(tmp_path), _rates(), lang, draft=True)
    document = _reopen(built, tmp_path)
    first = document.paragraphs[0]
    assert first.text == DRAFT[lang]
    assert first.runs[0].font.size.pt >= 20
    assert [s.header.paragraphs[0].text for s in document.sections] == [DRAFT[lang]]
    assert document.core_properties.title == "Cost case"
    assert f"Change: {NO_DATA[lang]}" in _texts(document)  # no previous round


# AC-18
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac18_every_placeholder_without_rates_is_no_data(tmp_path, lang):
    body = "# T\n\n" + "\n\n".join(f"{name}: {{{{ {name} }}}}" for name in sorted(PLACEHOLDERS)) + "\n"
    document = _reopen(build_document(_case(tmp_path, body), _estimate(tmp_path), None, lang), tmp_path)
    for name in PLACEHOLDERS:
        assert f"{name}: {NO_DATA[lang]}" in _texts(document)


# AC-18
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac18_template_of_the_plugin(tmp_path, lang):
    content = localize_template(TEMPLATE.read_text(encoding="utf-8"), lang)
    art = parse_text(content, tmp_path / "cost-case-r1.md")
    document = _reopen(build_document(art, _estimate(tmp_path, number=1), None, lang), tmp_path)
    everything = "\n".join(_texts(document))
    assert "<!--" not in everything and "estimate_digest" not in everything
    assert "Status: " not in everything
    assert {"en": "Round 1,", "pl": "Runda 1,"}[lang] in everything
    assert not any("Q-NNN" in cell for row in _cells(document) for cell in row)
    assert {"en": "none", "pl": "brak"}[lang] in _texts(document)


# AC-18
def test_ac18_unknown_facts_and_markup_are_written_as_text(tmp_path):
    body = "# T\n\n> quoted line\n\n```\nx = `<!-- kept -->`\n```\n\n<!-- never closed\n"
    document = _reopen(build_document(_case(tmp_path, body, ""), _estimate(tmp_path), None, "en"), tmp_path)
    texts = _texts(document)
    assert "Round 2, date no data, version no data, status no data." in texts
    assert "> quoted line" in texts
    assert "<!-- never closed" in texts
    assert "x = `<!-- kept -->`" in texts


# AC-18
@pytest.mark.parametrize("marker, style", [("-", "List Bullet"), ("1.", "List Number")])
def test_ac18_list_nested_deeper_than_word_styles_stays_on_the_third_level(tmp_path, marker, style):
    words = ["one", "two", "three", "four", "five"]
    body = "# T\n\n" + "".join(f"{'   ' * depth}{marker} {word}\n" for depth, word in enumerate(words))
    document = _reopen(build_document(_case(tmp_path, body), _estimate(tmp_path), None, "en"), tmp_path)
    styles = {p.text: p.style.name for p in document.paragraphs}
    assert [styles[word] for word in words] == [style, f"{style} 2", f"{style} 3", f"{style} 3", f"{style} 3"]


# AC-18
@pytest.mark.parametrize("wrong",["{{money.first.rate}}", "{{ other }}", "{{money.first.total", "{{a{b}}"])
def test_ac18_unknown_or_broken_placeholder_is_refused(tmp_path, wrong):
    with pytest.raises(ValueError):
        build_document(_case(tmp_path, f"# T\n\n{wrong}\n"), _estimate(tmp_path), _rates(), "en")


# AC-18
@pytest.mark.parametrize("leak", [
    "We pay 150 PLN.", "It costs PLN 150 each.", "That is 150/h.", "Stawka to 150 zł za godzinę.",
    "| Who | Price |\n|---|---|\n| ROLE-001 | 150 PLN |", "# 150 PLN per hour",
])
def test_ac18_a_rate_in_the_text_is_refused_without_the_value(tmp_path, leak):
    with pytest.raises(ValueError) as error:
        build_document(_case(tmp_path, f"# T\n\n{leak}\n"), _estimate(tmp_path), _rates(), "en")
    assert "150" not in str(error.value)


# AC-18
def test_ac18_the_same_number_as_hours_is_not_a_rate(tmp_path):
    body = "# T\n\nThe work takes 150 hours.\n"
    document = build_document(_case(tmp_path, body), _estimate(tmp_path), _rates(), "en")
    assert "The work takes 150 hours." in _texts(_reopen(document, tmp_path))


# AC-18
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac18_an_amount_of_the_program_may_equal_a_rate(tmp_path, lang):
    est = _estimate(tmp_path)
    est.costs[:] = [Cost("COST-001", "Licence", "yearly", "first", "150", "150", "150", "offer", 1)]
    body = "# Cost case\n\nPer year: {{money.first.yearly}}\n"
    document = build_document(_case(tmp_path, body), est, _rates(), lang)
    assert f"Per year: {_money('150', '150', '150')}" in _texts(document)
    with pytest.raises(ValueError) as error:  # written by hand it is still refused
        build_document(_case(tmp_path, body + "\nWe pay 150 PLN per hour.\n"), est, _rates(), lang)
    assert "150" not in str(error.value)


# AC-18
def test_ac18_table_header_is_bold_and_text_after_a_table_keeps_a_distance(tmp_path):
    document = build_document(_case(tmp_path, "# T\n\n| A | B |\n|---|---|\n| c | d |\n\nAfter.\n"),
                              _estimate(tmp_path), _rates(), "en")
    header, row = document.tables[0].rows
    assert header.cells[0].paragraphs[0].runs[0].bold and not row.cells[0].paragraphs[0].runs[0].bold
    after = next(p for p in document.paragraphs if p.text == "After.")
    assert after.paragraph_format.space_before.pt == 6


QUESTIONS = """# T

<!-- section: open-questions -->
## Open questions

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-001 | Is there no data yet? | TBD | open |
| Q-002 | Who pays? | ROLE-001 | closed |
| Q-003 | When? | TBD | answered |
| Q-NNN | <question> | TBD | open |
"""


def test_polish_shows_internal_words_and_the_question_table_in_polish(tmp_path):
    body = QUESTIONS + ("\nASSUMPTION: the price has no data. **no data** [no data](https://x.invalid/ASSUMPTION)\n\n"
                        "Kept: `no data ASSUMPTION`, ASSUMPTIONS, casino database, no dataset.\n\n"
                        "| A | Owner |\n|---|---|\n| no data | TBD |\n")
    document = _reopen(build_document(_case(tmp_path, body), _estimate(tmp_path), None, "pl"), tmp_path)
    assert _cells(document) == [
        ["ID", "Pytanie", "Właściciel", "Status"],
        ["Q-001", "Is there brak danych yet?", "nie ustalono", "otwarte"],
        ["Q-002", "Who pays?", "ROLE-001", "zamknięte"],
        ["Q-003", "When?", "nie ustalono", "z odpowiedzią"],
        ["A", "Owner"], ["brak danych", "TBD"]]
    assert "ZAŁOŻENIE: the price has brak danych. brak danych brak danych" in _texts(document)
    assert "Kept: no data ASSUMPTION, ASSUMPTIONS, casino database, no dataset." in _texts(document)


def test_english_question_table_only_names_an_owner_that_is_not_set(tmp_path):
    document = build_document(_case(tmp_path, QUESTIONS), _estimate(tmp_path), None, "en")
    assert _cells(document) == [["ID", "Question", "Owner", "Status"],
                                ["Q-001", "Is there no data yet?", "not set", "open"],
                                ["Q-002", "Who pays?", "ROLE-001", "closed"],
                                ["Q-003", "When?", "not set", "answered"]]


def test_a_written_question_with_a_template_id_is_kept(tmp_path):
    body = QUESTIONS.replace("<question>", "Real question?")
    document = build_document(_case(tmp_path, body), _estimate(tmp_path), None, "en")
    assert _cells(document)[-1][:2] == ["Q-NNN", "Real question?"]


def test_the_instructions_are_those_of_the_template():
    assert list(TEMPLATE_INSTRUCTIONS) == template_paragraphs(TEMPLATE.read_text(encoding="utf-8"))


@pytest.mark.parametrize("lang", ["en", "pl"])
def test_unchanged_instructions_are_left_out_and_changed_ones_kept(tmp_path, lang):
    content = localize_template(TEMPLATE.read_text(encoding="utf-8"), lang)
    content = content.replace("<!-- section: included -->", "Our own words.\n\n<!-- section: included -->")
    art = parse_text(content, tmp_path / "cost-case-r1.md")
    texts = _texts(build_document(art, _estimate(tmp_path, number=1), None, lang))
    for sentence in with_translations(TEMPLATE_INSTRUCTIONS):
        assert sentence.replace("`", "") not in texts
    assert "Our own words." in texts
    changed = build_document(_case(tmp_path, "# T\n\nWhat the cost includes and what it leaves out. More.\n"),
                             _estimate(tmp_path), None, lang)
    assert "What the cost includes and what it leaves out. More." in _texts(changed)


@pytest.mark.parametrize("lang, word", [("en", "without"), ("pl", "bez")])
def test_missing_costs_are_named_and_a_name_cannot_break_a_table(tmp_path, lang, word):
    est = _estimate(tmp_path)
    name = "Host | **x** [a](b) _c_ `d`"
    est.costs.append(Cost("COST-002", name, "one-off", "first", "no data", "no data", "no data", "offer", 1))
    old = _estimate(tmp_path, "5 / 10 / 15", 1)
    body = "# T\n\n| A | B |\n|---|---|\n| {{money.first.total}} | {{money.change.total}} |\n"
    document = _reopen(build_document(_case(tmp_path, body), est, _rates(), lang, previous=(old, _rates())), tmp_path)
    total, change = _cells(document)[1]
    at_least = {"en": "at least", "pl": "co najmniej"}[lang]
    named = f"{word}: COST-002 ({name})"
    assert total == f"{at_least} {_money('2 500', '4 000', '5 500')}, {named}"
    assert change == f"{_money('750', '1 500', '2 250')}, {named}"


def test_a_rate_in_a_cost_name_is_refused(tmp_path):
    est = _estimate(tmp_path)
    est.costs.append(Cost("COST-002", "Help at 150 PLN/h", "one-off", "first", "?", "?", "?", "offer", 1))
    with pytest.raises(ValueError) as error:
        build_document(_case(tmp_path, "# T\n\n{{money.first.total}}\n"), est, _rates(), "en")
    assert "150" not in str(error.value)


def test_a_rate_in_a_left_out_row_is_still_refused(tmp_path):
    body = QUESTIONS.replace("<question> | TBD", "<question> | 150 PLN/h")
    with pytest.raises(ValueError):
        build_document(_case(tmp_path, body), _estimate(tmp_path), _rates(), "en")
