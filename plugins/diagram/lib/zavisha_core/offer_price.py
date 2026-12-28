"""The price of an offer: decimal numbers from the estimate of its scenario, rates for the client and the settings.

`est` is always `offer_spec.source_estimate(offer)`. No rate and no amount goes into an exception message or a `repr`:
a message names ids, stage numbers, codes and settings only.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from .estimate_money import _check_rates
from .estimate_market import load_market
from .estimate_market_accept import holds_market
from .estimate_people import split_code
from .estimate_rates import RateSet, rate_of
from .estimate_spec import Cost, Estimate, Range
from .offer_private import PrivateOffer
from .offer_spec import COST_TREATMENTS, LEFT_OUT, ROLE_TREATMENTS, STAGE_KINDS, Offer, Treatment
from .results import CheckResult
from .work_log_spec import named_by_estimate

FIXED_PRICE = "fixed-price"
TIME_AND_MATERIAL = "time-and-material"
ONCE = "once"
YEARLY = "yearly"
_ZERO = Decimal(0)
_ONE = Decimal(1)
_HUNDRED = Decimal(100)
_NOTHING = Range(_ZERO, _ZERO, _ZERO)


def _hidden():
    return field(repr=False)


@dataclass(frozen=True)
class StagePrice:
    number: str
    kind: str
    labour: Range = _hidden()  # hours times the client's rates, without reserve and rounding
    included: Range = _hidden()
    reserve: Decimal = _hidden()  # the amount added to the likely labour
    computed: Decimal = _hidden()  # likely labour, reserve and likely included costs, before rounding
    price: Decimal = _hidden()
    priced_work: bool


@dataclass(frozen=True)
class Line:
    """One specialisation or own role of an offer for hours worked, one-off or yearly."""

    code: str
    kind: str
    rate: Decimal = _hidden()
    low_hours: Decimal
    high_hours: Decimal
    low: Decimal = _hidden()
    high: Decimal = _hidden()


@dataclass(frozen=True)
class OfferPrice:
    stages: tuple[StagePrice, ...]  # fixed price only
    lines: tuple[Line, ...]  # hours worked only
    passed_on: dict[str, Decimal] = _hidden()  # cost id -> likely amount
    once: Decimal = _hidden()  # fixed price: the sum of the one-off stages; hours worked: 0
    yearly: Decimal = _hidden()


@dataclass(frozen=True)
class WorkRow:
    """One hour row that enters the offer: of a work item that is not left out."""

    code: str
    item: str
    kind: str  # once or yearly
    hours: Range
    client: bool  # hours of the client's own people: not priced


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _fail(message: str, ids: list[str] | None = None) -> ValueError:
    return ValueError(f"{message}: {', '.join(dict.fromkeys(ids))}" if ids else message)


def rounded(value: Decimal, step: Decimal) -> Decimal:
    """`value` to the step, half away from zero, as `ROUND(value / step, 0) * step` of a workbook."""
    return (value / step).quantize(_ONE, rounding=ROUND_HALF_UP) * step


def _treatments(offer: Offer) -> dict[str, Treatment]:
    found: dict[str, Treatment] = {}
    twice = []
    for row in offer.treatments:
        if row.item in found:
            twice.append(row.item)
        found[row.item] = row
    if twice:
        raise _fail("more than one treatment", twice)
    return found


def _left_out(treatments: dict[str, Treatment]) -> set[str]:
    return {item for item, row in treatments.items() if item.startswith("WI-") and row.treatment == LEFT_OUT}


def work_rows(offer: Offer, est: Estimate) -> list[WorkRow]:
    """Every hour row of the offer. Raises ValueError for a role without an answer or hours that cannot be read."""
    treatments = _treatments(offer)
    left = _left_out(treatments)
    items = {_bare(i.id): i for i in est.items}
    rows: list[WorkRow] = []
    unreadable: list[str] = []
    unknown: list[str] = []
    unanswered: list[str] = []
    for row in est.effort:
        code, item = _bare(row.role), _bare(row.item)
        if item in left:
            continue
        if item not in items:
            unknown.append(item)
            continue
        hours = row.hours()
        if hours is None:
            unreadable.append(f"{code} / {item}")
            continue
        client = False
        if not code.startswith("SPEC-"):
            answer = treatments.get(code)
            if answer is None or answer.treatment not in ROLE_TREATMENTS:
                unanswered.append(code)
                continue
            client = answer.treatment == "client"
        kind = YEARLY if _bare(items[item].kind) == "maintenance" else ONCE
        rows.append(WorkRow(code, item, kind, hours, client))
    if unanswered:
        raise _fail(f"say for each role whether it is {' or '.join(ROLE_TREATMENTS)}", unanswered)
    if unknown:
        raise _fail("hours of a work item that the estimate does not have", unknown)
    if unreadable:
        raise _fail("hours cannot be read", unreadable)
    return rows


def client_hours(offer: Offer, est: Estimate, yearly: bool = False) -> dict[str, Range]:
    """Role -> hours of the client's own people: the one-off ones, or with `yearly` the hours per year."""
    found: dict[str, Range] = {}
    for row in work_rows(offer, est):
        if row.client and (row.kind == YEARLY) == yearly:
            found[row.code] = found.get(row.code, _NOTHING) + row.hours
    return found


