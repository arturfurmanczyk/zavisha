"""The price of an offer (B1). All names, rates and amounts are made up."""
import datetime as dt
from decimal import Decimal
from pathlib import Path

import pytest

from zavisha_core.estimate_rates import RateSet
from zavisha_core.estimate_spec import Range
from zavisha_core.offer_price import OfferPrice, as_prices, client_hours, line_hours, offer_price, rounded
from zavisha_core.offer_private import PrivateOffer, Settings
from zavisha_core.offer_spec import load_offer, source_estimate

ESTIMATE_REL = "knowledge/estimates/demo/estimate-r1.md"
KEY = "ab" * 32
D = Decimal


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""]) + "\n"


def build(root: Path, *, items=(("WI-001", "build"),), effort=(("SPEC-developer", "WI-001", "5 / 10 / 20"),),
          costs=(), scenarios=(), stages=(("1", "once"),), results=(("1", "WI-001"),), treatments=(),
          settlement="fixed-price", context=None):
    """(offer, estimate of the offer). `items`: (id, kind[, covers]); `costs`: (id, kind, low, likely, high[,
    scenarios]); `treatments`: (item, treatment[, stage])."""
    estimate = "---\nartifact: estimate\ninputs: []\n---\n" + "".join([
        _table("context", "| Field | Value |", ["| Currency | PLN |", "| Amounts | net |"]),
        _table("scenarios", "| Scenario | Specialisation | Mode |",
               [f"| {a} | {b} | {c} |" for a, b, c in scenarios]) if scenarios else "",
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |",
               [f"| {i[0]} | Item {i[0]} | {i[1]} | first | {i[2] if len(i) > 2 else 'REQ-001'} | S-001 |"
                for i in items]),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |",
               [f"| {r} | {w} | {h} | why |  | proposed |  |" for r, w, h in effort]),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source | Scenarios |",
               [f"| {c[0]} | Cost {c[0]} | {c[1]} | first | {c[2]} | {c[3]} | {c[4]} | price | "
                f"{c[5] if len(c) > 5 else ''} |" for c in costs]),
    ])
    path = root / ESTIMATE_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(estimate.encode("utf-8"))

    values = {"Title": "Example shop", "Scenario": scenarios[0][0] if scenarios else "main",
              "Settlement": settlement, "Currency": "PLN", "Amounts": "net", "Rate set": "client",
              "Client rates confirmed": "", "Offer date": "2027-02-01", "Valid until": "2027-03-01",
              "AI": "not used in this scenario", **(context or {})}
    offer = (f'---\nartifact: offer\nstatus: draft\nestimate: "{ESTIMATE_REL}"\npricing_seal: ""\n'
             "inputs: []\n---\n# Offer\n\n") + "".join([
        _table("context", "| Field | Value |", [f"| {k} | {v} |" for k, v in values.items()]),
        _table("stages", "| Stage | Name | Kind |", [f"| {n} | Stage name {n} | {k} |" for n, k in stages]),
        _table("scope", "| Stage | Result | Covers |", [f"| {s} | A result | {c} |" for s, c in results]),
        "<!-- section: price -->\n## Price\n\nWritten only by the script.\n\n",
        _table("terms", "| Topic | Text |", ["| payment | no data |"]),
        _table("treatments", "| Item | Treatment | Stage | Reason |",
               [f"| {t[0]} | {t[1]} | {t[2] if len(t) > 2 else ''} |  |" for t in treatments]),
        "<!-- section: open-questions -->\n## Open questions\n",
    ])
    path = root / "knowledge" / "offers" / "shop" / "offer-r1.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(offer.encode("utf-8"))
    loaded = load_offer(path)
    return loaded, source_estimate(loaded)


def rate_set(rates=None, name="client", currency="PLN", amounts="net", market=False) -> RateSet:
    values = {"SPEC-developer": "100"} if rates is None else rates
    return RateSet(name, dt.date(2027, 1, 1), currency, amounts,
                   {code: None if value is None else D(value) for code, value in values.items()}, market)


def private(reserve="0", step="1", own_total=None, own_stages=None, cost_set="") -> PrivateOffer:
    return PrivateOffer(settings=Settings(
        reserve=None if reserve is None else D(reserve), step=D(step),
        own_total=None if own_total is None else D(own_total),
        own_stages={k: D(v) for k, v in (own_stages or {}).items()}, cost_set=cost_set), key=KEY)


