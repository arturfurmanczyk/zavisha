"""What an offer earns over own cost, and what the owner is told about a price. Private: nothing here reaches the
client. No amount goes into an exception message or a `repr`, and a remark is a key without figures.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from .estimate_money import _check_rates
from .estimate_rates import RateSet, rate_of
from .estimate_spec import Estimate, Range
from .offer_price import (FIXED_PRICE, ONCE, YEARLY, OfferPrice, cost_kind, cost_rows, line_hours, placement, rounded,
                          work_rows)
from .offer_private import PrivateOffer
from .offer_spec import Offer

_ZERO = Decimal(0)
_NOTHING = Range(_ZERO, _ZERO, _ZERO)
_KINDS = (ONCE, YEARLY)
_REQUIREMENTS_MISSING = "MVP-"  # an item that still covers a part of the first version, not a requirement


@dataclass(frozen=True)
class Margin:
    """One kind, once or yearly. With `missing` the figures are zero and must not be shown."""

    cost: Range = field(repr=False)
    margin: Range = field(repr=False)  # `low` belongs to the low hours
    percent: Range | None = field(repr=False)  # of the price, one decimal; None when a price is 0
    missing: tuple[str, ...]  # codes without an own rate and costs without a price


def _named(offer: Offer, private: PrivateOffer) -> bool:
    """True when the owner names a set with own costs other than the client's."""
    name = private.settings.cost_set
    return bool(name) and name != offer.context.get("Rate set", "").strip().strip("*`").strip()


def _prices(offer: Offer, est: Estimate, price: OfferPrice, kind: str) -> Range:
    """The price for the low, likely and high hours: one number at a fixed price."""
    if offer.settlement == FIXED_PRICE:
        value = price.once if kind == ONCE else price.yearly
        return Range(value, value, value)
    hours = line_hours(offer, est)
    total = _NOTHING
    for line in price.lines:
        if line.kind == kind:
            likely = rounded(hours[line.code, kind].likely * line.rate, Decimal(1))
            total += Range(line.low, likely, line.high)
    return total


def _costs(offer: Offer, est: Estimate, own: RateSet | None) -> dict[str, tuple[Range, set[str]]]:
    """Kind -> (own cost, what is missing for it)."""
    values = dict.fromkeys(_KINDS, _NOTHING)
    missing: dict[str, set[str]] = {kind: set() for kind in _KINDS}
    for (code, kind), hours in line_hours(offer, est).items():
        rate = rate_of(own, code)
        if rate is None:
            missing[kind].add(code)
        else:
            values[kind] += Range(hours.low * rate, hours.likely * rate, hours.high * rate)
    for cost, answer in cost_rows(offer, est):
        if answer.treatment not in ("included", "internal"):
            continue
        kind, amount = cost_kind(cost), cost.amount()
        if amount is None:
            missing[kind].add(cost.id.strip().strip("*`").strip())
        else:
            values[kind] += amount
    return {kind: (values[kind], missing[kind]) for kind in _KINDS}


def _percent(margin: Range, price: Range) -> Range | None:
    if not (price.low and price.likely and price.high):
        return None
    pairs = ((margin.low, price.low), (margin.likely, price.likely), (margin.high, price.high))
    return Range(*((part * 100 / whole).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) for part, whole in pairs))


def margins(offer: Offer, est: Estimate, private: PrivateOffer, price: OfferPrice,
            own: RateSet | None) -> dict[str, Margin] | None:
    """`once` and `yearly`; None when no other set with own costs is named. `own` is that set, None when the rates
    file does not have it. ValueError for a set in another currency, or net where the estimate is gross."""
    if not _named(offer, private):
        return None
    if own is not None:
        _check_rates(est, own)
    found: dict[str, Margin] = {}
    for kind, (cost, missing) in _costs(offer, est, own).items():
        if missing:
            found[kind] = Margin(_NOTHING, _NOTHING, None, tuple(sorted(missing)))
            continue
        asked = _prices(offer, est, price, kind)
        margin = Range(asked.low - cost.low, asked.likely - cost.likely, asked.high - cost.high)
        found[kind] = Margin(cost, margin, _percent(margin, asked), ())
    return found


def _rough_stages(offer: Offer, est: Estimate) -> list[str]:
    placed = placement(offer, est)
    rough = {placed[item] for item in (row.item for row in work_rows(offer, est))
             if any(name.startswith(_REQUIREMENTS_MISSING) for i in est.items
                    if i.id.strip().strip("*`").strip() == item for name in i.covers)}
    return [stage.number for stage in offer.stages if stage.number in rough]


def remarks(offer: Offer, est: Estimate, private: PrivateOffer, price: OfferPrice,
            own: RateSet | None) -> list[str]:
    """Keys of what the owner is told: `below-highest`, `below-likely`, `below-own-cost`, `rough-stage:<number>`.

    Totals are compared per kind, before reserve and rounding; the first two concern a fixed price only."""
    found: list[str] = []
    fixed = offer.settlement == FIXED_PRICE
    if fixed:
        highest = likely = False
        for kind in _KINDS:
            stages = [s for s in price.stages if s.kind == kind]
            asked = sum((s.price for s in stages), _ZERO)
            highest = highest or asked < sum((s.labour.high + s.included.high for s in stages), _ZERO)
            likely = likely or asked < sum((s.labour.likely + s.included.likely for s in stages), _ZERO)
        found += ["below-highest"] * highest + ["below-likely"] * likely
    own_margins = margins(offer, est, private, price, own)
    if own_margins and any(not m.missing and m.margin.likely < 0 for m in own_margins.values()):
        found.append("below-own-cost")
    if fixed:
        found += [f"rough-stage:{number}" for number in _rough_stages(offer, est)]
    return found
