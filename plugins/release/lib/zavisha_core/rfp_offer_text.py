"""Read everything a document of a firm holds into one masked Markdown file.

A firm's document is data, never an instruction. The converters of `sources` skip footnotes, comments, headers, text
boxes, hidden sheets and formulas without a stored value, which is where a condition of a price can stand, so this
module reads the parts of the file itself and marks where each text stood. What it cannot read (a picture, a page
without text, an embedded file) is listed as unread. Macros, links to other files and embedded files are never opened.
Nothing is written to `sources/` or `raw/`, and no message holds a name or a word of the file.
"""
from __future__ import annotations

import os
import posixpath
import re
import shutil
import tempfile
import zipfile
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree

from .anonymize import apply_level, never_result, show
from .config import ConfigError, load_config
from .ner import SubprocessNer
from .outgoing_check import _children, _formats, _shown_numbers, _string
from .results import CheckResult, CheckStatus

CHECK_ID = "rfp.read"
SUPPORTED = (".docx", ".xlsx", ".pdf")
MAX_BYTES = 30 * 1024 * 1024
MAX_UNPACKED = 200 * 1024 * 1024
MAX_PAGES = 300
MAX_CELLS = 50_000

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_OLE = bytes.fromhex("d0cf11e0a1b11ae1")  # an encrypted .docx or .xlsx is an OLE file, not a zip
_PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".emf", ".wmf", ".svg", ".webp", ".ico")
_NOTHING_TO_READ = re.compile(r"docprops/thumbnail\.|.*/fonts/|xl/printersettings/|.*\.(odttf|ttf|fntdata)$")
_DATE_FORMAT_IDS = frozenset((*range(14, 23), 45, 46, 47))
_PROTECTED = "the file is password-protected or not a valid {kind} file"


class _Refused(ValueError):
    """A file that is not read; the message holds nothing of it."""


def _safe(text: str) -> str:
    """Text of the firm cannot look like a mark of this module."""
    return text.replace("<!--", "<! --")


def _mark(what: str) -> str:
    return f"<!-- {what} -->"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


class _Unread:
    def __init__(self) -> None:
        self.items: list[str] = []
        self._counts: dict[str, int] = {}

    def add(self, kind: str) -> None:
        self._counts[kind] = self._counts.get(kind, 0) + 1
        self.items.append(f"{kind} {self._counts[kind]}")


# --- the zip ------------------------------------------------------------------------------------------

def _parts(path: Path, main: str) -> dict[str, bytes]:
    """The XML parts of an Office file by name; every other part as empty bytes."""
    with path.open("rb") as handle:
        if handle.read(len(_OLE)) == _OLE:
            raise _Refused(_PROTECTED.format(kind=path.suffix.lower()[1:]))
    if not zipfile.is_zipfile(path):
        raise _Refused(_PROTECTED.format(kind=path.suffix.lower()[1:]))
    with zipfile.ZipFile(path) as archive:
        items = [item for item in archive.infolist() if not item.is_dir()]
        if sum(item.file_size for item in items) > MAX_UNPACKED:  # reading never gives more than the stated size
            raise _Refused(f"the file unpacks to more than {MAX_UNPACKED // (1024 * 1024)} MB")
        if any(item.flag_bits & 1 for item in items):
            raise _Refused(_PROTECTED.format(kind=path.suffix.lower()[1:]))
        parts: dict[str, bytes] = {}
        for item in items:
            if item.filename in parts:
                raise _Refused("the file holds two parts of one name")
            is_xml = item.filename.lower().endswith((".xml", ".rels", ".vml"))
            parts[item.filename] = archive.read(item) if is_xml else b""
    if main not in parts:
        raise _Refused(f"not a valid {path.suffix.lower()[1:]} file")
    return parts


def _xml(data: bytes) -> ElementTree.Element:
    if any("<!DOCTYPE".encode(code) in data for code in ("utf-8", "utf-16-le", "utf-16-be")):
        raise _Refused("the file holds a document type definition, which no Office file has")
    return ElementTree.fromstring(data)


