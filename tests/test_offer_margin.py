"""Margin and remarks of an offer (B2). All names, rates and amounts are made up."""
from decimal import Decimal

import pytest

from test_offer_price import build, private, rate_set
from zavisha_core.estimate_spec import Range
from zavisha_core.offer_margin import margins, remarks
from zavisha_core.offer_price import offer_price

D = Decimal
NOTHING = Range(D(0), D(0), D(0))


def own_set(rates=None, **kwargs):
    return rate_set({"SPEC-developer": "60"} if rates is None else rates, name="own", **kwargs)


def _plan(tmp_path, costs=(("COST-001", "one-off", 200, 200, 200),), treatments=(("COST-001", "included", "1"),),
          **kwargs):
    """The fixed price of the plan: 10 h at 100, reserve 15 %, included cost 200, step 100: 1400."""
    offer, est = build(tmp_path, costs=costs, treatments=treatments, **kwargs)
    return offer, est, private(reserve="15", step="100", cost_set="own")


def _margins(offer, est, settings, own=None, rates=None):
    price = offer_price(offer, est, settings, rate_set() if rates is None else rates)
    return margins(offer, est, settings, price, own_set() if own is None else own)


def _remarks(offer, est, settings, own=None, rates=None):
    price = offer_price(offer, est, settings, rate_set() if rates is None else rates)
    return remarks(offer, est, settings, price, own_set() if own is None else own)


# --- margin -------------------------------------------------------------------------------------------

# OFF-AC-8
def test_margin_of_the_plan(tmp_path):
    found = _margins(*_plan(tmp_path, effort=(("SPEC-developer", "WI-001", "10 / 10 / 10"),)))
    once = found["once"]
    assert once.cost == Range(D(800), D(800), D(800))
    assert once.margin == Range(D(600), D(600), D(600))
    assert once.percent == Range(D("42.9"), D("42.9"), D("42.9"))
    assert once.missing == ()
    yearly = found["yearly"]
    assert (yearly.cost, yearly.margin, yearly.percent, yearly.missing) == (NOTHING, NOTHING, None, ())


def test_margin_low_belongs_to_the_low_hours(tmp_path):
    once = _margins(*_plan(tmp_path))["once"]  # 5 / 10 / 20 h at 60 and cost 200
    assert once.cost == Range(D(500), D(800), D(1400))
    assert once.margin == Range(D(900), D(600), D(0))
    assert once.percent == Range(D("64.3"), D("42.9"), D("0.0"))


def test_percent_is_half_up_also_below_zero(tmp_path):
    offer, est = build(tmp_path, effort=(("SPEC-developer", "WI-001", "8 / 8 / 8"),))
    settings = private(cost_set="own")  # price 800, cost 8 * 100.05 = 800.4
    once = _margins(offer, est, settings, own=own_set({"SPEC-developer": "100.05"}))["once"]
    assert once.margin.likely == D("-0.40")
    assert once.percent.likely == D("-0.1")  # -0.05 %


# OFF-AC-8
def test_missing_own_rate_gives_no_data_and_no_figure(tmp_path):
    once = _margins(*_plan(tmp_path), own=own_set({"SPEC-tester": "60"}))["once"]
    assert once.missing == ("SPEC-developer",)
    assert (once.cost, once.margin, once.percent) == (NOTHING, NOTHING, None)


def test_a_named_set_that_is_not_there_misses_every_rate(tmp_path):
    offer, est, settings = _plan(tmp_path)
    price = offer_price(offer, est, settings, rate_set())
    assert margins(offer, est, settings, price, None)["once"].missing == ("SPEC-developer",)


def test_internal_cost_without_a_price_gives_no_data(tmp_path):
    offer, est, settings = _plan(tmp_path, costs=(("COST-002", "one-off", "no data", "no data", "no data"),),
                                 treatments=(("COST-002", "internal"),))
    assert _margins(offer, est, settings)["once"].missing == ("COST-002",)


# OFF-AC-6
def test_passed_on_and_client_pays_change_nothing_and_internal_lowers_the_margin(tmp_path):
    costs = (("COST-001", "one-off", 200, 200, 200), ("COST-002", "one-off", 30, 30, 30),
             ("COST-003", "one-off", 40, 40, 40))
    offer, est, settings = _plan(tmp_path, costs=costs, treatments=(
        ("COST-001", "included", "1"), ("COST-002", "passed-on"), ("COST-003", "client-pays")))
    assert _margins(offer, est, settings)["once"].margin.likely == 600
    offer, est, settings = _plan(tmp_path, costs=costs, treatments=(
        ("COST-001", "included", "1"), ("COST-002", "internal"), ("COST-003", "client-pays")))
    assert _margins(offer, est, settings)["once"].margin.likely == 570


def test_yearly_stands_apart_and_own_roles_cost(tmp_path):
    offer, est = build(tmp_path, items=(("WI-001", "build"), ("WI-002", "maintenance")),
                       effort=(("SPEC-developer", "WI-001", "10 / 10 / 10"), ("ROLE-001", "WI-002", "2 / 2 / 2"),
                               ("ROLE-002", "WI-002", "9 / 9 / 9")),
                       stages=(("1", "once"), ("2", "yearly")), results=(("1", "WI-001"), ("2", "WI-002")),
                       treatments=(("ROLE-001", "ours"), ("ROLE-002", "client")))
    settings = private(cost_set="own")
    rates = rate_set({"SPEC-developer": "100", "ROLE-001": "50"})
    found = _margins(offer, est, settings, rates=rates, own=own_set({"SPEC-developer": "60", "ROLE-001": "20"}))
    assert (found["once"].cost.likely, found["once"].margin.likely) == (600, 400)
    assert (found["yearly"].cost.likely, found["yearly"].margin.likely) == (40, 60)


