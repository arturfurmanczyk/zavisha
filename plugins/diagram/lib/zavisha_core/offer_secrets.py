"""What must not go out in an offer, and what may.

`offer_secrets` adds to the secrets of the project what only an offer has: market rates, own cost, margin, reserve,
sums before rounding, and the prices and parties of the other offers. What the client is meant to see is allowed also
when an internal number is equal. A source that cannot be read stops: nothing goes out on a doubt. No message and no
`repr` holds an amount or a party.
"""
from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable, Mapping
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

from . import i18n
from .estimate_cost_case import _block, _section_span
from .estimate_digest import is_frozen
from .estimate_leaks import _AMOUNT_UNITS, _CENT, _ONE, _SMALL, _frame_amounts, _read, _rounded
from .estimate_market import Market, _hourly, groups, load_market
from .estimate_rates import RateSet, load_rates, rate_of
from .estimate_scenarios import MAIN_NAME, scenarios
from .estimate_spec import Estimate, load_estimate
from .knowledge_checks import is_no_data
from .legal_brief import Term
from .offer_computed import block_differs
from .offer_margin import Margin, _named
from .offer_price import (ONCE, TIME_AND_MATERIAL, YEARLY, OfferPrice, as_prices, client_hours, cost_rows, line_hours,
                          placement, rounded, work_rows)
from .offer_private import Party, PrivateOffer, all_private, load_private, private_path
from .offer_spec import Offer, all_offers, source_estimate
from .outgoing_check import Secrets, _bare, _clean, _fits, _numbers_of, _per_day, _whole, project_secrets, search
from .results import CheckResult, CheckStatus
from .spec_engine import slugify

SECRETS_ID = "offer.secrets"
_KINDS = (ONCE, YEARLY)
_ZERO = Decimal(0)


def _error(message: str, location: object = "") -> CheckResult:
    return CheckResult(SECRETS_ID, CheckStatus.ERROR, message, str(location))


# --- amounts and hours ----------------------------------------------------------------------------------

def _all_rounded(values: Iterable[Decimal], units: tuple[Decimal, ...] = _AMOUNT_UNITS) -> set[Decimal]:
    return {abs(each) for value in values for each in _rounded(value, units)}


def _market_rates(market: Market) -> set[Decimal]:
    """Every published rate as given and per hour, and the figures of every group."""
    found = []
    for seen in market.observations:
        hourly = _hourly(seen, market)
        found += [seen.low, seen.typical, seen.high, *(hourly if isinstance(hourly, list) else ())]
    for group in groups(market, dt.date.today()):
        found += [group.lowest, group.typical, group.highest, group.mean]
    return _all_rounded((value for value in found if value is not None), (_CENT, _ONE))


def _sums(offer: Offer, est: Estimate, rates: RateSet | None = None) -> list[Decimal]:
    """Hours of the offer, or hours times rate, per specialisation, per stage and in all, for low, likely and high.
    Work that is left out is not in them, so the sums of the estimate do not cover them."""
    placed = placement(offer, est)
    sums: dict[tuple, Decimal] = {}
    for row in work_rows(offer, est):
        factor = rate_of(rates, row.code) if rates is not None else _ONE
        if row.client or factor is None:
            continue
        for index, hours in enumerate(_numbers_of(row.hours)):
            for key in (("code", row.code, row.kind), ("stage", placed[row.item]), ("all", row.kind)):
                sums[(*key, index)] = sums.get((*key, index), _ZERO) + hours * factor
    return list(sums.values())


def _own_amounts(offer: Offer, est: Estimate, private: PrivateOffer, price: OfferPrice,
                 margins: Mapping[str, Margin] | None, sets: Iterable[RateSet]) -> set[Decimal]:
    """What the private workbook shows, and every sum before reserve and rounding."""
    totals: list[Decimal] = []
    for rates in sets:
        if _fits(est, rates):
            totals += _sums(offer, est, rates)
    for margin in (margins or {}).values():
        if not margin.missing:
            totals += [*_numbers_of(margin.cost), *_numbers_of(margin.margin)]
    more = _ONE + (private.settings.reserve or _ZERO) / 100
    parts: dict[tuple, Decimal] = {}  # per stage, and per kind
    for stage in price.stages:
        computed = rounded(stage.computed, private.settings.step)
        shown = [stage.reserve, stage.computed, computed]
        for labour, included in zip(_numbers_of(stage.labour), _numbers_of(stage.included)):
            shown += [labour, included, labour + included, labour * more, labour * more + included]
        for index, value in enumerate(shown):
            for key in (("stage", stage.number), ("kind", stage.kind)):
                parts[(*key, index)] = parts.get((*key, index), _ZERO) + value
    totals += parts.values()
    hours = line_hours(offer, est)
    for kind in _KINDS:
        totals.append(sum((rounded(hours[line.code, kind].likely * line.rate, _ONE) for line in price.lines
                           if line.kind == kind), _ZERO))
    costs = [value for cost, answer in cost_rows(offer, est) if cost.amount() is not None
             for value in _numbers_of(cost.amount())]
    return _all_rounded(totals) | _all_rounded(costs, (_CENT, _ONE))


