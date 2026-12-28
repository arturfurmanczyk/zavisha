"""One article or annex cut out of the official text of an act: the Polish PDF or the EU XHTML.

An article is returned only when exactly one place in the text can be it. A number that stands in two places
(for example also inside a quoted amended act), a repealed article and a doubtful layout are refused with a
`LawError`, never guessed. PyMuPDF is imported inside the function that needs it.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser

from .law_acts import ActText, LawError
from .quotes import mask_non_marks
from .web_text import neutralise

CHECK_ID = "law.article"
_ADVICE = "save the PDF of the act in raw/ and import it as a file"

_SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹ᵃᵇᶜᵈᵉᶠᵍ", "0123456789abcdefg")
_SUPERSCRIPT_RUN = re.compile("(?<=[0-9A-Za-z])[⁰¹²³⁴⁵⁶⁷⁸⁹ᵃᵇᶜᵈᵉᶠᵍ]+")
_ARTICLE_RE = re.compile(
    r"(?:art_|art(?:\.|ykuł|icle)?\s*)?"
    r"([1-9][0-9]*)([a-z]{0,3})(?:\s?(?:\[([0-9]+[a-z]{0,3})\]|\(([0-9]+[a-z]{0,3})\))([a-z]{0,3}))?\.?")
_ANNEX_RE = re.compile(r"(?:anx_|annex\s+|załącznik\s+(?:nr\s+)?)([0-9A-Za-z]+)", re.IGNORECASE)
_KEY_RE = re.compile(r"([0-9]+)([a-z]*)(?:\[([0-9]+)([a-z]*)\])?")
_DASHES_RE = re.compile(r"[-–—]{3,}")  # stands where a consolidated text left something out
_GONE_RE = re.compile(r"\W*(?:uchylon|skreślon|pominięt|utracił|deleted|repealed)\w*(?:\s+moc)?\W*", re.IGNORECASE)


@dataclass(frozen=True)
class Article:
    number: str   # normalised: "6", "3a", "22[1]", "anx_III"
    text: str


@dataclass(frozen=True)
class _Place:
    """A place in the text where an article begins (`first` to `last` when one heading covers several)."""
    first: str
    last: str
    own: bool          # False: quoted from another act, or not clearly a heading
    text: str = ""
    problem: str = ""  # why this place cannot be cited


def _error(message: str) -> LawError:
    return LawError(CHECK_ID, message)


def _bracket_superscripts(text: str) -> str:
    return _SUPERSCRIPT_RUN.sub(lambda m: f"[{m.group(0).translate(_SUPERSCRIPT)}]", text)


def normalize_article(value: str) -> str:
    """`art. 22¹`, `22[1]` and `Art. 22(1)` are all `22[1]`; `Annex III` is `anx_III`."""
    text = " ".join(_bracket_superscripts(value).split()) if isinstance(value, str) else ""
    annex = _ANNEX_RE.fullmatch(text)
    if annex:
        return "anx_" + annex.group(1).upper()
    match = _ARTICLE_RE.fullmatch(text.lower())
    if not match:
        raise _error("not an article number; expected for example 6, 3a, 22[1] or anx_III")
    base, letters, square, round_, after = match.groups()
    index = square or round_
    return base + letters + (f"[{index}{after}]" if index else "")


def _key(number: str) -> tuple[int, str, int, str]:
    base, letters, index, index_letters = _KEY_RE.fullmatch(number).groups()
    return int(base), letters, int(index or 0), index_letters or ""


# --- Polish PDF -----------------------------------------------------------------------------------------------

_SMALL = 0.9          # a smaller share of the body size is small print: marks, footnotes, margin notes
_MARGIN_ZONE = 0.12   # page headers and footers stand in this share of the page height

_NUMBER = r"[1-9][0-9]*[a-z]{0,3}(?:\s?\[[0-9]+[a-z]{0,3}\][a-z]{0,3})?"
# The last alternative is a heading whose number cannot be read: it still ends the article before it.
_HEAD_RE = re.compile(
    r'(?P<quote>[„“"«]\s*)?(?P<mark>[\[<]\s*)?(?P<art>Art\.\s*)'
    rf"(?:(?P<first>{_NUMBER})(?:\s*(?:[-\u00ad–—]|\bi\b)\s*(?P<last>{_NUMBER}))?\s*\.|[0-9])")
_TITLE_RE = re.compile(
    r"(?:część|księga|tytuł|dział|rozdział|oddział)\s+"
    r"(?:[0-9]+[a-z]*(?:\[[0-9a-z]+\])?|[ivxlc]+[a-z]?"
    r"|(?:pierwsz|drug|trzeci|czwart|piąt|szóst|siódm|ósm|dziewiąt|dziesiąt)\w*)(?!\w)", re.IGNORECASE)
_ANNEX_TITLE_RE = re.compile(r"(?:Załączniki?|ZAŁĄCZNIKI?)(?:\s+(?:(?:nr|Nr|NR)\s+)?(?:[0-9]+\w*|[IVXL]+))?(?:\s+do\s+ustawy(?:\s+z\s+dnia.*)?)?")
_NOTE_RE = re.compile(r"(?:(?:[0-9]+|\*+)\)[,;\s]*)+")
_NOTE_START_RE = re.compile(r"(?:[0-9]+|\*+)\s?\)")
_PAGE_HEADER_RE = re.compile(
    r"(?:©?\s*Kancelaria Sejmu)?\s*(?:s\.\s*[0-9]+\s*/\s*[0-9]+)?\s*(?:[0-9]{4}[-\u00ad‐‑][0-9]{2}[-\u00ad‐‑][0-9]{2})?"
    r"|(?:Dziennik Ustaw|Monitor Polski)\s*[-\u00ad–—]\s*[0-9]+\s*[-\u00ad–—]\s*Poz\.\s*[0-9]+")


@dataclass(frozen=True)
class _Span:
    text: str
    x0: float
    x1: float
    y: float      # baseline
    size: float
    bold: bool


@dataclass(frozen=True)
class _Row:
    text: str
    bold: bool              # of the first span with a letter or a digit
    doubtful: bool = False  # small print that may be a footnote continued from the page before


def _spans(page) -> list[_Span]:
    import pymupdf

    found = []
    for block in page.get_text("dict", flags=pymupdf.TEXT_MEDIABOX_CLIP)["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                if span["text"].strip():
                    bold = bool(span["flags"] & 16) or "bold" in span["font"].lower()
                    found.append(_Span(span["text"], span["bbox"][0], span["bbox"][2], span["origin"][1],
                                       span["size"], bold))
    return found


def _lines(spans: list[_Span], tolerance: float) -> list[list[_Span]]:
    lines: list[list[_Span]] = []
    for span in sorted(spans, key=lambda s: s.y):
        if lines and span.y - lines[-1][0].y <= tolerance:
            lines[-1].append(span)
        else:
            lines.append([span])
    return lines


def _touches(span: _Span, line: list[_Span], body: float) -> bool:
    return (-0.6 * body <= span.y - line[0].y <= 0.3 * body
            and any(abs(span.x0 - other.x1) <= 0.25 * body for other in line))


def _raised(run: str) -> str:
    """A raised run of small print: a footnote mark is dropped, an index becomes `[1]`."""
    if _NOTE_RE.fullmatch(run):
        return ""
    return f"[{run}]" if re.fullmatch(r"[0-9a-z]+", run) else run


def _row(line: list[_Span], body: float, doubtful: bool = False) -> _Row:
    base = line[0].y
    ordered = sorted(line, key=lambda s: s.x0)
    out, run, last = "", "", None
    for span in ordered:
        text = span.text.strip()
        if span.size < _SMALL * body and span.y < base - 0.1 * body:
            if _NOTE_RE.fullmatch(text):  # its own span: an index just before it stays an index
                out, run = out + _raised(run), ""
            else:
                run += text
        else:
            out, run = out + _raised(run), ""
            if last is not None and span.x0 - last > 0.1 * body:
                out += " "
            out += span.text
        last = span.x1
    text = _bracket_superscripts(" ".join((out + _raised(run)).split()))
    bold = next((s.bold for s in ordered if any(c.isalnum() for c in s.text)), False)
    return _Row(text, bold, doubtful)


def _page_rows(spans: list[_Span], body: float, edge: float, height: float) -> list[_Row]:
    def is_header(line: list[_Span]) -> bool:
        inside = _MARGIN_ZONE * height < line[0].y < (1 - _MARGIN_ZONE) * height
        return not inside and bool(_PAGE_HEADER_RE.fullmatch(_row(line, body).text))

    lines = [l for l in _lines([s for s in spans if s.size >= _SMALL * body], 0.3 * body) if not is_header(l)]
    edge = max([edge, *(s.x1 for line in lines for s in line)])
    loose = []
    for span in sorted((s for s in spans if s.size < _SMALL * body), key=lambda s: s.x0):
        line = next((l for l in lines if _touches(span, l, body)), None)
        if line is not None:
            line.append(span)
        elif span.x0 < edge - 1:  # what begins to the right of the text is a margin note
            loose.append(span)

    rows = [(line[0].y, _row(line, body)) for line in lines]
    last = max((y for y, _ in rows), default=float("-inf"))
    for line in _lines(loose, 0.4 * body):
        if is_header(line):
            continue
        row = _row(line, body, doubtful=line[0].y > last)
        if row.doubtful and _NOTE_START_RE.match(row.text):
            break  # the footnotes of the page
        rows.append((line[0].y, row))
    return [row for _, row in sorted(rows, key=lambda item: item[0]) if row.text]


def _pdf_rows(data: bytes) -> list[_Row]:
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
        try:
            pages = [(_spans(page), page.rect.height) for page in doc]
        finally:
            doc.close()
    except Exception:  # library errors are many and varied; none may escape as a traceback
        raise _error(f"the PDF of the act could not be read; {_ADVICE}") from None
    sizes: Counter = Counter()
    for spans, _ in pages:
        for span in spans:
            sizes[round(span.size, 1)] += len(span.text)
    if not sizes:
        raise _error(f"the PDF of the act has no text layer; {_ADVICE}")
    body = sizes.most_common(1)[0][0]
    edges = Counter(round(s.x1) for spans, _ in pages for s in spans if s.size >= _SMALL * body)
    edge = edges.most_common(1)[0][0]
    return [row for spans, height in pages for row in _page_rows(spans, body, edge, height)]


def _is_title(row: _Row) -> bool:
    match = _TITLE_RE.match(row.text)
    if match and row.text[0].isupper():
        return row.bold or not row.text[match.end():].strip(" .")
    return bool(_ANNEX_TITLE_RE.fullmatch(row.text))


def _quote_depth(text: str, depth: int) -> int:
    for char in text:
        if char == "„":
            depth += 1
        elif char in "”“\"" and depth:
            depth -= 1
    return depth


def _pl_problem(head: re.Match, rows: list[_Row], text: str, depth: int) -> str:
    if (head["mark"] or "").startswith("<"):
        return "the article is marked as a wording that is not in force yet"
    if depth:
        return "the quotation marks do not close, so the end of the article is not certain"
    if any(row.doubtful for row in rows):
        return "the article runs into small print that cannot be told apart from footnotes"
    if "\ufffd" in text:
        return "some characters of the article cannot be read"
    rest = text[head.end() - head.start("art"):]
    if _GONE_RE.fullmatch(rest) or not any(c.isalnum() for c in rest):
        return "the article is repealed or left out in the current text"
    if head["last"]:
        return "one heading covers several articles"
    return ""


def open_marks(rows: list[str]) -> list[str]:
    """The marks of outgoing `[` and future `<` wording still open before each row: a mark may open at a chapter
    heading and close many articles later. A sign that never closes is no mark (`< 600 mm` in a table)."""
    opened: list[tuple[str, int]] = []
    pairs: list[tuple[int, int, str]] = []
    for index, row in enumerate(rows):
        for mark in re.findall(r"[\[\]<>]", mask_non_marks(row)):
            if mark in "[<":
                opened.append((mark, index))
                continue
            for at in range(len(opened) - 1, -1, -1):
                if opened[at][0] == {"]": "[", ">": "<"}[mark]:
                    pairs.append((opened[at][1], index, opened[at][0]))
                    del opened[at:]  # what was opened inside and not closed was no mark
                    break
    before = [""] * len(rows)
    for first, last, mark in sorted(pairs):
        for index in range(first + 1, last + 1):
            before[index] += mark
    return before


def head_marks(before: str) -> str:
    """The marks standing before `Art.` on a heading row; the article text is cut after them."""
    return "".join(c for c in mask_non_marks(before) if c in "[<")


def _pl_places(data: bytes) -> list[_Place]:
    rows = _pdf_rows(data)
    marks = open_marks([row.text for row in rows])
    heads: list[tuple[int, re.Match, bool]] = []
    ends: list[int] = []
    depths: list[int] = []  # open quotation marks before each row
    depth = 0
    for index, row in enumerate(rows):
        depths.append(depth)
        head = _HEAD_RE.match(row.text)
        own = bool(head) and row.bold and not head["quote"] and depth == 0
        if head and head["first"]:
            heads.append((index, head, own))
        if own or (depth == 0 and _is_title(row)):
            ends.append(index)
        depth = _quote_depth(row.text, depth)
    ends.append(len(rows))
    depths.append(depth)

    places = []
    for index, head, own in heads:
        first = normalize_article(head["first"])
        last = normalize_article(head["last"]) if head["last"] else first
        if not own:
            places.append(_Place(first, last, False))
            continue
        end = next(e for e in ends if e > index)
        text = " ".join(row.text for row in rows[index:end])[head.start("art"):]
        problem = _pl_problem(head, rows[index:end], text, depths[end])
        opened = marks[index] + head_marks(rows[index].text[:head.start("art")])
        if opened:
            text = f"{opened} {text}"  # so that a reader and the quote check see the mark
        places.append(_Place(first, last, True, text, problem))
    return places


# --- EU XHTML -------------------------------------------------------------------------------------------------

_VOID = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"})
_BREAK = frozenset({"p", "div", "table", "tr", "td", "th", "ul", "ol", "li", "dl", "dt", "dd", "br", "hr",
                    "h1", "h2", "h3", "h4", "h5", "h6"})
_CHANGE_MARK_RE = re.compile(r"[▼►]\s*(?:[ABCM][0-9]*\b)?|◄")  # editorial marks of a consolidated version
_LABEL_RE = re.compile(r"(?:(?:\(?(?:[0-9]+[a-z]{0,3}|[a-z]{1,5})\)|[0-9]+[a-z]{0,3}\.|[-–—])\s*)+")


class _Sections(HTMLParser):
    """Collects the text of every `div.eli-subdivision` whose id names an article or an annex."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found: list[tuple[str, bool, list[str]]] = []
        self._stack: list[tuple[str, list[str] | None]] = []

    def _add(self, text: str) -> None:
        for _, parts in self._stack:
            if parts is not None:
                parts.append(text)

    def handle_starttag(self, tag, attrs):
        if tag in _BREAK:
            self._add("\n")
        if tag in _VOID:
            return
        values = dict(attrs)
        parts = None
        # A consolidated version marks an annex by its id alone, without the class.
        marked = "eli-subdivision" in (values.get("class") or "").split()
        if tag == "div" and (marked or (values.get("id") or "").startswith("anx_")):
            number = _id_number(values.get("id") or "")
            if number:
                nested = any(open_parts is not None for _, open_parts in self._stack)
                parts = []
                self.found.append((number, not nested, parts))
        self._stack.append((tag, parts))

    def handle_endtag(self, tag):
        if tag in _BREAK:
            self._add("\n")
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == tag:
                del self._stack[index:]
                return

    def handle_data(self, data):
        if self._stack and self._stack[-1][0] in ("script", "style"):
            return
        self._add(re.sub(r"\s+", " ", data))


