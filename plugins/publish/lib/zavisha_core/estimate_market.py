"""Market rates found in public pages and reports: `.zavisha/estimate/market-rates.yml`, a file that git ignores.

An observation is one rate, or one range, that a publisher states, with the link and the day it was read. The program
computes from them; it never fills a number in. The observations are public and may be shown. A value that breaks a
rule is still not repeated, because it may be an own rate typed in the wrong place.
"""
from __future__ import annotations

import calendar
import datetime as dt
import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from dataclasses import replace as changed
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import yaml

from .estimate_people import is_hour_code, split_code
from .estimate_rates import (AMOUNTS, _Malformed, _mapping, _parse_date, _parse_rate, _text, _write, protected_path)
from .estimate_spec import format_number
from .quotes import source_text
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded

MARKET_REL = ".zavisha/estimate/market-rates.yml"
MARKET_CHECK = "estimate.market-rates"
KINDS = ("client-price", "staff-leasing", "b2b", "employment")
DEFAULT_KIND = "client-price"
LEVELS = ("lowest", "typical", "highest")
UNITS = ("hour", "day", "month")
SOURCE_TYPES = ("report", "price-list", "advert")
UNKNOWN = "unknown"
FIELDS = ("code", "kind", "low", "typical", "high", "per", "currency", "amounts", "country", "source_type",
          "publisher", "url", "published", "place")
_NUMBERS = ("low", "typical", "high")
_MOST = Decimal(1_000_000_000)  # one larger number would stop every later calculation
_MAX_TEXT = {"publisher": 100, "url": 500, "place": 200}
_MOST_HOURS = {"hours_per_day": 24, "hours_per_month": 744}
_TOP = ("hours_per_day", "hours_per_month", "shown_kind", "shown_country", "observations", "taken")
_TAKEN = ("set", "code", "kind", "level", "date", "replaced")

_ID_RE = re.compile(r"MR-[0-9]{3,}")
_CURRENCY_RE = re.compile(r"[A-Z]{3}")
_COUNTRY_RE = re.compile(r"[A-Z]{2}")
_PUBLISHED_RE = re.compile(r"[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?")
_URL_RE = re.compile(r"https?://[^\s/]+\S*")
_SOURCE_RE = re.compile(r"S-[0-9]{3,}")


@dataclass(frozen=True)
class Observation:
    id: str
    code: str
    kind: str
    low: Decimal | None
    typical: Decimal | None
    high: Decimal | None
    per: str
    currency: str
    amounts: str
    country: str
    source_type: str
    publisher: str
    url: str
    published: str  # YYYY-MM-DD, YYYY-MM, YYYY or `unknown`
    read: dt.date
    place: str


@dataclass(frozen=True)
class Taken:
    """A rate that was copied from the market into a rate set. The number itself is in the rates file only."""
    set_name: str
    code: str
    kind: str
    level: str
    date: dt.date
    replaced: bool = False  # the user gave an own rate later; the kind of the set stays known


@dataclass(frozen=True)
class Market:
    observations: tuple[Observation, ...] = ()
    hours_per_day: Decimal | None = None
    hours_per_month: Decimal | None = None
    shown_kind: str = DEFAULT_KIND
    shown_country: str | None = None
    taken: tuple[Taken, ...] = ()


def publisher_key(name: str) -> str:
    """Two spellings of one publisher give one key, also when they differ in characters that nobody sees."""
    seen = "".join(c for c in unicodedata.normalize("NFKC", name) if unicodedata.category(c) != "Cf")
    return " ".join(seen.split()).casefold()


def group_key(seen: Observation) -> tuple[str, str, str, str, str]:
    return seen.code, seen.kind, seen.currency, seen.amounts, seen.country


# --- rules of one observation -------------------------------------------------------------------------

def _date_of(published: str) -> dt.date | None:
    """The first day of what `published` names; None for `unknown` or a wrong form."""
    if not _PUBLISHED_RE.fullmatch(published):
        return None
    parts = [int(part) for part in published.split("-")]
    try:
        return dt.date(*parts, *(1,) * (3 - len(parts)))
    except ValueError:
        return None


