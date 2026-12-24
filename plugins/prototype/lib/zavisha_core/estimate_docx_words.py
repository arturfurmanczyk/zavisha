"""What the Word file of a cost case says differently from its source: template text left as it was, the
open-questions table, and internal English words in the content language."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .estimate_cost_case import _row, _section_span
from .i18n import text
from .knowledge_checks import _SEPARATOR_CELL_RE, _split_row
from .markdown_scan import FenceTracker

if TYPE_CHECKING:
    import docx.document

CODE_FONT = "Consolas"

# The prose of the cost-case template; a test compares it with the template file.
TEMPLATE_INSTRUCTIONS = (
    "Status: draft. Agents write drafts only; a human approves. Mark anything unverified as ASSUMPTION.",
    "The decision needed, from whom and by when.",
    "The problem to solve and the cost of doing nothing, with its source or `no data`.",
    "The options side by side (first release, whole scope, do nothing), each with its costs and hours.",
    "What the cost includes and what it leaves out.",
    "The widest unknowns behind the range and who can settle each of them.",
    "The assumptions the numbers rest on and the risks that could change them.",
    "What changed since the previous round and why.",
    "Questions that block the decision, one row each.",
)

_COLUMNS = ("id", "question", "owner", "status")
_STATUSES = ("open", "closed", "answered")


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


# --- the open-questions table -------------------------------------------------------------------------

def _is_separator(line: str) -> bool:
    cells = _split_row(line) if "|" in line else []
    return any(cells) and all(_SEPARATOR_CELL_RE.match(c) for c in cells if c)


def _translated(value: str, key: str, lang: str) -> str:
    """`value` in the content language; unchanged where that language says it as English does."""
    word = text(f"estimate.docx.{key}", lang)
    return value if word == text(f"estimate.docx.{key}", "en") else word


def _is_placeholder_row(cells: list[str], at: dict[str, int]) -> bool:
    first = _bare(cells[0]) if cells else ""
    question = _bare(cells[at["question"]]) if at["question"] < len(cells) else ""
    unwritten = not question or (question.startswith("<") and question.endswith(">"))
    return unwritten and (first.startswith("<") or first.endswith("-NNN"))


def _data_row(cells: list[str], at: dict[str, int], lang: str) -> str:
    cells = list(cells)
    owner, status = at["owner"], at["status"]
    if owner < len(cells) and _bare(cells[owner]) == "TBD":
        cells[owner] = text("estimate.docx.not_set", lang)
    if status < len(cells) and _bare(cells[status]).lower() in _STATUSES:
        cells[status] = _translated(cells[status], f"question_{_bare(cells[status]).lower()}", lang)
    return _row(cells)


def _question_table(table: list[str], lang: str) -> list[str]:
    """The lines of one table of the section; a table that is not of questions stays as it is."""
    header = _split_row(table[0])
    names = [_bare(cell).lower() for cell in header]
    if not all(name in names for name in _COLUMNS):
        return table
    at = {name: names.index(name) for name in _COLUMNS}
    rows = [_split_row(line) for line in table[2:]]
    kept = [cells for cells in rows if not _is_placeholder_row(cells, at)]
    if rows and not kept:
        return ["", text("confirm_none", lang), ""]
    for name, column in at.items():
        header[column] = _translated(header[column], f"column_{name}", lang)
    return [_row(header), table[1], *(_data_row(cells, at, lang) for cells in kept)]


def with_open_questions(lines: list[str], body: str, lang: str) -> list[str]:
    """`lines` are those of `body` without comments, one for one, so the section marker is looked up in `body`."""
    span = _section_span(body.splitlines(), "open-questions")
    if span is None:
        return lines
    start, end = span
    section = lines[start:end]
    fence = FenceTracker()
    found: list[str] = []
    at = 0
    while at < len(section):
        line = section[at]
        if (not fence.skip(line) and line.lstrip().startswith("|") and at + 1 < len(section)
                and _is_separator(section[at + 1])):
            stop = at + 2
            while stop < len(section) and section[stop].lstrip().startswith("|"):
                stop += 1
            found += _question_table(section[at:stop], lang)
            at = stop
        else:
            found.append(line)
            at += 1
    return [*lines[:start], *found, *lines[end:]]


# --- internal words -----------------------------------------------------------------------------------

def _token(word: str) -> re.Pattern:
    # Not inside a longer word, a path, an anchor or a file name.
    return re.compile(rf"(?<![\w\-/#]){word}(?![\w\-]|\.\w)")


def in_content_language(value: str, lang: str) -> str:
    """The tokens `no data` and `ASSUMPTION` in the content language."""
    for pattern, word in ((_token("no data"), text("estimate.no_data", lang)),
                          (_token("ASSUMPTION"), text("assumption", lang).upper())):
        value = pattern.sub(lambda _: word, value)
    return value


def translate_words(document: docx.document.Document, lang: str) -> None:
    """Every run of the body and the tables, code left as it is."""
    paragraphs = list(document.paragraphs)
    paragraphs += [p for table in document.tables for row in table.rows for cell in row.cells
                   for p in cell.paragraphs]
    for paragraph in paragraphs:
        for run in paragraph.runs:
            if run.font.name != CODE_FONT:
                value = in_content_language(run.text, lang)
                if value != run.text:
                    run.text = value