def three_stages(root: Path, **kwargs):
    """Three one-off stages of 10 h each."""
    ids = ("WI-001", "WI-002", "WI-003")
    return build(root, items=tuple((i, "build") for i in ids),
                 effort=tuple(("SPEC-developer", i, "10 / 10 / 10") for i in ids),
                 stages=(("1", "once"), ("2", "once"), ("3", "once")),
                 results=tuple((str(n), i) for n, i in enumerate(ids, 1)), **kwargs)


def prices(price: OfferPrice) -> list[Decimal]:
    return [stage.price for stage in price.stages]


def refused(*args) -> str:
    with pytest.raises(ValueError) as caught:
        offer_price(*args)
    assert caught.value.__context__ is None
    return str(caught.value)


# --- fixed price --------------------------------------------------------------------------------------

# OFF-AC-3
def test_fixed_price(tmp_path):
    offer, est = build(tmp_path, costs=(("COST-001", "one-off", 100, 200, 300),),
                       treatments=(("COST-001", "included", "1"),))
    price = offer_price(offer, est, private(reserve="15", step="100"), rate_set())
    [stage] = price.stages
    assert stage.computed == Decimal(1350) and stage.price == Decimal(1400)
    assert stage.labour == Range(D(500), D(1000), D(2000))
    assert stage.included == Range(D(100), D(200), D(300))
    assert (stage.number, stage.kind, stage.reserve, stage.priced_work) == ("1", "once", D(150), True)
    assert (price.once, price.yearly, price.lines, price.passed_on) == (D(1400), D(0), (), {})


@pytest.mark.parametrize("value, step, expected", [
    ("1049.99", "100", "1000"), ("1050", "100", "1100"), ("2.5", "1", "3"), ("1", "3", "0"), ("4.5", "3", "6"),
    ("4.49", "0.5", "4.5")])
def test_rounding_is_half_up(value, step, expected):
    assert rounded(D(value), D(step)) == D(expected)


# OFF-AC-3
def test_own_total_leaves_the_rest_to_the_first_largest(tmp_path):
    offer, est = three_stages(tmp_path)
    price = offer_price(offer, est, private(step="100", own_total="1000"), rate_set())
    assert prices(price) == [400, 300, 300]
    assert price.once == 1000
    assert [s.computed for s in price.stages] == [1000, 1000, 1000]


# OFF-AC-3
def test_own_total_with_a_negative_rest(tmp_path):
    offer, est = three_stages(tmp_path)
    assert prices(offer_price(offer, est, private(step="100", own_total="500"), rate_set())) == [100, 200, 200]


# OFF-AC-3
def test_share_of_zero_is_refused(tmp_path):
    offer, est = three_stages(tmp_path)
    message = refused(offer, est, private(step="100", own_total="100"), rate_set())
    assert "own total" in message and "100" not in message


def test_the_rest_goes_to_the_largest_not_to_the_first(tmp_path):
    offer, est = build(tmp_path, items=(("WI-001", "build"), ("WI-002", "build")),
                       effort=(("SPEC-developer", "WI-001", "1 / 1 / 1"), ("SPEC-developer", "WI-002", "2 / 2 / 2")),
                       stages=(("1", "once"), ("2", "once")), results=(("1", "WI-001"), ("2", "WI-002")))
    assert prices(offer_price(offer, est, private(own_total="100"), rate_set())) == [33, 67]


def test_own_total_keeps_a_stage_without_priced_work_at_zero_and_leaves_yearly_alone(tmp_path):
    offer, est = build(tmp_path, items=(("WI-001", "build"), ("WI-002", "maintenance")),
                       effort=(("SPEC-developer", "WI-001", "10 / 10 / 10"),
                               ("SPEC-developer", "WI-002", "2 / 2 / 2")),
                       stages=(("1", "once"), ("2", "once"), ("3", "yearly")),
                       results=(("1", "WI-001"), ("2", "none"), ("3", "WI-002")))
    price = offer_price(offer, est, private(own_total="900"), rate_set())
    assert prices(price) == [900, 0, 200]
    assert (price.once, price.yearly) == (900, 200)