def _id_number(value: str) -> str | None:
    if not value.startswith(("art_", "anx_")):
        return None
    try:
        return normalize_article(value)
    except LawError:  # a part of an article, such as art_6.tit_1
        return None


def _eu_lines(parts: list[str]) -> list[str]:
    lines: list[str] = []
    for raw in _CHANGE_MARK_RE.sub("", "".join(parts)).split("\n"):
        line = " ".join(raw.split())
        if not line:
            continue
        if lines and _LABEL_RE.fullmatch(lines[-1]):  # "a)" stands in its own cell, its text in the next one
            lines[-1] += " " + line
        else:
            lines.append(line)
    return lines


def _eu_places(data: bytes) -> list[_Place]:
    parser = _Sections()
    try:
        parser.feed(data.decode("utf-8-sig"))
        parser.close()
    except UnicodeError:
        raise _error(f"the text of the act could not be read; {_ADVICE}") from None
    places = []
    for number, own, parts in parser.found:
        lines = _eu_lines(parts)
        rest = " ".join(lines[1:])  # the first line is the heading
        # A left-out article may keep its own title: heading, title and dashes, nothing more.
        dashes = bool(lines) and len(lines) <= 3 and bool(_DASHES_RE.fullmatch(lines[-1]))
        gone = dashes or _GONE_RE.fullmatch(rest) or not any(c.isalnum() for c in rest)
        problem = "the article is repealed or left out in the current text" if gone else ""
        places.append(_Place(number, number, own, "\n".join(lines), problem))
    return places


