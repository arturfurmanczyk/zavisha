"""The check of a finished file before it leaves the company.

`file_texts` reads every text a saved Word or Excel file holds, `search` compares it with the secrets of the project,
`verdict` says whether the file may be written. What is refused has no way through; what is only suspicious waits for
the user, and the code they are given holds for exactly these places. A doubt refuses or asks; it never passes. This
is a help and no guarantee: the user still reads the file.

No number, and no word of another firm, goes into a message or a `repr`.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import lru_cache
from itertools import product
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

from . import legal_brief, pii
from .config import ConfigError, load_config
from .estimate_calc import hour_totals
from .estimate_leaks import (_AMOUNT_UNITS, _CENT, _ID_OR_DATE_RE, _NUM, _ONE, _PERCENT_RE, _PLACEHOLDER_RE,
                             _QUANTITY_RE, _cost_numbers, _log_hours, _money, _patterns, _prices, _rounded,
                             _secrets, _values)
from .estimate_money import labour, other_costs
from .estimate_paths import round_files
from .estimate_people import split_code
from .estimate_rates import RATES_REL, RateSet, load_rates, rate_of
from .estimate_scenarios import scenarios, view
from .estimate_spec import Estimate, Range, load_estimate, parse_number, parse_range
from .knowledge_checks import ID_PREFIXES
from .legal_brief import Term
from .legal_export import _ANY_GAP, _pattern, similar_places
from .results import CheckResult, CheckStatus
from .work_log_spec import load_all

CHECK_ID = "outgoing.check"
UNDECIDED = ("refuse", "ignore")

# kind of a finding -> what the user reads
KINDS = {
    "amount": "a known rate, an amount computed from rates or a price of the own estimate",
    "amount-alone": "a number equal to a known rate or own amount, without a currency",
    "other-amount": "an amount of money",
    "other-price": "a price of another firm",
    "other-price-alone": "a number equal to a price of another firm, without a currency",
    "hours": "a number equal to own hours or to hours of another firm, given as time",
    "id": "an internal id",
    "id-like": "a code that looks like an internal id",
    "path": "a path of the project or of a computer",
    "path-like": "text that looks like a path of the project",
    "leftover": "a placeholder or a comment that was left over",
    "personal-data": "personal data",
    "personal-data-like": "a number that looks like personal data",
    "name": "a name that must not be in the file",
    "similar": "a word that looks like a hidden name",
    "undecided": "a name nobody decided about",
    "opener": "a word that may be a name or may only open a sentence",
    "other-firm": "the name or the letter of another firm",
    "other-firm-like": "a word that looks like the name of another firm",
    "other-firm-part": "an ordinary word that also stands in the address or the contact of another firm",
    "vendor": "the name of a firm that sent an offer; it may stay only when the reader may know that firm",
    "word": "a word to look at",
    "percent": "a percentage to look at",
    "picture": "a picture; text inside a picture is not read",
    "unread": "a part of the file that cannot be read",
}


@dataclass(frozen=True)
class Secrets:
    """What must not go out, and what may. No field that holds a value is shown by `repr`."""
    amounts: frozenset[Decimal] = field(repr=False)          # rates, computed amounts, prices of other costs
    hours: frozenset[Decimal] = field(repr=False)            # own hours: row, item, specialisation, total
    names: tuple[Term, ...] = field(repr=False)              # decisions of the user
    refused_words: tuple[str, ...] = field(default=(), repr=False)   # names and letters of other firms
    exact_words: frozenset[str] = field(default=frozenset(), repr=False)  # refused words nothing else is like
    refused_prices: frozenset[Decimal] = field(default=frozenset(), repr=False)
    allowed_ids: tuple[str, ...] = ()                        # prefixes that may go out
    allowed_amounts: frozenset[Decimal] = field(default=frozenset(), repr=False)  # win over an equal secret
    allowed_hours: frozenset[Decimal] = field(default=frozenset(), repr=False)
    asked_words: tuple[str, ...] = field(default=(), repr=False)     # whole words, any case
    asked_firms: tuple[str, ...] = field(default=(), repr=False)     # firms that may be named; a message shows none
    asked_parts: tuple[str, ...] = field(default=(), repr=False)     # as `asked_words`, but no message shows them
    asked_percents: frozenset[Decimal] = field(default=frozenset(), repr=False)
    undecided_names: str = "refuse"                          # or "ignore": names without a decision are not looked for
    root: Path | None = field(default=None, repr=False)      # the project; needed to look for undecided names
    currencies: tuple[str, ...] = ()                         # currencies of the project beside the usual ones
    no_rates_file: bool = False                              # True: no rates were there to search for; tell the user


@dataclass(frozen=True)
class Found:
    kind: str      # a key of KINDS
    place: str
    around: str    # the surroundings, the find in «»; a number reads `#`, a word of another firm `***`
    refused: bool
    mark: str = field(default="", repr=False)  # digest of the real surroundings, so that the code notices a change


# --- the secrets of a project --------------------------------------------------------------------------

def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _numbers_of(value: Range) -> tuple[Decimal, ...]:
    return value.low, value.likely, value.high


class _Unreadable(Exception):
    def __init__(self, result: CheckResult) -> None:
        super().__init__("a source cannot be read")
        self.result = result


def _all_estimates(root: Path) -> list[list[Estimate]]:
    """The rounds of every estimate; one that cannot be read stops, because its amounts would not be searched for."""
    base = root / "knowledge" / "estimates"
    found = []
    for folder in sorted(base.iterdir()) if base.is_dir() else ():
        rounds = []
        for path in round_files(folder).values():
            est = load_estimate(path)
            if isinstance(est, CheckResult):
                raise _Unreadable(CheckResult(CHECK_ID, CheckStatus.ERROR,
                                              "an estimate cannot be read, so its hours and amounts cannot be "
                                              f"searched for: {est.message}", est.location or str(path)))
            for row in est.effort:
                if row.hours() is None:
                    raise _Unreadable(CheckResult(CHECK_ID, CheckStatus.ERROR,
                                                  "hours of an estimate cannot be read, so they cannot be searched for",
                                                  f"{path}:{row.line}"))
            rounds.append(est)
        found.append(rounds)
    return found


def _views(est: Estimate) -> list[Estimate]:
    return [view(est, s.name) for s in scenarios(est)] or [est]


def _per_day(est: Estimate) -> Decimal:
    try:
        value = parse_number(_bare(est.context.get("Hours per day", "")))
    except ValueError:
        value = Decimal(8)
    return value if value > 0 else Decimal(8)


def _group_sums(est: Estimate, times=lambda code: Decimal(1)) -> list[Decimal]:
    """Sums per work item and per specialisation, with its mode and without; each row times `times(code)`."""
    sums: dict[tuple, Decimal] = {}
    for row in est.effort:
        code, factor = _bare(row.role), times(_bare(row.role))
        if factor is None:
            continue
        for index, hours in enumerate(_numbers_of(row.hours())):
            for key in {("item", _bare(row.item)), ("code", code), ("code", split_code(code)[0])}:
                sums[(*key, index)] = sums.get((*key, index), Decimal(0)) + hours * factor
    return list(sums.values())


def _own_hours(est: Estimate) -> set[Decimal]:
    found: set[Decimal] = set()
    for row in est.effort:
        for cell in (row.proposed, row.confirmed):
            try:
                found |= set(_numbers_of(parse_range(cell)))
            except ValueError:  # an empty cell; `row.hours()` can be read
                continue
    sums = []
    for shown in _views(est):
        sums += _group_sums(shown)
        sums += [value for _scope, _hours, total in hour_totals(shown) for value in _numbers_of(total)]
    days = {value / _per_day(est) for value in sums}  # a total is often said in days
    return found | set(sums) | days | {_quantized(value, Decimal("0.1")) for value in days} | {
        _quantized(value, _ONE) for value in days}


def _quantized(value: Decimal, unit: Decimal) -> Decimal:
    return (value / unit).to_integral_value(rounding=ROUND_HALF_UP) * unit


def _fits(est: Estimate, rates: RateSet) -> bool:
    return (rates.currency, rates.amounts) == (_bare(est.currency), _bare(est.context.get("Amounts", "")).lower())


def _own_amounts(est: Estimate, sets: Iterable[RateSet]) -> set[Decimal]:
    """The amounts the search of `knowledge/` does not need: rows, items, specialisations, labour alone, costs alone,
    and the rate of a day."""
    found = _cost_numbers(est)
    for rates in sets:
        for rate in rates.rates.values():
            if rate is not None:
                for hours in {_per_day(est), Decimal(8)}:
                    found |= _rounded(rate * hours, (_CENT, _ONE))
    for shown in _views(est):
        for scope, yearly in product(("first", "later", "all"), (False, True)):
            for value in _numbers_of(other_costs(shown, scope, yearly).value):
                found |= _rounded(value, _AMOUNT_UNITS)
        for rates in sets:
            if not _fits(shown, rates):
                continue
            for scope, yearly in product(("first", "later", "all"), (False, True)):
                for value in _numbers_of(labour(shown, rates, scope, yearly).value):
                    found |= _rounded(value, _AMOUNT_UNITS)
            exact = _group_sums(shown, lambda code, rates=rates: rate_of(rates, code))
            for row in shown.effort:
                rate = rate_of(rates, _bare(row.role))
                exact += [hours * rate for hours in _numbers_of(row.hours()) if rate is not None]
            for value in exact:  # rounded to the unit only: rounded further, small sums would refuse round numbers
                found |= _rounded(value, (_CENT, _ONE))
    return found


def project_secrets(root: Path) -> Secrets | CheckResult:
    """Every rate, own amount and own hours of the project: all estimates, rounds, scenarios, rate sets and work logs.

    A CheckResult when the rates file, an estimate, a work log or the configuration exists and cannot be read. Without
    a rates file the rates are empty and `no_rates_file` is set, which the caller tells the user."""
    root = Path(root)
    try:
        load_config(root)
        sets = load_rates(root)
        if isinstance(sets, CheckResult):
            return sets
        logs = load_all(root)
        if isinstance(logs, CheckResult):
            return logs
        amounts = _secrets(sets, None, None, logs)
        hours = _log_hours(logs)
        currencies = {s.currency for s in sets.values()} | {log.settings.currency for log in logs}
        for rounds in _all_estimates(root):
            old = None
            for est in rounds:
                amounts |= _secrets(sets, est, old, []) | _own_amounts(est, sets.values())
                hours |= _own_hours(est)
                currencies.add(_bare(est.currency))
                old = est
    except _Unreadable as exc:
        return exc.result
    except ConfigError:
        return CheckResult(CHECK_ID, CheckStatus.ERROR, "the configuration cannot be read", ".zavisha/config.yml")
    except Exception as exc:  # fail closed; the text of the exception may hold a rate
        return CheckResult(CHECK_ID, CheckStatus.ERROR,
                           f"the secrets of the project cannot be collected ({type(exc).__name__})")
    return Secrets(frozenset(abs(v) for v in amounts if v), frozenset(abs(v) for v in hours if v), (), root=root,
                   currencies=tuple(sorted(c for c in currencies if c)),
                   no_rates_file=not (root / RATES_REL).exists())


# --- the texts of a finished file ----------------------------------------------------------------------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_BIBLIOGRAPHY = "{http://schemas.openxmlformats.org/officeDocument/2006/bibliography}"
_NOT_TEXT = ("{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}",
             "{http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing}",
             "{urn:schemas-microsoft-com:office:excel}")  # positions and sizes written as text
# A text that says that a part could not be read. No XML text can hold the first character.
_UNREAD = "\0unread"
_PICTURE = "\0picture"
_PICTURE_SUFFIXES = frozenset((".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".emf", ".wmf", ".svg",
                               ".webp", ".ico"))
_FONT_SUFFIXES = frozenset((".odttf", ".ttf", ".fntdata"))
_BREAKS = {"tab": "\t", "ptab": "\t", "br": "\n", "cr": "\n", "noBreakHyphen": "-"}
# attributes a person can write into, or that carry a name or an address
_ATTRIBUTES = frozenset(("descr", "title", "alt", "author", "initials", "tooltip", "instr", "displayText", "caption",
                         "promptTitle", "prompt", "errorTitle", "error", "connection", "command", "displayName",
                         "userId", "altText", "altTextSummary"))
_NAMED = frozenset(("docPr", "cNvPr", "bookmarkStart", "docVar", "table", "tableColumn", "property"))
_VALUED = frozenset(("alias", "tag", "docVar", "default", "helpText", "statusText", "listItem", "sheetName",
                     "definedName", "result", "tblCaption", "tblDescription"))
_TECHNICAL_PROPERTIES = frozenset((
    "created", "modified", "lastPrinted", "revision", "TotalTime", "Pages", "Words", "Characters", "Lines",
    "Paragraphs", "Slides", "Notes", "CharactersWithSpaces", "Application", "AppVersion", "DocSecurity", "ScaleCrop",
    "LinksUpToDate", "SharedDoc", "HyperlinksChanged"))
_FIELD_WORD_RE = re.compile(r"^\s*[A-Za-z]+\b|\\\*\s*\w+|\\[a-zA-Z@#!]")
_HEADER_CODE_RE = re.compile(r'&"[^"]*"|&K[0-9A-Fa-f]{6}|&[0-9]+ ?|&[A-Za-z]')
_FORMULA_NOISE_RE = re.compile(r"'(?:[^']|'')*'!|[^\W\d]\w*!|\$?[A-Z]{1,3}\$?[0-9]+(?![\w(])|\$?[0-9]+:\$?[0-9]+"
                               r"|\$?[A-Z]{1,3}:\$?[A-Z]{1,3}|[A-Za-z][\w.]*\(|\b(?:TRUE|FALSE)\b|#[A-Z/0]+[!?]?")
Texts = list[tuple[str, str]]


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _symbol(element: ElementTree.Element) -> str:
    """The character of `w:sym`; symbol fonts keep ordinary characters in a private range."""
    try:
        code = int(element.get(f"{_W}char", ""), 16)
    except ValueError:
        return " "
    return chr(code - 0xF000) if 0xF020 <= code <= 0xF0FF else chr(code) if code < 0x110000 else " "


@dataclass
class _Paragraph:
    whole: list[str] = field(default_factory=list)      # everything but deleted text
    visible: list[str] = field(default_factory=list)    # without hidden text
    deleted: list[str] = field(default_factory=list)
    codes: list[str] = field(default_factory=list)      # instructions of fields
    inner: list[ElementTree.Element] = field(default_factory=list)  # text boxes and the like


def _collect(element: ElementTree.Element, into: _Paragraph, hidden: bool = False, top: bool = True) -> None:
    name = _local(element.tag)
    if element.tag.startswith(_NOT_TEXT) and name in ("posOffset", "align", "pctWidth", "pctHeight", "pctPosHOffset",
                                                      "pctPosVOffset"):
        return
    if not top and (name in ("txbxContent", "p") or element.tag == f"{_MC}Fallback"):
        into.inner.append(element)
        return
    if element.tag == f"{_W}r":
        vanish = element.find(f"{_W}rPr/{_W}vanish")
        hidden = hidden or vanish is not None and vanish.get(f"{_W}val", "true") not in ("0", "false", "off")
    text = _BREAKS.get(name, "") if element.tag.startswith(_W) else ""
    if element.tag == f"{_W}sym":
        text = _symbol(element)
    text += element.text or "" if len(element) == 0 or (element.text or "").strip() else ""
    if name == "delText":
        into.deleted.append(text)
    elif name in ("instrText", "delInstrText"):
        into.codes.append(text)
    elif text:
        into.whole.append(text)
        if not hidden:
            into.visible.append(text)
    for child in element:
        _collect(child, into, hidden, False)


class _WordPart:
    """The paragraphs of one part with a place a person can find: paragraph, table cell or text box."""

    def __init__(self, label: str) -> None:
        self.label, self.found = label, []
        self.paragraphs = self.tables = self.boxes = 0

    def visit(self, element: ElementTree.Element, where: str = "") -> None:
        name = _local(element.tag)
        if name == "p":
            self._paragraph(element, where)
        elif element.tag == f"{_W}tbl":
            self.tables += 1
            base = f"{where or self.label}table {self.tables}"
            row = 0
            for tr in _children(element, f"{_W}tr"):
                row += 1
                for column, tc in enumerate(_children(tr, f"{_W}tc"), 1):
                    for child in tc:
                        self.visit(child, f"{base}, row {row}, cell {column}")
        elif name == "txbxContent":
            self._box(element)
        else:
            if (element.text or "").strip() and not element.tag.startswith(_NOT_TEXT):
                self.found.append((where or f"{self.label}other text", element.text))
            for child in element:
                self.visit(child, where)

    def _box(self, element: ElementTree.Element) -> None:
        self.boxes += 1
        for child in element:
            self.visit(child, f"{self.label}text box {self.boxes}")

    def _paragraph(self, element: ElementTree.Element, where: str) -> None:
        if not where:
            self.paragraphs += 1
            where = f"{self.label}paragraph {self.paragraphs}"
        parts = _Paragraph()
        _collect(element, parts)
        whole, visible = "".join(parts.whole), "".join(parts.visible)
        self.found.append((where, visible))
        if whole != visible:
            self.found.append((f"{where}, with hidden text", whole))
        self.found.append((f"{where}, deleted text", "".join(parts.deleted)))
        self.found.append((f"{where}, field", _field_text("".join(parts.codes))))
        for inner in parts.inner:
            if _local(inner.tag) == "p":
                self.visit(inner, where)
            elif _local(inner.tag) == "txbxContent":
                self._box(inner)
            else:  # the older copy of a drawing or a symbol
                rest = _Paragraph()
                _collect(inner, rest)
                self.found.append((where, "".join(rest.whole)))
                for each in rest.inner:
                    self.visit(each, "" if _local(each.tag) == "txbxContent" else where)


def _children(element: ElementTree.Element, tag: str) -> Iterator[ElementTree.Element]:
    """Rows or cells, also inside content controls, but not those of a table inside."""
    for child in element:
        if child.tag == tag:
            yield child
        elif child.tag not in (f"{_W}tbl", f"{_W}tr", f"{_W}tc"):
            yield from _children(child, tag)


def _field_text(code: str) -> str:
    return _FIELD_WORD_RE.sub(" ", code).strip()


def _attribute_texts(root: ElementTree.Element, label: str) -> Texts:
    found = []
    for element in root.iter():
        name = _local(element.tag)
        for key, value in element.attrib.items():
            key = _local(key)
            if key == "instr":
                found.append((f"{label}field", _field_text(value)))
            elif (key in _ATTRIBUTES or key == "name" and name in _NAMED
                    or key in ("val", "value") and name in _VALUED):
                kind = {"descr": "alternative text", "alt": "alternative text", "author": "author",
                        "initials": "author", "tblCaption": "title of a table",
                        "tblDescription": "description of a table"}.get(name if key == "val" else key, f"{name} {key}")
                found.append((f"{label}{kind}", value))
            elif name == "textpath" and key == "string":
                found.append((f"{label}watermark", value))
            elif name == "lvlText" and key == "val":
                found.append((f"{label}list numbers", re.sub(r"%[0-9]", " ", value)))
            elif name == "absPath" and key == "url":
                found.append((f"{label}path of the file", value))
    return found


def _style_names(root: ElementTree.Element) -> Texts:
    """The names a person gave to styles. Word names the character form of a built-in style itself (`Title Char`)."""
    def value(style: ElementTree.Element, tag: str) -> str:
        found = style.find(f"{_W}{tag}")
        return "" if found is None else found.get(f"{_W}val", "")

    styles = {style.get(f"{_W}styleId", ""): style for style in root.iter(f"{_W}style")}
    custom = {ident for ident, style in styles.items() if style.get(f"{_W}customStyle") in ("1", "true", "on")}
    found = []
    for ident in custom:
        name, link = value(styles[ident], "name"), value(styles[ident], "link")
        if link in styles and link not in custom and re.search(r" (?:Char|Znak|Zchn)$", name):
            continue
        other = [] if ident == re.sub(r"\W", "", name) else [ident]  # Word makes the id from the name
        found += [("name of a style", each) for each in (name, value(styles[ident], "aliases"), *other)]
    return sorted(found)


class _Comments:
    """Collects the comments of an XML part: a tree leaves them out."""

    def __init__(self) -> None:
        self.found: list[str] = []

    def comment(self, text: str) -> None:
        self.found.append(text)

    def close(self) -> list[str]:
        return self.found


def _drawing_texts(root: ElementTree.Element, label: str) -> Texts:
    """Paragraphs of drawings, charts and comments, then every other text."""
    found, seen = [], set()
    for number, paragraph in enumerate(root.iter(f"{_A}p"), 1):
        seen |= set(map(id, paragraph.iter()))
        found.append((f"{label}paragraph {number}", "".join(e.text or "" for e in paragraph.iter())))
    found += [(f"{label}text", e.text) for e in root.iter()
              if id(e) not in seen and e.text and not e.tag.startswith(_NOT_TEXT)]
    return found


def _property_texts(root: ElementTree.Element, name: str) -> Texts:
    found = []
    if name == "custom.xml":
        for number, element in enumerate(root, 1):
            value = " ".join(e.text or "" for e in element.iter()).strip()
            found.append((f"custom property {number}", f"{element.get('name', '')}: {value}"))
        return found
    for element in root:
        if _local(element.tag) not in _TECHNICAL_PROPERTIES | {"HeadingPairs"}:
            found += [(f"property {_local(element.tag)}", e.text) for e in element.iter() if e.text]
    return found


def _link_texts(root: ElementTree.Element) -> Texts:
    return [("link", element.get("Target", "")) for element in root.iter() if element.get("TargetMode") == "External"]


def _custom_xml(root: ElementTree.Element, label: str) -> Texts:
    found = [(label, e.text) for e in root.iter() if e.text]
    if not root.tag.startswith(_BIBLIOGRAPHY) and _local(root.tag) != "datastoreItem":
        found += [(label, value) for e in root.iter() for value in e.attrib.values()]
    return found


# Excel ------------------------------------------------------------------------------------------------

_BUILT_IN = {**dict.fromkeys((5, 6), '"$"0'), **dict.fromkeys((7, 8), '"$"0.00'), 9: "0%", 10: "0.00%", 1: "0",
             2: "0.00", 3: "0", 4: "0.00", 37: "0", 38: "0", 39: "0.00", 40: "0.00", 41: "0", 42: '"$"0',
             43: "0.00", 44: '"$"0.00'}


def _string(element: ElementTree.Element | None) -> str:
    """The text of a string without its reading aid, however it is split into runs."""
    if element is None:
        return ""
    aids = {id(e) for aid in element.iter(f"{_S}rPh") for e in aid.iter()}
    return "".join(e.text or "" for e in element.iter(f"{_S}t") if id(e) not in aids)


def _formats(root: ElementTree.Element | None) -> list[str]:
    """The number format of every cell style."""
    if root is None:
        return []
    own = {e.get("numFmtId"): e.get("formatCode", "") for e in root.iter(f"{_S}numFmt")}
    styles = root.find(f"{_S}cellXfs")
    ids = [e.get("numFmtId", "0") for e in styles] if styles is not None else []
    return [own.get(key, _BUILT_IN.get(int(key), "") if key.isdigit() else "") for key in ids]


def _shown_numbers(value: str, code: str) -> list[str]:
    """A number as the file holds it and as the cell shows it, with the words of its number format."""
    try:
        number = Decimal(value)
    except InvalidOperation:
        return [value]
    words = "".join(re.findall(r'"([^"]*)"', code)) + " ".join(re.findall(r"\[\$([^\]\-]*)", code))
    rest = re.sub(r'"[^"]*"|\[[^\]]*\]', "", code)
    words += "".join(re.findall(r"\\(.)", rest)) + "".join(c for c in rest if c in "€£$zł")
    main = re.sub(r"\\.", "", rest).split(";")[0]
    share = "%" in main
    if share:
        number, words = number * 100, f"% {words}"
    decimals = re.search(r"[0#?]\.([0#?]+)", main)
    values = [number]
    if re.search(r"[0#]", main):
        values.append(_quantized(number, Decimal(1).scaleb(-len(decimals.group(1)) if decimals else 0)))
    values.append(_quantized(number, _CENT))
    found = []
    for each in values:
        text = format(each, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
            if re.search(r"\.[0-9]{3}$", text):  # `1.125` could be read as 1125
                text += "0"
        shown = f"{text}{words if share else ' ' + words}".strip()
        if shown not in found:
            found.append(shown)
    return found


def _formula_text(formula: str) -> str:
    """The texts, numbers and names typed into a formula, without cells, sheets and functions."""
    strings = [s.replace('""', '"') for s in re.findall(r'"((?:[^"]|"")*)"', formula)]
    rest = _FORMULA_NOISE_RE.sub(" ; ", re.sub(r'"(?:[^"]|"")*"', " ; ", formula))
    pieces = strings + [p.strip() for p in re.split(r"[;,()=+*/&<>{}^-]", rest)]
    return " ; ".join(p for p in pieces if p)


def _sheet_texts(root: ElementTree.Element, label: str, strings: list[str], formats: list[str],
                 used: set[int]) -> Texts:
    found = []
    for cell in root.iter(f"{_S}c"):
        place, kind = f"{label}cell {cell.get('r', '?')}", cell.get("t", "n")
        value = cell.findtext(f"{_S}v") or ""
        if kind == "s" and value.strip().isdigit() and int(value) < len(strings):
            used.add(int(value))
            found.append((place, strings[int(value)]))
        elif kind == "inlineStr":
            found.append((place, _string(cell.find(f"{_S}is"))))
        elif kind == "n" and value:
            style = cell.get("s", "0")
            code = formats[int(style)] if style.isdigit() and int(style) < len(formats) else ""
            found += [(place, text) for text in _shown_numbers(value, code)]
        elif kind not in ("b", "e"):
            found.append((place, value))
        formula = cell.findtext(f"{_S}f")
        if formula:
            found.append((f"{place}, formula", _formula_text(formula)))
    for element in root.iter():
        name, text = _local(element.tag), element.text or ""
        if name in ("formula1", "formula2", "formula"):
            found.append((f"{label}rule or list of a cell", _formula_text(text)))
        elif name in ("oddHeader", "evenHeader", "firstHeader", "oddFooter", "evenFooter", "firstFooter"):
            found.append((f"{label}header or footer", _HEADER_CODE_RE.sub(" ", text.replace("&&", "\0"))
                          .replace("\0", "&")))
        elif name == "cfRule" and element.get("text"):
            found.append((f"{label}rule or list of a cell", element.get("text")))
    return found


def _excel_part(name: str, root: ElementTree.Element, state: dict) -> Texts | None:
    """The texts of the parts only Excel has; None for any other part."""
    if name == "xl/workbook.xml":
        found = [(f"sheet {number}, name", sheet.get("name", ""))
                 for number, sheet in enumerate(root.iter(f"{_S}sheet"), 1)]
        for each in root.iter(f"{_S}definedName"):
            if not each.get("name", "").startswith("_xlnm."):
                found.append(("defined name", each.get("name", "")))
            found += [("defined name", _formula_text(each.text or "")), ("defined name", each.get("comment", ""))]
        return found
    if name in state["sheets"]:
        return _sheet_texts(root, f"sheet {state['sheets'][name]}, ", state["strings"], state["formats"],
                            state["used"])
    if name == "xl/styles.xml":
        return ([("number format", " ".join(re.findall(r'"([^"]*)"', e.get("formatCode", ""))))
                 for e in root.iter(f"{_S}numFmt")]
                + [("name of a style", e.get("name", "")) for e in root.iter(f"{_S}cellStyle")
                   if e.get("builtinId") is None])
    if name == "xl/sharedStrings.xml":
        return []
    if re.fullmatch(r"xl/comments[^/]*\.xml|xl/comments/[^/]+\.xml", name):
        return ([("comments, author", e.text or "") for e in root.iter(f"{_S}author")]
                + [(f"comments, cell {e.get('ref', '?')}", _string(e.find(f"{_S}text")))
                   for e in root.iter(f"{_S}comment")])
    if name.startswith(("xl/pivotCache/", "xl/externalLinks/")):
        return [("stored data", value) for e in root.iter()
                for value in (e.text or "", e.get("v", ""), e.get("name", ""))]
    return None


def _excel_state(archive: zipfile.ZipFile) -> dict:
    """What the cells need: the file of every sheet in the order of the workbook, strings and number formats."""
    names = set(archive.namelist())

    def read(name: str) -> ElementTree.Element | None:
        return ElementTree.fromstring(archive.read(name)) if name in names else None

    links = read("xl/_rels/workbook.xml.rels")
    targets = {e.get("Id"): e.get("Target", "") for e in links} if links is not None else {}
    sheets = {}
    for number, sheet in enumerate(read("xl/workbook.xml").iter(f"{_S}sheet"), 1):
        target = next((targets.get(v, "") for k, v in sheet.attrib.items() if k.endswith("}id")), "")
        sheets[target.lstrip("/") if target.startswith("/") else f"xl/{target}"] = number
    for name in sorted(names):  # a sheet the workbook does not list
        if re.fullmatch(r"xl/worksheets/[^/]+\.xml", name):
            sheets.setdefault(name, len(sheets) + 1)
    strings = read("xl/sharedStrings.xml")
    return {"sheets": sheets, "strings": [_string(e) for e in strings] if strings is not None else [],
            "formats": _formats(read("xl/styles.xml")), "used": set()}


def _other_part(name: str, data: bytes, counts: dict[str, int]) -> tuple[str, str] | None:
    """The place and the mark of a part that is no XML; the mark of a picture holds the digest of its bytes."""
    suffix = PurePosixPath(name).suffix.lower()
    kind, mark = ("embedded file", _UNREAD)
    if suffix in _PICTURE_SUFFIXES:
        kind, mark = "picture", _PICTURE + hashlib.sha256(data).hexdigest()
    if suffix in _FONT_SUFFIXES:
        return None
    counts[kind] = counts.get(kind, 0) + 1
    return f"{kind} {counts[kind]}", mark


def _word_label(name: str) -> str:
    stem = PurePosixPath(name).stem
    match = re.fullmatch(r"([a-z]+)([0-9]*)", stem)
    if name == "word/document.xml":
        return ""
    if match and match.group(1) in ("header", "footer", "footnotes", "endnotes", "comments"):
        return f"{match.group(1)}{' ' + match.group(2) if match.group(2) else ''}, "
    return f"{PurePosixPath(name).parent.name} {stem}, "


def _part_texts(name: str, data: bytes, state: dict | None, counts: dict[str, int]) -> Texts:
    folder, suffix = name.split("/")[0], f".{name.rpartition('.')[2].lower()}"  # `_rels/.rels` has one too
    if suffix not in (".xml", ".rels", ".vml"):
        other = _other_part(name, data, counts)
        return [other] if other else []
    try:
        root = ElementTree.fromstring(data)
        comments = ElementTree.fromstring(data, ElementTree.XMLParser(target=_Comments()))
    except ElementTree.ParseError:
        counts["part"] = counts.get("part", 0) + 1
        return [(f"unreadable part {counts['part']}", _UNREAD)]
    return [("comment in the code of the file", text) for text in comments] + _xml_texts(name, folder, suffix, root,
                                                                                         state)


def _xml_texts(name: str, folder: str, suffix: str, root: ElementTree.Element, state: dict | None) -> Texts:
    if name == "[Content_Types].xml":
        return []
    if suffix == ".rels":
        return _link_texts(root)
    if folder == "docProps":
        return _property_texts(root, PurePosixPath(name).name)
    if folder == "customXml":
        return _custom_xml(root, f"custom XML {PurePosixPath(name).stem}")
    label = _word_label(name)
    texts = _excel_part(name, root, state) if state is not None else None
    if texts is None:
        if any(True for _ in root.iter(f"{_W}p")):
            part = _WordPart(label)
            part.visit(root)
            texts = part.found
        else:
            texts = _drawing_texts(root, label)
        if name == "word/styles.xml":
            texts += _style_names(root)
    return texts + _attribute_texts(root, label)


def file_texts(path: Path) -> Texts:
    """(place, text) of everything a saved `.docx` or `.xlsx` holds: body, tables, headers, notes, comments, text
    boxes, watermarks, alternative texts, field codes, links, deleted and hidden text, cells as stored and as shown,
    formulas, hidden sheets, names, also those of styles, comments of the XML, properties and custom XML. A part
    that cannot be read, an embedded file and a picture are places of their own, which `search` reports. ValueError for
    a file that cannot be read."""
    path = Path(path)
    main = {".docx": "word/document.xml", ".xlsx": "xl/workbook.xml"}.get(path.suffix.lower())
    if main is None:
        raise ValueError("only .docx and .xlsx files can be searched")
    found: Texts = []
    counts: dict[str, int] = {}
    try:
        with zipfile.ZipFile(path) as archive:
            if main not in archive.namelist():
                raise ValueError("the file has no content of its kind")
            state = _excel_state(archive) if path.suffix.lower() == ".xlsx" else None
            for item in archive.infolist():  # a name can be there twice; both are read
                if not item.is_dir():
                    with archive.open(item) as part:
                        found += _part_texts(item.filename, part.read(), state, counts)
    except (OSError, zipfile.BadZipFile, ElementTree.ParseError, RuntimeError, NotImplementedError, EOFError) as exc:
        raise ValueError(f"the file cannot be searched ({type(exc).__name__})") from None
    if state is not None:
        found += [("text of no cell", text) for number, text in enumerate(state["strings"])
                  if number not in state["used"]]
    return [(place, text) for place, text in found if text and text.strip()]


# --- the search ----------------------------------------------------------------------------------------

_LETTER = r"[^\W\d_]"
_CURRENCY_WORDS = ("euros", "dollar", "dollars", "dolar", "dolara", "dolary", "dolarów", "pound", "pounds", "funt",
                   "funta", "funty", "funtów", "frank", "franka", "franki", "franków", "koron", "korony", "SEK", "NOK",
                   "DKK", "HUF", "RON", "BGN", "UAH", "JPY", "CNY", "CAD", "AUD", "TRY", "INR")
_NO_NAMES = frozenset(w.casefold() for w in (*_CURRENCY_WORDS, "PLN", "EUR", "EURO", "USD", "GBP", "CHF", "CZK", "zł"))
_JOIN = r"(?:\s*/\s*|\s*[-–—]\s*|\s+(?:to|do|or|lub|and|i|oraz)\s+)"
_TIME = (r"(?:h|hrs?|hours?|godz(?:\.|in\w*)?|rbh|rbg|rh|m\.?d\.?s?"
         r"|(?:man|person|working|work|business)[ -]?(?:hours?|days?)"
         r"|(?:roboczo|osobo)(?:godzin\w*|dni\w*|dzień)|days?|dni|dnia|dzień|dniów\w*|weeks?|tydzień|tygodni\w*"
         r"|months?|miesi\w+)(?!" + _LETTER + ")")
_HOURS_RE = re.compile(rf"(?P<nums>{_NUM}(?:{_JOIN}{_NUM}){{0,9}})[\s*_`~\\()\[\]-]{{0,4}}"
                       rf"(?:{_LETTER}{{2,20}}[ .-]{{1,3}})?{_TIME}", re.IGNORECASE)  # also `120 test hours`
# hours whose unit is not behind the number: `in hours: 63`, `Hours: 63`, `Hours in total: 63`, `hours are 63`
_HOUR_WORD = (r"(?:hours?|hrs|godzin\w*|godz\.?|rbh|rbg|(?:man|person|working|work)[ -]?(?:hours?|days?)"
              r"|(?:roboczo|osobo)(?:godzin\w*|dni\w*|dzień))(?!" + _LETTER + ")")
_HOURS_BEFORE_RE = re.compile(
    rf"(?<![^\W_])(?:(?:in|w)\s+{_HOUR_WORD}|(?:{_HOUR_WORD}(?:\s+{_LETTER}+){{0,3}}|days|dni)(?=\s*[:=])"
    rf"|{_HOUR_WORD}(?=[\s*_|]{{1,4}}(?:(?:are|is|was|were|to|wynos\w+)\s+)?[0-9]))", re.IGNORECASE)
_SENTENCE_END_RE = re.compile(r"[.!?](?=\s|$)|[;\n]|$")
_HOUR_LABEL_RE = re.compile(rf"(?<![^\W_]){_HOUR_WORD}|^\W*(?:h|md|days|dni)\W*$|[(\[]\s*(?:h|md)\s*[)\]]",
                            re.IGNORECASE)
_PRICE_LABEL_RE = re.compile(rf"(?<!{_LETTER})(?:(?:rates?|price|cost|stawk\w*|cen[ay]|koszt\w*)(?!{_LETTER})"
                             rf"|(?:per|za|na)\s+{_HOUR_WORD})|/\s*h", re.IGNORECASE)
_CELL_RE = re.compile(r"(?P<table>.*table [0-9]+), row (?P<row>[0-9]+), cell (?P<column>[0-9]+)"
                      r"|(?P<sheet>sheet [0-9]+), cell (?P<letters>[A-Z]+)(?P<number>[0-9]+)")
_SHARE_RE = re.compile(rf"(?P<nums>{_NUM}(?:{_JOIN}{_NUM}){{0,9}})\s{{0,2}}(?:%|(?:percent|per cent|pct|procent\w*"
                       rf"|proc\.)(?!{_LETTER}))", re.IGNORECASE)
_JOINED_RE = re.compile(rf"(?<=[0-9])(?:\s+(?:to|do|or|lub|and|i|oraz)\s+|\s*[-–—]\s*)(?=[0-9])", re.IGNORECASE)
_LOCAL_DATE_RE = re.compile(r"(?<![0-9.])(?:0?[1-9]|[12][0-9]|3[01])\.(?:0?[1-9]|1[0-2])\.(?:19|20)[0-9]{2}(?![0-9])")
_KNOWN_IDS = tuple(sorted({*ID_PREFIXES, "S", "OFF", "PART", "CRIT", "TQ", "STG"}, key=len, reverse=True))
_ID_RE = re.compile(rf"(?<![^\W_])(?P<prefix>{'|'.join(_KNOWN_IDS)})[-_](?P<number>[0-9]+|(?<=OFF.)(?-i:[A-Z]{{1,2}}))"
                    r"(?![^\W_])", re.IGNORECASE)
_SPEC_RE = re.compile(r"(?<![^\W_])(?:SPEC|Spec|spec)-[A-Za-z][\w-]*(?:\+\w+)?")
_ID_LIKE_RE = re.compile(r"(?<![\w-])[A-Z]{2,8}-[0-9]{3}(?![\w-])")
_LEFTOVER_RE = re.compile(r"\{\{[^{}\n]{0,80}\}\}|<!--(?:(?!-->).)*(?:-->|$)|-->"
                          r"|<[a-z][a-z0-9 _/-]{0,60}>", re.DOTALL)  # `<item>` of a template
_PATH_START = r"(?<![\w/\\.:-])(?:\.{1,2}[/\\])*"
_PATH_RE = re.compile(
    rf"{_PATH_START}(?:knowledge|sources|raw|exports)[/\\][^\s/\\]+(?:[/\\][^\s,;]+|\.\w+)"
    rf"|(?<!\w)\.(?:zavisha|claude|git)(?:[/\\][^\s,;]*|(?!\w))|(?<!{_LETTER})[A-Za-z]:[/\\][^\s,;]*"
    r"|file:/[^\s,;]*|\\\\[\w.$-]+\\[^\s,;]*|(?<![\w/.:-])~?/(?:home|Users|srv|var|tmp|mnt|opt|etc)/[^\s,;]*",
    re.IGNORECASE)
_PATH_LIKE_RE = re.compile(rf"{_PATH_START}(?:knowledge|sources|raw|exports)[/\\]\w[^\s,;]*", re.IGNORECASE)
_SEARCHED_AROUND = 40
Span = tuple[int, int]


def _clean(text: str) -> str:
    """The text as its reader sees it: no invisible characters, ordinary spaces and hyphens, ordinary digits."""
    text = legal_brief.plain(text)
    return "".join(str(unicodedata.digit(c)) if unicodedata.category(c) == "Nd"
                   else " " if unicodedata.category(c) == "Zs"
                   else "-" if c in "\u2010\u2011" else c for c in text)


def _blank(text: str, spans: Iterable[Span], char: str = " ") -> str:
    for start, end in spans:
        text = text[:start] + char * (end - start) + text[end:]
    return text


def _lower(text: str) -> str:
    """Lower case with every character in its place."""
    return "".join(low if len(low := c.lower()) == 1 else c for c in text)


def _inside(span: Span, others: Iterable[Span]) -> bool:
    return any(start <= span[0] and span[1] <= end for start, end in others)


def _whole(term: str, text: str, ignore_case: bool = True) -> list[Span]:
    pattern = _pattern(Term(_clean(term), "", "", ""), _ANY_GAP)
    return [m.span() for m in re.finditer(pattern, text, re.IGNORECASE if ignore_case else 0)] if pattern else []


@lru_cache(maxsize=16)
def _money_patterns(currencies: tuple[str, ...]):
    return _patterns(*currencies)


@lru_cache(maxsize=16)
def _loose_patterns(currencies: tuple[str, ...]) -> tuple[re.Pattern, re.Pattern, re.Pattern]:
    words = "|".join(("PLN", "EURO?", "USD", "GBP", "CHF", "CZK", r"z[łl](?:ot\w*)?", *map(re.escape, currencies)))
    currency = rf"(?:[€$£]|(?:{words})(?!{_LETTER}))"
    return (re.compile(rf"(?<=[0-9])(?:\s*[,;:=/|–—-]\s*|\s+[.,][0-9]{{2}}\s*)(?={currency}(?!\s*[0-9]))",
                       re.IGNORECASE),
            re.compile(rf"(?<!{_LETTER}){currency}(?P<gap>\s*[–—-]\s*)(?=[0-9])", re.IGNORECASE),
            re.compile(rf"(?<=[0-9])(?P<gap>\s*)(?:p/|an?\s+)(?P<unit>hour|hr|h|day)(?!{_LETTER})", re.IGNORECASE))


def _loose(shadow: str, currencies: tuple[str, ...]) -> str:
    """The shadow where odd ways to join a number with its currency or time read as the usual ones: `1099, PLN`,
    `1099/PLN`, `1099 .00 PLN`, `PLN - 1099`, `83 p/h`, `83 an hour`. Ordinary text looks like this too, so only a
    known secret is judged in it."""
    behind, before, unit = _loose_patterns(currencies)

    def joined(match: re.Match) -> str:
        if re.search(r"[0-9][\s*]*$", shadow[max(0, match.start() - 12):match.start()]):
            return match.group()  # `100 PLN - 83 shops`: the currency has its number
        gap = match.group("gap")
        return match.group()[:-len(gap)] + "*" * len(gap)

    found = before.sub(joined, shadow)
    found = behind.sub(lambda m: "*" * len(m.group()), found)
    return unit.sub(lambda m: f"{m['gap']}/{m['unit']}".ljust(len(m.group())), found)


def _hour_cells(texts: Texts) -> set[str]:
    """The places of table cells under a heading, or beside a title of the row, that names hours."""
    cells, columns, rows = {}, {}, {}
    for place, text in texts:
        match = _CELL_RE.fullmatch(place)
        if match is None:
            continue
        if match["sheet"]:
            column = 0
            for letter in match["letters"]:
                column = column * 26 + ord(letter) - 64
            table, row = match["sheet"], int(match["number"])
        else:
            table, row, column = match["table"], int(match["row"]), int(match["column"])
        cells[place] = table, row, column
        text = _clean(text)
        if (len(text) <= 60 and _HOUR_LABEL_RE.search(text) and not _PRICE_LABEL_RE.search(text)
                and not _HOURS_RE.search(text)):
            columns[table, column] = min(row, columns.get((table, column), row))
            rows[table, row] = min(column, rows.get((table, row), column))
    return {place for place, (table, row, column) in cells.items()
            if columns.get((table, column), row) < row or rows.get((table, row), column) < column}


def _hidden_spans(text: str, term: Term, kept: list[str]) -> list[Span]:
    """Where a hidden name stands, also inside a longer word unless the user kept exactly that word. As
    `legal_export.leaks`, for one text and with places."""
    spans = _whole(term.term, text)
    name = _lower(_clean(term.term)).strip()
    if len(name) < 4 or term.kind in ("amount", "address", "letter"):
        return spans
    rest = _lower(text)
    for word in kept:
        if name in word and word != name:
            rest = rest.replace(word, " " * len(word))
    spans += [m.span() for m in re.finditer(rf"[\w.-]*{re.escape(name)}[\w-]*", rest)
              if not any(start < m.end() and m.start() < end for start, end in spans)]
    return spans


class _Text:
    """One text of the file, and what was found in it."""

    def __init__(self, place: str, text: str) -> None:
        self.place, self.text = place, _clean(text)
        self.hits: list[tuple[int, int, str, bool]] = []
        self.secret_words: list[Span] = []

    def add(self, kind: str, span: Span, refused: bool = False) -> None:
        if (*span, kind, refused) not in self.hits:
            self.hits.append((*span, kind, refused))

    def spans(self, *kinds: str) -> list[Span]:
        return [(start, end) for start, end, kind, _ in self.hits if kind in kinds]

    def found(self) -> list[Found]:
        ids = self.spans("id", "id-like")
        shown = _blank(self.text, self.secret_words, "\0")
        shown = "".join("\x01" if c.isdigit() and not _inside((i, i + 1), ids) else c for i, c in enumerate(shown))
        result = []
        for start, end, kind, refused in sorted(self.hits):
            left, right = max(0, start - _SEARCHED_AROUND), end + _SEARCHED_AROUND
            around = f"{shown[left:start]}«{shown[start:end]}»{shown[end:right]}"
            around = re.sub(r"\x01(?:[ .,'’]?\x01)*", "#", re.sub(r"\x00+", "***", around))
            real = f"{start - left}\n{end - left}\n{self.text[left:right]}"
            result.append(Found(kind, self.place, " ".join(around.split()), refused,
                                hashlib.sha256(real.encode("utf-8", "replace")).hexdigest()))
        return result


def _find_ids(text: _Text, allowed: frozenset[str]) -> list[Span]:
    """Marks ids, and gives the places of all of them, the allowed ones too."""
    spans = []
    for match in _ID_RE.finditer(text.text):
        spans.append(match.span())
        prefix = match.group("prefix").upper()
        if prefix not in allowed:
            sure = len(prefix) > 2 or len(match.group("number")) > 2  # `Q-1` may be a quarter
            text.add("id" if sure else "id-like", match.span(), sure)
    for match in _SPEC_RE.finditer(text.text):
        spans.append(match.span())
        if "SPEC" not in allowed:
            sure = match.group().startswith("SPEC")
            text.add("id" if sure else "id-like", match.span(), sure)
    for match in _ID_LIKE_RE.finditer(text.text):
        if not _inside(match.span(), spans) and match.group().split("-")[0] not in allowed:
            text.add("id-like", match.span())
    return spans


def _find_paths(text: _Text, root: Path | None) -> None:
    for match in _PATH_RE.finditer(text.text):
        text.add("path", match.span(), True)
    if root is not None:
        for own in {str(root), root.as_posix()}:
            if len(own) > 3 and (at := _lower(text.text).find(_lower(own))) >= 0:
                text.add("path", (at, at + len(own)), True)
    for match in _PATH_LIKE_RE.finditer(text.text):
        if not _inside(match.span(), text.spans("path")):
            text.add("path-like", match.span())


def _find_numbers(text: _Text, secrets: Secrets, ids: list[Span], money_free: set[Decimal],
                  money_hidden: set[Decimal], hours_cell: bool = False) -> None:
    """Amounts, prices, hours and percentages, compared by value. A shadow of the same length is read, where ids and
    dates are no numbers and every range is written with `/`. In an `hours_cell` a number alone counts hours."""
    shadow = _blank(text.text, ids, "#")
    shadow = _PLACEHOLDER_RE.sub(lambda m: "\0" * len(m.group()), shadow)
    shadow = _ID_OR_DATE_RE.sub(lambda m: "#" * len(m.group()), shadow)
    shadow = _LOCAL_DATE_RE.sub(lambda m: "#" * len(m.group()), shadow)
    # `1200,- zł`, `1200 (PLN)`, `1200 net PLN`: `*` may stand between a number and its currency, and joins no digits.
    shadow = re.sub(r"(?<=[0-9])[_·∙⋅‧](?=[0-9]{3}(?![0-9]))", " ", shadow)
    shadow = re.sub(r"(?<=[0-9])[.,][-–—]+|[()\[\]]|(?<=[0-9 ])(?:netto|brutto|net|gross)(?![^\W_])\.?",
                    lambda m: "*" * len(m.group()), shadow, flags=re.IGNORECASE)
    shadow = _JOINED_RE.sub(lambda m: "/".center(len(m.group())), shadow)

    def end_of(start: int) -> int:
        return _QUANTITY_RE.match(shadow, start).end()

    def groups(pattern: re.Pattern) -> dict[int, set[Decimal]]:
        return {q.start(): _values(q) for match in pattern.finditer(shadow)
                for q in _QUANTITY_RE.finditer(shadow, *match.span("nums"))}

    def left(values: set[Decimal], allowed: frozenset[Decimal], secret: frozenset[Decimal]) -> set[Decimal]:
        """The readings to judge; empty when one of them is allowed and no other one is a secret."""
        rest = values - allowed
        return set() if values & allowed and not rest & secret else rest

    known = secrets.amounts | secrets.refused_prices | money_hidden
    currencies = tuple(sorted({*secrets.currencies, *_CURRENCY_WORDS} - {""}))
    patterns = _money_patterns(currencies)
    money = _money(shadow, patterns)
    for start, values in _prices(shadow, patterns).items():
        money[start] = money.get(start, set()) | values
    loose = _loose(shadow, currencies)
    if loose != shadow:
        for start, values in (*_money(loose, patterns).items(), *_prices(loose, patterns).items()):
            if start not in money and left(values, secrets.allowed_amounts, known) & known:
                money[start] = values
    for start, values in money.items():
        rest, span = left(values, secrets.allowed_amounts, known), (start, end_of(start))
        if rest & (secrets.amounts | money_hidden):
            text.add("amount", span, True)
        elif rest & secrets.refused_prices:
            text.add("other-price", span, True)
        elif any(rest) and not rest & money_free:
            text.add("other-amount", span)

    shares, timed = groups(_SHARE_RE), groups(_HOURS_RE)
    for start, values in shares.items():
        if values & secrets.asked_percents:
            text.add("percent", (start, end_of(start)))
    for start, values in timed.items():
        if start not in money and left(values, secrets.allowed_hours, secrets.hours) & secrets.hours:
            text.add("hours", (start, end_of(start)))

    asked = {start for start, _ in text.spans("hours")}
    spoken = [(0, len(shadow))] if hours_cell else [
        (m.end(), _SENTENCE_END_RE.search(shadow, m.end()).start()) for m in _HOURS_BEFORE_RE.finditer(shadow)
        # `48 hours 14 tests`: the unit of the number before it
        if re.match(r"\s*[:=]", shadow[m.end():]) or not re.search(r"[0-9][\s*]*$", shadow[:m.start()])]
    for quantity in _QUANTITY_RE.finditer(shadow):
        start, end = quantity.span()
        glued = shadow[start - 1:start].isalpha() or shadow[end:end + 1].isalpha()
        if start in money or start in shares or start in asked or (glued and len(quantity.group("num")) == 1):
            continue  # one digit in a word is part of it: `web2print`
        if _PERCENT_RE.match(shadow, end):
            continue
        if (_inside((start, end), spoken)
                and left(_values(quantity), secrets.allowed_hours, secrets.hours) & secrets.hours):
            text.add("hours", (start, end))
            continue
        rest = left(_values(quantity), secrets.allowed_amounts | secrets.allowed_hours, known)
        if rest & (secrets.amounts | money_hidden):
            text.add("amount-alone", (start, end))
        elif rest & secrets.refused_prices:
            text.add("other-price-alone", (start, end))


def _is_letter(word: str) -> bool:
    """The letter of a firm, alone or as an id, or groups of digits: they have no other forms."""
    return re.fullmatch(r"(?:[A-Za-z]+-)?\w{1,2}|[\W\d]+\s[\W\d]+", word.strip()) is not None


def _find_asked_firms(text: _Text, secrets: Secrets) -> None:
    """Firms that may be named, and words of other firms that can be ordinary ones. One word alone is a name only with
    its capital letter."""
    terms = [Term(word, "name", "replace", "") for word in secrets.asked_firms if word.strip()]
    done = text.spans("other-firm", "other-firm-like")
    for term in terms:
        for span in _whole(term.term, text.text):
            if not _inside(span, done) and (len(term.term.split()) > 1 or text.text[span[0]].isupper()):
                text.add("vendor", span)
    rest = _blank(text.text, [*done, *text.spans("vendor")], "\n")
    for word, _, _ in similar_places([rest], terms):
        for span in _whole(word, rest, ignore_case=False) if word[0].isupper() else ():
            text.add("vendor", span)
    for word in secrets.asked_parts:
        for span in _whole(word, text.text):
            text.add("other-firm-part", span)


def _find_hidden(text: _Text, hidden: list[Term], firms: list[Term], kept: list[str]) -> None:
    for terms, sure, like in ((hidden, "name", "similar"), (firms, "other-firm", "other-firm-like")):
        for term in terms:
            for span in _hidden_spans(text.text, term, kept):
                text.add(sure, span, True)
        rest = _blank(text.text, text.spans(sure), "\n")
        for word, _, _ in similar_places([rest], [t for t in terms if t.kind != "letter"]):
            for span in _whole(word, rest, ignore_case=False):
                text.add(like, span)


def _find_undecided(texts: list[_Text], ids: list[list[Span]], secrets: Secrets, kept: list[Term]) -> None:
    """Names, addresses and personal data nobody decided about."""
    kept_spans = [[span for term in kept for span in _whole(term.term, text.text)] for text in texts]
    dictionary = load_config(secrets.root).privacy_dictionary
    lines = []
    for text, own_ids, covered in zip(texts, ids, kept_spans):
        for hit in pii.detect(text.text, dictionary["allow_terms"], dictionary["allow_persons"],
                              dictionary["persons"]):
            if not _inside((hit.start, hit.end), covered):
                text.add("personal-data" if hit.valid else "personal-data-like", (hit.start, hit.end), hit.valid)
        # The candidates are made for Markdown: nothing in a finished file may read as a comment, a table or a heading.
        line = " ".join(_blank(text.text, own_ids, ",").replace("<!--", " ").replace("-->", " ").split())
        lines.append(re.sub(r"^[|#\s`,.:-]+", "", line.replace("`", " ")))
    found = legal_brief.candidates(secrets.root, "\n" + "\n".join(dict.fromkeys(lines)))
    longest = sorted((t for t in found if t.kind != "amount" and t.term.casefold() not in _NO_NAMES),
                     key=lambda t: (t.kind == "opener", -len(t.term)))
    for text, own_ids, covered in zip(texts, ids, kept_spans):
        done = [*covered, *own_ids, *text.spans("name", "other-firm", "personal-data", "path")]
        for term in longest:
            for span in _whole(term.term, text.text):
                word = text.text[slice(*span)]
                if term.kind in ("name", "other", "opener") and not legal_brief._name_like(word):
                    continue  # the same word in small letters is no name
                if not _inside(span, done):
                    text.add("opener" if term.kind == "opener" else "undecided", span, term.kind != "opener")
                    done.append(span)


def _values_of(terms: Iterable[Term]) -> set[Decimal]:
    return {v for t in terms if t.kind == "amount" for q in _QUANTITY_RE.finditer(_clean(t.term)) for v in _values(q)}


def search(texts: Texts, secrets: Secrets) -> list[Found]:
    """Everything that must not go out (`refused`) or that the user has to look at, in the order of the texts.

    With `undecided_names="refuse"` a name without a decision is refused, which needs `Secrets.root`."""
    if secrets.undecided_names not in UNDECIDED:
        raise ValueError(f"undecided_names is one of {' or '.join(UNDECIDED)}")
    strict = secrets.undecided_names == "refuse"
    if strict and secrets.root is None:
        raise ValueError("the folder of the project is needed to look for names without a decision")
    # a currency of the project is no name, however rare it is
    kept = [*(t for t in secrets.names if t.decision == "keep"),
            *(Term(code, "other", "keep", "") for code in secrets.currencies if code.strip())]
    open_names = [t for t in secrets.names if t.decision == "keep-internal" or strict and not t.decision]
    hidden = [t for t in secrets.names if t.decision not in legal_brief.DECISIONS or t.decision == "replace"]
    kept_words = [_lower(_clean(t.term)) for t in kept]
    firms = [Term(w, "letter" if _is_letter(w) or w in secrets.exact_words else "name", "replace", "")
             for w in secrets.refused_words if w.strip()]
    # a message shows no word of these names, also when only a part of one is found, or found for another reason
    firm_words = {word for name in (*secrets.refused_words, *secrets.asked_firms)
                  for word in re.findall(rf"{_LETTER}{{3,}}", _clean(name))
                  if word.casefold() not in legal_brief._COMMON}
    allowed = frozenset(p.rstrip("-").upper() for p in secrets.allowed_ids)
    money_free = _values_of(kept)
    money_hidden = _values_of(hidden) - money_free

    found: list[Found | _Text] = []
    ids: list[list[Span]] = []
    read: list[_Text] = []
    hour_cells = _hour_cells(texts) if secrets.hours else set()
    for place, raw in texts:
        if raw == _UNREAD or raw.startswith(_PICTURE):
            unread = raw == _UNREAD
            found.append(Found("unread" if unread else "picture", place, "", unread, "" if unread else raw[1:]))
            continue
        text = _Text(place, raw)
        ids.append(_find_ids(text, allowed))
        for match in _LEFTOVER_RE.finditer(text.text):
            text.add("leftover", match.span(), True)
        _find_paths(text, secrets.root)
        _find_numbers(text, secrets, ids[-1], money_free, money_hidden, place in hour_cells)
        _find_hidden(text, hidden, firms, kept_words)
        _find_asked_firms(text, secrets)
        text.secret_words = [*text.spans("other-firm", "other-firm-like", "vendor", "other-firm-part"),
                             *(span for word in firm_words for span in _whole(word, text.text))]
        for word in secrets.asked_words:
            for span in _whole(word, text.text):
                text.add("word", span)
        covered = [span for term in kept for span in _whole(term.term, text.text)]
        for term in open_names:
            for span in _whole(term.term, text.text):
                if not _inside(span, covered):
                    text.add("undecided", span, True)
        read.append(text)
        found.append(text)
    if strict:
        for text in read:  # a listed name is reported once
            text.hits.sort()
        _find_undecided(read, [own + text.spans("undecided") for own, text in zip(ids, read)], secrets, kept)
    return [each for item in found for each in (item.found() if isinstance(item, _Text) else [item])]


# --- the code and the verdict --------------------------------------------------------------------------

def places_code(found: list[Found], target_name: str, owner: str = "") -> str:
    """The code for exactly these places in the file with this name; any change of one of them gives another code.
    `owner` is the offer or request the file belongs to: the names of the files are the same for all of them."""
    places = sorted((f.kind, f.place, f.mark or f.around) for f in found)
    return hashlib.sha256(repr((owner, target_name, places)).encode("utf-8", "replace")).hexdigest()[:12]


def verdict(found: list[Found], target_name: str, confirm: str | None, owner: str = "") -> list[CheckResult]:
    """Empty: the file may be written. A refused place is `failed` and no code helps. Places to look at stop with a
    code; `confirm` is the code the user agreed to, or several of them with commas when files go out together."""
    def row(status: CheckStatus, each: Found) -> CheckResult:
        around = f": '{each.around}'" if each.around else ""
        return CheckResult(CHECK_ID, status, f"{KINDS.get(each.kind, each.kind)}{around}", each.place)

    refused = [f for f in found if f.refused]
    asked = [f for f in found if not f.refused]
    openers = [f for f in asked if f.kind == "opener"]
    shown = [row(CheckStatus.UNVERIFIED, f) for f in asked if f.kind != "opener"]
    if openers:  # one row: every different word once, because most of them only open a sentence or a cell
        words = sorted({w for f in openers for w in re.findall(r"«([^»]*)»", f.around)}, key=str.casefold)
        shown.append(CheckResult(CHECK_ID, CheckStatus.UNVERIFIED,
                                 f"{len(openers)} place(s) where a word may be a name or may only open a sentence; show "
                                 f"the user this whole list at once: {', '.join(words)}", target_name))
    if refused:
        return [row(CheckStatus.FAILED, f) for f in refused] + shown
    code = places_code(asked, target_name, owner)
    if not asked or code in re.split(r"[\s,;]+", confirm or ""):
        return []
    return [CheckResult(CHECK_ID, CheckStatus.FAILED,
                        f"{len(asked)} place(s) in {target_name} need a look before the file may go out. Show every "
                        "one to the user; only after they say these may stay, run the same command again with the "
                        f"code {code}"),
            *shown]
