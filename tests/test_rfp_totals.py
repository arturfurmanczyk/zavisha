"""Totals, gaps and the weighted sum of offers. All ids and numbers are made up."""
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from zavisha_core.rfp_offers import Exclusion, Extra, Score, Value, Version
from zavisha_core.rfp_spec import Criterion, Part, Request, Requirement, TermQuestion
from zavisha_core.rfp_totals import Total, gaps, settled, totals, weighted

TODAY = dt.date(2027, 3, 1)


def d(number) -> Decimal:
    return Decimal(str(number))


def price(amount, **kwargs) -> Value:
    return Value("price", amount=d(amount), **kwargs)


def inside(part) -> Value:
    return Value("included", included_in=part)


def part(ident, payment="one-off", release="first") -> Part:
    return Part(ident, "Name", "Content", payment, release, (), 1)


def request(parts=None, weights=(60, 40), round_number=1, years=3) -> Request:
    parts = parts or [part("PART-001"), part("PART-002"), part("PART-003")]
    criteria = [Criterion(f"CRIT-00{i}", "Name", w, True, 1) for i, w in enumerate(weights, 1)]
    return Request(Path(f"knowledge/rfps/x/rfp-r{round_number}.md"), None, {"Running years": str(years)}, parts,
                   [Requirement("REQ-001", "text", "must", "", 1), Requirement("REQ-002", "text", "must", "", 2)],
                   [], [TermQuestion("TQ-001", "question", "", 1)], criteria, [], [])


def offer(parts=None, **kwargs) -> Version:
    kwargs.setdefault("price_kind", "fixed")
    kwargs.setdefault("answers", {"REQ-001": Value("yes"), "REQ-002": Value("yes")})
    kwargs.setdefault("terms", {"TQ-001": Value("yes", words="given")})
    return Version(1, TODAY, kwargs.pop("round", 1), parts=parts or {}, **kwargs)


REQUEST = request()
ALFA = offer({"PART-001": price(100), "PART-002": price(50), "PART-003": price(30)})
BETA = offer({"PART-001": price(100), "PART-002": price(20), "PART-003": Value("missing")})


# RFP-AC-12
def test_gap_never_looks_cheapest():
    assert totals(REQUEST, ALFA)["all"] == Total(d(180), (), 0, "fixed", True)
    assert totals(REQUEST, BETA)["all"] == Total(d(120), ("PART-003",), 0, "fixed", True)


@pytest.mark.parametrize("state", ["not-offered", "missing", "unclear"])
def test_every_gap_state_goes_to_without(state):
    version = offer({"PART-001": price(100), "PART-002": Value(state)})
    total = totals(REQUEST, version)["all"]
    assert total.value == d(100) and total.without == ("PART-002", "PART-003")


# RFP-AC-12
def test_included_part_adds_nothing():
    version = offer({"PART-001": price(100), "PART-002": inside("PART-001"), "PART-003": inside("PART-002")})
    assert settled(REQUEST, version) == version
    assert totals(REQUEST, version)["all"] == Total(d(100), (), 0, "fixed", True)


# RFP-AC-12
def test_included_in_a_missing_part_is_unclear():
    version = offer({"PART-001": price(100), "PART-002": inside("PART-003"), "PART-003": Value("missing")})
    assert settled(REQUEST, version).parts["PART-002"].state == "unclear"
    assert totals(REQUEST, version)["all"].without == ("PART-002", "PART-003")


@pytest.mark.parametrize("target", [part("PART-002", release="later"), part("PART-002", payment="yearly")])
def test_included_in_a_part_of_another_release_or_payment_is_unclear(target):
    other = request([part("PART-001"), target])
    version = offer({"PART-001": inside("PART-002"), "PART-002": price(10)})
    assert settled(other, version).parts["PART-001"].state == "unclear"


def test_included_in_a_circle_or_in_nothing_is_unclear():
    version = offer({"PART-001": inside("PART-002"), "PART-002": inside("PART-001"), "PART-003": inside("PART-009")})
    assert {v.state for v in settled(REQUEST, version).parts.values()} == {"unclear"}


# RFP-AC-12
def test_years():
    parts = [part("PART-001"), part("PART-002", payment="yearly", release="later")]
    version = offer({"PART-001": price(180), "PART-002": price(12)})
    found = totals(request(parts), version)
    assert [found[k].value for k in ("first", "all", "yearly", "years")] == [d(180), d(180), d(12), d(216)]


# RFP-AC-12
def test_scopes_extras_and_exclusions():
    parts = [part("PART-001"), part("PART-002", release="later"), part("PART-003", payment="yearly")]
    version = offer(
        {"PART-001": price(100), "PART-002": price(40), "PART-003": price(10)},
        extras=(Extra("a", "one-off", "first", price(5)), Extra("b", "one-off", "later", price(3)),
                Extra("c", "yearly", "first", price(2))),
        exclusions=(Exclusion("x"), Exclusion("y"), Exclusion("z", "", "assumption")))
    found = totals(request(parts), version)
    assert [found[k].value for k in ("first", "all", "yearly", "years")] == [d(105), d(148), d(12), d(184)]
    assert {t.exclusions for t in found.values()} == {2} and {t.without for t in found.values()} == {()}


