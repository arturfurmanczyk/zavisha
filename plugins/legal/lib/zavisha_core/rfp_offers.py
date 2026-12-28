"""Offers of firms for a request: `.zavisha/estimate/rfp/<slug>/offers.yml`, a file that git must ignore.

It holds names of firms, their prices and their words. None of them leaves this module in a message, a `repr` or an
exception: a message holds an id (`OFF-A`, `PART-001`) and a rule only. What a firm did not give stays `missing`.
"""
from __future__ import annotations

import datetime as dt
import re
from collections.abc import Callable
from dataclasses import MISSING, dataclass, field, fields, replace
from decimal import Decimal
from pathlib import Path

import yaml

from .estimate_people import is_known
from .estimate_rates import _write, protected_path
from .estimate_spec import format_number
from .quotes import normalize_quote
from .results import CheckResult, CheckStatus
from .rfp_spec import PAYMENTS, Request, load_request, request_files
from .spec_engine import run_bounded

OFFERS_REL = ".zavisha/estimate/rfp"
CHECK_ID = "rfp.offers"

STATES = ("price", "included", "not-offered", "missing", "unclear")   # a part or an extra cost
ANSWERS = ("yes", "partly", "no", "missing", "unclear")   # a requirement or a term; for a term `yes`: answered
PRICE_KINDS = ("fixed", "estimate", "time and materials", "missing")
ORIGINS = ("form", "document", "carried")
STATUSES = ("read", "proposed", "confirmed")
EXCLUSION_KINDS = ("exclusion", "assumption")
RELEASES = ("first", "later")
VERSION_TARGETS = ("price-kind", "valid-until")   # beside the ids of the request, `EXTRA-<n>` and `EXCL-<n>`

_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_OFFER_RE = re.compile(r"OFF-[A-Z]+")
_DECIMAL_RE = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
_ID_RE = re.compile(r"\b[A-Z]{1,5}-[0-9]+\b")
_ITEM_RE = re.compile(r"(EXTRA|EXCL)-([1-9][0-9]{0,4})")
# Stems of the month names, English and Polish.
_MONTHS = (r"jan|stycz", r"feb|lut", r"mar(?:ch|zec|ca|\b)", r"apr|kwie", r"may\b|maj", r"jun|czerw", r"jul|lip",
           r"aug|sierp", r"sep|wrze", r"oct|pa\u017adz", r"nov|listopad", r"dec|grud")
_NUMBER_RE = re.compile(r"[0-9]+(?:[ \u00a0\u202f][0-9]{3}(?![0-9]))*(?:[.,][0-9]+)*")
# What stands right after or before a number of a quote and changes what it says.
_SCALE_RE = re.compile(r"\s*(?:(?P<thousand>tys\b|tysi[ąę]c\w*|k\b|thousand\b)|(?P<million>mln\b|milion\w*|million\w*))", re.I)
_RANGE_AFTER_RE = re.compile(r"[^\W\d_]*\s*(?:[-\u2010-\u2015]|\b(?:do|to)\b)\s*[0-9]", re.I)
_RANGE_BEFORE_RE = re.compile(r"[0-9][ .]*[^\W\d_]*\s*(?:[-\u2010-\u2015]|\b(?:do|to)\b)\s*$", re.I)
_ABOUT_RE = re.compile(r"\b(?:od|from|około|ok\.?|ca\.?|about|around|approx\w*\.?|min\.?|minimum|at least|co najmniej"
                       r"|up to|nawet)\s*(?:[A-Z]{3}\s*)?$", re.I)
_ORDINAL_RE = re.compile(r"\b(?:etap|faza|część|stage|phase|part|release|wersja|version)\s+$", re.I)
_POINTS_MAX = Decimal(5)


def _secret(default: object = MISSING) -> object:
    return field(repr=False) if default is MISSING else field(default=default, repr=False)


@dataclass(frozen=True)
class Value:
    """A part, an extra cost, an answer or a term."""

    state: str
    amount: Decimal | None = _secret(None)
    hours: Decimal | None = _secret(None)
    included_in: str | None = None
    words: str = _secret("")
    origin: str = "form"
    status: str = "read"
    by: str = ""
    day: dt.date | None = None
    place: str = _secret("")
    quote: str = _secret("")
    carried_from: int | None = None
    differs: bool = False                      # the form and the document of one version say different things
    form: Value | None = _secret(None)         # what the form said, when `differs`
    calc: str = _secret("")                    # how `amount` was computed from numbers of the quote


@dataclass(frozen=True)
class Extra:
    name: str = _secret()
    kind: str = ""                             # one-off or yearly; empty: not given
    release: str = ""                          # first or later; empty: not given
    value: Value = field(default_factory=lambda: Value("missing"))
    borrowed: tuple[str, ...] = ()             # `kind`, `release`: taken from a document for a row of the form


@dataclass(frozen=True)
class Exclusion:
    text: str = _secret()
    part: str = ""
    kind: str = "exclusion"                    # or assumption
    carried_from: int | None = None
    source: Value | None = None                # read in a document: place, quote and who confirmed it


@dataclass(frozen=True)
class Version:
    number: int
    received: dt.date
    round: int
    digests: dict[str, str] = field(default_factory=dict)          # "form" or "document" to the digest of the file
    price_kind: str = "missing"
    parts: dict[str, Value] = field(default_factory=dict)
    extras: tuple[Extra, ...] = ()
    exclusions: tuple[Exclusion, ...] = ()
    answers: dict[str, Value] = field(default_factory=dict)
    terms: dict[str, Value] = field(default_factory=dict)
    unread: tuple[str, ...] = _secret(())
    valid_until: dt.date | None = None
    firm_totals: dict[str, Decimal] = field(default_factory=dict, repr=False)  # sums as the firm states them
    price_kind_read: Value | None = None       # read in a document; `words` is the kind
    valid_until_read: Value | None = None      # read in a document; `words` is the day


