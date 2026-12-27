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
from .rfp_spec import Request, load_request, request_files
from .spec_engine import run_bounded

OFFERS_REL = ".zavisha/estimate/rfp"
CHECK_ID = "rfp.offers"

STATES = ("price", "included", "not-offered", "missing", "unclear")   # a part or an extra cost
ANSWERS = ("yes", "partly", "no", "missing", "unclear")               # a requirement or a term; a term: `yes` = answered
PRICE_KINDS = ("fixed", "estimate", "time and materials", "missing")
ORIGINS = ("form", "document", "carried")
STATUSES = ("read", "proposed", "confirmed")
EXCLUSION_KINDS = ("exclusion", "assumption")

_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_OFFER_RE = re.compile(r"OFF-[A-Z]+")
_DECIMAL_RE = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
_ID_RE = re.compile(r"\b[A-Z]{1,5}-[0-9]+\b")
_NUMBER_RE = re.compile(r"[0-9]+(?:[ \u00a0\u202f][0-9]{3}(?![0-9]))*(?:[.,][0-9]+)*")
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


@dataclass(frozen=True)
class Extra:
    name: str = _secret()
    kind: str = ""                             # one-off or yearly; empty: not given
    release: str = ""                          # first or later; empty: not given
    value: Value = field(default_factory=lambda: Value("missing"))


@dataclass(frozen=True)
class Exclusion:
    text: str = _secret()
    part: str = ""
    kind: str = "exclusion"                    # or assumption
    carried_from: int | None = None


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
    return _record(Extra, node, {"value": _value(STATES)})


def _exclusion(node: object) -> Exclusion:
    return _record(Exclusion, node, {"kind": _one_of(EXCLUSION_KINDS), "carried_from": _int})


def _version(node: object) -> Version:
    return _record(Version, node, {
        "number": _int, "received": _date, "round": _int, "digests": _by_key(_text),
        "price_kind": _one_of(PRICE_KINDS), "parts": _by_key(_value(STATES)), "extras": _rows(_extra),
        "exclusions": _rows(_exclusion), "answers": _by_key(_value(ANSWERS)), "terms": _by_key(_value(ANSWERS)),
        "unread": _rows(_text), "valid_until": _date, "firm_totals": _by_key(_decimal)})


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


_HEAD = ("# Offers of firms. Git ignores this file: keep a copy. Written by the program; do not edit it and never paste\n"
         "# it into a conversation.\n")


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

    extras, used = list(new.extras), set()
    for extra in old.extras:
        at = next((i for i, e in enumerate(extras)
                   if i not in used and e.name.casefold() == extra.name.casefold()), None)
        if at is None:
            at = len(extras)
            extras.append(replace(extra, value=mark(extra.value)))
        elif extras[at].value.state == "missing":
            extras[at] = replace(extra, value=mark(extra.value))
        used.add(at)
    said = {(e.kind, e.text.casefold(), e.part) for e in new.exclusions}
    exclusions = new.exclusions + tuple(
        replace(e, carried_from=e.carried_from or old.number)
        for e in old.exclusions if (e.kind, e.text.casefold(), e.part) not in said)
    return replace(
        new, parts=values(old.parts, new.parts), answers=values(old.answers, new.answers),
        terms=values(old.terms, new.terms), extras=tuple(extras), exclusions=exclusions,
        price_kind=old.price_kind if new.price_kind == "missing" else new.price_kind,
        unread=tuple(dict.fromkeys((*old.unread, *new.unread))),
        valid_until=new.valid_until or old.valid_until)


def add_version(root: Path, slug: str, offer: str, version: Version, *, carry: bool) -> CheckResult:
    """Add the next version of an offer; its number is given here. Earlier versions and their points stay as they are."""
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