def test_own_total_of_stages_that_compute_to_zero_is_refused(tmp_path):
    offer, est = build(tmp_path, effort=(("SPEC-developer", "WI-001", "0 / 0 / 5"),))
    assert "own total" in refused(offer, est, private(own_total="900"), rate_set())


# OFF-AC-3
def test_own_amounts_per_stage(tmp_path):
    offer, est = three_stages(tmp_path)
    price = offer_price(offer, est, private(step="100", own_stages={"2": "777"}), rate_set())
    assert prices(price) == [1000, 777, 1000]
    assert price.once == 2777
    assert price.stages[1].computed == 1000


def test_own_amount_for_a_stage_that_does_not_exist_is_refused(tmp_path):
    offer, est = three_stages(tmp_path)
    assert "9" in refused(offer, est, private(own_stages={"9": "777"}), rate_set())


def test_step_larger_than_the_price_is_refused(tmp_path):
    offer, est = build(tmp_path)
    message = refused(offer, est, private(step="10000"), rate_set())
    assert "step" in message and "1000" not in message


def test_step_at_the_border_of_zero(tmp_path):
    offer, est = build(tmp_path)  # computed 1000
    assert prices(offer_price(offer, est, private(step="2000"), rate_set())) == [2000]
    assert "step" in refused(offer, est, private(step="2001"), rate_set())


def test_stage_without_priced_work_is_zero(tmp_path):
    offer, est = build(tmp_path, stages=(("1", "once"), ("2", "once")), results=(("1", "WI-001"), ("2", "none")))
    price = offer_price(offer, est, private(step="100"), rate_set())
    assert prices(price) == [1000, 0]
    assert [s.priced_work for s in price.stages] == [True, False]


def test_fixed_price_without_a_reserve_is_refused(tmp_path):
    offer, est = build(tmp_path)
    assert "reserve" in refused(offer, est, private(reserve=None), rate_set())


# OFF-AC-6
def test_four_treatments_and_yearly_stages(tmp_path):
    offer, est = build(
        tmp_path, items=(("WI-001", "build"), ("WI-002", "maintenance")),
        effort=(("SPEC-developer", "WI-001", "10 / 10 / 10"), ("SPEC-developer", "WI-002", "2 / 3 / 4")),
        costs=(("COST-001", "one-off", 50, 50, 50), ("COST-002", "yearly", 70, 80, 90),
               ("COST-003", "one-off", "no data", "no data", "no data"), ("COST-004", "one-off", 9, 9, 9),
               ("COST-005", "yearly", 11, 11, 11)),
        stages=(("1", "once"), ("2", "yearly")), results=(("1", "WI-001"), ("2", "WI-002")),
        treatments=(("COST-001", "included", "1"), ("COST-002", "passed-on"), ("COST-003", "client-pays"),
                    ("COST-004", "internal"), ("COST-005", "included", "2")))
    price = offer_price(offer, est, private(reserve="10"), rate_set())
    assert prices(price) == [1150, 341]  # 1000 * 1.1 + 50; 300 * 1.1 + 11
    assert (price.once, price.yearly) == (1150, 341)
    assert price.passed_on == {"COST-002": D(80)}


@pytest.mark.parametrize("treatments, stages, word", [
    ((), (("1", "once"),), "COST-001"),
    ((("COST-001", "maybe"),), (("1", "once"),), "COST-001"),
    ((("COST-001", "included"),), (("1", "once"),), "COST-001"),
    ((("COST-001", "included", "7"),), (("1", "once"),), "COST-001"),
    ((("COST-001", "included", "2"),), (("1", "once"), ("2", "yearly")), "COST-001"),
    ((("COST-001", "internal"), ("COST-001", "client-pays")), (("1", "once"),), "COST-001"),
])
def test_a_cost_without_a_usable_treatment_is_refused(tmp_path, treatments, stages, word):
    offer, est = build(tmp_path, costs=(("COST-001", "one-off", 5, 5, 5),), treatments=treatments, stages=stages)
    assert word in refused(offer, est, private(), rate_set())