@dataclass(frozen=True)
class Offer:
    id: str
    name: str = _secret()
    versions: tuple[Version, ...] = ()


@dataclass(frozen=True)
class Score:
    offer: str
    version: int
    criterion: str
    points: Decimal
    by: str
    day: dt.date


@dataclass(frozen=True)
class Question:
    offer: str
    version: int
    about: str
    text: str = _secret()
    own: bool = False
    removed: bool = False


@dataclass(frozen=True)
class Sent:
    """Questions of a version that the user says were sent."""

    offer: str
    version: int
    day: dt.date


@dataclass(frozen=True)
class Offers:
    offers: tuple[Offer, ...] = ()
    scores: tuple[Score, ...] = ()
    questions: tuple[Question, ...] = ()
    sent: tuple[Sent, ...] = ()


def _result(status: CheckStatus, message: str, location: object = None) -> CheckResult:
    return CheckResult(CHECK_ID, status, message, None if location is None else str(location))


def _refused(message: str) -> CheckResult:
    return _result(CheckStatus.FAILED, message)


# --- the file ----------------------------------------------------------------------------------------

class _Malformed(Exception):
    """A problem in the file. The message never repeats a value or a key of the file."""


def _text(node: object) -> str:
    if not isinstance(node, str):
        raise _Malformed
    return node


def _one_of(allowed: tuple[str, ...]) -> Callable[[object], str]:
    def read(node: object) -> str:
        if _text(node) not in allowed:
            raise _Malformed
        return node
    return read


def _decimal(node: object) -> Decimal:
    if not _DECIMAL_RE.fullmatch(_text(node)):
        raise _Malformed
    return Decimal(node)


def _int(node: object) -> int:
    if not re.fullmatch(r"[0-9]{1,6}", _text(node)):
        raise _Malformed
    return int(node)


def _bool(node: object) -> bool:
    return _one_of(("true", "false"))(node) == "true"


def _date(node: object) -> dt.date:
    try:
        return dt.date.fromisoformat(_text(node))
    except ValueError:
        raise _Malformed from None


def _rows(read: Callable) -> Callable[[object], tuple]:
    def many(node: object) -> tuple:
        if not isinstance(node, list):
            raise _Malformed
        return tuple(read(item) for item in node)
    return many


def _by_key(read: Callable) -> Callable[[object], dict]:
    def many(node: object) -> dict:
        if not isinstance(node, dict):
            raise _Malformed
        return {_text(key): read(item) for key, item in node.items()}
    return many


def _record(cls: type, node: object, readers: dict[str, Callable]):
    """A dataclass from a mapping; an unknown or a missing key is refused."""
    if not isinstance(node, dict) or set(node) - {f.name for f in fields(cls)}:
        raise _Malformed
    values = {name: readers.get(name, _text)(item) for name, item in node.items()}
    try:
        return cls(**values)
    except TypeError:
        raise _Malformed from None


def _value(states: tuple[str, ...]) -> Callable[[object], Value]:
    def read(node: object) -> Value:
        return _record(Value, node, {
            "state": _one_of(states), "amount": _decimal, "hours": _decimal, "origin": _one_of(ORIGINS),
            "status": _one_of(STATUSES), "day": _date, "carried_from": _int, "differs": _bool,
            "form": read})
    return read


def _extra(node: object) -> Extra:
    return _record(Extra, node, {"value": _value(STATES), "borrowed": _rows(_one_of(("kind", "release")))})


def _exclusion(node: object) -> Exclusion:
    return _record(Exclusion, node, {"kind": _one_of(EXCLUSION_KINDS), "carried_from": _int,
                                    "source": _value(ANSWERS)})


def _version(node: object) -> Version:
    return _record(Version, node, {
        "number": _int, "received": _date, "round": _int, "digests": _by_key(_text),
        "price_kind": _one_of(PRICE_KINDS), "parts": _by_key(_value(STATES)), "extras": _rows(_extra),
        "exclusions": _rows(_exclusion), "answers": _by_key(_value(ANSWERS)), "terms": _by_key(_value(ANSWERS)),
        "unread": _rows(_text), "valid_until": _date, "firm_totals": _by_key(_decimal),
        "price_kind_read": _value(ANSWERS), "valid_until_read": _value(ANSWERS)})


def _offer(node: object) -> Offer:
    offer = _record(Offer, node, {"versions": _rows(_version)})
    if not _OFFER_RE.fullmatch(offer.id):
        raise _Malformed
    return offer


def _parse(data: bytes) -> Offers:
    # BaseLoader: every scalar stays a text, so no number becomes a float.
    node = yaml.load(data.decode("utf-8-sig"), Loader=yaml.BaseLoader)
    return _record(Offers, node, {
        "offers": _rows(_offer),
        "scores": _rows(lambda n: _record(Score, n, {"version": _int, "points": _decimal, "day": _date})),
        "questions": _rows(lambda n: _record(Question, n, {"version": _int, "own": _bool, "removed": _bool})),
        "sent": _rows(lambda n: _record(Sent, n, {"version": _int, "day": _date}))})