def _own_hours(offer: Offer, est: Estimate) -> set[Decimal]:
    hours = _sums(offer, est)
    return set(hours) | _all_rounded((value / _per_day(est) for value in hours), (Decimal("0.1"), _ONE))


def _shown_amounts(offer: Offer, private: PrivateOffer, price: OfferPrice) -> set[Decimal]:
    """The amounts of the Word file. A frozen offer takes them from its private file, never from a new calculation."""
    prices = private.prices if is_frozen(offer.art) else as_prices(price)
    found = [*prices.values(), *private.settings.amounts.values()]
    if offer.settlement == TIME_AND_MATERIAL:
        for start in ("from.", "to."):  # the file shows the sums of its rows, one-off and yearly apart
            names = [name for name in prices if name.startswith(start)]
            yearly = [name for name in names if name.startswith(f"{start}yearly.")]
            for part in (yearly, [name for name in names if name not in yearly]):
                found.append(sum((prices[name] for name in part), _ZERO))
    return _all_rounded(found, (_CENT,))


def _shown_hours(offer: Offer, est: Estimate, price: OfferPrice) -> set[Decimal]:
    """From low to high; the likely hours are not shown, so they are asked about."""
    found = {value for yearly in (False, True) for hours in client_hours(offer, est, yearly).values()
             for value in (hours.low, hours.high)}
    return found | {value for line in price.lines for value in (line.low_hours, line.high_hours)}


# --- parties --------------------------------------------------------------------------------------------

_LEGAL_FORM_RE = re.compile(
    r"[\s,]+(?:sp(?:\.|ółka|olka)?\s*z\s*o\.?\s*o\.?(?:\s*sp\.?\s*k\.?)?|spółka\s.*|sp\.?\s*[jkp]\.?"
    r"|p?\.?\s?s\.?\s?a\.?|s\.?\s?c\.?|s\.?\s?r\.?\s?[ol]\.?|ltd\.?|limited|llc|inc\.?|gmbh(?:\s*&\s*co\.?\s*kg)?|ag|plc"
    r"|corp\.?|b\.?v\.?|sarl|sas|oy|ab|a/s)\s*$", re.IGNORECASE)
_MAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_DIGITS_RE = re.compile(r"\+?[0-9](?:[ ()./-]{0,2}[0-9]){6,}")
_LABEL_RE = re.compile(r"\b(?:tel(?:efon)?|phone|mobile|kom|fax|e-?mail|www|contact|kontakt)\b\.?:?", re.IGNORECASE)
_SPACED_NUMBER_RE = re.compile(r"[0-9+()./ -]* [0-9+()./ -]*")
_GROUPS = {9: ((3, 3, 3), (2, 3, 2, 2)), 10: ((3, 3, 2, 2), (3, 2, 2, 3))}


def _short_name(name: str) -> str:
    """The name of a firm without its legal form."""
    return _LEGAL_FORM_RE.sub("", _clean(name).strip()).strip(" ,")


def _number_forms(text: str) -> set[str]:
    """A tax or telephone number with and without its separators and, for a telephone, the number of the country."""
    found = set()
    for match in _DIGITS_RE.finditer(_clean(text)):
        digits = re.sub(r"[^0-9]", "", match.group())
        found.add(match.group())
        for number in {digits, digits[-9:]} if match.group().startswith(("+", "00")) else {digits}:
            found.add(number)
            for sizes in _GROUPS.get(len(number), ()):
                ends = [sum(sizes[:i + 1]) for i in range(len(sizes))]
                parts = [number[end - size:end] for size, end in zip(sizes, ends)]
                found |= {" ".join(parts), "-".join(parts), ".".join(parts)}
    return found


def _known(text: str) -> bool:
    return any(c.isalnum() for c in text) and not is_no_data(text.strip())