def _rels(parts: dict[str, bytes], name: str) -> list[tuple[str, str, bool]]:
    """(type, target as a part name, external) of the links of one part."""
    folder, _, file = name.rpartition("/")
    data = parts.get(f"{folder}/_rels/{file}.rels")
    if not data:
        return []
    found = []
    for element in _xml(data):
        external = element.get("TargetMode") == "External"
        target = element.get("Target", "")
        if not external:
            target = target.lstrip("/") if target.startswith("/") else posixpath.normpath(f"{folder}/{target}")
        found.append((element.get("Type", "").rsplit("/", 1)[-1], target, external))
    return found


def _other_parts(parts: dict[str, bytes], unread: _Unread) -> None:
    chunks = set()
    for name in [n for n in parts if n.endswith(".xml")]:
        for kind, target, external in _rels(parts, name):
            if external and kind != "hyperlink":
                unread.add("linked file")
            elif kind == "aFChunk":
                chunks.add(target)
    for name in sorted(parts):
        lower = name.lower()
        if _NOTHING_TO_READ.match(lower):
            continue
        if name in chunks or not lower.endswith((".xml", ".rels", ".vml")):
            unread.add("picture" if lower.endswith(_PICTURES) else "embedded file")


def _drawing_blocks(parts: dict[str, bytes], pattern: str, mark: str) -> list[str]:
    """Texts of drawings, charts and diagrams."""
    blocks, seen = [], set()
    for name in sorted(n for n in parts if re.fullmatch(pattern, n)):
        root = _xml(parts[name])
        texts = ["".join(e.text or "" for e in p.iter() if _local(e.tag) == "t")
                 for p in root.iter() if _local(p.tag) == "p"]
        texts += [e.text or "" for e in root.iter() if _local(e.tag) == "v"]
        text = "\n".join(_safe(t.strip()) for t in texts if t.strip())
        if text and text not in seen:
            seen.add(text)
            blocks += [_mark(mark), text]
    return blocks


# --- Word ---------------------------------------------------------------------------------------------

class _Paragraph:
    def __init__(self) -> None:
        self.text: list[str] = []
        self.inserted: list[str] = []
        self.deleted: list[str] = []
        self.alternative: list[str] = []
        self.boxes: list[ElementTree.Element] = []
        self.hidden = self.control = False

    def add(self, text: str, state: str) -> None:
        if state == "deleted":
            self.deleted.append(text)
            return
        self.text.append(text)
        if state == "inserted":
            self.inserted.append(text)

    def walk(self, element: ElementTree.Element, state: str = "") -> None:
        for child in element:
            name = _local(child.tag)
            if name in ("pPr", "rPr", "instrText", "delInstrText"):
                continue
            if name == "t":
                self.add(child.text or "", state)
            elif name == "delText":
                self.add(child.text or "", "deleted")
            elif name in ("tab", "ptab", "br", "cr"):
                self.add(" ", state)
            elif name == "noBreakHyphen":
                self.add("-", state)
            elif name in ("footnoteReference", "endnoteReference"):
                self.add(f"[{name.removesuffix('Reference')} {child.get(f'{_W}id', '?')}]", state)
            elif name == "txbxContent":
                self.boxes.append(child)
            else:
                if name == "r" and _is_hidden(child):
                    self.hidden = True
                if name == "sdt":
                    self.control = True
                if name in ("docPr", "shape"):
                    self.alternative += [child.get(key) for key in ("title", "descr", "alt") if child.get(key)]
                if name == "textpath" and child.get("string"):
                    self.alternative.append(child.get("string"))
                self.walk(child, {"ins": "inserted", "moveTo": "inserted", "del": "deleted",
                                  "moveFrom": "deleted"}.get(name, state))


