"""Search for rates, and for amounts computed from rates, in files under `knowledge/`.

A result names the file and the line, never the number. Without `rates.yml` only the form of the text is judged; with
it the known values are searched for as well.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from itertools import product
from pathlib import Path

from .artifact import Artifact
from .estimate_calc import hour_totals
from .estimate_paths import round_files, round_of
from .estimate_scenarios import scenarios, view
from .estimate_spec import Estimate, load_estimate, parse_number
from .knowledge_checks import ID_PREFIXES, _md_files, _split_row
from .results import CheckResult, CheckStatus
from .work_log_spec import WorkLog, load_work_log, log_files

CHECK_ID = "estimate.no-rates"

_PRICE = "a price per time is shown; rates stay out of knowledge/"
_COLUMN = "a table has a column for rates or salaries; rates stay out of knowledge/"
_MONEY = ("a money value is in no cost row of the estimate of this round and in no file under "
          "knowledge/analysis/problems/")
_LOG_MONEY = "a money value is shown; a work log holds no amount"
_OFFER_MONEY = ("a money value is in no file under knowledge/analysis/problems/; an offer holds no amount: name it as "
                "a placeholder")
_SECRET = "a known rate or an amount computed from rates is shown"

_RATE_COLUMNS = frozenset({
    "rate", "rates", "hourly rate", "hourly rates", "daily rate", "daily rates", "hourly cost", "salary",
    "stawka", "stawki", "stawka godzinowa", "stawki godzinowe", "stawka dzienna", "stawki dzienne", "koszt godzinowy",
    "wynagrodzenie",
})
_CENT = Decimal("0.01")
_ONE = Decimal(1)
_AMOUNT_UNITS = (_CENT, _ONE, Decimal(10), Decimal(100), Decimal(1000))
_SMALL = Decimal(1000)  # a whole number below it, without a currency, is usually hours

# --- pieces of the patterns ----------------------------------------------------------------------------

_LETTER = r"[^\W\d_]"
_GAP = r"[ \t\u00a0\u202f\u2009*_`~\\]*"  # spaces, and markup such as `**100** PLN`
_NUM = (r"(?<![0-9])(?:[0-9]{1,3}(?:[ \u00a0\u202f\u2009'’.,][0-9]{3}(?![0-9]))+(?:[.,][0-9]+)?"
        r"|[0-9]+(?:[.,][0-9]+)?)(?![0-9])")
_MULT = r"(?:tysięcy|tysiąc\w*|tys\.?|thousand|milion\w*|millions?|mln\.?|k|m)"
_SEP = rf"(?:{_GAP}/{_GAP}|[-–—])"  # `low / likely / high PLN`, `10-20 PLN`
_UNIT = (rf"(?:/{_GAP}(?:h|hrs?|hours?|godz(?:\.|in\w*)?|md|day|dzień|dnia|rbh|rbg)"
         r"|per[\s_-]+(?:(?:man|person|working)[\s_-]*)?(?:hour|hr|h|day|md)"
         r"|(?:za|na)[\s_]+(?:roboczo)?godz(?:in\w*|\.)?"
         rf"|za[\s_]+(?:dzień|md))(?!{_LETTER})")
# What may stand between `rate` and its number: `rate per hour: 100`, `stawka godzinowa: 100`
_PERIOD = (rf"(?:{_UNIT}|(?<!{_LETTER})(?:hourly|daily|(?:godzinow|dzienn)(?:a|y|e|ą|ej))(?!{_LETTER}))")

_QUANTITY_RE = re.compile(rf"(?P<num>{_NUM})(?:{_GAP}(?P<mult>{_MULT})(?!{_LETTER}))?", re.IGNORECASE)
_PERCENT_RE = re.compile(rf"{_GAP}%")
_PLACEHOLDER_RE = re.compile(r"\{\{[ \t]*[A-Za-z_][\w-]*(?:\.[A-Za-z_][\w-]*(?:\+(?:ai|native))?)*[ \t]*\}\}")
_CODE_PART = r"[a-z](?:[a-z]|[0-9](?![.,]?[0-9]))*"
# A year, or a year and a month, that ends the name in the `Rate set` row: `client-rates-2027`.
_SET_YEAR_RE = re.compile(r"(?m)^(\|[ \t]*Rate set[ \t]*\|[ \t]*[a-z][a-z0-9-]*)(-20[0-9]{2}(?:-[0-9]{2})?)(?=[ \t]*\|)")
# The topic of the terms of an offer that has the word `rate` in its key: `| change-rate | 30 days before |`.
_RATE_TOPIC_RE = re.compile(r"(?m)^(\|[ \t]*)(change-rate)(?=[ \t]*\|)")
_ID_OR_DATE_RE = re.compile(rf"(?<!{_LETTER})(?:{'|'.join((*ID_PREFIXES, 'S'))})-[0-9]+(?![0-9])"
                            # Only a single digit is part of a code (`web3`, `k8s`). A longer number, or a part that
                            # starts with a digit, stays: it may be a rate typed against the code or its mode.
                            rf"|(?<!{_LETTER})SPEC-{_CODE_PART}(?:-{_CODE_PART})*(?:\+(?:ai|native)(?![a-z]))?"
                            r"|(?<![0-9])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9])")
_ROW_PREFIX_RE = re.compile(r"^(?:\s|>|<!--)+")
_SEPARATOR_ROW_RE = re.compile(r"\|?(?:\s*:?-+:?\s*\|)+\s*(?::?-+:?)?\s*")
_ENTITIES = (("&nbsp;", "\u00a0"), ("&euro;", "€"), ("&pound;", "£"))


@dataclass(frozen=True)
class _Patterns:
    money: tuple[re.Pattern, ...]
    price: tuple[re.Pattern, ...]   # a number, then the unit of time
    label: tuple[re.Pattern, ...]   # a word such as `rate`, then a number
    column_noise: re.Pattern        # what may stand beside the name of a column: `Rate (PLN/h)`


def _patterns(*currencies: str) -> _Patterns:
    words, symbols = r"PLN|EURO?|USD|GBP|CHF|CZK|z[łl](?:ot\w*)?", "€$£"
    for currency in currencies:
        if re.fullmatch(rf"{_LETTER}{{2,12}}", currency):
            words += f"|{currency}"
        elif len(currency) == 1 and unicodedata.category(currency) == "Sc":
            symbols += currency
    symbol, word = f"[{symbols}]", rf"(?:{words})(?!{_LETTER})"
    either = rf"(?:{symbol}|{word})"

    left = rf"{_NUM}(?:{_GAP}{_MULT})?"
    right = rf"{_NUM}(?:{_GAP}{_MULT}(?!{_LETTER}))?"
    # A line may break before a currency code. Not before a symbol: `$` also starts a line of a shell example.
    # The chains are bounded: without a limit a long run of numbers takes quadratic time.
    after = (rf"(?P<nums>{left}(?:{_SEP}{left}){{0,9}})"
             rf"(?:{_GAP}{symbol}|{_GAP}(?:\n{_GAP})?{word})")
    before = (rf"(?:{symbol}|(?<!{_LETTER}){word}){_GAP}(?:[)\]]?{_GAP}[:=]{_GAP})?[-+]?"
              rf"(?P<nums>{right}(?:{_SEP}{right}){{0,9}})")

    price = (rf"(?P<nums>{left})(?:{_GAP}{either})?(?:{_GAP}(?:netto|brutto|net|gross))?{_GAP}\n?{_GAP}"
             rf"(?:{_UNIT}|hourly(?!{_LETTER}))")

    label = (rf"(?<!{_LETTER})(?:rates?(?!{_LETTER})(?![\s_-]*sets?(?!{_LETTER}))"
             rf"|staw(?:ka|ki|kę|ką|ce)(?!{_LETTER})"
             rf"|hourly(?!{_LETTER})(?:[ _-]+(?:cost|price|pay|wage|salary|fee)(?!{_LETTER}))?"
             rf"|(?:{either}|cost|price|fee|salary|wage|pay|koszt|cena|wynagrodzenie|pensja|płaca){_GAP}{_PERIOD})")
    link = (r"(?:[ \t\u00a0*_`~\\:=≈()\[\]+–—#-]"  # `#` stands for an id, see `_prepare`
            rf"|(?<!{_LETTER})(?:of|is|was|at|for|to|wynosi|dla|about|around|około|netto|brutto|net|gross)(?!{_LETTER})"
            rf"|{_PERIOD}|{symbol}|(?<!{_LETTER}){word})*")
    number = rf"{link}(?P<nums>{right})"
    labels = (
        rf"{label}{number}",
        # Into the next cell only from the first cell or from a cell that holds nothing else: a reason that ends with
        # "change rate" stands beside a cell of hours.
        rf"^[ \t>]*\|[^|\n]*?{label}[^|\n]*\|{number}",
        rf"\|{_GAP}{label}{_GAP}(?:[(\[]?{_PERIOD}[)\]]?{_GAP})?:?{_GAP}\|{number}",
    )
    flags = re.IGNORECASE | re.MULTILINE
    return _Patterns(
        money=(re.compile(after, flags), re.compile(before, flags)),
        price=(re.compile(price, flags),),
        label=tuple(re.compile(p, flags) for p in labels),
        column_noise=re.compile(rf"\([^)]*\)|{_UNIT}|{symbol}|(?<!{_LETTER}){word}", flags),
    )


# --- numbers in a text ---------------------------------------------------------------------------------

def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _prepare(text: str) -> str:
    """The text with the same lines, where placeholders, ids, dates and the year in the name of the rate set no longer
    look like numbers."""
    text = "\n".join(text.splitlines())
    for entity, char in _ENTITIES:
        text = text.replace(entity, char)
    text = _PLACEHOLDER_RE.sub(lambda m: "\0" * len(m.group()), text)
    text = _SET_YEAR_RE.sub(lambda m: m.group(1) + "#" * len(m.group(2)), text)
    return _ID_OR_DATE_RE.sub(lambda m: "#" * len(m.group()), text)


def _readings(number: str) -> set[Decimal]:
    """What a written number can mean: `1.500` is 1.5 or 1500."""
    digits = re.sub(r"[^0-9.,]", "", number)
    marks = re.findall(r"[.,]", digits)
    plain = Decimal(re.sub(r"[.,]", "", digits))
    if not marks:
        return {plain}
    if marks.count(marks[-1]) > 1:
        return {plain}
    head, tail = digits.rsplit(marks[-1], 1)
    decimal = Decimal(f"{re.sub(r'[.,]', '', head)}.{tail}")
    if len(marks) == 1 and len(tail) == 3 and len(head) <= 3 and head != "0":
        return {decimal, plain}
    return {decimal}


def _factor(quantity: re.Match) -> int:
    word = quantity.group("mult")
    if not word:
        return 1
    return 1000 if word[0].lower() in "kt" else 1_000_000


def _values(quantity: re.Match, factors: set[int] | None = None) -> set[Decimal]:
    return {value * factor for value in _readings(quantity.group("num"))
            for factor in (factors or {_factor(quantity)})}


def _find(patterns: tuple[re.Pattern, ...], text: str) -> dict[int, set[Decimal]]:
    """Position of every number that a pattern finds, with its readings."""
    found: dict[int, set[Decimal]] = {}
    for pattern in patterns:
        for match in pattern.finditer(text):
            quantities = list(_QUANTITY_RE.finditer(text, *match.span("nums")))
            for quantity in quantities:
                # In `10-20k PLN` the first number may mean thousands too.
                factors = None if quantity.group("mult") else {1, _factor(quantities[-1])}
                found.setdefault(quantity.start(), set()).update(_values(quantity, factors))
    return found


def _money(text: str, patterns: _Patterns) -> dict[int, set[Decimal]]:
    return _find(patterns.money, text)


def _prices(text: str, patterns: _Patterns) -> dict[int, set[Decimal]]:
    found = _find(patterns.price, text)
    for start, values in _find(patterns.label, text).items():
        # `error rate 5%` is a share, not a price.
        if not _PERCENT_RE.match(text, _QUANTITY_RE.match(text, start).end()):
            found.setdefault(start, set()).update(values)
    return found


def _numbers(text: str) -> set[Decimal]:
    return {value for quantity in _QUANTITY_RE.finditer(_prepare(text)) for value in _values(quantity)}


def _line(text: str, position: int) -> int:
    return text.count("\n", 0, position) + 1


def _rate_columns(text: str, patterns: _Patterns, placeholders: bool = False) -> list[int]:
    """Lines of table headers that name a rate or a salary, also inside code blocks and comments. With `placeholders`
    such a column may stand when nothing but placeholders is in it, as in the computed table of an offer."""
    rows = [_ROW_PREFIX_RE.sub("", line) for line in text.split("\n")]
    found = []

    def names(row: str) -> list[str]:
        return [re.sub(r"[\W_]+", " ", patterns.column_noise.sub(" ", cell)).strip().lower()
                for cell in _split_row(row)]

    def typed(index: int, columns: list[int]) -> bool:
        """True unless every cell of these columns is empty or a placeholder, which `_prepare` made unreadable."""
        for row in rows[index + 1:]:
            if not row.startswith("|"):
                return False
            if _SEPARATOR_ROW_RE.fullmatch(row):
                continue
            cells = _split_row(row)
            if any(cells[c].strip(" \0") for c in columns if c < len(cells)):
                return True
        return False

    for index, row in enumerate(rows):
        first = row.startswith("|") and not (index and rows[index - 1].startswith("|"))
        ruled = "|" in row and index + 1 < len(rows) and _SEPARATOR_ROW_RE.fullmatch(rows[index + 1])
        if not (first or ruled):
            continue
        columns = [n for n, name in enumerate(names(row)) if name in _RATE_COLUMNS]
        if columns and (not placeholders or typed(index, columns)):
            found.append(index + 1)
    return found


# --- what may be shown, and what may not ---------------------------------------------------------------

def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _load(path: Path | None) -> Estimate | None:
    est = load_estimate(path) if path is not None else None
    return est if isinstance(est, Estimate) else None


def _rounds(art: Artifact) -> tuple[Estimate | None, Estimate | None]:
    """The estimate of the round of this file, and the one of the round before it."""
    files = round_files(art.path.parent)
    number = round_of(art.path) or 0
    current = art.path if art.meta.get("artifact") == "estimate" else files.get(number)
    earlier = max((n for n in files if n < number), default=None)
    return _load(current), _load(files.get(earlier))


def _cost_numbers(est: Estimate | None) -> set[Decimal]:
    if est is None:
        return set()
    return {value for cost in est.costs for cell in (cost.low, cost.likely, cost.high) for value in _numbers(cell)}


def _all_cost_numbers(root: Path) -> set[Decimal]:
    """The prices of the cost rows of every round of every estimate that can be read."""
    base = root / "knowledge" / "estimates"
    return {value for folder in (base.iterdir() if base.is_dir() else ()) for path in round_files(folder).values()
            for value in _cost_numbers(_load(path))}


def _hour_numbers(est: Estimate | None) -> set[Decimal]:
    if est is None:
        return set()
    try:
        return {v for _scope, _hours, r in hour_totals(est) for v in (r.low, r.likely, r.high)}
    except ValueError:  # `estimate.range` reports it
        return set()


def _offer_estimate(path: Path) -> tuple[Estimate, Estimate | None, set[Decimal]] | CheckResult:
    """The whole estimate of an offer with all its scenarios, the round before it, and the hours the offer shows."""
    from .offer_price import client_hours, line_hours  # here, because these modules import this one
    from .offer_spec import load_offer, source_estimate

    offer = load_offer(path)
    est = offer if isinstance(offer, CheckResult) else source_estimate(offer)
    whole = est if isinstance(est, CheckResult) else load_estimate(offer.estimate_path)
    if isinstance(whole, CheckResult):
        return CheckResult(CHECK_ID, CheckStatus.UNVERIFIED,
                           "the offer or its estimate cannot be read, so amounts computed from it were not "
                           "searched for",
                           str(path))
    files, number = round_files(offer.estimate_path.parent), round_of(offer.estimate_path) or 0
    hours: set[Decimal] = set()
    with suppress(ValueError):  # a role without an answer yet; `offer.treatments` reports it
        for shown in (line_hours(offer, est), client_hours(offer, est), client_hours(offer, est, yearly=True)):
            hours |= {value for each in shown.values() for value in (each.low, each.high)}
    return whole, _load(files.get(max((n for n in files if n < number), default=None))), hours


def _offer_prices(root: Path) -> tuple[set[Decimal], set[str], list[CheckResult]]:
    """The prices of all offers, their currencies, and an `unverified` result for each private file that cannot be
    read. The likely amount of a cost is no price of an offer: it stands in its estimate."""
    from .offer_private import _FILE_RE, _SLUG_RE, PRIVATE_REL, load_private
    from .offer_spec import Offer, all_offers

    try:
        names = sorted(path.name for path in (root / PRIVATE_REL).iterdir())
    except FileNotFoundError:
        return set(), set(), []
    except OSError:
        return set(), set(), [CheckResult(CHECK_ID, CheckStatus.UNVERIFIED,
                                          "the private files of offers cannot be listed, so their prices were not "
                                          "searched for", str(root / PRIVATE_REL))]
    prices: set[Decimal] = set()
    unread = []
    for match in filter(None, map(_FILE_RE.fullmatch, names)):
        if not _SLUG_RE.fullmatch(match["slug"]):
            continue
        value = load_private(root, match["slug"], int(match["number"]))
        if isinstance(value, CheckResult):
            unread.append(CheckResult(CHECK_ID, CheckStatus.UNVERIFIED,
                                      "the private file of an offer cannot be read, so its prices were not "
                                      "searched for",
                                      value.location))
        elif value is not None:
            prices |= {price for name, price in value.prices.items() if price and not name.startswith("cost.")}
    currencies = {_bare(offer.context.get("Currency", "")) for offer in all_offers(root) if isinstance(offer, Offer)}
    return prices, currencies, unread


def _problem_numbers(root: Path) -> set[Decimal]:
    texts = (_read(path) for path in _md_files(root / "knowledge" / "analysis" / "problems"))
    return {value for text in texts if text is not None for value in _numbers(text)}


def _frame_amounts(root: Path, currencies: Iterable[str] = ()) -> set[Decimal]:
    """The amounts of the problem frame: with a currency, or a number from 1000 up. A smaller number without a currency
    counts people or days, and an equal rate stays a secret."""
    patterns, found = _patterns(*sorted(c for c in currencies if c)), set()
    for path in _md_files(root / "knowledge" / "analysis" / "problems"):
        text = _prepare(_read(path) or "")
        found |= {value for values in _money(text, patterns).values() for value in values}
        found |= {value for value in _numbers(text) if value >= _SMALL}
    return found


def _work_logs(root: Path) -> tuple[list[WorkLog], list[CheckResult]]:
    """Every work log that can be read, and an `unverified` result for each of the others."""
    logs, unread = [], []
    for _period, path in log_files(root):
        log = load_work_log(path)
        if isinstance(log, WorkLog):
            logs.append(log)
        else:
            unread.append(CheckResult(CHECK_ID, CheckStatus.UNVERIFIED,
                                      "the work log cannot be read, so amounts computed from it were not searched for",
                                      str(path)))
    return logs, unread


def _log_hours(logs: list[WorkLog]) -> set[Decimal]:
    """The hours of every entry and of every totals table, without a sign, as the search reads numbers."""
    found = {abs(hours) for log in logs for entry in log.entries if (hours := entry.value()) is not None}
    for row in (row for log in logs for row in log.totals):
        with suppress(ValueError):  # `none` or an empty cell
            found.add(abs(parse_number(_bare(row.hours))))
    return found


def _log_amounts(log: WorkLog, rates: dict[str, Decimal | None]) -> list[Decimal]:
    """Hours times rate of every billed entry, and the sums per specialisation, of work, earlier and correction
    entries, and of all of them."""
    amounts: list[Decimal] = []
    sums: dict[str, Decimal] = {}
    for entry in log.entries:
        spec, hours = _bare(entry.spec), entry.value()
        rate = rates.get(spec)
        if _bare(entry.billed) != "yes" or hours is None or rate is None:
            continue
        amount = hours * rate
        amounts.append(amount)
        kind = "corrections" if _bare(entry.corrects) else "earlier" if _bare(entry.earlier) == "yes" else "work"
        for key in (spec, kind, "total"):
            sums[key] = sums.get(key, Decimal(0)) + amount
    return amounts + list(sums.values())


def _rounded(value: Decimal, units: tuple[Decimal, ...]) -> set[Decimal]:
    return {value} | {(value / unit).to_integral_value(rounding=ROUND_HALF_UP) * unit for unit in units}


def _secrets(sets: dict, est: Estimate | None, old: Estimate | None, logs: list[WorkLog]) -> set[Decimal]:
    """Every known rate, and every amount that any rate set gives for any scenario of this round or for a work log in
    its currency. Zero tells nothing."""
    from .estimate_money import options, round_change

    amounts = []
    if est is not None:
        views = [view(est, s.name) for s in scenarios(est)] or [est]
        for shown, rates in product(views, sets.values()):
            with suppress(ValueError):  # a set in another currency, or hours that cannot be read
                amounts += [amount for option in options(shown, rates).values() for amount in option.values()]
        if old is not None:
            for old_rates, new_rates in product(sets.values(), repeat=2):
                with suppress(ValueError):
                    amounts += round_change(old, old_rates, est, new_rates).values()
    found: set[Decimal] = set()
    for rates in sets.values():
        for rate in rates.rates.values():
            if rate is not None:
                found |= _rounded(rate, (_CENT, _ONE))
    for amount in amounts:
        for value in (amount.value.low, amount.value.likely, amount.value.high):
            found |= _rounded(abs(value), _AMOUNT_UNITS)
    for log, rates in product(logs, sets.values()):
        if rates.currency == log.settings.currency:
            for value in _log_amounts(log, rates.rates):
                found |= _rounded(abs(value), _AMOUNT_UNITS)
    return {value for value in found if value}


# --- the check -----------------------------------------------------------------------------------------

def _bare_leaks(text: str, known: set[int], secrets: set[Decimal], exempt: set[Decimal]) -> list[int]:
    """Positions of secret values without a currency; `known` are the positions already judged."""
    found = []
    for quantity in _QUANTITY_RE.finditer(text):
        start, end = quantity.span()
        if start in known or text[start - 1:start].isalpha() or text[end:end + 1].isalpha():
            continue
        values = _values(quantity)
        if values & exempt:
            continue
        if any(v >= _SMALL or v != v.to_integral_value() for v in values & secrets):
            found.append(start)
    return found


def _other_leaks(root: Path, own: Path, patterns: _Patterns, secrets: set[Decimal],
                 costs: set[Decimal]) -> list[CheckResult]:
    results = []
    for path in _md_files(root / "knowledge"):
        if path.resolve() == own.resolve():
            continue
        raw = _read(path)
        if raw is None:
            results.append(CheckResult(CHECK_ID, CheckStatus.UNVERIFIED,
                                       "the file cannot be read, so it was not searched for rates", str(path)))
            continue
        text = _prepare(raw)
        hits = [start for start, values in _prices(text, patterns).items() if values & secrets]
        # A price of a cost row may stand elsewhere, for example beside a vendor. Hours carry no currency.
        hits += [start for start, values in _money(text, patterns).items()
                 if values & secrets and not values & costs]
        results += [CheckResult(CHECK_ID, CheckStatus.FAILED, _SECRET, f"{path}:{line}")
                    for line in sorted({_line(text, start) for start in hits})]
    return results


def check_no_rates(art: Artifact, root: Path) -> list[CheckResult]:
    """Fail every line of an estimate, a cost case or a work log that shows a rate or an amount computed from rates;
    with known rates also every such line of the other files under `knowledge/`. The prices of offers are searched for
    in the other files too, unless the problem frame has the same number: it can be the budget of the client."""
    from .estimate_rates import load_rates  # here, because it imports the gates, which import the checks

    root = Path(root)
    raw = _read(art.path)
    if raw is None:
        return [CheckResult(CHECK_ID, CheckStatus.ERROR, "the file cannot be read", str(art.path))]
    text = _prepare(raw)
    is_log = art.meta.get("artifact") == "work-log"
    is_offer = art.meta.get("artifact") == "offer"
    others: list[CheckResult] = []
    shown_hours: set[Decimal] = set()
    if is_offer:
        text = _RATE_TOPIC_RE.sub(lambda m: m.group(1) + "#" * len(m.group(2)), text)
        est = old = None
        source = _offer_estimate(art.path)
        if isinstance(source, CheckResult):
            others.append(source)
        else:
            est, old, shown_hours = source
    else:
        est, old = (None, None) if is_log else _rounds(art)
    currency = _bare(est.currency) if est is not None else ""
    if is_log and isinstance(own := load_work_log(art.path), WorkLog):
        currency = own.settings.currency
    patterns = _patterns(currency)
    costs = _cost_numbers(est)
    frame = _problem_numbers(root)
    allowed = set() if is_log else frame if is_offer else costs | frame

    prices, money = _prices(text, patterns), _money(text, patterns)
    found = {(line, _COLUMN) for line in _rate_columns(text, patterns, is_offer)}
    found |= {(_line(text, start), _PRICE) for start in prices}
    money_message = _LOG_MONEY if is_log else _OFFER_MONEY if is_offer else _MONEY
    found |= {(_line(text, start), money_message) for start, values in money.items()
              if start not in prices and not values & allowed}

    sets = load_rates(root)
    prices_of_offers, currencies, unread_offers = _offer_prices(root)
    prices_of_offers -= frame
    secrets: set[Decimal] = set()
    logs: list[WorkLog] = []
    if isinstance(sets, CheckResult):
        others.append(CheckResult(CHECK_ID, CheckStatus.UNVERIFIED,
                                  "the rates file cannot be read, so known rates and amounts were not searched for",
                                  sets.location))
    elif sets or is_offer:
        logs, unread = _work_logs(root) if sets else ([], [])
        others += unread
        secrets = _secrets(sets, est, old, logs)
        exempt = _hour_numbers(est) | _log_hours(logs)
        # An offer may quote the client's amounts, but no price of a cost: the client may not see it.
        exempt |= shown_hours | _frame_amounts(root, (currency,)) if is_offer else costs
        hits = [start for start, values in money.items()
                if start not in prices and values & allowed and values & secrets and not values & exempt]
        bare = secrets | costs if is_offer else secrets
        hits += _bare_leaks(text, set(prices) | set(money), bare, exempt)
        found |= {(_line(text, start), _SECRET) for start in hits}
    others += unread_offers
    if isinstance(sets, dict) and sets or prices_of_offers:
        wide = _patterns(*sorted({currency, *currencies, *(log.settings.currency for log in logs)} - {""}))
        others += _other_leaks(root, art.path, wide, secrets | prices_of_offers, costs | _all_cost_numbers(root))

    results = [CheckResult(CHECK_ID, CheckStatus.FAILED, message, f"{art.path}:{line}")
               for line, message in sorted(found)]
    return results + others or [CheckResult(CHECK_ID, CheckStatus.PASSED,
                                            "no rate and no amount computed from rates is shown", str(art.path))]
