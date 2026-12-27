"""The owner's own Word file as letterhead of an offer.

The file comes from outside. It is never changed, its text is data, and a copy is taken only after it passed the
refusals below. `python-docx` and `lxml` are imported inside the functions, so that this module loads without them.
No message holds the name or the text of the owner's file.
"""
from __future__ import annotations

import copy
import hashlib
import io
import os
import posixpath
import re
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from .estimate_rates import protected_path
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded

if TYPE_CHECKING:
    from docx.document import Document

CHECK_ID = "offer.letterhead"
MAX_BYTES = 20 * 1024 * 1024
_MAX_UNPACKED = 200 * 1024 * 1024
_FOLDER = (".zavisha", "estimate", "offers")
_MARKER = "{{offer}}"

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_MAIN_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
_FRAME_TYPES = ("wordprocessingml.header+xml", "wordprocessingml.footer+xml")

_BIBLIOGRAPHY = "{http://schemas.openxmlformats.org/officeDocument/2006/bibliography}Sources"
_STORE_PROPERTIES = "{http://schemas.openxmlformats.org/officeDocument/2006/customXml}datastoreItem"

_MACROS = "it has macros"
_EMBEDDED = "it has embedded files"
_CUSTOM_XML = "it has custom XML parts (Word: File, Info, Check for Issues, Inspect Document removes them)"
_COMMENTS = "it has comments; delete them and save the file again"
_TRACKED = "it has tracked changes; accept or reject them and save the file again"
_OUTSIDE = ("it has links to outside content (a linked picture, template or file, or a link in the text); "
            "only plain web and mail links in the header or footer may stay")
_NOT_DOCX = "it is not a .docx document (or it is protected by a password)"
_UNREADABLE = "it cannot be read as a Word document; open it in Word and save it again"

_RELATION_REASONS = {"vbaProject": _MACROS, "oleObject": _EMBEDDED, "package": _EMBEDDED, "aFChunk": _EMBEDDED,
                     "control": _EMBEDDED, "customXml": _CUSTOM_XML}
_TRACKED_TAGS = frozenset({"ins", "del", "moveFrom", "moveTo", "cellIns", "cellDel", "cellMerge"})
_COMMENT_TAGS = frozenset({"comment", "commentReference", "commentRangeStart"})
_OUTSIDE_FIELD_RE = re.compile(r"\s*(DDE|DDEAUTO|INCLUDETEXT|INCLUDEPICTURE|LINK|IMPORT|DATABASE|RD)\b", re.IGNORECASE)

_PLAIN_NAMES = ("Title", "Heading 1", "Heading 2", "Heading 3", "Heading 4", "Heading 5", "Table Grid")
_LIST_NAMES = tuple(f"{kind}{level}" for kind in ("List Bullet", "List Number") for level in ("", " 2", " 3"))


def letterhead_path(root: Path, slug: str, number: int) -> Path:
    return Path(root).joinpath(*_FOLDER, f"{slug}-r{number}-letterhead.docx")