# OFF-AC-8
def test_no_other_set_named_gives_no_margin(tmp_path):
    offer, est, settings = _plan(tmp_path)
    price = offer_price(offer, est, settings, rate_set())
    assert margins(offer, est, private(), price, own_set()) is None
    assert margins(offer, est, private(cost_set="client"), price, rate_set()) is None


def test_the_own_set_must_be_in_the_same_currency(tmp_path):
    with pytest.raises(ValueError, match="currency"):
        _margins(*_plan(tmp_path), own=own_set(currency="EUR"))


def test_hours_worked_margin_follows_the_hours(tmp_path):
    offer, est = build(tmp_path, settlement="time-and-material", costs=(("COST-001", "one-off", 10, 10, 10),),
                       treatments=(("COST-001", "internal"),))
    once = _margins(offer, est, private(reserve=None, cost_set="own"))["once"]  # 5 / 10 / 20 h
    assert once.cost == Range(D(310), D(610), D(1210))
    assert once.margin == Range(D(190), D(390), D(790))
    assert once.percent == Range(D("38.0"), D("39.0"), D("39.5"))


def test_no_percent_when_a_price_is_zero(tmp_path):
    offer, est = build(tmp_path, settlement="time-and-material",
                       effort=(("SPEC-developer", "WI-001", "0 / 1 / 2"),))
    once = _margins(offer, est, private(reserve=None, cost_set="own"))["once"]
    assert once.percent is None
    assert once.margin.likely == 40


def test_repr_holds_no_amount(tmp_path):
    for margin in _margins(*_plan(tmp_path)).values():
        assert "600" not in repr(margin) and "800" not in repr(margin) and "42.9" not in repr(margin)


# --- remarks ------------------------------------------------------------------------------------------

# OFF-AC-7
@pytest.mark.parametrize("own_total, expected", [
    ("2000", []),  # the highest case: 20 h at 100
    ("1999", ["below-highest"]),
    ("1000", ["below-highest"]),  # the likely case: 10 h at 100
    ("999", ["below-highest", "below-likely"]),
])
def test_remarks_on_the_highest_and_the_likely_case(tmp_path, own_total, expected):
    offer, est = build(tmp_path)
    assert _remarks(offer, est, private(own_total=own_total, cost_set="own")) == expected


def test_included_costs_belong_to_the_cases(tmp_path):
    offer, est = build(tmp_path, costs=(("COST-001", "one-off", 1, 2, 3),),
                       treatments=(("COST-001", "included", "1"),))
    assert _remarks(offer, est, private(own_total="2003")) == []
    assert _remarks(offer, est, private(own_total="2002")) == ["below-highest"]
    assert _remarks(offer, est, private(own_total="1001")) == ["below-highest", "below-likely"]


def test_one_off_and_yearly_are_compared_apart_but_not_stage_by_stage(tmp_path):
    offer, est = build(tmp_path, items=(("WI-001", "build"), ("WI-002", "build"), ("WI-003", "maintenance")),
                       effort=(("SPEC-developer", "WI-001", "10 / 10 / 10"),
                               ("SPEC-developer", "WI-002", "10 / 10 / 10"),
                               ("SPEC-developer", "WI-003", "1 / 1 / 1")),
                       stages=(("1", "once"), ("2", "once"), ("3", "yearly")),
                       results=(("1", "WI-001"), ("2", "WI-002"), ("3", "WI-003")))
    assert _remarks(offer, est, private(own_stages={"1": "1", "2": "1999"})) == []
    assert _remarks(offer, est, private(own_stages={"3": "99"})) == ["below-highest", "below-likely"]


# OFF-AC-7
@pytest.mark.parametrize("own_total, expected", [
    ("600", ["below-highest", "below-likely"]),  # own likely cost: 10 h at 60
    ("599", ["below-highest", "below-likely", "below-own-cost"]),
])
def test_remark_on_own_cost(tmp_path, own_total, expected):
    offer, est = build(tmp_path)
    assert _remarks(offer, est, private(own_total=own_total, cost_set="own")) == expected


def test_no_own_cost_remark_without_complete_own_data(tmp_path):
    offer, est = build(tmp_path)
    low = private(own_total="1", cost_set="own")
    assert "below-own-cost" not in _remarks(offer, est, low, own=own_set({}))
    assert "below-own-cost" not in _remarks(offer, est, private(own_total="1"))


# OFF-AC-7
def test_rough_stage_names_stages_with_items_without_requirements(tmp_path):
    offer, est = build(tmp_path, items=(("WI-001", "build", "REQ-001"), ("WI-002", "build", "REQ-002, MVP-003")),
                       effort=(("SPEC-developer", "WI-001", "1 / 1 / 1"), ("SPEC-developer", "WI-002", "1 / 1 / 1")),
                       stages=(("1", "once"), ("2", "once")), results=(("1", "WI-001"), ("2", "WI-002")))
    assert _remarks(offer, est, private()) == ["rough-stage:2"]


def test_a_left_out_rough_item_is_no_remark(tmp_path):
    offer, est = build(tmp_path, items=(("WI-001", "build"), ("WI-002", "build", "MVP-001")),
                       treatments=(("WI-002", "left-out"),))
    assert _remarks(offer, est, private()) == ["below-highest"]  # 20 h against a price of 10 h; nothing about rough hours


def test_hours_worked_has_the_own_cost_remark_only(tmp_path):
    offer, est = build(tmp_path, settlement="time-and-material", items=(("WI-001", "build", "MVP-001"),))
    settings = private(reserve=None, cost_set="own")
    assert _remarks(offer, est, settings) == []
    assert _remarks(offer, est, settings, own=own_set({"SPEC-developer": "101"})) == ["below-own-cost"]