def _checked(value: Value, target: str, request: Request, text: str) -> Value | str:
    """The value as it is stored, or why it is refused. The reason holds nothing of the value."""
    prefix = target.split("-")[0]
    known = {"PART": request.parts, "REQ": request.requirements, "NFR": request.requirements, "TQ": request.terms}
    if target not in {row.id for row in known.get(prefix, ())}:
        return "the request has no such id"
    if value.state not in (STATES if prefix == "PART" else ANSWERS):
        return f"{target} cannot have this state"
    numbers = [n for n in (value.amount, value.hours) if n is not None]
    if prefix != "PART" and (numbers or value.included_in):
        return f"{target} takes words only, no number"
    if value.state == "missing":
        return f"{target}: a missing value has no number" if numbers else value
    if not value.quote.strip() or normalize_quote(value.quote) not in normalize_quote(text):
        return f"{target}: the quote is not in the text of the offer"
    if not value.place.strip():
        return f"{target}: give the place of the quote"
    readings = _readings(value.quote)
    unsure = False
    for number in numbers:
        holding = [r for r in readings if number in r]
        if number < 0 or not holding:
            return f"{target}: a number is not in the quote"
        unsure = unsure or all(len(r) > 1 for r in holding)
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

    `text` is the text of that document. Against a value of the form, the two are merged."""
    def change(offers: Offers):
        found = _offer_of(offers, offer)
        if found is None or not found.versions:
            return _refused("there is no such offer with a version")
        version = found.versions[-1]
        request = _request_of(root, slug, version.round)
        if isinstance(request, CheckResult):
            return request
        read = replace(value, origin="document", status="proposed", by="", day=None, carried_from=None,
                       differs=False, form=None)
        read = _checked(read, target, request, text)
        if isinstance(read, str):
            return _refused(read)
        name = "parts" if target.startswith("PART-") else "terms" if target.startswith("TQ-") else "answers"
        values = dict(getattr(version, name))
        old = values.get(target)
        form = None
        if old is not None and old.origin != "carried":  # an answer of a new version replaces a carried value
            form = old.form if old.differs else old if old.origin == "form" else None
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
        names = ("parts", "answers", "terms")
        groups = {name: dict(getattr(version, name)) for name in names}
        if not targets:
            return _refused("name the values to confirm")
        for target in targets:
            group = next((g for g in groups.values() if target in g), None)
            if group is None:
                return _refused("a named value is not in the newest version; nothing is confirmed")
            group[target] = replace(group[target], status="confirmed", by=by, day=today)
        return (_with_newest(offers, found, replace(version, **groups)),
                f"{offer}: confirmed {len(set(targets))}")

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
            continue
        offers = _load_file(folder / slug / "offers.yml")
        if isinstance(offers, CheckResult):
            return offers
        found += [(slug, offer) for offer in offers.offers]
    return found


def _prices(version: Version) -> set[Decimal]:
    """Every amount of a version, also those written in its words ("from 3 000")."""
    values = [*version.parts.values(), *version.answers.values(), *version.terms.values(),
              *(e.value for e in version.extras)]
    values += [v.form for v in values if v.form is not None]
    found = {v.amount for v in values if v.amount is not None}
    found |= set(version.firm_totals.values())
    texts = [t for v in values for t in (v.words, v.quote)] + [e.text for e in version.exclusions]
    for text in texts:
        for readings in _readings(text):
            found |= readings
    return found - {Decimal(0)}


def known_prices(root: Path) -> dict[tuple[str, str], frozenset[Decimal]] | CheckResult:
    """Prices by (slug, offer). A file that cannot be read gives its error, so that no search passes without them."""
    offers = _all_offers(root)
    if isinstance(offers, CheckResult):
        return offers
    return {(slug, offer.id): frozenset().union(*(_prices(v) for v in offer.versions)) for slug, offer in offers}


def known_names(root: Path) -> dict[tuple[str, str], str] | CheckResult:
    offers = _all_offers(root)
    if isinstance(offers, CheckResult):
        return offers
    return {(slug, offer.id): offer.name for slug, offer in offers}