@pytest.mark.parametrize("treatment", ["included", "passed-on"])
def test_a_cost_without_a_price_cannot_be_shown_or_priced(tmp_path, treatment):
    offer, est = build(tmp_path, costs=(("COST-001", "one-off", 1, "no data", 5),),
                       treatments=(("COST-001", treatment, "1"),))
    assert "COST-001" in refused(offer, est, private(), rate_set())


@pytest.mark.parametrize("kwargs, word", [
    (dict(results=(("1", "none"),)), "WI-001"),
    (dict(results=(("1", "WI-001"), ("2", "WI-001")), stages=(("1", "once"), ("2", "once"))), "WI-001"),
    (dict(results=(("1", "WI-001"),), treatments=(("WI-001", "left-out"),)), "WI-001"),
    (dict(results=(("1", "WI-001, WI-009"),)), "WI-009"),
    (dict(results=(("1", "WI-001"), ("5", "none"))), "5"),
    (dict(items=(("WI-001", "maintenance"),)), "WI-001"),
    (dict(stages=(("1", "yearly"),)), "WI-001"),
    (dict(stages=(("1", "monthly"),)), "1"),
    (dict(stages=(("1", "once"), ("1", "once"))), "1"),
])
def test_every_work_item_is_in_one_stage_of_its_kind(tmp_path, kwargs, word):
    offer, est = build(tmp_path, **kwargs)
    assert word in refused(offer, est, private(), rate_set())


# OFF-AC-6
def test_a_left_out_item_brings_neither_hours_nor_price(tmp_path):
    offer, est = build(tmp_path, items=(("WI-001", "build"), ("WI-002", "build")),
                       effort=(("SPEC-developer", "WI-001", "1 / 1 / 1"), ("SPEC-tester", "WI-002", "5 / 5 / 5"),
                               ("ROLE-001", "WI-002", "5 / 5 / 5")),
                       treatments=(("WI-002", "left-out"),))
    price = offer_price(offer, est, private(), rate_set())  # no rate and no answer for the left-out work
    assert price.once == 100
    assert client_hours(offer, est) == {}


# --- roles --------------------------------------------------------------------------------------------

def _roles(tmp_path, *treatments, **kwargs):
    return build(tmp_path, items=(("WI-001", "business-time"),),
                 effort=(("SPEC-developer", "WI-001", "1 / 2 / 3"), ("ROLE-001", "WI-001", "4 / 5 / 6")),
                 treatments=treatments, **kwargs)


def test_our_role_is_priced_and_the_clients_is_listed(tmp_path):
    rates = rate_set({"SPEC-developer": "100", "ROLE-001": "50"})
    offer, est = _roles(tmp_path, ("ROLE-001", "ours"))
    assert offer_price(offer, est, private(), rates).once == 450
    assert client_hours(offer, est) == {}
    offer, est = _roles(tmp_path, ("ROLE-001", "client"))
    assert offer_price(offer, est, private(), rates).once == 200
    assert client_hours(offer, est) == {"ROLE-001": Range(D(4), D(5), D(6))}
    assert client_hours(offer, est, yearly=True) == {}


@pytest.mark.parametrize("treatments", [(), (("ROLE-001", "included"),)])
def test_a_role_without_an_answer_gives_no_price(tmp_path, treatments):
    offer, est = _roles(tmp_path, *treatments)
    assert "ROLE-001" in refused(offer, est, private(), rate_set())
    with pytest.raises(ValueError, match="ROLE-001"):
        client_hours(offer, est)


def test_our_role_without_a_rate_is_refused(tmp_path):
    offer, est = _roles(tmp_path, ("ROLE-001", "ours"))
    assert "ROLE-001" in refused(offer, est, private(), rate_set())


# --- the rate set -------------------------------------------------------------------------------------

# OFF-AC-5
@pytest.mark.parametrize("rates", [{}, {"SPEC-developer": None}, {"SPEC-tester": "100"}])
def test_missing_rate_names_the_code_and_no_amount(tmp_path, rates):
    offer, est = build(tmp_path, effort=(("SPEC-developer", "WI-001", "1 / 2 / 3"),))
    message = refused(offer, est, private(), rate_set(rates))
    assert "SPEC-developer" in message and "100" not in message


def test_a_row_of_no_hours_needs_no_rate(tmp_path):
    offer, est = build(tmp_path, effort=(("SPEC-developer", "WI-001", "1 / 1 / 1"),
                                         ("SPEC-tester", "WI-001", "0 / 0 / 0")))
    assert offer_price(offer, est, private(), rate_set()).once == 100