def _problems(values: Mapping[str, str], root: Path, today: dt.date) -> tuple[list[str], dict[str, Decimal | None]]:
    """(what is wrong, the numbers). `values` holds text for every field of FIELDS, "" for a missing one."""
    found: list[str] = []

    def need(name: str, ok: object, rule: str) -> None:
        if not values[name]:
            found.append(f"{name} is missing")
        elif not ok:
            found.append(f"{name} must be {rule}")

    need("code", is_hour_code(values["code"], root), "a ROLE- or STK- id or a known specialisation code")
    need("kind", values["kind"] in KINDS, f"one of: {', '.join(KINDS)}")
    need("per", values["per"] in UNITS, f"one of: {', '.join(UNITS)}")
    need("currency", _CURRENCY_RE.fullmatch(values["currency"]), "three capital letters")
    need("amounts", values["amounts"] in AMOUNTS, " or ".join(AMOUNTS))
    need("country", _COUNTRY_RE.fullmatch(values["country"]), "two capital letters")
    need("source_type", values["source_type"] in SOURCE_TYPES, f"one of: {', '.join(SOURCE_TYPES)}")

    for name, longest in _MAX_TEXT.items():
        value = values[name]
        if not value:
            found.append(f"{name} is missing")
        elif (len(value) > longest or value.startswith("=")
              or any(unicodedata.category(c) in ("Cc", "Cn", "Cs", "Zl", "Zp") for c in value)):
            found.append(f"{name} must be one line of at most {longest} characters that does not start with '='")
    url = values["url"]
    if url and not _URL_RE.fullmatch(url):
        if not _SOURCE_RE.fullmatch(url):
            found.append("url must be an http(s) address or the S-NNN id of an imported source")
        elif source_text(url, root)[0] is None:
            found.append("url names a source that is not imported")

    published = values["published"]
    day = _date_of(published)
    need("published", published == UNKNOWN or day is not None, f"a date, a month, a year or '{UNKNOWN}'")
    if day is not None and day > today:
        found.append("published is in the future")

    numbers: dict[str, Decimal | None] = {}
    for name in _NUMBERS:
        numbers[name] = None
        if values[name]:
            valid, number = _parse_rate(values[name])
            if valid and number is not None and number <= _MOST:
                numbers[name] = number
            else:
                found.append(f"{name} must be a number above zero and at most {_MOST}, without an exponent")
    given = [numbers[name] for name in _NUMBERS if numbers[name] is not None]
    if not any(values[name] for name in _NUMBERS):
        found.append("at least one of low, typical and high is needed")
    elif given != sorted(given):
        found.append("low, typical and high must not go down")
    return found, numbers


# --- reading -----------------------------------------------------------------------------------------

def _sequence(node: yaml.Node, where: str) -> list[yaml.Node]:
    if not isinstance(node, yaml.SequenceNode):
        raise _Malformed(f"{where} must be a list", node)
    return node.value


def _row(node: yaml.Node, where: str, keys: tuple[str, ...]) -> dict[str, str]:
    fields = _mapping(node, where, keys.__contains__, f"the keys are {', '.join(keys)}")
    return {key: _text(value) for key, value in fields.items()}


def _observation(node: yaml.Node, number: int, root: Path) -> Observation:
    where = f"observation {number}"
    values = _row(node, where, ("id", "read", *FIELDS))
    values = {**dict.fromkeys(("id", "read", *FIELDS), ""), **values}
    read = _parse_date(values["read"])
    if not _ID_RE.fullmatch(values["id"]) or read is None:
        raise _Malformed(f"{where}: it needs an id MR-NNN and the day it was read", node)
    found, numbers = _problems(values, root, read)
    if found:
        raise _Malformed(f"{where}: {found[0]}", node)
    return Observation(read=read, **{key: values[key] for key in ("id", *FIELDS) if key not in _NUMBERS}, **numbers)


def _taken(node: yaml.Node, number: int) -> Taken:
    where = f"taken rate {number}"
    values = _row(node, where, _TAKEN)
    day = _parse_date(values.get("date", ""))
    if (day is None or not values.get("set") or not values.get("code") or values.get("kind") not in KINDS
            or values.get("level") not in LEVELS or values.get("replaced", "true") != "true"):
        raise _Malformed(f"{where} is incomplete", node)
    return Taken(values["set"], values["code"], values["kind"], values["level"], day, "replaced" in values)