def letterhead_digest(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# --- where the offer goes -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Anchor:
    """Where the new blocks go: before the paragraph `{{offer}}`, which is then removed, or at the end."""

    marker: object | None = None  # the `w:p` element of `{{offer}}`
    kept: tuple = field(default=(), repr=False)  # the body paragraphs the file had, without the marker

    def move(self, document: Document, first_new: object) -> None:
        """Put `first_new` (a paragraph or table added at the end of the body) and all blocks after it in their
        place. Call once, after the writing; the section settings stay last."""
        if self.marker is None:
            return
        block = getattr(first_new, "_element", first_new)
        blocks = []
        while block is not None and block.tag != f"{{{_W}}}sectPr":
            blocks.append(block)
            block = block.getnext()
        if self.marker in blocks or self.marker.getparent() is not document.element.body:
            raise ValueError("the first new block must come after the place of the offer")
        for block in blocks:
            self.marker.addprevious(block)
        properties = self.marker.find(f"{{{_W}}}pPr")
        if properties is not None and properties.find(f"{{{_W}}}sectPr") is not None:
            for child in list(self.marker):  # it ends a section: the paragraph stays, empty
                if child is not properties:
                    self.marker.remove(child)
        else:
            self.marker.getparent().remove(self.marker)


def _paragraph_text(paragraph) -> str:
    parts = []
    for node in paragraph.iter(f"{{{_W}}}t", f"{{{_W}}}tab", f"{{{_W}}}br", f"{{{_W}}}noBreakHyphen"):
        if next(node.iterancestors(f"{{{_W}}}p"), None) is not paragraph:
            continue  # a text box inside: its paragraphs are listed on their own
        name = node.tag.rsplit("}", 1)[1]
        parts.append((node.text or "") if name == "t" else "-" if name == "noBreakHyphen" else " ")
    return "".join(parts).strip()


def kept_text(document: Document, anchor: Anchor) -> tuple[str, ...]:
    """The paragraphs of the body that will stay, also when the offer is already written."""
    return tuple(text for paragraph in anchor.kept if (text := _paragraph_text(paragraph)))


def open_document(path: Path | None) -> tuple[Document, Anchor]:
    """The document to write the offer into; `path` is a letterhead that passed `take_letterhead`, None the plain
    look."""
    return _open(None if path is None else Path(path).read_bytes())


def _open(data: bytes | None) -> tuple[Document, Anchor]:
    import docx

    document = docx.Document() if data is None else docx.Document(io.BytesIO(data))
    for ident, relation in list(document.part.rels.items()):  # who commented and changed: accounts and addresses
        if relation.reltype.endswith("/relationships/people"):
            del document.part.rels[ident]
    _complete(document)
    body = document.element.body
    marker = next((p for p in body.iterchildren(f"{{{_W}}}p") if _paragraph_text(p) == _MARKER), None)
    kept = tuple(p for p in body.iter(f"{{{_W}}}p")
                 if p is not marker and next(p.iterancestors(_MC_FALLBACK), None) is None)
    return document, Anchor(marker, kept)


# --- what the file lacks --------------------------------------------------------------------------------

def _complete(document) -> None:
    """Add what the writer uses and the file lacks, from the plain look of `python-docx`."""
    import docx

    plain = docx.Document()
    styles = document.styles.element
    template = {style.styleId: style for style in plain.styles.element.style_lst}
    by_name = {(style.name_val or "").lower(): style for style in styles.style_lst}

    def add(source):
        name = source.name_val.lower()
        if name in by_name:
            return by_name[name]
        style = copy.deepcopy(source)
        ids = {other.styleId for other in styles.style_lst}
        ident, number = source.styleId, 1
        while ident in ids:
            number += 1
            ident = f"{source.styleId}{number}"
        style.styleId = ident
        if any(other.type == style.type and other.default for other in styles.style_lst):
            style.attrib.pop(f"{{{_W}}}default", None)
        for numbering in style.findall(f"{{{_W}}}pPr/{{{_W}}}numPr"):
            numbering.getparent().remove(numbering)  # its ids belong to the plain look
        styles.append(style)
        by_name[name] = style
        for tag in ("basedOn", "next", "link"):
            reference = style.find(f"{{{_W}}}{tag}")
            if reference is None:
                continue
            other = template.get(reference.get(f"{{{_W}}}val"))
            found = None if other is None else (add(other) if tag == "basedOn" else by_name.get(other.name_val.lower()))
            if found is None:
                style.remove(reference)
            else:
                reference.set(f"{{{_W}}}val", found.styleId)
        return style

    sources = {(style.name_val or "").lower(): style for style in template.values()}
    if not any(style.get(f"{{{_W}}}type") == "paragraph" and style.default for style in styles.style_lst):
        add(sources["normal"]).default = True
    for wanted in (*_PLAIN_NAMES, *_LIST_NAMES):
        source = sources[wanted.lower()]
        found = by_name.get(wanted.lower())
        if found is None:
            add(source)
        else:
            found.name_val = source.name_val  # python-docx finds built-in styles only by this spelling
    _number_lists(document, plain, sources, by_name)
    _page(document, plain)


def _numbering(document):
    """The numbering part, made when there is none: `python-docx` cannot make one."""
    from docx.opc.constants import CONTENT_TYPE, RELATIONSHIP_TYPE
    from docx.opc.packuri import PackURI
    from docx.oxml import parse_xml
    from docx.parts.numbering import NumberingPart

    part = document.part
    try:
        return part.part_related_by(RELATIONSHIP_TYPE.NUMBERING).element
    except KeyError:
        name = PackURI("/word/numbering.xml")
        if any(other.partname == name for other in part.package.iter_parts()):
            name = part.package.next_partname("/word/numbering%d.xml")
        numbering = NumberingPart(name, CONTENT_TYPE.WML_NUMBERING, parse_xml(f'<w:numbering xmlns:w="{_W}"/>'),
                                  part.package)
        part.relate_to(numbering, RELATIONSHIP_TYPE.NUMBERING)
        return numbering.element


def _number_lists(document, plain, sources: dict, by_name: dict) -> None:
    """Give every list style a numbering of its own that the writer can use."""
    numbering = _numbering(document)
    by_id = {style.styleId: style for style in document.styles.element.style_lst}

    def abstract_ids():
        return {int(a.get(f"{{{_W}}}abstractNumId")) for a in numbering.findall(f"{{{_W}}}abstractNum")}

    def own(style):
        properties = style.pPr
        return None if properties is None or properties.numPr is None or properties.numPr.numId is None \
            else properties.numPr

    def usable(num_pr, numbered: bool) -> bool:
        ident = num_pr.numId.val
        if not any(num.numId == ident and num.abstractNumId.val in abstract_ids() for num in numbering.num_lst):
            return False
        # The writer starts a numbered list at level 0, so a style of a deeper level would lose its indent.
        return not numbered or num_pr.ilvl is None or num_pr.ilvl.val == 0

    for wanted in _LIST_NAMES:
        style = by_name[wanted.lower()]
        numbered = wanted.startswith("List Number")
        parent, seen, num_pr = style, set(), None
        while parent is not None and parent.styleId not in seen and num_pr is None:
            seen.add(parent.styleId)
            num_pr = own(parent)
            parent = by_id.get(parent.basedOn_val) if parent.basedOn_val else None
        if num_pr is not None and usable(num_pr, numbered):
            if own(style) is None:
                properties = style.get_or_add_pPr()
                if properties.numPr is not None:
                    properties.remove(properties.numPr)
                properties._insert_numPr(copy.deepcopy(num_pr))
            continue

        source = plain.part.numbering_part.element
        abstract_id = source.num_having_numId(sources[wanted.lower()].pPr.numPr.numId.val).abstractNumId.val
        abstract = copy.deepcopy(source.xpath(f'./w:abstractNum[@w:abstractNumId="{abstract_id}"]')[0])
        new_id = max(abstract_ids(), default=-1) + 1
        abstract.set(f"{{{_W}}}abstractNumId", str(new_id))
        for unique in abstract.findall(f"{{{_W}}}nsid"):
            abstract.remove(unique)  # a shared one would join two lists in Word
        for reference in abstract.iter(f"{{{_W}}}pStyle"):
            reference.set(f"{{{_W}}}val", style.styleId)
        if numbering.num_lst:
            numbering.num_lst[0].addprevious(abstract)
        else:
            numbering.append(abstract)
        num = numbering.add_num(new_id)
        properties = style.get_or_add_pPr()
        if properties.numPr is not None:
            properties.remove(properties.numPr)
        properties.get_or_add_numPr().get_or_add_numId().val = num.numId


def _page(document, plain) -> None:
    """A table needs the width of the page: take what is missing from the plain look."""
    document.element.body.get_or_add_sectPr()
    section, source = document.sections[-1], plain.sections[0]
    for name in ("page_width", "page_height", "left_margin", "right_margin", "top_margin", "bottom_margin"):
        if getattr(section, name) is None:
            setattr(section, name, getattr(source, name))


# --- taking the file ------------------------------------------------------------------------------------

class _Refused(Exception):
    """Why a file is not taken."""


def _xml(data: bytes):
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        root = etree.fromstring(data, parser)
    except etree.XMLSyntaxError:
        raise _Refused(_UNREADABLE) from None
    if root.getroottree().docinfo.doctype:
        raise _Refused(_UNREADABLE)
    return root


def _inspect(data: bytes) -> None:
    """Raise `_Refused` for a file that must not become a letterhead."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError):
        raise _Refused(_NOT_DOCX) from None
    with archive:
        entries = [info for info in archive.infolist() if not info.is_dir()]
        if sum(info.file_size for info in entries) > _MAX_UNPACKED:
            raise _Refused("it is too large when unpacked")
        for info in entries:
            name = info.filename.lower()
            if "vbaproject" in name:
                raise _Refused(_MACROS)
            if name.startswith(("word/embeddings/", "word/activex/")):
                raise _Refused(_EMBEDDED)
        try:
            parts = {info.filename: archive.read(info) for info in entries}
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError):
            raise _Refused(_UNREADABLE) from None

    stores = _empty_bibliographies(parts)

    if "[Content_Types].xml" not in parts or "_rels/.rels" not in parts:
        raise _Refused(_NOT_DOCX)
    defaults, overrides = {}, {}
    for entry in _xml(parts["[Content_Types].xml"]).iterchildren("{*}Default", "{*}Override"):
        kind = entry.get("ContentType", "")
        if "macroenabled" in kind.lower() or "vbaproject" in kind.lower():
            raise _Refused(_MACROS)
        if entry.get("PartName") is None:
            defaults[entry.get("Extension", "").lower()] = kind
        else:
            overrides[entry.get("PartName").lstrip("/")] = kind

    def content_type(name: str) -> str:
        return overrides.get(name) or defaults.get(name.rsplit(".", 1)[-1].lower(), "")

    mains = [posixpath.normpath(r.get("Target", "")).lstrip("/")
             for r in _xml(parts["_rels/.rels"]).iterchildren("{*}Relationship")
             if r.get("Type", "").endswith("/officeDocument")]
    if not mains or any(content_type(name) != _MAIN_TYPE for name in mains):
        raise _Refused("it is not a .docx document: it is a template or another kind of Office file")

    for name, content in parts.items():
        if name.endswith(".rels"):
            _inspect_relations(name, _xml(content), content_type, stores)
        elif name.lower().endswith(".xml") or content_type(name).endswith("xml"):
            _inspect_part(_xml(content))


def _empty_bibliographies(parts: dict[str, bytes]) -> set[str]:
    """Word puts an empty list of sources into most documents. It is the only custom XML that may stay: return the
    names of such lists, and refuse any other custom XML."""
    stores = set()
    for name, content in parts.items():
        lower = name.lower()
        if not lower.startswith("customxml/"):
            continue
        if re.fullmatch(r"customxml/_rels/item[0-9]*\.xml\.rels", lower):
            continue
        root = _xml(content) if lower.endswith(".xml") else None
        if root is not None and re.fullmatch(r"customxml/item[0-9]*\.xml", lower) and root.tag == _BIBLIOGRAPHY \
                and not len(root) and not (root.text or "").strip():
            stores.add(name)
        elif not (root is not None and re.fullmatch(r"customxml/itemprops[0-9]*\.xml", lower)
                  and root.tag == _STORE_PROPERTIES):
            raise _Refused(_CUSTOM_XML)
    return stores


def _inspect_relations(name: str, root, content_type: Callable[[str], str], stores: set[str]) -> None:
    folder, _, file = name.rpartition("/")
    source = posixpath.join(posixpath.dirname(folder), file.removesuffix(".rels"))
    for relation in root.iterchildren("{*}Relationship"):
        kind = relation.get("Type", "").rsplit("/", 1)[-1]
        external = relation.get("TargetMode", "").lower() == "external"
        target = relation.get("Target", "")
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(folder), target)).lstrip("/")
        to_store = not external and resolved in stores
        if kind in _RELATION_REASONS and not (kind == "customXml" and to_store):
            raise _Refused(_RELATION_REASONS[kind])
        if not external:
            continue
        plain_link = (kind == "hyperlink" and content_type(source).endswith(_FRAME_TYPES)
                      and target.lower().startswith(("http://", "https://", "mailto:")))
        if not plain_link:
            raise _Refused(_OUTSIDE)


def _inspect_part(root) -> None:
    instruction: list[str] = []  # one field code may be split over several runs

    def check_field() -> None:
        if _OUTSIDE_FIELD_RE.match("".join(instruction)):
            raise _Refused(_OUTSIDE)
        instruction.clear()

    for node in root.iter(f"{{{_W}}}*"):
        tag = node.tag.rsplit("}", 1)[1]
        if tag in _COMMENT_TAGS:
            raise _Refused(_COMMENTS)
        if tag in _TRACKED_TAGS or tag.endswith("Change"):
            raise _Refused(_TRACKED)
        if tag == "altChunk":
            raise _Refused(_EMBEDDED)
        if tag == "instrText":
            instruction.append(node.text or "")
        elif tag == "fldChar":
            check_field()
        elif tag == "fldSimple" and _OUTSIDE_FIELD_RE.match(node.get(f"{{{_W}}}instr", "")):
            raise _Refused(_OUTSIDE)
    check_field()


def take_letterhead(source: Path, target: Path, run: Callable = run_bounded) -> list[CheckResult]:
    """Copy the owner's file to `target` (see `letterhead_path`) when it may be a letterhead. A refused file leaves
    `target` as it was; `source` is only read."""
    source, target = Path(source), Path(target)

    def failed(reason: str) -> list[CheckResult]:
        return [CheckResult(CHECK_ID, CheckStatus.FAILED, f"the letterhead is not taken: {reason}", target.name)]

    if target.parts[-4:-1] != _FOLDER:
        return failed("the copy belongs in .zavisha/estimate/offers/")
    if source.suffix.lower() != ".docx":
        return failed("it is not a .docx document")
    try:
        if source.stat().st_size > MAX_BYTES:
            return failed("it is over 20 MB")
        data = source.read_bytes()
    except OSError:
        return failed("the file cannot be read")
    try:
        _inspect(data)
        _open(data)
    except _Refused as refusal:
        return failed(str(refusal))
    except Exception:  # whatever python-docx says about a broken file may quote it
        return failed(_UNREADABLE)

    ignored = protected_path(target.parents[3], "/".join((*_FOLDER, target.name)), run)
    if ignored.status is not CheckStatus.PASSED:
        return failed(ignored.message)
    temporary = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.replace(temporary, target)
    except OSError:
        return failed("the copy cannot be written; close the file if it is open")
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)
    return [CheckResult(CHECK_ID, CheckStatus.PASSED, "the letterhead is copied", target.name)]