def line_hours(offer: Offer, est: Estimate) -> dict[tuple[str, str], Range]:
    """(code, once or yearly) -> hours that are priced, in the order of the lines; codes without hours are left out."""
    found: dict[tuple[str, str], Range] = {}
    for row in work_rows(offer, est):
        if not row.client and row.hours != _NOTHING:
            key = (row.code, row.kind)
            found[key] = found.get(key, _NOTHING) + row.hours
    return {key: found[key] for key in sorted(found, key=lambda k: k[1] != ONCE)}


def _stage_kinds(offer: Offer) -> dict[str, str]:
    kinds: dict[str, str] = {}
    bad, twice = [], []
    for stage in offer.stages:
        if stage.number in kinds:
            twice.append(stage.number)
        if stage.kind not in STAGE_KINDS:
            bad.append(stage.number)
        kinds[stage.number] = stage.kind
    if twice:
        raise _fail("a stage number is used twice", twice)
    if bad:
        raise _fail(f"a stage is {' or '.join(STAGE_KINDS)}, not so for stage", bad)
    return kinds


def placement(offer: Offer, est: Estimate) -> dict[str, str]:
    """Work item -> number of its stage. Every item that is not left out is in exactly one stage of its kind."""
    kinds = _stage_kinds(offer)
    left = _left_out(_treatments(offer))
    items = {_bare(i.id): i for i in est.items}
    placed: dict[str, str] = {}
    twice, unknown, stages = [], [], []
    for result in offer.results:
        if result.stage not in kinds:
            stages.append(result.stage)
        for item in result.covers:
            if item not in items:
                unknown.append(item)
            elif item in left or placed.get(item, result.stage) != result.stage:
                twice.append(item)
            placed[item] = result.stage
    if stages:
        raise _fail("the scope names a stage that does not exist", stages)
    if unknown:
        raise _fail("the scope names a work item that the estimate does not have", unknown)
    if twice:
        raise _fail("in two stages, or left out and in a stage", twice)
    missing = [item for item in items if item not in placed and item not in left]
    if missing:
        raise _fail("in no stage and not left out", missing)
    wrong = [item for item, stage in placed.items()
             if kinds[stage] != (YEARLY if _bare(items[item].kind) == "maintenance" else ONCE)]
    if wrong:
        raise _fail("maintenance belongs to a yearly stage and other work to a one-off stage, not so for", wrong)
    return placed


def cost_rows(offer: Offer, est: Estimate) -> list[tuple[Cost, Treatment]]:
    """Every cost of the scenario with its treatment. A cost without a price is not shown and not in the price."""
    treatments = _treatments(offer)
    found, unanswered, unpriced = [], [], []
    for cost in est.costs:
        key = _bare(cost.id)
        answer = treatments.get(key)
        if answer is None or answer.treatment not in COST_TREATMENTS:
            unanswered.append(key)
            continue
        if answer.treatment in ("included", "passed-on") and cost.amount() is None:
            unpriced.append(key)
        found.append((cost, answer))
    if unanswered:
        raise _fail(f"a cost needs a treatment, {' | '.join(COST_TREATMENTS)}", unanswered)
    if unpriced:
        raise _fail("a cost without a price can only be client-pays or internal", unpriced)
    return found