def _hours(name: str, text: str) -> Decimal | None:
    valid, number = _parse_rate(text)
    return number if valid and number is not None and 1 <= number <= _MOST_HOURS[name] else None


def _parse(data: bytes, root: Path) -> Market:
    try:
        node = yaml.compose(data.decode("utf-8-sig"), Loader=yaml.SafeLoader)
    except UnicodeDecodeError:
        raise _Malformed("the file is not UTF-8 text") from None
    except (yaml.YAMLError, ValueError, OverflowError, RecursionError):  # the original error quotes the file
        raise _Malformed("the file is not valid YAML") from None
    if node is None:
        raise _Malformed("the file is empty: restore it, or delete it to start again")
    top = _mapping(node, "the file", _TOP.__contains__, f"the keys are {', '.join(_TOP)}")
    if "observations" not in top:
        raise _Malformed("the file has no 'observations'", node)

    hours: dict[str, Decimal | None] = {}
    for name in _MOST_HOURS:
        hours[name] = None
        if name in top:
            hours[name] = _hours(name, _text(top[name]))
            if hours[name] is None:
                raise _Malformed(f"{name} must be a number of hours", top[name])
    kind = _text(top["shown_kind"]) if "shown_kind" in top else DEFAULT_KIND
    if kind not in KINDS:
        raise _Malformed(f"shown_kind must be one of: {', '.join(KINDS)}", top["shown_kind"])
    country = _text(top["shown_country"]) if "shown_country" in top else None
    if country is not None and not _COUNTRY_RE.fullmatch(country):
        raise _Malformed("shown_country must be two capital letters", top["shown_country"])

    observations: list[Observation] = []
    ids: set[str] = set()
    publishers: set[tuple] = set()
    for number, item in enumerate(_sequence(top["observations"], "'observations'"), start=1):
        seen = _observation(item, number, root)
        key = (*group_key(seen), publisher_key(seen.publisher))
        if seen.id in ids or key in publishers:
            raise _Malformed(f"observation {number} repeats an id, or a publisher of its group", item)
        ids.add(seen.id)
        publishers.add(key)
        observations.append(seen)
    taken = tuple(_taken(item, number) for number, item in
                  enumerate(_sequence(top["taken"], "'taken'") if "taken" in top else [], start=1))
    return Market(tuple(observations), hours["hours_per_day"], hours["hours_per_month"], kind, country, taken)


def load_market(root: Path) -> Market | CheckResult:
    """The market file; an empty market without a file; an `estimate.market-rates` error for a malformed file."""
    path = Path(root) / MARKET_REL
    try:
        return _parse(path.read_bytes(), Path(root))
    except FileNotFoundError:
        return Market()
    except OSError:
        return CheckResult(MARKET_CHECK, CheckStatus.ERROR, "the market file cannot be read", str(path))
    except _Malformed as exc:
        return CheckResult(MARKET_CHECK, CheckStatus.ERROR, str(exc), f"{path}:{exc.line}" if exc.line else str(path))


# --- writing -----------------------------------------------------------------------------------------

def _dump(market: Market) -> str:
    top: dict[str, object] = {}
    for name in _MOST_HOURS:
        if getattr(market, name) is not None:
            top[name] = format_number(getattr(market, name))
    top["shown_kind"] = market.shown_kind
    if market.shown_country is not None:
        top["shown_country"] = market.shown_country
    rows = []
    for seen in market.observations:
        row: dict[str, str] = {"id": seen.id}
        for name in FIELDS:
            value = getattr(seen, name)
            if value is not None:
                row[name] = format_number(value) if name in _NUMBERS else value
        rows.append({**row, "read": seen.read.isoformat()})
    top["observations"] = rows
    top["taken"] = [{"set": t.set_name, "code": t.code, "kind": t.kind, "level": t.level, "date": t.date.isoformat(),
                     **({"replaced": True} if t.replaced else {})} for t in market.taken]
    return yaml.safe_dump(top, sort_keys=False, allow_unicode=True, width=1000)


def _result(root: Path, status: CheckStatus, message: str) -> CheckResult:
    return CheckResult(MARKET_CHECK, status, message, str(Path(root) / MARKET_REL))