def _plain(value: object) -> object:
    """Dataclasses as mappings without the defaults, numbers and days as texts."""
    if hasattr(value, "__dataclass_fields__"):
        found = {}
        for f in fields(value):
            item = getattr(value, f.name)
            default = f.default_factory() if f.default_factory is not MISSING else f.default
            if default is MISSING or item != default:
                found[f.name] = _plain(item)
        return found
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, Decimal):
        return format_number(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return value


_HEAD = ("# Offers of firms. Git ignores this file: keep a copy. Written by the program; do not\n"
         "# edit it and never paste it into a conversation.\n")


def _dump(offers: Offers) -> str:
    content = {f.name: _plain(getattr(offers, f.name)) for f in fields(offers)}
    return _HEAD + yaml.safe_dump(content, sort_keys=False, allow_unicode=True, default_flow_style=False,
                                  width=1_000_000)


def _load_file(path: Path) -> Offers | CheckResult:
    try:
        return _parse(path.read_bytes())
    except FileNotFoundError:
        return Offers()
    except OSError:
        return _result(CheckStatus.ERROR, "the offers file cannot be read", path)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        location = f"{path}:{mark.line + 1}" if mark is not None else path
        return _result(CheckStatus.ERROR, "the offers file is not valid YAML", location)
    except (_Malformed, ValueError, ArithmeticError, RecursionError):  # the original error may quote the file
        return _result(CheckStatus.ERROR, "the offers file is malformed: restore it from a copy", path)


def _path(root: Path, slug: str) -> Path | None:
    return Path(root) / OFFERS_REL / slug / "offers.yml" if _SLUG_RE.fullmatch(slug) else None


def load_offers(root: Path, slug: str) -> Offers | CheckResult:
    path = _path(root, slug)
    return _refused("not a name of a request") if path is None else _load_file(path)


def save_offers(root: Path, slug: str, offers: Offers, run: Callable = run_bounded) -> CheckResult:
    """Write the file in one step, only where git ignores it. With any problem it stays as it was."""
    path = _path(root, slug)
    if path is None:
        return _refused("not a name of a request")
    guard = protected_path(Path(root), f"{OFFERS_REL}/{slug}/offers.yml", run)
    if guard.status is not CheckStatus.PASSED:
        return guard
    old = _load_file(path)
    if isinstance(old, CheckResult):
        return old
    try:
        text = _dump(offers)
        if _parse(text.encode("utf-8")) != offers:  # never write a file that would not be read back
            return _result(CheckStatus.ERROR, "the offers cannot be saved as they are", path)
        _write(path, text)
    except (OSError, ValueError, _Malformed, yaml.YAMLError):  # a ValueError here may quote a value
        return _result(CheckStatus.ERROR, "the offers file cannot be written", path)
    return _result(CheckStatus.PASSED, "the offers are saved", path)


def _change(root: Path, slug: str, change: Callable[[Offers], "tuple[Offers, str] | CheckResult"]) -> CheckResult:
    offers = load_offers(root, slug)
    if isinstance(offers, CheckResult):
        return offers
    changed = change(offers)
    if isinstance(changed, CheckResult):
        return changed
    saved = save_offers(root, slug, changed[0])
    return replace(saved, message=changed[1]) if saved.status is CheckStatus.PASSED else saved


def _offer_of(offers: Offers, offer: str) -> Offer | None:
    return next((o for o in offers.offers if o.id == offer), None)


def _with_offer(offers: Offers, offer: Offer) -> Offers:
    return replace(offers, offers=tuple(offer if o.id == offer.id else o for o in offers.offers))


def _with_newest(offers: Offers, offer: Offer, version: Version) -> Offers:
    return _with_offer(offers, replace(offer, versions=(*offer.versions[:-1], version)))


def _request_of(root: Path, slug: str, round_number: int) -> Request | CheckResult:
    path = request_files(Path(root), slug).get(round_number)
    if path is None:
        return _refused(f"there is no request of round {round_number}")
    return load_request(path)


# --- offers and versions -----------------------------------------------------------------------------

def _letters(number: int) -> str:
    """1 is A, 26 is Z, 27 is AA."""
    letters = ""
    while number:
        number, rest = divmod(number - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def add_offer(root: Path, slug: str, name: str) -> CheckResult:
    def change(offers: Offers):
        clean = " ".join(name.split())
        if not clean:
            return _refused("give the name of the firm")
        for offer in offers.offers:
            if offer.name.casefold() == clean.casefold():
                return _refused(f"the firm is there already as {offer.id}")
        new = Offer(f"OFF-{_letters(len(offers.offers) + 1)}", clean)
        return replace(offers, offers=(*offers.offers, new)), f"added {new.id}"

    return _change(root, slug, change)


def _same_cost(one: Extra, other: Extra) -> int:
    """2: the same name, kind and release; 1: the same name, and nothing said in both differs; 0: another cost."""
    if one.name.casefold() != other.name.casefold():
        return 0
    pairs = ((one.kind, other.kind), (one.release, other.release))
    if all(a == b for a, b in pairs):
        return 2
    return 0 if any(a and b and a != b for a, b in pairs) else 1


def _carry(old: Version, new: Version) -> Version:
    """`new` with what it says nothing about taken from `old`, each marked with the version it first stood in."""
    def mark(value: Value) -> Value:
        return replace(value, origin="carried", carried_from=value.carried_from or old.number)

    def values(before: dict[str, Value], after: dict[str, Value]) -> dict[str, Value]:
        found = dict(after)
        for key, value in before.items():
            if value.state != "missing" and (key not in found or found[key].state == "missing"):
                found[key] = mark(value)
        return found

    extras, places = list(new.extras), {}  # the place of an old cost -> of the new one that restates it
    for wanted in (2, 1):
        for n, extra in enumerate(old.extras):
            at = None if n in places else next(
                (i for i, e in enumerate(new.extras) if i not in places.values() and _same_cost(e, extra) == wanted),
                None)
            if at is not None:
                places[n] = at
    for n, extra in enumerate(old.extras):
        at = places.get(n)
        if at is None:
            extras.append(replace(extra, value=mark(extra.value)))
        elif extras[at].value.state == "missing":
            extras[at] = replace(extra, value=mark(extra.value))
    said = {(e.kind, e.text.casefold(), e.part) for e in new.exclusions}
    exclusions = new.exclusions + tuple(
        replace(e, carried_from=e.carried_from or old.number, source=None if e.source is None else mark(e.source))
        for e in old.exclusions if (e.kind, e.text.casefold(), e.part) not in said)
    carried = replace(
        new, parts=values(old.parts, new.parts), answers=values(old.answers, new.answers),
        terms=values(old.terms, new.terms), extras=tuple(extras), exclusions=exclusions,
        unread=tuple(dict.fromkeys((*old.unread, *new.unread))))
    if new.price_kind == "missing" and new.price_kind_read is None:
        source = old.price_kind_read or _from_form(old, "price-kind")
        carried = replace(carried, price_kind=old.price_kind, price_kind_read=None if source is None else mark(source))
    if new.valid_until is None and new.valid_until_read is None:
        source = old.valid_until_read or _from_form(old, "valid-until")
        carried = replace(carried, valid_until=old.valid_until,
                          valid_until_read=None if source is None else mark(source))
    return carried


def add_version(root: Path, slug: str, offer: str, version: Version, *, carry: bool) -> CheckResult:
    """Add the next version of an offer; its number is given here. Earlier versions and points stay as they are."""
    def change(offers: Offers):
        found = _offer_of(offers, offer)
        if found is None:
            return _refused("there is no such offer")
        request = _request_of(root, slug, version.round)
        if isinstance(request, CheckResult):
            return request
        if str(request.art.meta.get("status", "")).strip() != "approved":
            return _refused(f"round {version.round} of the request is not approved")
        new = replace(version, number=found.versions[-1].number + 1 if found.versions else 1)
        if carry and found.versions:
            old = found.versions[-1]
            if old.round != new.round:
                return _refused("values are not carried from another round of the request")
            new = _carry(old, new)
        return (_with_offer(offers, replace(found, versions=(*found.versions, new))),
                f"{offer}: version {new.number} added")

    return _change(root, slug, change)


# --- values ------------------------------------------------------------------------------------------

def _said(value: Value) -> str:
    said = [value.state]
    if value.amount is not None:
        said.append(format_number(value.amount))
    if value.hours is not None:
        said.append(f"hours {format_number(value.hours)}")
    if value.included_in:
        said.append(value.included_in)
    if value.words:
        said.append(value.words)
    return ", ".join(said)


def merge_values(form: Value | None, document: Value | None, *, words_matter: bool = False) -> Value:
    """One value from the form and the document of a version. Neither wins: what differs is `unclear`, with both.

    `words_matter` is for terms, where the words are the answer."""
    if document is None or document.state == "missing":
        return form or document or Value("missing")
    if form is None or form.state == "missing":
        return document
    same = ((form.state, form.amount, form.included_in) == (document.state, document.amount, document.included_in)
            and (form.hours is None or document.hours is None or form.hours == document.hours)
            and not (words_matter and form.words and document.words
                     and normalize_quote(form.words) != normalize_quote(document.words)))
    proposed = "proposed" in (form.status, document.status)
    if same:
        borrowed = form.hours is None and document.hours is not None
        return replace(form, hours=document.hours if borrowed else form.hours, words=form.words or document.words,
                       place=form.place or document.place, quote=form.quote or document.quote,
                       status=document.status if borrowed else form.status)
    return Value("unclear", words=f"form: {_said(form)} | document: {_said(document)}", origin="document",
                 status="proposed" if proposed else form.status, place=document.place, quote=document.quote,
                 differs=True, form=form)


QUOTE_GAP = "[...]"                                      # between the pieces of the quote of a computed price
_CALC_NUMBER = r"[0-9]+(?:\.[0-9]{1,2})?"
_SUM_RE = re.compile(rf"{_CALC_NUMBER}(?:\s*\+\s*{_CALC_NUMBER})+")
_MONTHLY_RE = re.compile(rf"({_CALC_NUMBER})\s*\*\s*12")
_MONTH_WORD_RE = re.compile(r"\bmonth|\bmies(?:i[ąę]c|\.)|/\s*(?:mo|mc|m-c)\b", re.IGNORECASE)


def _readings(text: str) -> list[set[Decimal]]:
    """Every number in `text` with what it can mean: `1.500` is one and a half or fifteen hundred."""
    found = []
    for match in _NUMBER_RE.finditer(_ID_RE.sub(" ", text)):
        token = re.sub(r"[ \u00a0\u202f]", "", match.group())
        marks = [c for c in token if c in ".,"]
        if not marks:
            found.append({Decimal(token)})
        elif len(set(marks)) > 1:  # the last mark is the decimal one
            head, _, tail = token.rpartition(marks[-1])
            found.append({Decimal(head.replace(".", "").replace(",", "") + "." + tail)})
        elif len(marks) > 1:
            found.append({Decimal(token.replace(marks[0], ""))})
        else:
            head, _, tail = token.partition(marks[0])
            readings = {Decimal(f"{head}.{tail}")}
            if len(tail) == 3 and len(head) <= 3 and head != "0" and token == match.group():
                readings.add(Decimal(head + tail))
            found.append(readings)
    return found


def _meanings(quote: str) -> list[tuple[set[Decimal], bool]]:
    """Every number of a quote with what it can mean as an amount, and whether it is exact: `12 tys.` is 12 000, and
    the ends of a range or a number after "from" are not one amount."""
    text = _ID_RE.sub(" ", quote)
    found = []
    for match in _NUMBER_RE.finditer(text):
        before, after = text[:match.start()], text[match.end():]
        readings = set().union(*_readings(match.group()))
        scale = _SCALE_RE.match(after)
        if scale:
            readings = {number * (1000 if scale["thousand"] else 1_000_000) for number in readings}
            after = after[scale.end():].lstrip(".")
        first, _, rest = match.group().replace("\u00a0", " ").replace("\u202f", " ").partition(" ")
        if rest and len(first) == 1 and _ORDINAL_RE.search(before):  # "stage 2 500" is 2 500, or 500 for stage 2
            readings |= set().union(*_readings(rest))
        exact = not (_ABOUT_RE.search(before) or _RANGE_AFTER_RE.match(after) or _RANGE_BEFORE_RE.search(before))
        found.append((readings, exact))
    return found


def _checked(value: Value, target: str, request: Request, text: str) -> Value | str:
    """The value as it is stored, or why it is refused. The reason holds nothing of the value."""
    prefix = target.split("-")[0]
    known = {"PART": request.parts, "REQ": request.requirements, "NFR": request.requirements, "TQ": request.terms}
    if target not in {row.id for row in known.get(prefix, ())}:
        return "the request has no such id"
    if value.state not in (STATES if prefix == "PART" else ANSWERS):
        return f"{target} cannot have this state"
    numbers = [n for n in (value.amount, value.hours) if n is not None]
    if prefix != "PART" and (numbers or value.included_in or value.calc):
        return f"{target} takes words only, no number"
    if value.state == "missing":
        return f"{target}: a missing value has no number" if numbers else value
    return _supported(value, target, request, text)


def _unquoted(value: Value, label: str, text: str) -> str | None:
    """Why the quote and the place do not support a reading; None when they do. The quote of a computed price may hold
    several pieces of the text, with `[...]` between them."""
    pieces = value.quote.split(QUOTE_GAP) if value.calc else [value.quote]
    if any(not piece.strip() or normalize_quote(piece) not in normalize_quote(text) for piece in pieces):
        return f"{label}: the quote is not in the text of the offer"
    if not value.place.strip():
        return f"{label}: give the place of the quote"
    return None


def _calculated(value: Value, target: str, request: Request) -> Value | str:
    """A price computed from numbers of its quote: a sum of at least two, or a monthly price of a yearly part times 12.
    Each number of the quote counts once; a range or a number that can mean two amounts makes the price `unclear`."""
    if value.state != "price" or value.amount is not None or value.hours is not None:
        return f"{target}: a computed price takes the state `price` and no other number"
    monthly = _MONTHLY_RE.fullmatch(value.calc)
    if not monthly and not _SUM_RE.fullmatch(value.calc):
        return f"{target}: compute only a sum, `100 + 200`, or a year from a month, `100 * 12`"
    if monthly:
        part = next((p for p in request.parts if p.id == target), None)
        if part is None or part.payment != "yearly" or not _MONTH_WORD_RE.search(value.quote):
            return f"{target}: times 12 is only for a yearly part with a price for a month in the quote"
    numbers = [Decimal(monthly.group(1))] if monthly else [Decimal(n) for n in value.calc.split("+")]
    left = _meanings(value.quote)
    for number in numbers:
        holding = [m for m in left if number in m[0]]
        if not holding:
            return f"{target}: a number is not in the quote"
        best = min(holding, key=lambda m: (len(m[0]) > 1, not m[1]))
        if len(best[0]) > 1 or not best[1]:
            return replace(value, state="unclear", words=value.quote, calc="")
        left.remove(best)
    return replace(value, amount=numbers[0] * 12 if monthly else sum(numbers, Decimal(0)))


def _supported(value: Value, target: str, request: Request, text: str) -> Value | str:
    """A part or an extra cost against its quote: as it is stored, or why it is refused."""
    refusal = _unquoted(value, target, text)
    if refusal:
        return refusal
    if value.calc:
        return _calculated(value, target, request)
    numbers = [n for n in (value.amount, value.hours) if n is not None]
    meanings = _meanings(value.quote)
    unsure = False
    for number in numbers:
        holding = [(readings, exact) for readings, exact in meanings if number in readings]
        if number < 0 or not holding:
            return f"{target}: a number is not in the quote"
        unsure = unsure or all(len(readings) > 1 or not exact for readings, exact in holding)
    if value.state == "price" and value.amount is None:
        return f"{target}: a price needs a number"
    if value.state == "included" and (value.included_in == target
                                      or value.included_in not in {p.id for p in request.parts}):
        return f"{target}: name the other part it is included in"
    if unsure or (value.amount is not None and value.state != "price"):
        return replace(value, state="unclear", amount=None, hours=None, included_in=None, words=value.quote)
    if value.state == "unclear":
        return replace(value, words=value.words or value.quote)
    return value


def set_value(root: Path, slug: str, offer: str, target: str, value: Value, text: str) -> CheckResult:
    """A value that the agent read in a document of the newest version. It stays `proposed` until a person confirms it.

    `target` is a `PART-`, `REQ-`, `NFR-` or `TQ-` id, `price-kind` or `valid-until` (for these two the value is
    `yes` with the kind or the day in `words`, or `unclear`). `text` is the text of that document. Against a value of
    the form, the two are merged."""
    def change(offers: Offers):
        found = _offer_of(offers, offer)
        if found is None or not found.versions:
            return _refused("there is no such offer with a version")
        version = found.versions[-1]
        request = _request_of(root, slug, version.round)
        if isinstance(request, CheckResult):
            return request
        if target in VERSION_TARGETS:
            read = _checked_term_of_version(_as_read(value), target, text)
            if isinstance(read, str):
                return _refused(read)
            changed = _set_of_version(version, target, read)
            return (_with_newest(offers, found, changed),
                    f"{offer} {target}: stored as {_readable(changed)[target].state}")
        read = _checked(_as_read(value), target, request, text)
        if isinstance(read, str):
            return _refused(read)
        name = "parts" if target.startswith("PART-") else "terms" if target.startswith("TQ-") else "answers"
        values = dict(getattr(version, name))
        old = values.get(target)
        form = None if old is None else _form_reading(old)  # an answer of a new version replaces a carried value
        values[target] = read if form is None or form.state == "missing" else merge_values(
            form, read, words_matter=name == "terms")
        stored = values[target].state
        return (_with_newest(offers, found, replace(version, **{name: values})),
                f"{offer} {target}: stored as {stored}")

    return _change(root, slug, change)


def confirm_values(root: Path, slug: str, offer: str, targets: list[str], by: str, today: dt.date) -> CheckResult:
    """A person confirms values of the newest version: all of `targets` or none."""
    def change(offers: Offers):
        found = _offer_of(offers, offer)
        if found is None or not found.versions:
            return _refused("there is no such offer with a version")
        if not is_known(by, Path(root)):
            return _refused("`by` must be a role: ROLE-, STK- or SPEC-")
        version = found.versions[-1]
        readable = _readable(version)
        if not targets:
            return _refused("name the values to confirm")
        if any(target not in readable for target in targets):
            return _refused("a named value is not in the newest version; nothing is confirmed")
        for target in targets:
            version = _put(version, target, replace(readable[target], status="confirmed", by=by, day=today))
        return _with_newest(offers, found, version), f"{offer}: confirmed {len(set(targets))}"

    return _change(root, slug, change)


def set_score(root: Path, slug: str, offer: str, criterion: str, points: Decimal, by: str,
              today: dt.date) -> CheckResult:
    """Points that a person gives to the newest version; they replace the earlier ones of the same criterion."""
    def change(offers: Offers):
        found = _offer_of(offers, offer)
        if found is None or not found.versions:
            return _refused("there is no such offer with a version")
        if not is_known(by, Path(root)):
            return _refused("`by` must be a role: ROLE-, STK- or SPEC-")
        if not points.is_finite() or not 0 <= points <= _POINTS_MAX or points * 2 != int(points * 2):
            return _refused("points are 0 to 5 in steps of 0.5")
        version = found.versions[-1]
        request = _request_of(root, slug, version.round)
        if isinstance(request, CheckResult):
            return request
        if criterion not in {c.id for c in request.criteria}:
            return _refused("the request has no such criterion")
        kept = tuple(s for s in offers.scores
                     if (s.offer, s.version, s.criterion) != (offer, version.number, criterion))
        score = Score(offer, version.number, criterion, points, by, today)
        return replace(offers, scores=(*kept, score)), f"{offer} {criterion}: points saved"

    return _change(root, slug, change)


# --- the kind of price, the validity day, extra costs, assumptions and exclusions ----------------------

def _day_in(quote: str, day: dt.date) -> bool:
    """The day, the month (as a number or a name) and the year of `day` all stand in the quote."""
    numbers = [int(n) for n in re.findall(r"[0-9]+", quote)]
    if day.year not in numbers or day.day not in numbers:
        return False
    named = [n for n, stems in enumerate(_MONTHS, 1) if re.search(rf"\b(?:{stems})", quote.casefold())]
    if named:
        return day.month in named
    numbers.remove(day.year)
    numbers.remove(day.day)
    return day.month in numbers


def _checked_term_of_version(value: Value, target: str, text: str) -> Value | str:
    """A reading of the kind of price or of the validity day: `yes` with it in `words`, or `unclear`."""
    if value.state not in ("yes", "unclear"):
        return f"{target} is `yes` with what was read, or `unclear`"
    if value.amount is not None or value.hours is not None or value.included_in or value.calc:
        return f"{target} takes words only, no number"
    refusal = _unquoted(value, target, text)
    if refusal:
        return refusal
    if value.state == "unclear":
        return replace(value, words=value.words or value.quote)
    if target == "price-kind":
        return value if value.words in PRICE_KINDS[:-1] else f"{target}: name one of {', '.join(PRICE_KINDS[:-1])}"
    try:
        day = dt.date.fromisoformat(value.words)
    except ValueError:
        return f"{target}: give the day as YYYY-MM-DD"
    return value if _day_in(value.quote, day) else f"{target}: the day is not in the quote"


def _from_form(version: Version, target: str) -> Value | None:
    """What the version holds without a reading, as a value: it came from the form."""
    if target == "price-kind":
        said = "" if version.price_kind == "missing" else version.price_kind
    else:
        said = "" if version.valid_until is None else version.valid_until.isoformat()
    return Value("yes", words=said) if said else None


def _form_reading(old: Value) -> Value | None:
    """What the form said, for a new reading of a document to be merged with; None: the new reading replaces."""
    if old.origin == "carried":
        return None
    return old.form if old.differs else old if old.origin == "form" else None


def _set_of_version(version: Version, target: str, read: Value) -> Version:
    old = version.price_kind_read if target == "price-kind" else version.valid_until_read
    form = _from_form(version, target) if old is None else _form_reading(old)
    value = read if form is None else merge_values(form, read, words_matter=True)
    if target == "price-kind":
        return replace(version, price_kind=value.words if value.state == "yes" else "missing", price_kind_read=value)
    day = dt.date.fromisoformat(value.words) if value.state == "yes" else None
    return replace(version, valid_until=day, valid_until_read=value)


def _readable(version: Version) -> dict[str, Value]:
    """Every value of a version that a person can confirm, by its target."""
    found = {"price-kind": version.price_kind_read, "valid-until": version.valid_until_read,
             **version.parts, **version.answers, **version.terms}
    found |= {f"EXTRA-{n}": e.value for n, e in enumerate(version.extras, 1)}
    found |= {f"EXCL-{n}": e.source for n, e in enumerate(version.exclusions, 1)}
    return {target: value for target, value in found.items() if value is not None}


def _put(version: Version, target: str, value: Value) -> Version:
    item = _ITEM_RE.fullmatch(target)
    if item:
        name, attribute = ("extras", "value") if item[1] == "EXTRA" else ("exclusions", "source")
        rows = list(getattr(version, name))
        rows[int(item[2]) - 1] = replace(rows[int(item[2]) - 1], **{attribute: value})
        return replace(version, **{name: tuple(rows)})
    if target in VERSION_TARGETS:
        return replace(version, **{f"{target.replace('-', '_')}_read": value})
    name = "parts" if target in version.parts else "answers" if target in version.answers else "terms"
    return replace(version, **{name: {**getattr(version, name), target: value}})


def proposed(version: Version) -> list[str]:
    """The targets that nobody has confirmed yet; while there is one, a comparison is a draft."""
    return [target for target, value in _readable(version).items() if value.status == "proposed"]


def _replaced(rows: tuple, replaces: str, prefix: str, value_of: Callable) -> int | None:
    """The place of an entry that may be read again: from a document only, and not confirmed yet."""
    item = _ITEM_RE.fullmatch(replaces)
    if not item or item[1] != prefix or int(item[2]) > len(rows):
        return None
    value = value_of(rows[int(item[2]) - 1])
    if value is None or (value.origin, value.status, value.differs) != ("document", "proposed", False):
        return None
    return int(item[2]) - 1


def _merge_extra(old: Extra, new: Extra) -> Extra:
    """A cost read in a document against the row that is there. What differs from the form is unclear."""
    form = _form_reading(old.value)
    if form is None:
        if old.value.origin == "carried":
            return replace(new, kind=new.kind or old.kind, release=new.release or old.release)
        return new
    said, borrowed, conflict = {}, [], False
    for name in ("kind", "release"):
        stated = "" if name in old.borrowed else getattr(old, name)
        read = getattr(new, name)
        conflict = conflict or bool(stated and read and stated != read)
        said[name] = stated or read
        if not stated and read:
            borrowed.append(name)
    value = merge_values(form, new.value)
    if conflict:
        words = (f"form: {', '.join(filter(None, (_said(form), old.kind, old.release)))} | document: "
                 f"{', '.join(filter(None, (_said(new.value), new.kind, new.release)))}")
        value = Value("unclear", words=words, origin="document", status="proposed", place=new.value.place,
                      quote=new.value.quote, differs=True, form=form)
    elif borrowed and not value.differs:
        value = replace(value, status="proposed", place=value.place or new.value.place,
                        quote=value.quote or new.value.quote)
    return replace(old, value=value, borrowed=tuple(borrowed), **said)


def propose_item(root: Path, slug: str, offer: str, item: Extra | Exclusion, text: str, *,
                 replaces: str | None = None) -> CheckResult:
    """An extra cost, an assumption or an exclusion read in a document of the newest version; it stays `proposed`.

    The same assumption or exclusion, or a cost of the same name whose kind and release do not differ, is read again,
    not added twice; a one-off and a yearly cost of one name are two costs. `replaces` names an unconfirmed reading (`EXTRA-<n>`, `EXCL-<n>`) that this one corrects."""
    def change(offers: Offers):
        found = _offer_of(offers, offer)
        if found is None or not found.versions:
            return _refused("there is no such offer with a version")
        version = found.versions[-1]
        request = _request_of(root, slug, version.round)
        if isinstance(request, CheckResult):
            return request
        add = _add_extra if isinstance(item, Extra) else _add_exclusion
        added = add(version, item, request, text, replaces)
        if isinstance(added, str):
            return _refused(added)
        return _with_newest(offers, found, added[0]), f"{offer} {added[1]}"

    return _change(root, slug, change)


def _as_read(value: Value) -> Value:
    return replace(value, origin="document", status="proposed", by="", day=None, carried_from=None, differs=False,
                   form=None)


def _add_extra(version: Version, item: Extra, request: Request, text: str,
               replaces: str | None) -> tuple[Version, str] | str:
    label = "extra cost"
    name = " ".join(item.name.split())
    if not name:
        return f"{label}: give its name"
    if item.kind not in ("", *PAYMENTS) or item.release not in ("", *RELEASES):
        return f"{label}: the kind is one-off or yearly, the release first or later, or empty"
    if item.value.state not in STATES:
        return f"{label} cannot have this state"
    value = _supported(_as_read(item.value), label, request, text)
    if isinstance(value, str):
        return value
    new = Extra(name, item.kind, item.release, value)
    rows = list(version.extras)
    if replaces is None:
        places = next((found for wanted in (2, 1)
                       if (found := [i for i, e in enumerate(rows) if _same_cost(e, new) == wanted])), [])
        if not places:  # what differs from the form is unclear, not a second cost
            places = [i for i, e in enumerate(rows)
                      if e.name.casefold() == name.casefold() and _form_reading(e.value) is not None]
        if len(places) > 1:
            return f"{label}: there are several costs of this name; give the kind and the release"
        at = places[0] if places else None
    else:
        at = _replaced(version.extras, replaces, "EXTRA", lambda e: e.value)
        if at is None:
            return "only an unconfirmed reading of a document is replaced"
    if at is None:
        rows.append(new)
        at = len(rows) - 1
    else:
        rows[at] = _merge_extra(rows[at], new)
    return replace(version, extras=tuple(rows)), f"EXTRA-{at + 1}: stored as {rows[at].value.state}"


def _add_exclusion(version: Version, item: Exclusion, request: Request, text: str,
                   replaces: str | None) -> tuple[Version, str] | str:
    label = "assumption or exclusion"
    words = " ".join(item.text.split())
    if not words or item.kind not in EXCLUSION_KINDS:
        return f"{label}: give its text, and `assumption` or `exclusion`"
    if item.part and item.part not in {p.id for p in request.parts}:
        return f"{label}: the request has no such part"
    source = item.source or Value("yes")
    refusal = _unquoted(source, label, text)
    if refusal:
        return refusal
    quoted = set().union(*_readings(source.quote))
    if any(not readings & quoted for readings in _readings(words)):
        return f"{label}: a number is not in the quote"
    new = Exclusion(words, item.part, item.kind, source=_as_read(Value("yes", place=source.place, quote=source.quote)))
    rows = list(version.exclusions)
    if replaces is None:
        same = (new.kind, words.casefold(), new.part)
        at = next((i for i, e in enumerate(rows) if (e.kind, e.text.casefold(), e.part) == same), None)
        if at is not None and (rows[at].source is None or rows[at].source.origin == "form"):
            return version, f"EXCL-{at + 1}: already there"
    else:
        at = _replaced(version.exclusions, replaces, "EXCL", lambda e: e.source)
        if at is None:
            return "only an unconfirmed reading of a document is replaced"
    if at is None:
        rows.append(new)
        at = len(rows) - 1
    else:
        rows[at] = new
    return replace(version, exclusions=tuple(rows)), f"EXCL-{at + 1}: stored as proposed"


# --- what no file for a firm may hold ----------------------------------------------------------------

def _all_offers(root: Path) -> list[tuple[str, Offer]] | CheckResult:
    """Every offer of every request; the error of the first file that cannot be read."""
    folder = Path(root) / OFFERS_REL
    try:
        slugs = sorted(p.name for p in folder.iterdir())
    except FileNotFoundError:
        return []
    except OSError:
        return _result(CheckStatus.ERROR, "the offers cannot be listed", folder)
    found = []
    for slug in slugs:
        if not (folder / slug / "offers.yml").is_file():
            if any(re.fullmatch(r"OFF-[A-Z]+-v[0-9]+\.md", p.name) for p in (folder / slug).glob("OFF-*.md")):
                return _result(CheckStatus.ERROR, "texts of offers are here without the offers file, so names and "
                               "prices of firms are unknown: restore it from your copy, or delete the texts",
                               folder / slug)
            continue
        offers = _load_file(folder / slug / "offers.yml")
        if isinstance(offers, CheckResult):
            return offers
        found += [(slug, offer) for offer in offers.offers]
    return found


# Numbers in the words of a firm that are no price: `12 months`, `30 %`, `2027-01-31`.
_NO_PRICE_RE = re.compile(r"(?<![\d.,])(?:\d{4}-\d{2}-\d{2}|\d+(?:[.,]\d+)?\s?(?:%|(?:days?|weeks?|months?|years?|dni"
                          r"|dnia|dzień|tydzień|tygodni\w*|miesi\w+|lat|lata|roku?)\b))", re.IGNORECASE)


def _all_values(version: Version) -> list[Value]:
    values = [*version.parts.values(), *version.answers.values(), *version.terms.values(),
              *(e.value for e in version.extras)]
    values += [v for v in (version.price_kind_read, *(e.source for e in version.exclusions)) if v is not None]
    return values + [v.form for v in values if v.form is not None]


def _prices(version: Version) -> set[Decimal]:
    """Every amount of a version, also those written in its words ("from 3 000")."""
    values = _all_values(version)
    found = {v.amount for v in values if v.amount is not None}
    found |= set(version.firm_totals.values())
    texts = [t for v in values for t in (v.words, v.quote)] + [e.text for e in version.exclusions]
    for text in texts:
        said = _NO_PRICE_RE.sub(" ", text)
        found = found.union(*_readings(said), *(readings for readings, _ in _meanings(said)))
    return found - {Decimal(0)}


def _computed(root: Path, slug: str, version: Version) -> set[Decimal] | CheckResult:
    """The totals of the comparison. Without the request there are no scopes, only the sum of all prices."""
    from .rfp_totals import totals  # here, because it imports this module

    path = request_files(root, slug).get(version.round)
    if path is None:
        rows = [*version.parts.values(), *(e.value for e in version.extras)]
        return {sum((v.amount for v in rows if v.state == "price" and v.amount is not None), Decimal(0))} - {Decimal(0)}
    request = load_request(path)
    if isinstance(request, CheckResult):
        return _result(CheckStatus.ERROR, "a request cannot be read, so the totals of its offers cannot be searched "
                       "for", path)
    sums = {scope: total.value for scope, total in totals(request, version).items()}
    # beside the scopes also what is left for later, and all of it with one year
    return {*sums.values(), sums["all"] - sums["first"], sums["all"] + sums["yearly"]} - {Decimal(0)}


def known_prices(root: Path, *, exact: bool = False) -> dict[tuple[str, str], frozenset[Decimal]] | CheckResult:
    """Prices and computed totals by (slug, offer), and unless `exact` also as they are said when rounded. A file that
    cannot be read gives its error, so that no search passes without them."""
    from .estimate_leaks import _AMOUNT_UNITS, _ONE, _rounded  # here, to keep this module light

    offers = _all_offers(root)
    if isinstance(offers, CheckResult):
        return offers
    known = {}
    for slug, offer in offers:
        found: set[Decimal] = set()
        for version in offer.versions:
            sums = _computed(Path(root), slug, version)
            if isinstance(sums, CheckResult):
                return sums
            found |= _prices(version) | sums
            if not exact:
                amounts = sums | {v.amount for v in _all_values(version) if v.amount is not None}
                # a small price rounded far would refuse ordinary round numbers
                found |= {each for value in amounts for each in _rounded(
                    value, tuple(unit for unit in _AMOUNT_UNITS if unit <= max(_ONE, value / 10)))}
        known[slug, offer.id] = frozenset(found - {Decimal(0)})
    return known


def known_hours(root: Path) -> dict[tuple[str, str], frozenset[Decimal]] | CheckResult:
    """The hours each firm gave, and their sum in every version."""
    offers = _all_offers(root)
    if isinstance(offers, CheckResult):
        return offers
    known = {}
    for slug, offer in offers:
        found: set[Decimal] = set()
        for version in offer.versions:
            found |= {v.hours for v in _all_values(version) if v.hours is not None}
            rows = [*version.parts.values(), *(e.value for e in version.extras)]
            found.add(sum((v.hours for v in rows if v.hours is not None), Decimal(0)))
        known[slug, offer.id] = frozenset(found - {Decimal(0)})
    return known


def known_names(root: Path) -> dict[tuple[str, str], str] | CheckResult:
    offers = _all_offers(root)
    if isinstance(offers, CheckResult):
        return offers
    return {(slug, offer.id): offer.name for slug, offer in offers}
