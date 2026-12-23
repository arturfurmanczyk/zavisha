"""Markdown to Word: add a Markdown text to a `python-docx` document.

Supported: headings, paragraphs, bulleted and numbered lists (three levels), pipe tables, block quotes,
fenced code, bold, italic, code spans and links (written as `text (url)`). HTML comments and a leading
frontmatter block are left out; a comment that is never closed hides the rest of the text, so that a
broken marker cannot put a hidden note into the file.

`docx` is imported only inside the functions that use it.
"""
from __future__ import annotations

import html
import re
import unicodedata

from .knowledge_checks import _SEPARATOR_CELL_RE, _body_start, _split_row
from .markdown_scan import FenceTracker

MAX_LIST_LEVEL = 3
CODE_FONT = "Consolas"

_COMMENT_OR_CODE_RE = re.compile(r"(?P<code>(?<!`)(?P<ticks>`+)(?!`).*?(?<!`)(?P=ticks)(?!`))|<!--")
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:\s+(.*?))??(?:\s+#+)?\s*$")
_ITEM_RE = re.compile(r"^(\s*)(?:([-*+])|(\d{1,9})[.)])(?:\s+(.*))?$")
_RULE_RE = re.compile(r"^ {0,3}([-*_])(?:\s*\1){2,}\s*$")
_QUOTE_RE = re.compile(r"^ {0,3}>\s?")
_BREAK_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_HARD_BREAK_RE = re.compile(r"(?: {2,}|\\)$")

_INLINE_RE = re.compile(
    r"(?P<escape>\\[!-/:-@\[-`{-~])"
    r"|(?P<code>(?<!`)(?P<ticks>`+)(?!`)(?P<body>.+?)(?<!`)(?P=ticks)(?!`))"
    r"|(?P<link>!?\[(?P<label>(?:\\.|[^\[\]\\])*)\]\((?P<url>(?:[^()\s]|\([^()\s]*\))*)(?:\s+\"[^\"]*\")?\))"
    r"|<(?P<auto>(?:https?://|mailto:)[^<>\s]+)>"
    r"|(?P<br><br\s*/?>)"
    r"|(?P<delim>\*+|_+)",
    re.IGNORECASE | re.DOTALL,
)


def add_markdown(document, markdown: str) -> None:
    """Append the content of `markdown` to the end of `document` (a `python-docx` Document)."""
    lines = _visible_lines(markdown)
    numbering: dict[int, int] = {}  # list level -> numbering instance of the open numbered list
    indents: list[int] = []  # indentation of the open list levels
    i = 0
    while i < len(lines):
        text, is_code = lines[i]
        if is_code:
            end = i
            while end < len(lines) and lines[end][1]:
                end += 1
            run = document.add_paragraph().add_run("\n".join(line for line, _ in lines[i:end]))
            run.font.name = CODE_FONT
            indents.clear()
            numbering.clear()
            i = end
            continue
        if not text.strip():
            i += 1
            continue

        item = None if _RULE_RE.match(text) else _ITEM_RE.match(text)
        if item:
            indent = len(item.group(1).expandtabs(4))
            while indents and indent < indents[-1]:
                indents.pop()
            if not indents or indent > indents[-1]:
                indents.append(indent)
            level = min(len(indents), MAX_LIST_LEVEL)
            body, i = _gather(lines, i + 1, item.group(4) or "")
            _add_item(document, body, level, item.group(3), numbering)
            continue

        # An indented paragraph belongs to the list around it and does not end it.
        if not (indents and text[0].isspace()):
            indents.clear()
            numbering.clear()

        heading = _HEADING_RE.match(text)
        if heading:
            _add_inline(document.add_heading(level=len(heading.group(1))), heading.group(2) or "")
            i += 1
        elif _starts_table(lines, i):
            i = _add_table(document, lines, i)
        elif _RULE_RE.match(text):
            i += 1
        elif _QUOTE_RE.match(text):
            quoted = []
            while i < len(lines) and not lines[i][1] and _QUOTE_RE.match(lines[i][0]):
                quoted.append(_QUOTE_RE.sub("", lines[i][0]))
                i += 1
            for block in re.split(r"\n\s*\n", "\n".join(quoted)):
                if block.strip():
                    first, *rest = block.split("\n")
                    body = _join([first, *rest])
                    _add_inline(document.add_paragraph(style="Quote"), body)
        else:
            body, i = _gather(lines, i + 1, text)
            _add_inline(document.add_paragraph(), body)


def _visible_lines(markdown: str) -> list[tuple[str, bool]]:
    """Lines without frontmatter and comments, as (text, is fenced code)."""
    source = markdown.lstrip("\ufeff").splitlines()
    fence = FenceTracker()
    visible: list[tuple[str, bool]] = []
    in_comment = False
    for line in source[_body_start(source):]:
        if not in_comment:
            was_open = fence.unclosed
            if fence.skip(line):
                # a delimiter line separates blocks; a line inside the fence is code
                visible.append((line, True) if was_open and fence.unclosed else ("", False))
                continue
        kept, in_comment = _strip_comments(line, in_comment)
        visible.append((kept, False))
    return visible


def _strip_comments(line: str, in_comment: bool) -> tuple[str, bool]:
    kept = ""
    position = 0
    while True:
        if in_comment:
            end = line.find("-->", position)
            if end < 0:
                break
            position, in_comment = end + 3, False
            continue
        match = _COMMENT_OR_CODE_RE.search(line, position)
        if not match:
            kept += line[position:]
            break
        if match.group("code"):
            kept += line[position:match.end()]
            position = match.end()
        else:
            kept += line[position:match.start()]
            position, in_comment = match.start() + 4, True
    return (kept if kept.strip() else ""), in_comment


def _starts_table(lines: list[tuple[str, bool]], i: int) -> bool:
    if i + 1 >= len(lines) or lines[i + 1][1] or "|" not in lines[i][0] or "|" not in lines[i + 1][0]:
        return False
    cells = _split_row(lines[i + 1][0])
    return bool(cells) and all(_SEPARATOR_CELL_RE.match(c) for c in cells)


def _starts_block(lines: list[tuple[str, bool]], i: int) -> bool:
    text, is_code = lines[i]
    return (is_code or not text.strip()
            or any(p.match(text) for p in (_HEADING_RE, _ITEM_RE, _RULE_RE, _QUOTE_RE))
            or _starts_table(lines, i))


def _gather(lines: list[tuple[str, bool]], i: int, first: str) -> tuple[str, int]:
    """The text of a paragraph or list item: `first` and the lines that continue it."""
    parts = [first]
    while i < len(lines) and not _starts_block(lines, i):
        parts.append(lines[i][0])
        i += 1
    return _join(parts), i


def _join(parts: list[str]) -> str:
    """Join source lines: a space between them, a line break after a hard break."""
    text = ""
    for index, part in enumerate(parts):
        hard = index + 1 < len(parts) and _HARD_BREAK_RE.search(part)
        text += _HARD_BREAK_RE.sub("", part).strip() if hard else part.strip()
        if index + 1 < len(parts):
            text += "\n" if hard else " "
    return text


def _add_item(document, body: str, level: int, number: str | None, numbering: dict[int, int]) -> None:
    for deeper in [key for key in numbering if key > level]:
        del numbering[deeper]
    name = "List Number" if number else "List Bullet"
    paragraph = document.add_paragraph(style=name if level == 1 else f"{name} {level}")
    if number is None:
        numbering.pop(level, None)
    else:
        if level not in numbering:
            numbering[level] = _new_numbering(document, paragraph.style, int(number))
        properties = paragraph._p.get_or_add_pPr().get_or_add_numPr()
        properties.get_or_add_ilvl().val = 0
        properties.get_or_add_numId().val = numbering[level]
    _add_inline(paragraph, body)


def _new_numbering(document, style, start: int) -> int:
    """A numbering instance that looks like the style's one and begins at `start`.

    Without it every numbered list of the document would continue the previous one."""
    numbering = document.part.numbering_part.element
    style_num = style.element.pPr.numPr.numId.val
    abstract = numbering.num_having_numId(style_num).abstractNumId.val
    num = numbering.add_num(abstract)
    num.add_lvlOverride(ilvl=0).add_startOverride(start)
    return num.numId


def _add_table(document, lines: list[tuple[str, bool]], i: int) -> int:
    rows = [_split_row(lines[i][0])]
    i += 2
    while i < len(lines) and not lines[i][1] and "|" in lines[i][0]:
        rows.append(_split_row(lines[i][0]))
        i += 1
    width = max(len(row) for row in rows)
    table = document.add_table(rows=len(rows), cols=width)
    table.style = "Table Grid"
    for row_index, (row, cells) in enumerate(zip(table.rows, rows)):
        for cell, text in zip(row.cells, cells):
            _add_inline(cell.paragraphs[0], _BREAK_RE.sub("\n", text), bold=row_index == 0)
    return i


def _add_inline(paragraph, text: str, bold: bool = False) -> None:
    """Add `text` as runs; neighbouring pieces with the same formatting share one run."""
    merged: list[list] = []
    for piece, is_bold, is_italic, is_code in _spans(text):
        style = (bold or is_bold, is_italic, is_code)
        if merged and merged[-1][1] == style:
            merged[-1][0] += piece
        elif piece:
            merged.append([piece, style])
    for piece, (is_bold, is_italic, is_code) in merged:
        run = paragraph.add_run(piece)
        if is_bold:
            run.bold = True
        if is_italic:
            run.italic = True
        if is_code:
            run.font.name = CODE_FONT


def _punctuation(char: str) -> bool:
    return unicodedata.category(char)[0] in "PS"


def _delimiter(text: str, start: int, end: int) -> dict:
    """A run of `*` or `_` with the CommonMark rules for what it can open and close."""
    before = text[start - 1] if start else " "
    after = text[end] if end < len(text) else " "
    left = not after.isspace() and (not _punctuation(after) or before.isspace() or _punctuation(before))
    right = not before.isspace() and (not _punctuation(before) or after.isspace() or _punctuation(after))
    char = text[start]
    opens, closes = left, right
    if char == "_":
        opens = left and (not right or _punctuation(before))
        closes = right and (not left or _punctuation(after))
    return {"char": char, "left": end - start, "opens": opens, "closes": closes, "bold": 0, "italic": 0}


def _tokens(text: str) -> list[dict]:
    tokens: list[dict] = []

    def plain(value: str, code: bool = False) -> None:
        tokens.append({"text": value, "code": code, "bold": 0, "italic": 0})

    position = 0
    for match in _INLINE_RE.finditer(text):
        plain(html.unescape(text[position:match.start()]))
        position = match.end()
        if match.group("escape"):
            plain(match.group("escape")[1])
        elif match.group("code"):
            body = match.group("body")
            if body.startswith(" ") and body.endswith(" ") and body.strip():
                body = body[1:-1]
            plain(body, code=True)
        elif match.group("link"):
            label, url = match.group("label"), match.group("url")
            tokens.extend(_emphasis(_tokens(label)))
            if url and url != label:
                plain(f" ({url})" if label else url)
        elif match.group("auto"):
            plain(match.group("auto"))
        elif match.group("br"):
            plain("\n")
        else:
            tokens.append(_delimiter(text, match.start(), match.end()))
    plain(html.unescape(text[position:]))
    return tokens


def _emphasis(tokens: list[dict]) -> list[dict]:
    """Pair the delimiter runs and mark the tokens between them; what is left stays as text."""
    openers: list[int] = []
    for index, token in enumerate(tokens):
        if "char" not in token:
            continue
        while token["closes"] and token["left"]:
            found = next((k for k in range(len(openers) - 1, -1, -1)
                          if tokens[openers[k]]["char"] == token["char"]), None)
            if found is None:
                break
            start = openers[found]
            opener = tokens[start]
            used = 2 if opener["left"] >= 2 and token["left"] >= 2 else 1
            for inner in tokens[start + 1:index]:
                inner["bold" if used == 2 else "italic"] += 1
            opener["left"] -= used
            token["left"] -= used
            del openers[found + (1 if opener["left"] else 0):]
        if token["opens"] and token["left"]:
            openers.append(index)
    for token in tokens:
        if "char" in token:
            token.update(text=token.pop("char") * token.pop("left"), code=False)
    return tokens


def _spans(text: str) -> list[tuple[str, bool, bool, bool]]:
    return [(t["text"], bool(t["bold"]), bool(t["italic"]), t["code"]) for t in _emphasis(_tokens(text))]