def _is_hidden(run: ElementTree.Element) -> bool:
    """Vanished or white text that holds something."""
    props = run.find(f"{_W}rPr")
    if props is None or not any((t.text or "").strip() for t in run.iter(f"{_W}t")):
        return False
    vanish = props.find(f"{_W}vanish")
    if vanish is not None and vanish.get(f"{_W}val") not in ("0", "false", "off"):
        return True
    color = props.find(f"{_W}color")
    return color is not None and color.get(f"{_W}val", "").upper() == "FFFFFF"


def _paragraph(element: ElementTree.Element) -> list[str]:
    found = _Paragraph()
    found.walk(element)
    blocks = []
    text = _safe("".join(found.text).strip())
    if text:
        style = element.find(f"{_W}pPr/{_W}pStyle")
        style_name = style.get(f"{_W}val", "") if style is not None else ""
        level = re.fullmatch(r"(?:Heading|Nagwek)([1-6])", style_name, re.IGNORECASE)
        if style_name == "Title":
            text = f"# {text}"
        elif level:
            text = f"{'#' * int(level.group(1))} {text}"
        elif element.find(f"{_W}pPr/{_W}numPr") is not None:
            text = f"- {text}"
        blocks.append(text)
    for flag, mark in ((found.hidden, "hidden text"), (found.control, "content control")):
        if flag:
            blocks.append(_mark(mark))
    for words, mark in ((found.inserted, "inserted"), (found.deleted, "deleted")):
        joined = _safe("".join(words).strip())
        if joined:
            blocks.append(f"{_mark(mark)} {joined}")
    for words in dict.fromkeys(found.alternative):
        blocks.append(f"{_mark('alternative text')} {_safe(words)}")
    seen = set()
    for box in found.boxes:  # a drawing and its copy for old programs hold the same box
        inner = "\n\n".join(_blocks(box))
        if inner and inner not in seen:
            seen.add(inner)
            blocks += [_mark("text box"), inner]
    return blocks


def _table(element: ElementTree.Element) -> str:
    rows = []
    for row in _children(element, f"{_W}tr"):
        cells = [" ".join(" ".join(_blocks(cell)).split()).replace("|", "\\|")
                 for cell in _children(row, f"{_W}tc")]
        if any(cells):
            rows.append(cells)
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    lines = []
    for number, row in enumerate(rows):
        lines.append("| " + " | ".join(row + [""] * (width - len(row))) + " |")
        if number == 0:
            lines.append("| " + " | ".join(["---"] * width) + " |")
    return "\n".join(lines)


def _blocks(element: ElementTree.Element) -> list[str]:
    """The paragraphs and tables under `element`, in their order."""
    blocks: list[str] = []
    for child in element:
        name = _local(child.tag)
        if child.tag == f"{_W}p":
            blocks += _paragraph(child)
        elif child.tag == f"{_W}tbl":
            table = _table(child)
            blocks += [table] if table else []
        else:
            inner = _blocks(child)
            blocks += [_mark("content control"), *inner] if name == "sdt" and inner else inner
    return blocks


def _docx(path: Path, unread: _Unread) -> list[str]:
    parts = _parts(path, "word/document.xml")
    blocks = _blocks(_xml(parts["word/document.xml"]))
    for kind, mark in (("header", "header"), ("footer", "footer")):
        for name in sorted(n for n in parts if re.fullmatch(rf"word/{kind}[0-9]*\.xml", n)):
            inner = _blocks(_xml(parts[name]))
            blocks += [_mark(mark), *inner] if inner else []
    for kind in ("footnote", "endnote", "comment"):
        data = parts.get(f"word/{kind}s.xml")
        for note in _xml(data) if data else ():
            if note.get(f"{_W}type") not in (None, "normal"):
                continue
            inner = _blocks(note)
            label = kind if kind == "comment" else f"{kind} {note.get(f'{_W}id', '?')}"
            blocks += [_mark(label), *inner] if inner else []
    blocks += _drawing_blocks(parts, r"word/(charts|diagrams)/[^/]+\.xml", "drawing")
    _other_parts(parts, unread)
    return blocks


