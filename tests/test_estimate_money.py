from __future__ import annotations

import datetime as dt
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from zavisha_core.estimate_money import Amount, amount_text, labour, options, other_costs, round_change
from zavisha_core.estimate_rates import RateSet
from zavisha_core.estimate_spec import Cost, Effort, Estimate, Range, WorkItem


def rng(low: str, likely: str, high: str) -> Range:
    return Range(Decimal(low), Decimal(likely), Decimal(high))


def item(item_id: str, kind: str, release: str) -> WorkItem:
    return WorkItem(item_id, "work", kind, release, (), "source", 1)


def effort(role: str, item_id: str, hours: str) -> Effort:
    return Effort(role, item_id, hours, "reason", "", "proposed", "", 1)


def cost(cost_id: str, kind: str, release: str, low: str, likely: str, high: str) -> Cost:
    return Cost(cost_id, "cost", kind, release, low, likely, high, "source", 1)


def estimate() -> Estimate:
    return Estimate(
        path=Path("estimate-r1.md"),
        art=None,
        context={"Currency": "PLN", "Amounts": "net", "Running years": "2"},
        items=[item("WI-001", "build", "first"), item("WI-002", "maintenance", "first"),
               item("WI-003", "business-time", "first"), item("WI-004", "build", "later")],
        effort=[effort("ROLE-001", "WI-001", "1.5 / 2.5 / 4"), effort("ROLE-002", "WI-003", "0.5 / 0.75 / 1"),
                effort("ROLE-001", "WI-002", "0.5 / 1 / 1.5"), effort("ROLE-002", "WI-004", "1 / 2 / 3"),
                effort("STK-001", "WI-001", "1 / 1 / 1")],
        costs=[cost("COST-001", "one-off", "first", "10.25", "20.5", "30"),
               cost("COST-002", "yearly", "first", "1", "2", "3"),
               cost("COST-003", "one-off", "later", "no data", "no data", "no data")],
        coverage=[], not_estimated=[], feedback=[], changes=[], totals=[],
    )


def rate_set(first: str = "100.50", currency: str = "PLN", amounts: str = "net") -> RateSet:
    rates = {"ROLE-001": Decimal(first), "ROLE-002": Decimal("200"), "STK-001": None}
    return RateSet("base", dt.date(2026, 1, 1), currency, amounts, rates)


# AC-10
# By hand, rates ROLE-001 100.50, ROLE-002 200, STK-001 no data, 2 running years.
# first, one-off: ROLE-001 1.5/2.5/4 h = 150.75/251.25/402; ROLE-002 (business-time) 0.5/0.75/1 h = 100/150/200;
#   COST-001 10.25/20.5/30; sum 261/421.75/632.
# first, yearly: ROLE-001 0.5/1/1.5 h = 50.25/100.5/150.75; COST-002 1/2/3; sum 51.25/102.5/153.75.
# first, total: one-off + 2 * yearly = 363.5/626.75/939.5.
# all adds ROLE-002 1/2/3 h = 200/400/600 to one-off: 461/821.75/1232, total 563.5/1026.75/1539.5.
def test_ac_10_worked_example() -> None:
    result = options(estimate(), rate_set())

    assert list(result) == ["first", "all"]
    assert result["first"] == {
        "one-off": Amount(rng("261", "421.75", "632"), ("STK-001",)),
        "yearly": Amount(rng("51.25", "102.5", "153.75"), ()),
        "total": Amount(rng("363.5", "626.75", "939.5"), ("STK-001",)),
    }
    assert result["all"] == {
        "one-off": Amount(rng("461", "821.75", "1232"), ("COST-003", "STK-001")),
        "yearly": Amount(rng("51.25", "102.5", "153.75"), ()),
        "total": Amount(rng("563.5", "1026.75", "1539.5"), ("COST-003", "STK-001")),
    }


# AC-10
def test_ac_10_all_only_with_something_later() -> None:
    est = estimate()
    est.items = est.items[:3]
    est.costs = est.costs[:2]
    assert list(options(est, rate_set())) == ["first"]
    est.costs.append(cost("COST-004", "one-off", "later", "1", "1", "1"))
    assert list(options(est, rate_set())) == ["first", "all"]


# AC-10
def test_ac_10_missing_rates_and_zero_hours() -> None:
    est = estimate()
    assert labour(est, None, "all", False) == Amount(rng("0", "0", "0"), ("ROLE-001", "ROLE-002", "STK-001"))
    est.effort.append(effort("ROLE-009", "WI-001", "0 / 0 / 0"))
    assert labour(est, rate_set(), "first", False).missing == ("STK-001",)
    assert other_costs(est, "all", False) == Amount(rng("10.25", "20.5", "30"), ("COST-003",))
    assert other_costs(est, "all", True).complete


# AC-10
def test_ac_10_sum_joins_missing() -> None:
    one = Amount(rng("1", "2", "3"), ("ROLE-002",))
    two = Amount(rng("1", "1", "1"), ("COST-001", "ROLE-002"))
    assert one + two == Amount(rng("2", "3", "4"), ("COST-001", "ROLE-002"))
    assert not (one + two).complete