def _distinct(text: str) -> bool:
    """True for a text that stands for one firm or person: with digits, an address of mail or a name of two words."""
    words = text.split()
    return (any(c.isdigit() for c in text) and sum(c.isalnum() for c in text) > 2 or "@" in text
            or len(words) > 1 and all(word[0].isupper() for word in words))


def _party_names(party: Party) -> set[str]:
    """The name and the tax number of a firm in the ways they are written. One word that is left without the legal form
    is not in the list, because it can be an ordinary word."""
    found = set()
    if _known(party.name):
        short = _short_name(party.name)
        found.add(short if len(short.split()) > 1 else party.name)
    if _known(party.tax_number):
        found |= _number_forms(party.tax_number) or {party.tax_number}
    return found


def _without_ends(text: str) -> str:
    """An address without its house number: the search also looks for words that are like a word of a name, and a
    single `3` would be found in every table."""
    words = text.split()
    while len(words) > 2 and sum(c.isalnum() for c in words[-1]) <= 3:
        words.pop()
    while len(words) > 2 and words[0].isdigit() and len(words[0]) <= 3:
        words.pop(0)
    return " ".join(words)


def _party_words(party: Party) -> tuple[set[str], set[str]]:
    """(what stands for this party only, parts that can be ordinary words)."""
    found, unsure = _party_names(party), set()
    for text in (party.address, party.contact):
        if not _known(text):
            continue
        found |= {*_MAIL_RE.findall(text), *_number_forms(text)}
        rest = _DIGITS_RE.sub(" ", _MAIL_RE.sub(" ", _clean(text)))
        for part in re.split(r"[\n,;|]", rest):
            part = _LABEL_RE.sub(" ", part).strip(" .:-+()")
            if sum(c.isalnum() for c in part) > 3:
                if _distinct(part):
                    found.add(_without_ends(part))
                else:
                    unsure.add(part)
    return found, unsure - found


def _same(text: str) -> str:
    return " ".join(_clean(text).split()).casefold()


def _other_parties(private: PrivateOffer, others: list[PrivateOffer]) -> tuple[set[str], set[str], set[str]]:
    """(refused, refused numbers written with spaces, asked) from the parties of other offers. What this offer has too
    may go out. A word that stands inside its own data is asked about, because it may mean the other firm, and so is a
    part of an address or a contact that can be an ordinary word."""
    own = {_same(word) for party in (private.seller, private.client)
           for word in (*set().union(*_party_words(party)), party.name, _short_name(party.name),
                        party.address, party.contact)}
    words: dict[str, tuple[str, bool]] = {}
    for party in (party for other in others for party in (other.seller, other.client)):
        for part, sure in zip(_party_words(party), (True, False)):
            for word in part:
                words[_same(word)] = (word, sure or words.get(_same(word), ("", False))[1])
    refused, numbers, asked = set(), set(), set()
    for same, (word, sure) in words.items():
        if same in own:
            continue
        if not sure or any(same in text for text in own):
            asked.add(word)
        else:
            (numbers if _SPACED_NUMBER_RE.fullmatch(word) else refused).add(word)
    return refused, numbers, asked


# --- the secrets of an offer ----------------------------------------------------------------------------

def _other_offers(root: Path, offer: Offer) -> tuple[list[PrivateOffer], set[str]] | CheckResult:
    """The private files of all other offers and the currencies of the offers. Other versions of this one are left
    out. A version without its private file stops: its prices and parties cannot be looked for."""
    slug = offer.path.resolve().parent.name
    files = all_private(root)
    if isinstance(files, CheckResult):
        return files
    currencies = set()
    for each in all_offers(root):
        if isinstance(each, CheckResult):
            return each
        currencies.add(_bare(each.context.get("Currency", "")))
        name = each.path.resolve().parent.name
        if name != slug and (name, each.round) not in files:
            return _error("the private file of another offer is missing, so its prices and parties cannot be searched "
                          "for: restore it from your copy", private_path(root, name, each.round))
    return [value for (name, _), value in files.items() if name != slug], currencies


def _other_amounts(others: Iterable[PrivateOffer]) -> set[Decimal]:
    found: list[Decimal] = []
    for other in others:
        settings = other.settings
        found += [*other.prices.values(), *settings.amounts.values(), *settings.own_stages.values()]
        if settings.own_total is not None:
            found.append(settings.own_total)
    return _all_rounded(found, (_CENT, _ONE))