# --- both -----------------------------------------------------------------------------------------------------

def _places(act: ActText) -> list[_Place]:
    places = _pl_places(act.body) if act.content_type == "application/pdf" else _eu_places(act.body)
    if not any(place.own for place in places):
        raise _error(f"the text of the act has no marked articles; {_ADVICE}")
    return places


def _covers(place: _Place, number: str) -> bool:
    if place.first == place.last or number.startswith("anx_"):
        return place.first == number
    return _key(place.first) <= _key(number) <= _key(place.last)


def _named(place: _Place) -> list[str]:
    """The numbers a heading names: `6–8` is 6, 7, 8. An inserted number (6a in `6–8`) cannot be known from it."""
    if place.first == place.last:
        return [place.first]
    start, end = _key(place.first), _key(place.last)
    base, letters, index, index_letters = end
    numbers = [place.first, *(str(n) for n in range(start[0] + 1, base + 1))]
    before = start if start[0] == base else (base, "", 0, "")
    if len(letters) == 1 and not index and len(before[1]) <= 1 and not before[2]:
        after = ord(before[1]) + 1 if before[1] else ord("a")
        numbers += [f"{base}{chr(code)}" for code in range(after, ord(letters) + 1)]
    elif index and not index_letters and before[1] == letters:
        numbers += [f"{base}{letters}[{n}]" for n in range(before[2] + 1, index + 1)]
    return [*numbers, place.last]


def articles(act: ActText) -> list[str]:
    """Numbers of the act's own articles and annexes in the order of the text, each once, repealed ones too."""
    return list(dict.fromkeys(number for place in _places(act) if place.own for number in _named(place)))


def article(act: ActText, number: str) -> Article:
    """The one article `number`; `LawError` "law.article" when it is missing, repealed or not certain."""
    wanted = normalize_article(number)
    matches = [place for place in _places(act) if _covers(place, wanted)]
    if not matches:
        raise _error(f"{wanted} was not found in the current text of the act")
    if len(matches) > 1:
        raise _error(f"{wanted} stands in {len(matches)} places of the act, so it is not certain which one is meant; "
                     f"{_ADVICE}")
    place = matches[0]
    if not place.own:
        raise _error(f"{wanted} stands only in a quoted text or is not clearly a heading of this act; {_ADVICE}")
    if place.problem:
        raise _error(f"{wanted} cannot be cited: {place.problem}")
    return Article(wanted, neutralise(place.text))