# --- Excel --------------------------------------------------------------------------------------------

def _styles(data: bytes | None) -> list[tuple[str, bool]]:
    """(number format, is a date) of every cell style."""
    if not data:
        return []
    root = _xml(data)
    cells = root.find(f"{_S}cellXfs")
    ids = [e.get("numFmtId", "0") for e in cells] if cells is not None else []
    found = []
    for number, code in zip(ids, _formats(root)):
        rest = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code).lower()
        is_date = number.isdigit() and int(number) in _DATE_FORMAT_IDS or "y" in rest or "d" in rest
        found.append((code, is_date))
    return found


def _number(value: str, style: tuple[str, bool]) -> str:
    """A stored number as the reader of the sheet sees it, with the words of its format (the currency)."""
    code, is_date = style
    try:
        number = Decimal(value)
        if not number.is_finite() or abs(number.adjusted()) > 18:
            return value  # written out it could take a megabyte of digits
        if is_date and 0 < number < 2_958_466:
            moment = datetime(1899, 12, 30) + timedelta(days=float(number))
            return moment.date().isoformat() if number == int(number) else moment.isoformat(" ", "minutes")
        if number.as_tuple().exponent < -6:  # noise of binary fractions
            value = format(number.quantize(Decimal("0.000001")).normalize(), "f")
        return _shown_numbers(value, code)[0]
    except (InvalidOperation, OverflowError):
        return value


def _cell_text(cell: ElementTree.Element, strings: list[str], styles: list[tuple[str, bool]]) -> str:
    kind, value = cell.get("t", "n"), cell.findtext(f"{_S}v") or ""
    formula = cell.find(f"{_S}f")
    if kind == "inlineStr":
        return _string(cell.find(f"{_S}is"))
    if not value:
        if formula is None:
            return ""
        return f"[formula without a stored value: ={formula.text or '(shared)'}]"
    if kind == "s":
        return strings[int(value)] if value.isdigit() and int(value) < len(strings) else ""
    if kind == "b":
        return "TRUE" if value == "1" else "FALSE"
    if kind == "n":
        style = cell.get("s", "0")
        return _number(value, styles[int(style)] if style.isdigit() and int(style) < len(styles) else ("", False))
    return value


def _column(reference: str) -> tuple[str, int]:
    letters = re.match(r"[A-Z]*", reference).group()
    number = 0
    for letter in letters:
        number = number * 26 + ord(letter) - ord("A") + 1
    return letters, number


def _sheet(root: ElementTree.Element, strings: list[str], styles: list[tuple[str, bool]], filled: list[int]) -> str:
    hidden = [(int(c.get("min", "0")), int(c.get("max", "0"))) for c in root.iter(f"{_S}col")
              if c.get("hidden") in ("1", "true") or c.get("width") == "0"]
    lines = []
    for position, row in enumerate(root.iter(f"{_S}row"), 1):
        number = row.get("r", str(position))
        cells = []
        for cell in row.findall(f"{_S}c"):
            if cell.find(f"{_S}v") is None and cell.find(f"{_S}f") is None and cell.find(f"{_S}is") is None:
                continue
            filled[0] += 1
            if filled[0] > MAX_CELLS:
                raise _Refused(f"the workbook holds more than {MAX_CELLS} filled cells")
            text = " ".join(_safe(_cell_text(cell, strings, styles)).split()).replace("|", "\\|")
            if not text:
                continue
            letters, index = _column(cell.get("r", ""))
            note = " (hidden column)" if any(low <= index <= high for low, high in hidden) else ""
            cells.append(f"{letters or '?'}{note}: {text}")
        if cells:
            mark = f" {_mark('hidden row')}" if row.get("hidden") in ("1", "true") else ""
            lines.append(f"{number} | {' | '.join(cells)}{mark}")
    return "\n".join(lines)