def _asked_words(offer: Offer, lang: str, kept: Iterable[str]) -> set[str] | CheckResult:
    whole = load_estimate(offer.estimate_path)  # the estimate of an offer has the rows of one scenario only
    if isinstance(whole, CheckResult):
        return whole
    chosen = _bare(offer.context.get("Scenario", ""))
    words = {word.strip() for word in i18n.text("offer.asked_words", lang).split(",")}
    words |= {s.name for s in scenarios(whole) if s.name not in (MAIN_NAME, chosen)}
    return words | {" ".join(text.split()) for text in kept if text.strip()}


def _collect(root: Path, offer: Offer, est: Estimate, private: PrivateOffer, price: OfferPrice,
             margins: Mapping[str, Margin] | None, lang: str, kept: tuple[str, ...]) -> Secrets | CheckResult:
    project, market, sets = project_secrets(root), load_market(root), load_rates(root)
    others, words = _other_offers(root, offer), _asked_words(offer, lang, kept)
    for loaded in (project, market, sets, others, words):
        if isinstance(loaded, CheckResult):
            return loaded
    if margins is None and _named(offer, private):
        return _error("the margin was not computed, so own cost cannot be searched for", offer.path)
    others, currencies = others
    refused, numbers, asked = _other_parties(private, others)
    currencies |= {*project.currencies, *(seen.currency for seen in market.observations)}
    amounts = (project.amounts | _market_rates(market) | _other_amounts(others)
               | _own_amounts(offer, est, private, price, margins, sets.values()))
    percents = [private.settings.reserve or _ZERO]
    for margin in (margins or {}).values():
        percents += _numbers_of(margin.percent) if margin.percent is not None else ()
    return replace(
        project,
        amounts=frozenset(value for value in amounts if value),
        hours=frozenset(value for value in project.hours | _own_hours(offer, est) if value),
        # The kind `letter` is searched for exactly: its groups of digits are no words that other words are like. A
        # message shows no digit.
        names=tuple(Term(number, "letter", "replace", "") for number in sorted(numbers)),
        refused_words=tuple(sorted(refused)),
        allowed_amounts=frozenset(_shown_amounts(offer, private, price) | _frame_amounts(root, currencies)),
        allowed_hours=frozenset(_shown_hours(offer, est, price)),
        asked_words=tuple(sorted({*words, *asked})),
        asked_percents=frozenset(value for value in _all_rounded(percents, (_ONE,)) if value),
        undecided_names="ignore",
        currencies=tuple(sorted(code for code in currencies if code)),
    )


def offer_secrets(root: Path, offer: Offer, est: Estimate, private: PrivateOffer, price: OfferPrice,
                  margins: Mapping[str, Margin] | None, lang: str, kept: tuple[str, ...]) -> Secrets | CheckResult:
    """The secrets of the finished Word file of `offer`, for `outgoing_check.search`.

    `est` is `source_estimate(offer)`, `price` and `margins` come from `offer_price` and `margins`, and `kept` is the
    text that stays from the letterhead. A CheckResult when any source cannot be read: then nothing goes out."""
    try:
        return _collect(Path(root), offer, est, private, price, margins, lang, kept)
    except Exception as exc:  # fail closed; the text of the exception may hold an amount
        return _error(f"the secrets of the offer cannot be collected ({type(exc).__name__})", offer.path)


# --- private data in the text of an offer ---------------------------------------------------------------

PRIVATE_ID = "offer.private"
_LEAKS = {"name": "a name or a tax number of a party is shown; write {{client}} or {{seller}}",
          "percent": "the reserve is shown; it stays in the private file",
          "amount": "a price of this offer is shown; it stays in the private file"}


def _without_fresh_block(offer: Offer, lines: list[str]) -> list[str]:
    """The lines without the computed table, whose hours may equal a price; one changed by hand is searched."""
    est = source_estimate(offer)
    if isinstance(est, CheckResult) or block_differs(offer, est):
        return lines
    span = _section_span(lines, "price")
    start, end = _block(lines, span)
    return [*lines[:start], *[""] * (end - start), *lines[end:]]