# AC-10: one more hour of ROLE-001 is 100.5 at the old rate (scope). The new estimate has 3.5/5.5/8 h of ROLE-001
# over one-off and two years, at 10 more per hour: 35/55/80 (rates).
def test_ac_10_round_change() -> None:
    new = estimate()
    new.effort[0] = effort("ROLE-001", "WI-001", "2.5 / 3.5 / 5")
    change = round_change(estimate(), rate_set(), new, rate_set("110.50"))
    missing = ("STK-001",)  # COST-003 has no price in both rounds, so it cannot change the difference
    assert change == {
        "scope": Amount(rng("100.5", "100.5", "100.5"), missing),
        "rates": Amount(rng("35", "55", "80"), ("STK-001",)),
        "total": Amount(rng("135.5", "155.5", "180.5"), missing),
    }


# AC-10
def test_ac_10_round_change_negative_and_role_without_old_rate() -> None:
    new = estimate()
    new.effort = new.effort[:4]  # STK-001 is gone, but it had no old rate
    change = round_change(estimate(), rate_set(), new, rate_set("90.50"))
    assert change["rates"].value == rng("-25", "-45", "-70")
    assert "STK-001" in change["scope"].missing
    assert "STK-001" in change["rates"].missing


# AC-10
def test_ac_10_unknown_vendor_price_does_not_hide_that_the_rates_are_the_same() -> None:
    old = estimate()
    old.effort = old.effort[:4]  # every role has a rate; the price of COST-003 is unknown
    change = round_change(old, rate_set(), old, rate_set())
    assert change["rates"] == Amount(rng("0", "0", "0"), ())
    assert change["scope"].missing == ()


# AC-10
def test_ac_10_amount_text() -> None:
    whole = Amount(rng("363.5", "1026.49", "1234567.5"), ())
    assert amount_text(whole, "PLN", "en", "at least", "without") == "364 / 1\u00a0026 / 1\u00a0234\u00a0568 PLN"
    partial = Amount(rng("-1000.5", "-0.4", "2"), ("COST-001", "ROLE-002"))
    assert amount_text(partial, "EUR", "en", "at least", "without") == (
        "at least -1\u00a0001 / 0 / 2 EUR, without: COST-001, ROLE-002")
    unknown = Amount(rng("0", "0", "0"), ("ROLE-001",))
    assert amount_text(unknown, "PLN", "en", "at least", "without") == "no data"
    assert amount_text(unknown, "PLN", "pl", "co najmniej", "bez") == "brak danych"


# AC-10
@pytest.mark.parametrize("rates", [rate_set(currency="EUR"), rate_set(amounts="gross")])
def test_ac_10_rate_set_of_another_context(rates: RateSet) -> None:
    with pytest.raises(ValueError) as error:
        options(estimate(), rates)
    assert "100" not in str(error.value) and "200" not in str(error.value)
    with pytest.raises(ValueError):
        round_change(estimate(), rate_set(), replace(estimate(), context={"Currency": "USD", "Amounts": "net"}),
                     rate_set())


def _with_unknown(kind: str = "one-off", release: str = "first", years: str = "2", price: str = "no data",
                  present: bool = True) -> Estimate:
    est = estimate()
    est.context = {**est.context, "Running years": years}
    est.effort = est.effort[:4]  # every role has a rate
    est.costs = est.costs[:2]
    if present:
        est.costs.append(cost("COST-003", kind, release, price, price, price))
    return est


@pytest.mark.parametrize("old, new, listed", [
    ({}, {}, False),
    ({"kind": "yearly"}, {"kind": "yearly"}, False),
    ({}, {"years": "3"}, False),
    ({"kind": "yearly"}, {"kind": "yearly", "years": "3"}, True),
    ({}, {"kind": "yearly"}, True),
    ({}, {"release": "later"}, True),
    ({"present": False}, {}, True),
    ({}, {"present": False}, True),
    ({}, {"price": "5"}, True),
    ({"price": "5"}, {}, True),
])
def test_round_change_lists_only_costs_that_can_change_the_difference(old, new, listed) -> None:
    change = round_change(_with_unknown(**old), rate_set(), _with_unknown(**new), rate_set())
    expected = ("COST-003",) if listed else ()
    assert change["scope"].missing == change["total"].missing == expected
    assert change["rates"].missing == ()


def test_round_change_keeps_a_role_without_a_rate_beside_a_steady_cost() -> None:
    change = round_change(estimate(), rate_set(), estimate(), rate_set())
    assert change["total"].missing == ("STK-001",)


def test_difference_is_never_a_lower_bound_and_names_costs() -> None:
    partial = Amount(rng("-200", "-600", "-1200"), ("COST-003", "ROLE-002"))
    assert amount_text(partial, "PLN", "pl", "co najmniej", "bez", names={"COST-003": "Hosting"}, difference=True) == (
        "-200 / -600 / -1\u00a0200 PLN, bez: COST-003 (Hosting), ROLE-002")
    unknown = Amount(rng("0", "0", "0"), ("COST-003",))
    assert amount_text(unknown, "PLN", "pl", "co najmniej", "bez", difference=True) == "brak danych"