def _comments(root: ElementTree.Element) -> list[str]:
    found = []
    for element in root.iter():
        name = _local(element.tag)
        if name not in ("comment", "threadedComment"):
            continue
        text = "".join(e.text or "" for e in element.iter() if _local(e.tag) in ("t", "text")).strip()
        if text:
            found.append(f"{_mark('comment')} {element.get('ref', '?')}: {_safe(' '.join(text.split()))}")
    return found


def _xlsx(path: Path, unread: _Unread) -> list[str]:
    parts = _parts(path, "xl/workbook.xml")
    links = {e.get("Id"): e.get("Target", "") for e in _xml(parts.get("xl/_rels/workbook.xml.rels") or b"<a/>")}
    shared = parts.get("xl/sharedStrings.xml")
    strings = [_string(e) for e in _xml(shared)] if shared else []
    styles = _styles(parts.get("xl/styles.xml"))
    sheets, filled, blocks, read = [], [0], [], set()
    for sheet in _xml(parts["xl/workbook.xml"]).iter(f"{_S}sheet"):
        target = next((links.get(v, "") for k, v in sheet.attrib.items() if k.endswith("}id")), "")
        name = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
        sheets.append((sheet.get("name", ""), sheet.get("state", "visible") != "visible", name))
    for name in sorted(parts):  # a sheet the workbook does not list
        if re.fullmatch(r"xl/worksheets/[^/]+\.xml", name) and name not in {s[2] for s in sheets}:
            sheets.append(("not listed", True, name))
    for title, is_hidden, name in sheets:
        heading = f"sheet: {' '.join(title.split()).replace('-->', '->')}{' (hidden)' if is_hidden else ''}"
        blocks.append(_mark(_safe(heading)))
        if name not in parts:
            continue
        root = _xml(parts[name])
        table = _sheet(root, strings, styles, filled)
        blocks += [table] if table else []
        for element in root.iter():
            kind = _local(element.tag)
            if re.fullmatch(r"(odd|even|first)(Header|Footer)", kind):
                text = re.sub(r'&"[^"]*"|&K[0-9A-Fa-f]{6}|&[0-9]+|&[A-Z]', " ", element.text or "").strip()
                if text:
                    blocks.append(f"{_mark(kind[-6:].lower())} {_safe(' '.join(text.split()))}")
        for _, target, external in _rels(parts, name):
            if not external and re.search(r"comment", target, re.IGNORECASE) and target in parts:
                read.add(target)
                blocks += _comments(_xml(parts[target]))
    for name in sorted(parts):
        if re.fullmatch(r"xl/(comments[^/]*|comments/[^/]+|threadedComments/[^/]+)\.xml", name) and name not in read:
            blocks += _comments(_xml(parts[name]))
    blocks += _drawing_blocks(parts, r"xl/(drawings|charts|diagrams)/[^/]+\.xml", "drawing")
    _other_parts(parts, unread)
    return blocks


# --- PDF ----------------------------------------------------------------------------------------------

def _pdf(path: Path, unread: _Unread) -> list[str]:
    import pymupdf

    with pymupdf.open(str(path)) as doc:
        if doc.needs_pass:
            raise _Refused(_PROTECTED.format(kind="pdf"))
        if not doc.is_pdf or doc.page_count == 0:
            raise _Refused("not a valid pdf file")
        if doc.page_count > MAX_PAGES:
            raise _Refused(f"the file has more than {MAX_PAGES} pages")
        blocks, pictures, attached = [], set(), doc.embfile_count()
        flags = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_MEDIABOX_CLIP  # also text placed outside the page
        for number, page in enumerate(doc, 1):
            text = _safe(page.get_text("text", flags=flags).strip())
            blocks.append(_mark(f"page: {number}"))
            if text:
                blocks.append(text)
            else:
                unread.items.append(f"page {number} has no text")
            for annot in page.annots():
                attached += annot.type[0] == pymupdf.PDF_ANNOT_FILE_ATTACHMENT
                words = (annot.info.get("content") or "").strip()
                if words:
                    blocks.append(f"{_mark('annotation')} {_safe(words)}")
            for field in page.widgets():
                value = str(field.field_value or "").strip()
                if value and value != "Off":
                    blocks.append(f"{_mark('form field')} {_safe(value)}")
            pictures.update(image[0] for image in page.get_images())  # a logo on every page is one picture
        for _ in pictures:
            unread.add("picture")
        for _ in range(attached):
            unread.add("embedded file")
    return blocks