# OFF-AC-5
@pytest.mark.parametrize("kwargs, word", [(dict(currency="EUR"), "currency"), (dict(amounts="gross"), "gross")])
def test_another_currency_or_net_and_gross_is_refused(tmp_path, kwargs, word):
    offer, est = build(tmp_path)
    assert word in refused(offer, est, private(), rate_set(**kwargs))


def test_another_set_than_the_offer_names_is_refused(tmp_path):
    offer, est = build(tmp_path)
    assert "rate set" in refused(offer, est, private(), rate_set(name="other"))


# OFF-AC-5
def test_a_market_set_or_one_of_an_estimate_needs_the_confirmation(tmp_path):
    offer, est = build(tmp_path)
    assert "confirmed" in refused(offer, est, private(), rate_set(market=True))
    path = tmp_path / ESTIMATE_REL
    path.write_bytes(path.read_bytes().replace(b"| Amounts | net |", b"| Amounts | net |\n| Rate set | client |"))
    assert "confirmed" in refused(offer, est, private(), rate_set())
    offer, est = build(tmp_path, context={"Client rates confirmed": "yes"})
    assert offer_price(offer, est, private(), rate_set(market=True)).once == 1000


def test_fixed_price_takes_the_rate_of_the_mode(tmp_path):
    offer, est = build(tmp_path, effort=(("SPEC-developer+native", "WI-001", "1 / 1 / 1"),))
    rates = rate_set({"SPEC-developer+native": "120", "SPEC-developer": "100"})
    assert offer_price(offer, est, private(), rates).once == 120


# OFF-AC-2
def test_other_scenario_changes_nothing(tmp_path):
    kwargs = dict(scenarios=(("main", "SPEC-developer", "without-ai"), ("fast", "SPEC-developer", "ai")),
                  effort=(("SPEC-developer", "WI-001", "10 / 10 / 10"),),
                  costs=(("COST-001", "one-off", 5, 5, 5, "main"),), treatments=(("COST-001", "included", "1"),))
    offer, est = build(tmp_path, **kwargs)
    before = offer_price(offer, est, private(), rate_set())
    kwargs["effort"] += (("SPEC-developer+ai", "WI-001", "900 / 900 / 900"),)
    kwargs["costs"] += (("COST-002", "one-off", 700, 700, 700, "fast"),)
    offer, est = build(tmp_path, **kwargs)
    assert offer_price(offer, est, private(), rate_set()) == before
    assert before.once == 1005


# --- hours worked -------------------------------------------------------------------------------------

def _hours(tmp_path, **kwargs):
    kwargs.setdefault("effort", (("SPEC-developer", "WI-001", "10 / 15 / 20"),
                                 ("SPEC-tester", "WI-001", "10 / 15 / 20")))
    return build(tmp_path, settlement="time-and-material", **kwargs)


TWO = {"SPEC-developer": "99.99", "SPEC-tester": "99.99"}


# OFF-AC-4
def test_hours_worked_adds_rounded_rows(tmp_path):
    offer, est = _hours(tmp_path)
    price = offer_price(offer, est, private(reserve=None), rate_set(TWO))
    for line in price.lines:
        assert (line.low, line.high) == (1000, 2000)
        assert (line.kind, line.rate, line.low_hours, line.high_hours) == ("once", D("99.99"), 10, 20)
    assert [line.code for line in price.lines] == ["SPEC-developer", "SPEC-tester"]
    assert sum(line.low for line in price.lines) == 2000
    assert (price.stages, price.once, price.yearly) == ((), 0, 0)
    assert line_hours(offer, est)["SPEC-tester", "once"] == Range(D(10), D(15), D(20))


def test_yearly_work_has_lines_of_its_own_and_hours_of_a_code_are_added(tmp_path):
    offer, est = _hours(tmp_path, items=(("WI-001", "build"), ("WI-002", "maintenance"), ("WI-003", "testing")),
                        effort=(("SPEC-developer", "WI-001", "1 / 1 / 1"), ("SPEC-developer", "WI-002", "2 / 2 / 2"),
                                ("SPEC-developer", "WI-003", "4 / 4 / 4")),
                        stages=(("1", "once"), ("2", "yearly")),
                        results=(("1", "WI-001, WI-003"), ("2", "WI-002")))
    price = offer_price(offer, est, private(reserve=None), rate_set())
    assert [(line.code, line.kind, line.low) for line in price.lines] == [
        ("SPEC-developer", "once", 500), ("SPEC-developer", "yearly", 200)]


