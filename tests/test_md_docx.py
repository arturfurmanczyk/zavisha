"""Markdown to Word: written with `add_markdown`, saved and read back with python-docx."""
from __future__ import annotations

import pytest

from zavisha_core.md_docx import add_markdown

docx = pytest.importorskip("docx")


def _render(tmp_path, markdown: str):
    document = docx.Document()
    add_markdown(document, markdown)
    path = tmp_path / "out.docx"
    document.save(str(path))
    return docx.Document(str(path))


def _paragraphs(document) -> list[tuple[str, str]]:
    return [(p.style.name, p.text) for p in document.paragraphs]


def _runs(paragraph) -> list[tuple[str, bool, bool]]:
    return [(r.text, bool(r.bold), bool(r.italic)) for r in paragraph.runs]


def test_headings_and_wrapped_paragraphs(tmp_path):
    document = _render(tmp_path, "# Tytuł\n\n### Część ###\nPierwsza linia\ndruga linia.\n\nTrzecia.  \nCzwarta.\n")
    assert _paragraphs(document) == [
        ("Heading 1", "Tytuł"), ("Heading 3", "Część"),
        ("Normal", "Pierwsza linia druga linia."), ("Normal", "Trzecia.\nCzwarta."),
    ]


def test_bold_and_italic(tmp_path):
    document = _render(tmp_path, "a **b** *c* ***d*** __e__ _f_ **g *h* i**")
    assert _runs(document.paragraphs[0]) == [
        ("a ", False, False), ("b", True, False), (" ", False, False), ("c", False, True),
        (" ", False, False), ("d", True, True), (" ", False, False), ("e", True, False),
        (" ", False, False), ("f", False, True), (" ", False, False), ("g ", True, False),
        ("h", True, True), (" i", True, False),
    ]


@pytest.mark.parametrize("text", ["snake_case_name", "2 * 3 * 4", "**not closed", "a_ b"])
def test_unpaired_markers_stay_as_text(tmp_path, text):
    paragraph = _render(tmp_path, text).paragraphs[0]
    assert _runs(paragraph) == [(text, False, False)]


def test_code_links_and_escapes(tmp_path):
    document = _render(tmp_path, r"`a_*b*` [opis](https://example.org/x) \*c\* <https://example.org> A&amp;B")
    assert document.paragraphs[0].text == "a_*b* opis (https://example.org/x) *c* https://example.org A&B"


def test_frontmatter_and_comments_are_left_out(tmp_path):
    markdown = ("\ufeff---\nstatus: draft\n---\n<!-- section: questions -->\n# T\n\n"
                "przed <!-- ukryte --> po\n\n<!--\nukryte\n\n# też ukryte\n-->\nkoniec `<!-- kod -->`\n")
    document = _render(tmp_path, markdown)
    assert _paragraphs(document) == [
        ("Heading 1", "T"), ("Normal", "przed  po"), ("Normal", "koniec <!-- kod -->"),
    ]


def test_unclosed_comment_hides_the_rest(tmp_path):
    document = _render(tmp_path, "widać\n\n<!-- notatka\n\nukryte\n")
    assert _paragraphs(document) == [("Normal", "widać")]


def test_lists_with_levels_and_continuation(tmp_path):
    document = _render(tmp_path, "- jeden\n  dalej\n  - dwa\n    1. trzy\n- cztery\n")
    assert _paragraphs(document) == [
        ("List Bullet", "jeden dalej"), ("List Bullet 2", "dwa"),
        ("List Number 3", "trzy"), ("List Bullet", "cztery"),
    ]


@pytest.mark.parametrize(("marker", "style"), [("-", "List Bullet 3"), ("1.", "List Number 3")])
def test_lists_deeper_than_three_levels_stay_on_the_third(tmp_path, marker, style):
    markdown = "".join(f"{'   ' * depth}{marker} {depth + 1}\n" for depth in range(5))
    document = _render(tmp_path, markdown)
    assert _paragraphs(document)[2:] == [(style, "3"), (style, "4"), (style, "5")]


def _number(document, paragraph) -> tuple[int, int]:
    """(numbering instance, first number of that instance)."""
    num_id = paragraph._p.pPr.numPr.numId.val
    num = document.part.numbering_part.element.num_having_numId(num_id)
    return num_id, num.lvlOverride_lst[0].startOverride.val


def test_each_numbered_list_keeps_its_own_start(tmp_path):
    document = _render(tmp_path, "1. a\n\n2. b\n\ntekst\n\n1. c\n\ntekst\n\n5. d\n")
    a, b, _, c, _, d = document.paragraphs
    assert _number(document, a) == _number(document, b)
    assert _number(document, a)[0] != _number(document, c)[0]
    assert [_number(document, p)[1] for p in (a, c, d)] == [1, 1, 5]


def test_table(tmp_path):
    markdown = "Przed\n| Id | Pytanie |\n|----|:-------:|\n| LQ-1 | **Czy** a \\| b<br>c? |\n| LQ-2 |\n\nPo\n"
    document = _render(tmp_path, markdown)
    table = document.tables[0]
    assert [[c.text for c in row.cells] for row in table.rows] == [
        ["Id", "Pytanie"], ["LQ-1", "Czy a | b\nc?"], ["LQ-2", ""],
    ]
    assert table.rows[0].cells[0].paragraphs[0].runs[0].bold
    assert table.rows[1].cells[1].paragraphs[0].runs[0].bold
    assert [p.text for p in document.paragraphs] == ["Przed", "Po"]


def test_quote_code_and_rule(tmp_path):
    document = _render(tmp_path, "> cytat\n> dalej\n\n---\n\n```\n<!-- zostaje -->\n**tak**\n```\n")
    assert _paragraphs(document) == [("Quote", "cytat dalej"), ("Normal", "<!-- zostaje -->\n**tak**")]


def test_appends_after_existing_content(tmp_path):
    document = docx.Document()
    document.add_paragraph("jest")
    add_markdown(document, "nowe")
    add_markdown(document, "")
    assert [p.text for p in document.paragraphs] == ["jest", "nowe"]
