"""The Word file of a cost case, with the computed amounts filled in.

The document holds amounts, never a rate. No rate or amount goes into an exception message.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .artifact import Artifact
from .estimate_cost_case import PLACEHOLDERS, estimate_root
from .estimate_docx_words import (CODE_FONT, TEMPLATE_INSTRUCTIONS, in_content_language, translate_words,
                                  with_open_questions)
from .estimate_leaks import _CENT, _ONE, _money, _patterns, _prepare, _prices, _rounded
from .estimate_money import amount_text, cost_names, options, round_change, shown_missing
from .estimate_paths import round_of
from .estimate_people import code_names, split_code
from .estimate_rates import RateSet
from .estimate_spec import Estimate
from .i18n import text, with_translations
from .knowledge_checks import _SEPARATOR_CELL_RE, _split_row
from .markdown_scan import FenceTracker

if TYPE_CHECKING:
    import docx.document

_PLACEHOLDER_RE = re.compile(r"\{\{([^{}\n]*)\}\}")
_COMMENT_OR_CODE_RE = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)|<!--")
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
_ITEM_RE = re.compile(r"^(\s*)(?:([-*+])|([0-9]{1,9})[.)])\s+(.*)$")
_STATUS_RE = re.compile(r"^Status:")
_ILLEGAL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_INLINE_RE = re.compile(
    r"(?<!`)(?P<ticks>`+)(?!`)(?P<code>.+?)(?<!`)(?P=ticks)(?!`)"
    r"|\\(?P<escape>[\\`*_{}\[\]()#+\-.!|<>~])"
    r"|!?\[(?P<link>(?:[^\[\]]|\[[^\[\]]*\])*)\]\((?:[^()\s]|\([^()\s]*\))*(?:\s+\"[^\"]*\")?\)"
    r"|\*\*\*(?=\S)(?P<both>.+?)(?<=\S)\*\*\*"
    r"|\*\*(?=\S)(?P<bold>.+?)(?<=\S)\*\*"
    r"|(?<!\w)__(?=\S)(?P<bold2>.+?)(?<=\S)__(?!\w)"
    r"|(?<!\*)\*(?=[^\s*])(?P<italic>.+?)(?<=[^\s*])\*(?!\*)"
    r"|(?<!\w)_(?=[^\s_])(?P<italic2>.+?)(?<=[^\s_])_(?!\w)")
_MAX_LIST_LEVEL = 3  # the built-in template has three levels of each list style
_MAX_TITLE = 255  # the limit of a core property
_MARKDOWN_RE = re.compile(r"[\\`*_{}\[\]()#+\-.!|<>~]")


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


# --- the source text ----------------------------------------------------------------------------------

def _without_comments(body: str) -> list[str]:
    """The lines without HTML comments. Code keeps them, and a comment that never closes stays as text."""
    fence = FenceTracker()
    lines = body.splitlines()
    found: list[str] = []
    inside = False
    for number, line in enumerate(lines):
        if not inside and fence.skip(line):
            found.append(line)
            continue
        kept, at = "", 0
        while at < len(line):
            if inside:
                end = line.find("-->", at)
                if end < 0:
                    break
                inside, at = False, end + 3
                continue
            match = _COMMENT_OR_CODE_RE.search(line, at)
            if match is None:
                kept += line[at:]
                break
            closed = "-->" in line[match.end():] or any("-->" in later for later in lines[number + 1:])
            if match.group() == "<!--" and closed:
                kept += line[at:match.start()]
                inside = True
            else:
                kept += line[at:match.end()]
            at = match.end()
        found.append(kept.rstrip() if kept.strip() else "")
    return found


def _amounts(est: Estimate, rates: RateSet | None, previous: tuple[Estimate, RateSet | None] | None,
             lang: str) -> tuple[dict[str, str], dict[str, str]]:
    """Placeholder name -> the text that replaces it, and the same with `x` for the amounts.

    The second keeps the cost names, which a person wrote, so that they are searched for rates too."""
    found = dict.fromkeys(PLACEHOLDERS, text("estimate.no_data", lang))
    by_hand = dict.fromkeys(PLACEHOLDERS, "x")
    if rates is None:
        return found, by_hand
    currency = _bare(est.currency)
    words = (text("estimate.xlsx.at_least", lang), text("estimate.xlsx.without", lang))
    by_scope = options(est, rates)
    by_scope.setdefault("all", by_scope["first"])  # nothing is left for later
    values = {f"money.{scope}.{kind}": amount for scope, kinds in by_scope.items() for kind, amount in kinds.items()}
    estimates = [est]
    if previous is not None:
        old, old_rates = previous
        estimates.append(old)
        values |= {f"money.change.{part}": amount
                   for part, amount in round_change(old, old_rates, est, rates).items()}
    # A name goes into Markdown: without the escapes a `|` in it would add a cell to a table.
    found_names = cost_names(*estimates)
    if est.scenario_rows or any(split_code(_bare(row.role))[1] for row in est.effort):
        codes = {_bare(row.role) for row in est.effort}
        found_names = {**code_names(codes, estimate_root(est), lang, scenarios=True), **found_names}
    names = {key: _MARKDOWN_RE.sub(r"\\\g<0>", name) for key, name in found_names.items()}
    for name, amount in values.items():
        difference = name.startswith("money.change.")
        found[name] = amount_text(amount, currency, lang, *words, names=names, difference=difference)
        if amount.missing:
            by_hand[name] = f"x, {words[1]}: {shown_missing(amount.missing, names)}"
    return found, by_hand


def _filled(line: str, amounts: dict[str, str]) -> str:
    def replace(match: re.Match) -> str:
        name = match.group(1).strip()
        if name not in amounts:
            raise ValueError("the cost case has an unknown placeholder")
        return amounts[name]

    return _PLACEHOLDER_RE.sub(replace, line)


def _status_line(cost_case: Artifact, est: Estimate, lang: str) -> str:
    unknown = text("estimate.no_data", lang)

    def known(value: object) -> str:
        return str(value).strip() if value is not None and str(value).strip() else unknown

    status = known(cost_case.meta.get("status"))
    if status in ("draft", "approved"):
        status = text(f"estimate.docx.status_{status}", lang)
    return text("estimate.docx.status_line", lang).format(
        round=round_of(cost_case.path) or est.round or unknown, date=known(cost_case.meta.get("date")),
        version=known(cost_case.meta.get("version")), status=status)


def _with_status(lines: list[str], status: str) -> list[str]:
    """The status line of the template replaced; without one, the new line follows the title."""
    fence = FenceTracker()
    after_title = 0
    for number, line in enumerate(lines):
        if fence.skip(line):
            continue
        heading = _HEADING_RE.match(line)
        if heading and len(heading.group(1)) > 1:
            break
        if heading:
            after_title = number + 1
        elif _STATUS_RE.match(line):
            return [*lines[:number], "", status, "", *lines[number + 1:]]
    return [*lines[:after_title], "", status, "", *lines[after_title:]]


# --- writing the document -----------------------------------------------------------------------------

def _clean(value: str) -> str:
    return _ILLEGAL_RE.sub("", value)


def _inline(paragraph, source: str, bold: bool = False, italic: bool = False) -> None:
    """Add `source` to the paragraph as runs: bold, italic, code and the text of links."""

    def run(value: str, code: bool = False) -> None:
        value = _clean(value)
        if not value:
            return
        added = paragraph.add_run(value)
        added.bold = bold or None
        added.italic = italic or None
        if code:
            added.font.name = CODE_FONT

    at = 0
    for match in _INLINE_RE.finditer(source):
        run(source[at:match.start()])
        at = match.end()
        group = match.lastgroup
        value = match.group(group)
        if group == "code":
            run(value[1:-1] if value[:1] == value[-1:] == " " and value.strip() else value, code=True)
        elif group == "escape":
            run(value)
        else:
            _inline(paragraph, value, bold or group in ("both", "bold", "bold2"),
                    italic or group in ("both", "italic", "italic2"))
    run(source[at:])


def _code_block(document, lines: list[str]) -> None:
    run = document.add_paragraph().add_run(_clean("\n".join(lines)))
    run.font.name = CODE_FONT


def _table(document, rows: list[list[str]]) -> None:
    from docx.oxml import OxmlElement

    width = max(len(row) for row in rows)
    table = document.add_table(rows=len(rows), cols=width)
    table.style = "Table Grid"
    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))  # repeated on every page
    for number, (row, cells) in enumerate(zip(table.rows, rows)):
        for cell, value in zip(row.cells, cells):
            _inline(cell.paragraphs[0], value, bold=number == 0)


def _new_numbering(document, style: str, start: int) -> int:
    """A numbering of its own, so that every numbered list starts at its own first number."""
    numbering = document.part.numbering_part.element
    base = document.styles[style].element.pPr.numPr.numId.val
    num = numbering.add_num(numbering.num_having_numId(base).abstractNumId.val)
    num.add_lvlOverride(ilvl=0).add_startOverride(start)
    return num.numId


def _list_item(document, indents: list[int], numbers: dict[int, int], match: re.Match, content: str) -> None:
    indent = len(match.group(1).expandtabs(4))
    while indents and indent < indents[-1]:
        indents.pop()
    if not indents or indent > indents[-1]:
        indents.append(indent)
    level = min(len(indents), _MAX_LIST_LEVEL)
    for deeper in [key for key in numbers if key > level]:
        del numbers[deeper]
    number = match.group(3)
    style = ("List Number" if number else "List Bullet") + (f" {level}" if level > 1 else "")
    paragraph = document.add_paragraph(style=style)
    if number:
        if level not in numbers:
            numbers[level] = _new_numbering(document, style, int(number))
        num_pr = paragraph._p.get_or_add_pPr().get_or_add_numPr()
        num_pr.get_or_add_ilvl().val = 0
        num_pr.get_or_add_numId().val = numbers[level]
    else:
        numbers.pop(level, None)
    _inline(paragraph, content)


def _is_separator(line: str) -> bool:
    cells = _split_row(line) if "|" in line else []
    return any(cells) and all(_SEPARATOR_CELL_RE.match(c) for c in cells if c)


def _starts_block(lines: list[str], at: int) -> bool:
    line = lines[at]
    return (not line.strip() or bool(_HEADING_RE.match(line) or _ITEM_RE.match(line))
            or FenceTracker().skip(line)
            or (line.lstrip().startswith("|") and at + 1 < len(lines) and _is_separator(lines[at + 1])))


def _space_after_tables(document) -> None:
    from docx.shared import Pt

    for paragraph in document.paragraphs:
        before = paragraph._p.getprevious()
        if before is not None and before.tag.endswith("}tbl") and not paragraph.style.name.startswith("Heading"):
            paragraph.paragraph_format.space_before = Pt(6)


def _write_blocks(document, lines: list[str], skip: frozenset[str] = frozenset()) -> str:
    """Add the Markdown blocks to the document; returns the text of the title, "" without one.

    A paragraph that is one of `skip` as a whole is left out."""
    title = ""
    indents: list[int] = []
    numbers: dict[int, int] = {}
    at = 0
    while at < len(lines):
        line = lines[at]
        if not line.strip():
            at += 1
            continue
        item = _ITEM_RE.match(line)
        if item:
            parts = [item.group(4).strip()]
            at += 1
            while at < len(lines) and not _starts_block(lines, at):
                parts.append(lines[at].strip())
                at += 1
            _list_item(document, indents, numbers, item, " ".join(parts))
            continue
        indents.clear()
        numbers.clear()
        fence = FenceTracker()
        heading = _HEADING_RE.match(line)
        if fence.skip(line):
            code: list[str] = []
            at += 1
            while at < len(lines):
                fence.skip(lines[at])
                at += 1
                if not fence.unclosed:
                    break
                code.append(lines[at - 1])
            _code_block(document, code)
        elif heading:
            level = len(heading.group(1)) - 1
            if level == 0 and title:
                level = 1
            paragraph = document.add_heading(level=level)
            _inline(paragraph, heading.group(2))
            if level == 0:
                title = paragraph.text
            at += 1
        elif line.lstrip().startswith("|") and at + 1 < len(lines) and _is_separator(lines[at + 1]):
            rows = [_split_row(line)]
            at += 2
            while at < len(lines) and lines[at].lstrip().startswith("|"):
                rows.append(_split_row(lines[at]))
                at += 1
            _table(document, rows)
        else:
            parts = [line.strip()]
            at += 1
            while at < len(lines) and not _starts_block(lines, at):
                parts.append(lines[at].strip())
                at += 1
            content = " ".join(parts)
            if content not in skip:
                _inline(document.add_paragraph(), content)
    _space_after_tables(document)
    return title


def _mark_draft(document, words: str) -> None:
    """The words as the first paragraph, large, and in the header of every page."""
    from docx.shared import Pt

    first = document.paragraphs[0].insert_paragraph_before("")
    run = first.add_run(words)
    run.bold = True
    run.font.size = Pt(24)
    for section in document.sections:
        section.header.is_linked_to_previous = False
        section.header.paragraphs[0].text = words


# --- what must not be in the document -----------------------------------------------------------------

def _document_text(document) -> str:
    """Every text of the body, the headers and the title; a table row is one line with `|` between its cells."""
    lines = [document.core_properties.title]
    lines += [p.text for section in document.sections for p in section.header.paragraphs]
    lines += [p.text for p in document.paragraphs]
    for table in document.tables:
        lines.append("")
        lines += ["| " + " | ".join(cell.text for cell in row.cells) + " |" for row in table.rows]
    return "\n".join(lines)


def _check_no_rates(content: str, sets: list[RateSet]) -> None:
    for rates in sets:
        secrets = {value for rate in rates.rates.values() if rate is not None
                   for value in _rounded(rate, (_CENT, _ONE))}
        patterns = _patterns(rates.currency)
        prepared = _prepare(content)
        found = [*_money(prepared, patterns).values(), *_prices(prepared, patterns).values()]
        if any(values & secrets for values in found):
            raise ValueError(f"the document would show a rate of set '{rates.name}'; take it out of the cost case")


def build_document(cost_case: Artifact, est: Estimate, rates: RateSet | None, lang: str,
                   previous: tuple[Estimate, RateSet | None] | None = None,
                   draft: bool = False) -> docx.document.Document:
    """The cost case as a Word document; `previous` is the round before and its rates, for the change amounts.

    Raises ValueError for an unknown placeholder, a text that shows a rate, hours that cannot be read or a rate set
    that does not fit the estimate."""
    import docx

    source = _without_comments(cost_case.body)
    status = _status_line(cost_case, est, lang)

    def written(body: list[str], amounts: dict[str, str],
                skip: frozenset[str] = frozenset()) -> tuple[docx.document.Document, str]:
        document = docx.Document()
        lines = _with_status([_filled(line, amounts) for line in body], status)
        return document, _write_blocks(document, lines, skip) or text("estimate.docx.title", lang)

    amounts, hidden = _amounts(est, rates, previous, lang)
    shown = with_open_questions(source, cost_case.body, lang)
    document, title = written(shown, amounts, with_translations(TEMPLATE_INSTRUCTIONS))
    translate_words(document, lang)
    title = in_content_language(title, lang)
    if draft:
        _mark_draft(document, text("estimate.docx.draft", lang))

    properties = document.core_properties
    properties.title = title[:_MAX_TITLE]
    for name in ("author", "last_modified_by", "subject", "keywords", "comments", "category"):
        setattr(properties, name, "")

    if "{{" in _document_text(document):
        raise ValueError("the cost case has a '{{' that is not a placeholder")
    old_rates = previous[1] if previous is not None else None
    # Searched without the amounts of the program: a licence of 150 a year is no rate, even when a rate is 150 too.
    # Also of the whole source: nothing is left out or translated there.
    by_hand, written_title = written(source, hidden)
    _check_no_rates(f"{written_title}\n{_document_text(by_hand)}", [s for s in (rates, old_rates) if s is not None])
    return document