# OFF-AC-4
@pytest.mark.parametrize("general", ["100", None])
def test_mode_rate_that_would_not_be_billed_is_refused(tmp_path, general):
    offer, est = _hours(tmp_path, effort=(("SPEC-developer+native", "WI-001", "1 / 2 / 3"),))
    message = refused(offer, est, private(reserve=None),
                      rate_set({"SPEC-developer+native": "120", "SPEC-developer": general}))
    assert "SPEC-developer+native" in message and "120" not in message


def test_the_same_rate_for_the_mode_and_in_general_is_billed(tmp_path):
    offer, est = _hours(tmp_path, effort=(("SPEC-developer+native", "WI-001", "1 / 2 / 3"),))
    rates = rate_set({"SPEC-developer+native": "100.0", "SPEC-developer": "100"})
    assert offer_price(offer, est, private(reserve=None), rates).lines[0].high == 300


# OFF-AC-4
@pytest.mark.parametrize("settings, word", [
    (dict(reserve="0"), "reserve"), (dict(reserve=None, step="100"), "step"),
    (dict(reserve=None, own_total="5"), "own"), (dict(reserve=None, own_stages={"1": "5"}), "own")])
def test_settings_of_a_fixed_price_are_refused_for_hours_worked(tmp_path, settings, word):
    offer, est = _hours(tmp_path)
    assert word in refused(offer, est, private(**settings), rate_set(TWO))


def test_an_included_cost_is_refused_for_hours_worked(tmp_path):
    offer, est = _hours(tmp_path, costs=(("COST-001", "one-off", 5, 5, 5),),
                        treatments=(("COST-001", "included", "1"),))
    assert "COST-001" in refused(offer, est, private(reserve=None), rate_set(TWO))


def test_an_offer_without_a_settlement_has_no_price(tmp_path):
    offer, est = build(tmp_path, settlement="")
    assert "settlement" in refused(offer, est, private(), rate_set())


# --- what is kept -------------------------------------------------------------------------------------

def test_as_prices(tmp_path):
    offer, est = build(tmp_path, costs=(("COST-001", "one-off", 5, 6, 7),), treatments=(("COST-001", "passed-on"),))
    assert as_prices(offer_price(offer, est, private(), rate_set())) == {
        "price.stage.1": D(1000), "price.once": D(1000), "cost.COST-001": D(6)}
    offer, est = _hours(tmp_path, items=(("WI-001", "build"), ("WI-002", "maintenance")),
                        effort=(("SPEC-developer", "WI-001", "1 / 1 / 1"), ("SPEC-developer", "WI-002", "2 / 2 / 3")),
                        stages=(("1", "once"), ("2", "yearly")), results=(("1", "WI-001"), ("2", "WI-002")))
    assert as_prices(offer_price(offer, est, private(reserve=None), rate_set())) == {
        "rate.SPEC-developer": D(100), "from.SPEC-developer": D(100), "to.SPEC-developer": D(100),
        "from.yearly.SPEC-developer": D(200), "to.yearly.SPEC-developer": D(300)}


def test_repr_holds_no_amount(tmp_path):
    offer, est = build(tmp_path, effort=(("SPEC-developer", "WI-001", "7 / 7 / 7"),),
                       costs=(("COST-001", "one-off", 5, 6, 7),), treatments=(("COST-001", "passed-on"),))
    fixed = offer_price(offer, est, private(), rate_set({"SPEC-developer": "131"}))
    offer, est = _hours(tmp_path, effort=(("SPEC-developer", "WI-001", "7 / 7 / 7"),))
    hours = offer_price(offer, est, private(reserve=None), rate_set({"SPEC-developer": "131"}))
    for value in (fixed, *fixed.stages, hours, *hours.lines):
        assert "917" not in repr(value) and "131" not in repr(value)  # 917: 7 h at 131