def cost_kind(cost: Cost) -> str:
    return YEARLY if _bare(cost.kind) == YEARLY else ONCE


def _check_set(offer: Offer, est: Estimate, rates: RateSet) -> None:
    name = _bare(offer.context.get("Rate set", ""))
    if rates.name != name:
        raise ValueError("this is not the rate set that the offer names")
    _check_rates(est, rates)
    if _bare(offer.context.get("Client rates confirmed", "")).lower() == "yes":
        return
    root = offer.path.resolve().parents[3]
    market = load_market(root)
    if isinstance(market, CheckResult):
        raise ValueError("the market rates cannot be read")
    if holds_market(market, rates, name) or named_by_estimate(root, name):
        raise ValueError(f"rate set '{name}' is named by an estimate or holds market rates: it must be confirmed as "
                         "meant for the client")


def _rates_for(rows: list[WorkRow], rates: RateSet) -> dict[str, Decimal]:
    """Code -> rate of every priced code with hours."""
    found: dict[str, Decimal] = {}
    missing = []
    for row in rows:
        if row.client or row.hours == _NOTHING:
            continue
        rate = rate_of(rates, row.code)
        if rate is None:
            missing.append(row.code)
        else:
            found[row.code] = rate
    if missing:
        raise _fail("the rate set has no rate for", missing)
    return found


def _times(hours: Range, rate: Decimal) -> Range:
    return Range(hours.low * rate, hours.likely * rate, hours.high * rate)


def _shares(stages: list[tuple[str, str, Decimal]], total: Decimal, step: Decimal) -> dict[str, Decimal]:
    """An own total shared among the one-off stages (number, kind, computed) in proportion to their computed prices."""
    taking = [(number, computed) for number, kind, computed in stages if kind == ONCE and computed > 0]
    whole = sum((computed for _, computed in taking), _ZERO)
    if not whole:
        raise ValueError("the own total cannot be shared: the one-off stages compute to zero")
    # Multiplied before it is divided, so that a workbook gives the same number.
    found = {number: (total * computed / (whole * step)).quantize(_ONE, rounding=ROUND_HALF_UP) * step
             for number, computed in taking}
    largest = max(taking, key=lambda stage: stage[1])[0]  # the first of equal ones
    found[largest] += total - sum(found.values(), _ZERO)
    if any(share <= 0 for share in found.values()):
        raise ValueError("the own total is too small for the step: a stage would not stay above zero")
    return found


def _fixed(offer: Offer, est: Estimate, private: PrivateOffer, rates: RateSet) -> OfferPrice:
    settings = private.settings
    if settings.reserve is None:
        raise ValueError("a fixed price needs the reserve in percent; 0 is allowed")
    rows = work_rows(offer, est)
    placed = placement(offer, est)
    kinds = _stage_kinds(offer)
    costs = cost_rows(offer, est)
    rate = _rates_for(rows, rates)

    labour = dict.fromkeys(kinds, _NOTHING)
    included = dict.fromkeys(kinds, _NOTHING)
    for row in rows:
        if not row.client and row.hours != _NOTHING:
            labour[placed[row.item]] += _times(row.hours, rate[row.code])
    misplaced = []
    for cost, answer in costs:
        if answer.treatment != "included":
            continue
        if kinds.get(answer.stage) != cost_kind(cost):
            misplaced.append(_bare(cost.id))
        else:
            included[answer.stage] += cost.amount()
    if misplaced:
        raise _fail("an included cost needs a stage of its kind, one-off or yearly", misplaced)

    reserve = {number: value.likely * settings.reserve / _HUNDRED for number, value in labour.items()}
    computed = {number: labour[number].likely + reserve[number] + included[number].likely for number in kinds}

    unknown = [number for number in settings.own_stages if number not in kinds]
    if unknown:
        raise _fail("an own amount is given for a stage that does not exist", unknown)
    if settings.own_total is not None:
        chosen = _shares([(n, kinds[n], computed[n]) for n in kinds], settings.own_total, settings.step)
    else:
        chosen = settings.own_stages

    stages = []
    lost = []
    for number, kind in kinds.items():
        price = chosen.get(number)
        if price is None:
            price = rounded(computed[number], settings.step)
        work = labour[number].likely + included[number].likely > 0
        if work and price <= 0:
            lost.append(number)
        stages.append(StagePrice(number, kind, labour[number], included[number], reserve[number], computed[number],
                                 price, work))
    if lost:
        raise _fail("the step is too large: a stage with priced work would cost nothing, stage", lost)
    sums = {kind: sum((s.price for s in stages if s.kind == kind), _ZERO) for kind in STAGE_KINDS}
    return OfferPrice(tuple(stages), (), _passed_on(costs), sums[ONCE], sums[YEARLY])