def save_market(root: Path, market: Market, message: str, run: Callable = run_bounded) -> list[CheckResult]:
    """Write the whole file in one step, only where git ignores it."""
    guard = protected_path(root, MARKET_REL, run)
    if guard.status is not CheckStatus.PASSED:
        return [guard]
    try:
        _write(Path(root) / MARKET_REL, _dump(market))
    except OSError:
        return [_result(root, CheckStatus.ERROR, "the market file cannot be written")]
    return [_result(root, CheckStatus.PASSED, message)]


def add_observation(root: Path, values: Mapping[str, str], today: dt.date, *, replace: bool = False,
                    run: Callable = run_bounded) -> list[CheckResult]:
    """Add one observation. `values` holds the fields of FIELDS as text; `read` is `today`. With `replace`, the
    observation of the same publisher in the same group goes out."""
    root = Path(root)
    market = load_market(root)
    if isinstance(market, CheckResult):
        return [market]
    if set(values) - set(FIELDS):
        return [_result(root, CheckStatus.FAILED, f"the fields are {', '.join(FIELDS)}")]
    text = {name: (values.get(name) or "").strip() for name in FIELDS}
    found, numbers = _problems(text, root, today)
    if found:
        return [_result(root, CheckStatus.FAILED, problem) for problem in found]
    last = max((int(seen.id[3:]) for seen in market.observations), default=0)
    new = Observation(id=f"MR-{last + 1:03d}", read=today,
                      **{name: text[name] for name in FIELDS if name not in _NUMBERS}, **numbers)
    same = [seen for seen in market.observations
            if group_key(seen) == group_key(new) and publisher_key(seen.publisher) == publisher_key(new.publisher)]
    if same and not replace:
        return [_result(root, CheckStatus.FAILED, f"{same[0].id} is from this publisher in the same group; "
                                                  "use --replace to put this one in its place")]
    kept = tuple(seen for seen in market.observations if seen not in same)
    done = f"added {new.id}" + (f" in place of {same[0].id}" if same else "")
    return save_market(root, changed(market, observations=(*kept, new)), done, run)


def remove_observation(root: Path, ident: str, *, run: Callable = run_bounded) -> list[CheckResult]:
    root = Path(root)
    market = load_market(root)
    if isinstance(market, CheckResult):
        return [market]
    kept = tuple(seen for seen in market.observations if seen.id != ident)
    if len(kept) == len(market.observations):
        return [_result(root, CheckStatus.FAILED, "there is no observation with this id")]
    return save_market(root, changed(market, observations=kept), f"removed {ident}", run)


def set_hours(root: Path, per_day: str | None, per_month: str | None, *,
              run: Callable = run_bounded) -> list[CheckResult]:
    """Keep the hours of a working day and month that the user gave; None leaves a number as it was."""
    root = Path(root)
    market = load_market(root)
    if isinstance(market, CheckResult):
        return [market]
    changes: dict[str, Decimal] = {}
    for name, text in (("hours_per_day", per_day), ("hours_per_month", per_month)):
        if text is None:
            continue
        number = _hours(name, text)
        if number is None:
            return [_result(root, CheckStatus.FAILED,
                            f"{name} must be a number from 1 to {_MOST_HOURS[name]}")]
        changes[name] = number
    if not changes:
        return [_result(root, CheckStatus.FAILED, "no hours were given")]
    return save_market(root, changed(market, **changes), f"kept {', '.join(changes)}", run)


def set_shown(root: Path, kind: str, country: str, *, run: Callable = run_bounded) -> list[CheckResult]:
    """Keep the kind and country whose rates the amounts use."""
    root = Path(root)
    market = load_market(root)
    if isinstance(market, CheckResult):
        return [market]
    if kind not in KINDS or not _COUNTRY_RE.fullmatch(country):
        return [_result(root, CheckStatus.FAILED,
                        f"the kind is one of {', '.join(KINDS)}, the country two capital letters")]
    return save_market(root, changed(market, shown_kind=kind, shown_country=country),
                       f"shown: {kind}, {country}", run)


# --- groups --------------------------------------------------------------------------------------------

_CENT = Decimal("0.01")
_MIN_PUBLISHERS = 3
_OLD_MONTHS, _MAX_MONTHS = 12, 36


