"""Totals, gaps and weighted points of one version of an offer. The program computes; a gap is never counted as zero."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from decimal import Decimal

from .rfp_offers import RELEASES, Extra, Score, Value, Version
from .rfp_spec import PAYMENTS, Part, Request

SCOPES = ("first", "all", "yearly", "years")


@dataclass(frozen=True)
class Total:
    value: Decimal | None = field(repr=False)     # None: the offer answers another round, so there is no total
    without: tuple[str, ...]                      # ids of parts and `EXTRA-<n>`; not empty: "at least"
    exclusions: int
    price_kind: str
    comparable: bool
    priced: bool = True                           # False: no row of this total has a price, so 0 is not a sum


def settled(request: Request, version: Version) -> Version:
    """The version with "included in" a doubtful part turned into `unclear`: the chain has to end in a price of a part
    of the same release and payment."""
    parts = {p.id: p for p in request.parts}

    def holds(part: Part) -> bool:
        seen, at = set(), part.id
        while at not in seen:
            seen.add(at)
            target = parts.get(at)
            value = version.parts.get(at)
            if target is None or value is None or (target.payment, target.release) != (part.payment, part.release):
                return False
            if value.state != "included":
                return value.state == "price"
            at = value.included_in
        return False

    changed = dict(version.parts)
    for ident, value in version.parts.items():
        if value.state == "included" and ident in parts and not holds(parts[ident]):
            named = value.included_in or "another part"
            changed[ident] = replace(value, state="unclear", words=value.words or f"included in {named}")
    return replace(version, parts=changed)


def _scopes(payment: str, release: str) -> tuple[str, ...]:
    """The totals a row of this payment and release belongs to."""
    if payment == "yearly":
        return ("yearly", "years")
    return ("first", "all", "years") if release == "first" else ("all", "years")


def _number(value: Value | None) -> Decimal | None:
    if value is None or value.state != "price" or value.amount is None or value.amount < 0:
        return None
    return value.amount


def _extra_known(extra: Extra) -> bool:
    return extra.kind in PAYMENTS and extra.release in RELEASES


def totals(request: Request, version: Version) -> dict[str, Total]:
    """One-off of the first release and of the whole scope, yearly, and one-off plus the running years."""
    exclusions = sum(1 for e in version.exclusions if e.kind == "exclusion")
    if version.round != request.round:
        return {s: Total(None, (), exclusions, version.price_kind, False) for s in SCOPES}
    version = settled(request, version)
    sums = {s: Decimal(0) for s in SCOPES}
    without: dict[str, list[str]] = {s: [] for s in SCOPES}
    priced = {s: False for s in SCOPES}

    def add(ident: str, value: Value | None, payment: str, release: str) -> None:
        number = _number(value)
        included = value is not None and value.state == "included" and ident.startswith("PART-")
        for scope in _scopes(payment, release):
            if number is not None:
                priced[scope] = True
                sums[scope] += number * (request.running_years if scope == "years" and payment == "yearly" else 1)
            elif not included:
                without[scope].append(ident)

    for part in request.parts:
        if part.payment in PAYMENTS and part.release in RELEASES:
            add(part.id, version.parts.get(part.id), part.payment, part.release)
        else:  # a request that was not checked: the part counts in nothing, and every total says so
            for scope in SCOPES:
                without[scope].append(part.id)
    for n, extra in enumerate(version.extras, 1):
        if _extra_known(extra):
            add(f"EXTRA-{n}", extra.value, extra.kind, extra.release)
        else:
            for scope in SCOPES:
                without[scope].append(f"EXTRA-{n}")
    return {s: Total(sums[s], tuple(without[s]), exclusions, version.price_kind, True, priced[s] or not without[s])
            for s in SCOPES}


def _why(value: Value | None) -> str | None:
    if value is None or value.state == "missing":
        return "missing"
    if value.differs:
        return "differs"
    unusable = value.state == "price" and _number(value) is None    # no number, or a negative one
    return "unclear" if value.state == "unclear" or unusable else None


def _total_gaps(request: Request, version: Version) -> list[tuple[str, str]]:
    """Sums as the firm states them that are not the sums of its prices."""
    if not version.firm_totals or version.round != request.round:
        return []
    ours = {s: t.value for s, t in totals(request, version).items()}
    allowed = {s: {value} for s, value in ours.items()}
    allowed["later"] = {ours["all"] - ours["first"]}
    allowed["own"] = {ours["all"], ours["years"]}  # "your total": the one-off, or with the running years
    return [(key, "total-differs") for key, stated in version.firm_totals.items()
            if key in allowed and stated not in allowed[key]]


def gaps(request: Request, version: Version) -> list[tuple[str, str]]:
    """(what, why): `what` is an id, `EXTRA-<n>`, a total, `price-kind`, `valid-until` or what was not read; `why` is
    a code of `rfp.gap.*`."""
    version = settled(request, version)
    found: list[tuple[str, str]] = []
    for part in request.parts:
        value = version.parts.get(part.id)
        why = _why(value)
        if why is None and value.state == "price" and value.amount == 0:
            why = "zero"
        if why:
            found.append((part.id, why))
    for requirement in request.requirements:
        value = version.answers.get(requirement.id)
        why = _why(value)
        if why is None and value.state == "partly" and not value.words.strip():
            why = "partly-no-remark"
        if why:
            found.append((requirement.id, why))
    for term in request.terms:
        why = _why(version.terms.get(term.id))
        if why:
            found.append((term.id, why))
    for n, extra in enumerate(version.extras, 1):
        why = _why(extra.value)
        if why is None and extra.value.amount == 0:
            why = "zero"
        if not _extra_known(extra):
            found.append((f"EXTRA-{n}", "extra-no-release-or-kind"))
        if why:
            found.append((f"EXTRA-{n}", why))
    found += _total_gaps(request, version)
    found += [(what, "unread") for what in version.unread]
    if version.price_kind == "missing":
        read = version.price_kind_read
        found.append(("price-kind", "no-price-kind" if read is None else _why(read) or "no-price-kind"))
    valid = version.valid_until_read
    if valid is not None and _why(valid) in ("differs", "unclear"):
        found.append(("valid-until", _why(valid)))
    return found


def weighted(request: Request, scores: Iterable[Score], offer: str, version: int) -> Decimal | None:
    """sum(weight x points / 5) over the criteria with a weight; None when a point is missing or there are none."""
    given = {s.criterion: s.points for s in scores if (s.offer, s.version) == (offer, version)}
    criteria = [c for c in request.criteria if c.weight is not None]
    if not criteria or any(c.id not in given for c in criteria):
        return None
    return sum((c.weight * given[c.id] for c in criteria), Decimal(0)) / 5