def _passed_on(costs: list[tuple[Cost, Treatment]]) -> dict[str, Decimal]:
    found: dict[str, Decimal] = {}
    for cost, answer in costs:
        if answer.treatment == "passed-on":
            key = _bare(cost.id)
            found[key] = found.get(key, _ZERO) + cost.amount().likely
    return found


def _hours_worked(offer: Offer, est: Estimate, private: PrivateOffer, rates: RateSet) -> OfferPrice:
    settings = private.settings
    given = [name for name, is_given in (("reserve", settings.reserve is not None), ("step", settings.step != _ONE),
                                         ("own total", settings.own_total is not None),
                                         ("own amounts per stage", bool(settings.own_stages))) if is_given]
    if given:
        raise _fail("an offer for hours worked takes no", given)
    rows = work_rows(offer, est)
    placement(offer, est)
    costs = cost_rows(offer, est)
    included = [_bare(cost.id) for cost, answer in costs if answer.treatment == "included"]
    if included:
        raise _fail("an offer for hours worked cannot include a cost", included)
    rate = _rates_for(rows, rates)
    # Worked hours are billed at the general rate of a specialisation: the offer must show that one.
    other = [code for code, used in rate.items() if rates.rates.get(split_code(code)[0]) != used]
    if other:
        raise _fail("the general rate is missing or differs from the rate of the mode, so worked hours would not be "
                    "billed as offered, for", other)
    lines = tuple(
        Line(code, kind, rate[code], hours.low, hours.high, rounded(hours.low * rate[code], _ONE),
             rounded(hours.high * rate[code], _ONE))
        for (code, kind), hours in line_hours(offer, est).items())
    return OfferPrice((), lines, _passed_on(costs), _ZERO, _ZERO)


def offer_price(offer: Offer, est: Estimate, private: PrivateOffer, rates: RateSet) -> OfferPrice:
    """The price of the offer. Raises ValueError, without an amount, when there is none: never a partial sum."""
    if offer.settlement not in (FIXED_PRICE, TIME_AND_MATERIAL):
        raise ValueError(f"the settlement is not chosen: {FIXED_PRICE} or {TIME_AND_MATERIAL}")
    _check_set(offer, est, rates)
    build = _fixed if offer.settlement == FIXED_PRICE else _hours_worked
    return build(offer, est, private, rates)


def as_prices(price: OfferPrice) -> dict[str, Decimal]:
    """What the private file keeps, by the name of its placeholder; yearly lines have `from.yearly.CODE`."""
    found: dict[str, Decimal] = {f"price.stage.{s.number}": s.price for s in price.stages}
    for kind, value in ((ONCE, price.once), (YEARLY, price.yearly)):
        if any(s.kind == kind for s in price.stages):
            found[f"price.{kind}"] = value
    for line in price.lines:
        part = "yearly." if line.kind == YEARLY else ""
        found[f"rate.{line.code}"] = line.rate
        found[f"from.{part}{line.code}"] = line.low
        found[f"to.{part}{line.code}"] = line.high
    found.update({f"cost.{key}": value for key, value in price.passed_on.items()})
    return found