@dataclass(frozen=True)
class Group:
    """One code, kind, currency, net or gross, and country. The numbers are for one hour; all four are None (`no
    data`) with fewer than three publishers that have a typical rate or both bounds."""
    code: str
    kind: str
    currency: str
    amounts: str
    country: str
    lowest: Decimal | None
    typical: Decimal | None  # the median of the points
    highest: Decimal | None
    mean: Decimal | None
    publishers: int  # publishers with a point
    oldest: str | None  # `published` of the oldest counted observation with a date
    used: tuple[Observation, ...]
    unused: tuple[tuple[Observation, str], ...]  # with the reason
    remarks: tuple[str, ...]


def _cents(value: Decimal) -> Decimal:
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def _months_before(day: dt.date, months: int) -> dt.date:
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    return dt.date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def _hourly(seen: Observation, market: Market) -> list[Decimal | None] | str:
    """[low, typical, high] for one hour, or why they cannot be compared."""
    numbers = [seen.low, seen.typical, seen.high]
    if seen.per == "hour":
        return numbers
    hours = market.hours_per_day if seen.per == "day" else market.hours_per_month
    if hours is None:
        return f"not comparable: the hours per {seen.per} are not given"
    return [None if number is None else _cents(number / hours) for number in numbers]


def _median(points: list[Decimal]) -> Decimal:
    ordered, middle = sorted(points), len(points) // 2
    return ordered[middle] if len(points) % 2 else (ordered[middle - 1] + ordered[middle]) / 2


def _group(key: tuple[str, str, str, str, str], members: list[Observation], market: Market, today: dt.date) -> Group:
    used: list[Observation] = []
    unused: list[tuple[Observation, str]] = []
    remarks: list[str] = []
    numbers: list[Decimal] = []
    points: list[Decimal] = []
    dated: list[tuple[dt.date, str]] = []
    for seen in members:
        day = _date_of(seen.published)
        if day is not None and day < _months_before(today, _MAX_MONTHS):
            unused.append((seen, f"older than {_MAX_MONTHS} months"))
            continue
        hourly = _hourly(seen, market)
        if isinstance(hourly, str):
            unused.append((seen, hourly))
            continue
        used.append(seen)
        low, typical, high = hourly
        numbers += [number for number in hourly if number is not None]
        if typical is not None:
            points.append(typical)
        elif low is not None and high is not None:
            points.append((low + high) / 2)
            remarks.append(f"{seen.id}: the typical rate is taken as the middle of low and high")
        else:
            remarks.append(f"{seen.id}: one bound only, it counts for the range and not for the typical rate")
        if day is None:
            remarks.append(f"{seen.id}: the publication date is unknown")
        else:
            dated.append((day, seen.published))
            if day < _months_before(today, _OLD_MONTHS):
                remarks.append(f"{seen.id}: published more than {_OLD_MONTHS} months ago")
    enough = len(points) >= _MIN_PUBLISHERS
    return Group(*key,
                 lowest=min(numbers) if enough else None,
                 typical=_cents(_median(points)) if enough else None,
                 highest=max(numbers) if enough else None,
                 mean=_cents(sum(points, Decimal(0)) / len(points)) if enough else None,
                 publishers=len(points), oldest=min(dated)[1] if dated else None,
                 used=tuple(used), unused=tuple(unused), remarks=tuple(remarks))


def groups(market: Market, today: dt.date) -> list[Group]:
    """Every group of the observations, by kind and code. Nothing is combined across groups or converted between
    currencies or between net and gross."""
    found: dict[tuple[str, str, str, str, str], list[Observation]] = {}
    for seen in market.observations:
        found.setdefault(group_key(seen), []).append(seen)
    order = sorted(found, key=lambda key: (KINDS.index(key[1]), key[0], key[2:]))
    return [_group(key, found[key], market, today) for key in order]


def group_for(found: Sequence[Group], code: str, kind: str, currency: str, amounts: str,
              country: str) -> Group | None:
    """The group of `code`; a code with a mode and no group of its own has the group of its base code."""
    for wanted in (code, split_code(code)[0]):
        for group in found:
            if (group.code, group.kind, group.currency, group.amounts, group.country) == (
                    wanted, kind, currency, amounts, country):
                return group
    return None


def shown(market: Market) -> tuple[str, str | None]:
    """The kind and country of the amounts. Without a chosen country: the only one of the observations, else None."""
    countries = {seen.country for seen in market.observations}
    return market.shown_kind, market.shown_country or (countries.pop() if len(countries) == 1 else None)