def test_extra_without_release_or_kind_is_in_no_sum_and_makes_all_at_least():
    version = offer({"PART-001": price(1), "PART-002": price(1), "PART-003": price(1)},
                    extras=(Extra("a", "", "first", price(500)), Extra("b", "one-off", "", price(500))))
    found = totals(REQUEST, version)
    assert found["all"].value == d(3)
    assert all(t.without == ("EXTRA-1", "EXTRA-2") for t in found.values())


def test_extra_without_a_price_is_in_without_of_its_scope():
    version = offer(dict(ALFA.parts), extras=(Extra("a", "yearly", "first", Value("unclear")),))
    found = totals(REQUEST, version)
    assert found["yearly"].without == found["years"].without == ("EXTRA-1",)
    assert found["all"].without == ()


# RFP-AC-13
def test_older_round_has_no_totals():
    found = totals(request(round_number=2), ALFA)
    assert {t.value for t in found.values()} == {None} and not any(t.comparable for t in found.values())


def test_total_repr_holds_no_price():
    assert "180" not in repr(totals(REQUEST, ALFA))


def test_no_gaps_in_a_whole_offer():
    assert gaps(REQUEST, ALFA) == []


def test_gaps_of_values():
    version = offer(
        {"PART-001": price(0), "PART-002": Value("unclear", differs=True), "PART-003": inside("PART-002")},
        answers={"REQ-001": Value("partly")}, terms={"TQ-001": Value("unclear")}, price_kind="missing",
        extras=(Extra("a", "", "first", price(5)), Extra("b", "one-off", "first", Value("missing")),
                Extra("c", "one-off", "first", price(0))),
        unread=("picture on page 2",))
    assert gaps(REQUEST, version) == [
        ("PART-001", "zero"), ("PART-002", "differs"), ("PART-003", "unclear"),
        ("REQ-001", "partly-no-remark"), ("REQ-002", "missing"), ("TQ-001", "unclear"),
        ("EXTRA-1", "extra-no-release-or-kind"), ("EXTRA-2", "missing"), ("EXTRA-3", "zero"),
        ("picture on page 2", "unread"), ("price-kind", "no-price-kind")]


@pytest.mark.parametrize("value", [Value("price"), price(-5)])
def test_a_price_without_a_usable_number_is_a_gap_and_in_no_sum(value):
    version = offer(dict(ALFA.parts, **{"PART-002": value}))
    assert gaps(REQUEST, version) == [("PART-002", "unclear")]
    assert totals(REQUEST, version)["all"] == Total(d(130), ("PART-002",), 0, "fixed", True)


def test_partly_with_a_remark_and_not_offered_are_no_gaps():
    version = offer(dict(ALFA.parts, **{"PART-002": Value("not-offered")}),
                    answers={"REQ-001": Value("partly", words="without export"), "REQ-002": Value("no")})
    assert gaps(REQUEST, version) == []


# review focus: the firm types over a sum
def test_total_that_differs_is_a_gap_and_our_sum_stays():
    version = offer(dict(ALFA.parts), firm_totals={"all": d(150), "first": d(180), "later": d(0), "years": d(180)})
    assert gaps(REQUEST, version) == [("all", "total-differs")]
    assert totals(REQUEST, version)["all"].value == d(180)


def test_own_total_of_the_firm_may_be_the_one_off_or_the_total_for_the_years():
    parts = [part("PART-001"), part("PART-002", payment="yearly")]
    values = {"PART-001": price(100), "PART-002": price(10)}
    for amount, expected in ((100, []), (130, []), (99, [("own", "total-differs")])):
        assert gaps(request(parts), offer(values, firm_totals={"own": d(amount)})) == expected


def score(criterion, points, version=1, who="OFF-A") -> Score:
    return Score(who, version, criterion, d(points), "ROLE-001", TODAY)


# RFP-AC-14
def test_weighted_sum():
    scores = [score("CRIT-001", 5), score("CRIT-002", "2.5"), score("CRIT-001", 1, who="OFF-B"),
              score("CRIT-002", 1, version=2)]
    assert weighted(REQUEST, scores, "OFF-A", 1) == d(80)


# RFP-AC-14
def test_weighted_is_none_when_a_point_is_missing():
    assert weighted(REQUEST, [score("CRIT-001", 5)], "OFF-A", 1) is None
    assert weighted(REQUEST, [score("CRIT-001", 5), score("CRIT-002", 5, version=2)], "OFF-A", 1) is None
    assert weighted(request(weights=(None, None)), [], "OFF-A", 1) is None


@pytest.mark.parametrize("read,why", [(Value("unclear", differs=True), "differs"), (Value("unclear"), "unclear"),
                                      (None, "no-price-kind")])
def test_gap_of_the_price_kind_says_why(read, why):
    version = offer(dict(ALFA.parts), price_kind="missing", price_kind_read=read)
    assert gaps(REQUEST, version) == [("price-kind", why)]


@pytest.mark.parametrize("read,why", [(Value("unclear", differs=True), "differs"), (Value("unclear"), "unclear")])
def test_validity_that_cannot_be_read_is_a_gap(read, why):
    assert gaps(REQUEST, offer(dict(ALFA.parts), valid_until_read=read)) == [("valid-until", why)]