def _line_hits(lines: list[str], secrets: Secrets, kinds: dict[str, str]) -> set[tuple[int, str]]:
    """(number of the line, key of `_LEAKS`), also of what is wrapped over two lines."""
    texts = [(str(n), line) for n, line in enumerate(lines, 1)]
    pairs = [(str(n), f"{line} {lines[n]}") for n, line in enumerate(lines[:-1], 1)
             if line.strip() and lines[n].strip()]
    alone, wrapped = ({(int(f.place), kinds[f.kind]) for f in search(part, secrets) if f.kind in kinds}
                      for part in (texts, pairs))
    return alone | {(n, kind) for n, kind in wrapped if (n, kind) not in alone and (n + 1, kind) not in alone}


def _in_path(slug: str, words: Iterable[str], prices: Iterable[Decimal]) -> set[str]:
    """Keys of `_LEAKS` for the name of the folder."""
    names = {slugify(word) for word in words} - {""}
    found = {"name"} if any(f"-{name}-" in f"-{slug}-" for name in names) else set()
    numbers = {Decimal(part) for part in re.findall(r"[0-9]+", slug)}
    return found | ({"amount"} if numbers & {price for price in prices if price >= _SMALL} else set())


def private_leaks(offer: Offer, private: PrivateOffer) -> list[CheckResult]:
    """`offer.private`: every line of the offer that shows a name or a tax number of a party, the reserve with a percent
    sign or a price of the offer, and the name of its folder. A price needs a currency, or is 1000 or more: a smaller
    number usually counts hours. An amount of the problem frame may be quoted, also when the price is the same."""
    root = offer.path.resolve().parents[3]
    # The frontmatter names the estimate; that path is no text of the offer. Markup would split a name.
    raw = _read(offer.path)
    if raw is None:
        return [CheckResult(PRIVATE_ID, CheckStatus.ERROR, "the file cannot be read", str(offer.path))]
    lines = raw.replace(str(offer.art.meta.get("estimate") or "\0"), "").splitlines()
    settings, currency = private.settings, _bare(offer.context.get("Currency", ""))
    parties = (private.seller, private.client)
    names = set().union(*map(_party_names, parties))
    short = {word for party in parties if _known(party.name) and len((word := _short_name(party.name)).split()) == 1}
    prices = {value for value in (*private.prices.values(), *settings.amounts.values(), *settings.own_stages.values(),
                                  settings.own_total) if value}
    base = Secrets(frozenset(), frozenset(), tuple(Term(name, "name", "replace", "") for name in sorted(names)),
                   allowed_amounts=frozenset(_frame_amounts(root, (currency,))), undecided_names="ignore",
                   asked_percents=frozenset({settings.reserve} if settings.reserve else ()),
                   currencies=(currency,) if currency else ())
    readable = [re.sub(r"[*`]", "", line) for line in lines]
    hits = _line_hits(readable, replace(base, amounts=frozenset(prices)),
                      {"name": "name", "percent": "percent", "amount": "amount"})
    big = frozenset(value for value in prices if value >= _SMALL or value != value.to_integral_value())
    hits |= _line_hits(_without_fresh_block(offer, readable), replace(base, names=(), amounts=big),
                       {"amount-alone": "amount"})
    # One word that is left without the legal form can be an ordinary word: only with its own capitals it is the firm.
    hits |= {(n, "name") for n, line in enumerate(readable, 1)
             if any(_whole(word, _clean(line), ignore_case=False) for word in short)}
    found = [CheckResult(PRIVATE_ID, CheckStatus.FAILED, _LEAKS[kind], f"{offer.path}:{n}") for n, kind in sorted(hits)]
    slug = offer.path.resolve().parent.name
    found += [CheckResult(PRIVATE_ID, CheckStatus.FAILED, f"the name of the folder: {_LEAKS[kind]}", str(offer.path))
              for kind in sorted(_in_path(slug, names | short, prices))]
    return found or [CheckResult(PRIVATE_ID, CheckStatus.PASSED, "no party, reserve or price of the offer is shown",
                                 str(offer.path))]


# --- rate sets that must not change ---------------------------------------------------------------------

def offer_rate_sets(root: Path) -> frozenset[str] | CheckResult:
    """The client's set and the set with own costs of every approved or sent offer. A file that cannot be read stops:
    it may name the set in question. Without its private file an offer has no margin left to protect."""
    found = set()
    for offer in all_offers(Path(root)):
        if isinstance(offer, CheckResult):
            return offer
        if not is_frozen(offer.art):
            continue
        private = load_private(Path(root), offer.path.resolve().parent.name, offer.round)
        if isinstance(private, CheckResult):
            return private
        found |= {_bare(offer.context.get("Rate set", "")), private.settings.cost_set if private is not None else ""}
    return frozenset(found - {""})
