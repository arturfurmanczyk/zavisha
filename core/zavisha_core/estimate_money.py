"""Money for the options of an estimate, and a change between rounds split into scope and rates.

No rate or amount goes into an exception message.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from .estimate_rates import RateSet
from .estimate_scenarios import view
from .estimate_spec import RELEASES, Estimate, Range

_ZERO = Decimal(0)
_NOTHING = Range(_ZERO, _ZERO, _ZERO)
_NBSP = "\u00a0"
_SCOPE_RELEASES = {"first": ("first",), "later": ("later",), "all": RELEASES}


@dataclass(frozen=True)
class Amount:
    value: Range
    missing: tuple[str, ...]  # role and cost ids without a value, sorted, no repeats

    def __add__(self, other: Amount) -> Amount:
        return Amount(self.value + other.value, _ids(self.missing, other.missing))

    @property
    def complete(self) -> bool:
        return not self.missing


def _ids(*groups: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(sorted({key for group in groups for key in group}))


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _times(value: Range, factor: Decimal | int) -> Range:
    return Range(value.low * factor, value.likely * factor, value.high * factor)


def _minus(left: Range, right: Range) -> Range:
    return Range(left.low - right.low, left.likely - right.likely, left.high - right.high)


def _check_rates(est: Estimate, rates: RateSet) -> None:
    if rates.currency != _bare(est.currency):
        raise ValueError(f"the currency of rate set '{rates.name}' differs from the estimate's")
    if rates.amounts != _bare(est.context.get("Amounts", "")).lower():
        raise ValueError(f"net or gross of rate set '{rates.name}' differs from the estimate's")


def labour(est: Estimate, rates: RateSet | None, scope: str, yearly: bool) -> Amount:
    """Hours times the rate of the role. `yearly` takes maintenance only, otherwise every other kind."""
    est = view(est)
    if rates is not None:
        _check_rates(est, rates)
    releases = _SCOPE_RELEASES[scope]
    items = {_bare(i.id): i for i in est.items}
    value = _NOTHING
    missing: set[str] = set()
    for row in est.effort:
        item = items.get(_bare(row.item))
        if item is None or _bare(item.release) not in releases or (_bare(item.kind) == "maintenance") != yearly:
            continue
        role = _bare(row.role)
        hours = row.hours()
        if hours is None:
            raise ValueError(f"hours of {role} / {_bare(row.item)} cannot be read")
        rate = None if rates is None else rates.rates.get(role)
        if rate is not None:
            value += _times(hours, rate)
        elif hours != _NOTHING:
            missing.add(role)
    return Amount(value, _ids(tuple(missing)))


def other_costs(est: Estimate, scope: str, yearly: bool) -> Amount:
    """The cost table; a cost without a readable amount adds nothing and is missing."""
    est = view(est)
    releases = _SCOPE_RELEASES[scope]
    kind = "yearly" if yearly else "one-off"
    value = _NOTHING
    missing: set[str] = set()
    for cost in est.costs:
        if _bare(cost.release) not in releases or _bare(cost.kind) != kind:
            continue
        amount = cost.amount()
        if amount is None:
            missing.add(_bare(cost.id))
        else:
            value += amount
    return Amount(value, _ids(tuple(missing)))


def _option(est: Estimate, rates: RateSet | None, scope: str) -> dict[str, Amount]:
    one_off = labour(est, rates, scope, False) + other_costs(est, scope, False)
    yearly = labour(est, rates, scope, True) + other_costs(est, scope, True)
    running = Amount(_times(yearly.value, est.running_years), yearly.missing)
    return {"one-off": one_off, "yearly": yearly, "total": one_off + running}


def options(est: Estimate, rates: RateSet | None) -> dict[str, dict[str, Amount]]:
    """`first`, and `all` when anything is left for later. `total` covers the running years, without discounting."""
    est = view(est)
    later = any(_bare(row.release) == "later" for row in [*est.items, *est.costs])
    return {scope: _option(est, rates, scope) for scope in (("first", "all") if later else ("first",))}


def _unknown_costs(est: Estimate) -> dict[str, list[tuple]]:
    """id -> what decides how a cost without a price enters the total, for ids with no price at all."""
    est = view(est)
    found: dict[str, list[tuple]] = {}
    priced: set[str] = set()
    for cost in est.costs:
        key, kind = _bare(cost.id), _bare(cost.kind)
        if cost.amount() is None:
            years = est.running_years if kind == "yearly" else None
            found.setdefault(key, []).append((kind, _bare(cost.release), years))
        else:
            priced.add(key)
    return {key: sorted(rows, key=str) for key, rows in found.items() if key not in priced}


def _steady_costs(old: Estimate, new: Estimate) -> set[str]:
    """Costs without a price in both rounds that enter the total the same way: they cannot change a difference."""
    before, after = _unknown_costs(old), _unknown_costs(new)
    return {key for key, rows in before.items() if after.get(key) == rows}


def round_change(old: Estimate, old_rates: RateSet | None, new: Estimate,
                 new_rates: RateSet | None) -> dict[str, Amount]:
    """The change of the `total` of scope `all`: `scope` at the old rates, `rates` on the new estimate."""
    before = _option(old, old_rates, "all")["total"]
    at_old = _option(new, old_rates, "all")["total"]
    at_new = _option(new, new_rates, "all")["total"]
    # Roles of the old estimate without an old rate; those of the new one are already in `at_old.missing`.
    old_roles = _ids(labour(old, old_rates, "all", False).missing, labour(old, old_rates, "all", True).missing)
    steady = _steady_costs(old, new)
    unsettled = tuple(key for key in _ids(before.missing, at_old.missing) if key not in steady)
    scope = Amount(_minus(at_old.value, before.value), unsettled)
    # An unknown price of a vendor cannot change with the rates: only roles without a rate matter here.
    new_roles = [labour(new, r, "all", yearly).missing for r in (old_rates, new_rates) for yearly in (False, True)]
    rates = Amount(_minus(at_new.value, at_old.value), _ids(old_roles, *new_roles))
    return {"scope": scope, "rates": rates, "total": scope + rates}


def _whole(value: Decimal) -> str:
    # `int` also drops the sign of -0.
    return f"{int(value.to_integral_value(rounding=ROUND_HALF_UP)):,}".replace(",", _NBSP)


def cost_names(*estimates: Estimate) -> dict[str, str]:
    """id -> name of every cost; the first estimate that has the id names it."""
    found: dict[str, str] = {}
    for est in estimates:
        for cost in est.costs:
            found.setdefault(_bare(cost.id), " ".join(cost.name.split()))
    return found


def shown_missing(ids: tuple[str, ...], names: Mapping[str, str]) -> str:
    return ", ".join(f"{key} ({names[key]})" if names.get(key) else key for key in ids)


def amount_text(amount: Amount, currency: str, lang: str, at_least: str, without: str,
                names: Mapping[str, str] | None = None, difference: bool = False) -> str:
    """`low / likely / high CUR`; with missing values it is marked as a lower bound and names them.

    A `difference` of two totals has no lower bound, so it only names what is missing."""
    if amount.missing and amount.value == _NOTHING:
        return "brak danych" if lang == "pl" else "no data"
    value = amount.value
    text = f"{' / '.join(_whole(v) for v in (value.low, value.likely, value.high))} {currency}"
    if amount.complete:
        return text
    bound = "" if difference else f"{at_least} "
    return f"{bound}{text}, {without}: {shown_missing(amount.missing, names or {})}"