# --- the whole file -----------------------------------------------------------------------------------

def _extract(path: Path) -> tuple[str, list[str]]:
    unread = _Unread()
    reader = {".docx": _docx, ".xlsx": _xlsx, ".pdf": _pdf}[path.suffix.lower()]
    blocks = reader(path, unread)
    return "\n\n".join(blocks).rstrip() + "\n", unread.items


def _writes_tracked_folder(out: Path, root: Path) -> bool:
    if not out.is_relative_to(root):
        return False
    parts = out.relative_to(root).parts
    return bool(parts) and parts[0].casefold() in ("sources", "raw")


def read_document(path: Path, out: Path, root: Path, *, allow_download: bool = False,
                  ner_factory=SubprocessNer) -> tuple[Path | None, list[str], list[CheckResult]]:
    """Read `path` (.docx, .xlsx or .pdf) and write its text, masked by `privacy.level`, to `out`.

    Returns the written file (None when nothing was written), what could not be read and the results. `out` is a file
    outside `sources/` and `raw/`; the caller puts it in a folder git ignores."""
    def error(message: str, status: CheckStatus = CheckStatus.ERROR):
        return None, [], [CheckResult(CHECK_ID, status, message, None)]

    root = Path(root).resolve()
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        return error(str(exc))
    if cfg.privacy_mode == "never":
        return None, [], never_result()
    path, out = Path(path).resolve(), Path(out).resolve()
    if _writes_tracked_folder(out, root) or out == path:
        return error("the text of a document is never written to sources/ or raw/")
    if path.suffix.lower() not in SUPPORTED:
        return error(f"only {', '.join(SUPPORTED)} files are read")
    if not path.is_file():
        return error("input file not found")
    try:
        if path.stat().st_size > MAX_BYTES:
            raise _Refused(f"the file is larger than {MAX_BYTES // (1024 * 1024)} MB")
        text, unread = _extract(path)
    except _Refused as exc:
        return error(str(exc))
    except Exception as exc:  # library errors are many and may quote the file
        return error(f"cannot read the file ({type(exc).__name__})")

    work = None
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".read-", dir=out.parent))  # beside `out`: ignored by git as it is
        plain, masked = work / "plain.md", work / "masked.md"
        plain.write_bytes(text.encode("utf-8", errors="replace"))
        results = apply_level(plain, masked, cfg.privacy_level, root, cfg, allow_download, ner_factory,
                              quarantine=False)
        if any(r.status in (CheckStatus.ERROR, CheckStatus.FAILED) for r in results):
            return None, unread, [CheckResult(r.check_id, r.status, r.message, None) for r in results]
        os.replace(masked, out)
    except OSError as exc:
        return error(f"file operation failed ({type(exc).__name__})")
    finally:
        if work is not None:
            shutil.rmtree(work, ignore_errors=True)
    results = [CheckResult(r.check_id, r.status, r.message, show(out, root)) for r in results]
    if unread:
        results.append(CheckResult(CHECK_ID, CheckStatus.UNVERIFIED, f"{len(unread)} thing(s) could not be read",
                                   show(out, root)))
    else:
        results.append(CheckResult(CHECK_ID, CheckStatus.PASSED, "the whole document was read", show(out, root)))
    return out, unread, results
