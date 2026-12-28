"""Prices, rates and parties of offers in `knowledge/` (K2). All names, rates and amounts are made up."""
from __future__ import annotations

import re
from dataclasses import replace
from decimal import Decimal

import pytest

import test_estimate_leaks as leaks
import test_work_log_rates as logs
from test_offer_price import build, private, rate_set
from test_offer_secrets import CLIENT, SELLER, _keep, _rates, _write
from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_cost_case import _CLOSE, _OPEN
from zavisha_core.estimate_leaks import check_no_rates
from zavisha_core.offer_computed import price_block
from zavisha_core.offer_price import as_prices, offer_price
from zavisha_core.offer_private import private_path
from zavisha_core.offer_secrets import private_leaks
from zavisha_core.offer_spec import load_offer, source_estimate
from zavisha_core.results import CheckStatus

D = Decimal
FAILED, PASSED, UNVERIFIED = CheckStatus.FAILED, CheckStatus.PASSED, CheckStatus.UNVERIFIED
OFFER = "knowledge/offers/shop/offer-r1.md"
FRAME = "knowledge/analysis/problems/p.md"
COSTS = {"costs": (("COST-001", "one-off", 5001, 6001, 7001),), "treatments": (("COST-001", "passed-on"),)}


def _offer(root, need: str = "", *, rates: bool = True, slug="shop", **kwargs):
    """An offer with its computed block and `need` as one more section."""
    offer, est = build(root, **{**COSTS, **kwargs})
    text = offer.path.read_text(encoding="utf-8").replace(
        "Written only by the script.",
        f"{_OPEN}\n{price_block(offer, est, 'en')}\n{_CLOSE}").replace(
        "<!-- section: stages -->", f"<!-- section: need -->\n\n{need}\n\n<!-- section: stages -->")
    path = _write(root / f"knowledge/offers/{slug}/offer-r1.md", text)
    _write(root / ".zavisha/config.yml", "language: en\n")
    if rates:
        _rates(root)
    return load_offer(path)


def _check(root, path):
    results = check_no_rates(parse_artifact(path), root)
    assert results and not any(re.search(r"\d", r.message) for r in results)
    return [(r.status, r.location) for r in results]


def _at(path, text):
    lines = path.read_text(encoding="utf-8").splitlines()
    return f"{path}:{next(i for i, line in enumerate(lines, start=1) if text in line)}"


# --- check_no_rates for an offer -------------------------------------------------------------------------

# OFF-AC-14
@pytest.mark.parametrize("settlement", ["fixed-price", "time-and-material"])
@pytest.mark.parametrize("rates", [False, True])
def test_a_clean_offer_passes(tmp_path, settlement, rates):
    offer = _offer(tmp_path, "The client wants orders in 2 shops within 30 days.", settlement=settlement, rates=rates)
    text = offer.path.read_text(encoding="utf-8").replace("| payment | no data |",
                                                          "| payment | 14 days |\n| change-rate | 30 days before |")
    _write(offer.path, text)
    assert _check(tmp_path, offer.path) == [(PASSED, str(offer.path))]


# OFF-AC-14
@pytest.mark.parametrize("rates", [False, True])
@pytest.mark.parametrize("text", ["It costs 777 PLN", "It costs 6001 PLN", "at 131 PLN per hour", "stawka 131"])
def test_an_amount_or_a_rate_in_an_offer_fails(tmp_path, text, rates):
    offer = _offer(tmp_path, text, rates=rates)
    assert _check(tmp_path, offer.path) == [(FAILED, _at(offer.path, text))]


# OFF-AC-14
@pytest.mark.parametrize("text", ["It is 6001 in all", "It is 7311 in all"])  # a cost price; that and 10 h at 131
def test_a_known_amount_without_a_currency_fails(tmp_path, text):
    offer = _offer(tmp_path, text)
    assert _check(tmp_path, offer.path) == [(FAILED, _at(offer.path, text))]


# OFF-AC-14
def test_amounts_of_the_other_scenario_are_known(tmp_path):
    offer = _offer(tmp_path, "It is 8621 in all", effort=(("SPEC-developer", "WI-001", "5 / 10 / 15"),
                                                          ("SPEC-developer+ai", "WI-001", "20 / 20 / 20")),
                   scenarios=(("main", "SPEC-developer", "without-ai"), ("faster", "SPEC-developer", "ai")))
    assert _check(tmp_path, offer.path) == [(FAILED, _at(offer.path, "8621"))]


# OFF-AC-14
def test_a_rate_typed_into_the_price_table_fails(tmp_path):
    offer = _offer(tmp_path, settlement="time-and-material")
    text = offer.path.read_text(encoding="utf-8")
    _write(offer.path, text.replace("{{rate.SPEC-developer}}", "131"))
    assert FAILED in [status for status, _ in _check(tmp_path, offer.path)]


# OFF-AC-19
def test_a_budget_of_the_problem_frame_may_be_quoted(tmp_path):
    _write(tmp_path / FRAME, "The budget is 7311 PLN.\n")  # equal to the total at 131
    offer = _offer(tmp_path, "A budget of 7311 PLN")
    # As for an estimate, the problem frame itself is searched for amounts computed from rates.
    assert _check(tmp_path, offer.path) == [(FAILED, f"{tmp_path / FRAME}:1")]


# OFF-AC-14
def test_an_offer_without_a_readable_estimate_is_unverified(tmp_path):
    offer = _offer(tmp_path)
    offer.estimate_path.unlink()
    assert UNVERIFIED in [status for status, _ in _check(tmp_path, offer.path)]


# --- prices of offers in the other files -----------------------------------------------------------------

def _priced(root, total="100000", slug="shop", **kwargs):
    offer = _offer(root, **kwargs)
    value = private(own_total=total, reserve="0")
    _keep(root, slug, 1, replace(value, prices={"price.stage.1": D(total), "price.once": D(total),
                                                "cost.COST-001": D("6001")}))
    return offer


def _artifacts(root):
    """An estimate, a cost case and a work log beside the offer."""
    return [leaks._estimate(root), leaks._case(root, "A clean case."),
            logs._log(root, logs._row(1, "developer", "1"))]


# OFF-AC-19
@pytest.mark.parametrize("rates", [False, True])
def test_a_price_equal_to_the_budget_blocks_nothing(tmp_path, rates):
    _priced(tmp_path, rates=rates)
    _write(tmp_path / FRAME, "The budget is 100 000 PLN.\n")
    _write(tmp_path / "knowledge/domain.md", "The client has 100 000 PLN.\n")
    for path in _artifacts(tmp_path):
        assert _check(tmp_path, path) == [(PASSED, str(path))]


# OFF-AC-14
@pytest.mark.parametrize("rates", [False, True])
def test_a_price_in_another_file_fails(tmp_path, rates):
    _priced(tmp_path, rates=rates)
    domain = _write(tmp_path / "knowledge/domain.md", "First line\nWe asked for 100 000 PLN.\n")
    for path in _artifacts(tmp_path):
        assert _check(tmp_path, path) == [(FAILED, f"{domain}:2")]


# OFF-AC-19
def test_a_passed_on_cost_and_a_number_without_a_currency_may_stand_elsewhere(tmp_path):
    _priced(tmp_path)
    _write(tmp_path / "knowledge/domain.md", "The licence costs 6001 PLN. There are 100 000 orders.\n")
    for path in _artifacts(tmp_path):
        assert _check(tmp_path, path) == [(PASSED, str(path))]


# OFF-AC-14
def test_an_unreadable_private_file_is_unverified_and_the_others_are_searched(tmp_path):
    _priced(tmp_path)
    broken = _write(private_path(tmp_path, "bakery", 1), "prices: [100000\n")
    domain = _write(tmp_path / "knowledge/domain.md", "We asked for 100 000 PLN.\n")
    for path in _artifacts(tmp_path):
        results = _check(tmp_path, path)
        assert (FAILED, f"{domain}:1") in results
        assert [status for status, at in results if str(broken) in at] == [UNVERIFIED]


# --- private_leaks ---------------------------------------------------------------------------------------

def _leaks(root, need="", *, reserve="15", path=None, client=CLIENT, own=None, **kwargs):
    offer = _offer(root, need, **kwargs)
    hourly = kwargs.get("settlement") == "time-and-material"
    value = replace(private(reserve=None if hourly else reserve, own_total=own), seller=SELLER, client=client)
    value = replace(value, settings=replace(value.settings, amounts={"cap": D("50000")}))
    est = source_estimate(offer)
    value = replace(value, prices=as_prices(offer_price(offer, est, value, rate_set())))
    results = private_leaks(offer, value)
    assert results and {r.check_id for r in results} == {"offer.private"}
    for r in results:
        assert not re.search(r"\d", r.message)
        assert not any(word in r.message for word in ("Beta", "Alfa", "beta"))
    return offer, results


# OFF-AC-14
@pytest.mark.parametrize("settlement", ["fixed-price", "time-and-material"])
def test_a_clean_offer_holds_nothing_private(tmp_path, settlement):
    offer, results = _leaks(tmp_path, "{{client}} wants 1200 orders in 30 days, 5 % more", settlement=settlement)
    assert [(r.status, r.location) for r in results] == [(PASSED, str(offer.path))]


# OFF-AC-14
@pytest.mark.parametrize("text", [
    "Example Beta S.A. wants it", "for example beta", "for Example **Beta**", "Example Alfa", "NIP 234-567-89-01",
    "PL2345678901", "a reserve of 15 %", "15% more", "It is 1150 PLN", "It is 1 150 in all", "up to 50 000",
    "6001 PLN for the licence", "Wanted by Example\nBeta", "from 1100 to 1150 PLN"])
def test_private_data_in_the_text_fails(tmp_path, text):
    offer, results = _leaks(tmp_path, text)
    assert [r.status for r in results] == [FAILED], results
    assert results[0].location == _at(offer.path, text.split("\n")[0])


# OFF-AC-14
def test_the_title_is_searched(tmp_path):
    _, results = _leaks(tmp_path, context={"Title": "Shop for Example Beta"})
    assert [r.status for r in results] == [FAILED]


# OFF-AC-14
@pytest.mark.parametrize("slug", ["example-beta-shop", "shop-1150", "shop-2345678901"])
def test_the_path_is_searched(tmp_path, slug):
    offer, _ = _leaks(tmp_path)
    moved = _write(tmp_path / f"knowledge/offers/{slug}/offer-r1.md", offer.path.read_text(encoding="utf-8"))
    value = replace(private(), client=CLIENT, prices={"price.once": D("1150")})
    assert [(r.status, r.location) for r in private_leaks(load_offer(moved), value)] == [(FAILED, str(moved))]


def test_a_small_price_without_a_currency_is_usually_hours(tmp_path):
    _, results = _leaks(tmp_path, "Our 900 shops", own="900")
    assert [r.status for r in results] == [PASSED]
    _, results = _leaks(tmp_path, "It is 900 PLN", own="900")
    assert [r.status for r in results] == [FAILED]


# OFF-AC-19
def test_the_budget_of_the_client_may_equal_the_price(tmp_path):
    _write(tmp_path / FRAME, "The budget is 100 000 PLN.\n")
    _, results = _leaks(tmp_path, "A budget of 100 000 PLN", own="100000")
    assert [r.status for r in results] == [PASSED]


def test_one_ordinary_word_of_a_name_is_found_as_a_name_only(tmp_path):
    firm = replace(CLIENT, name="Smart Sp. z o.o.")
    assert [r.status for r in _leaks(tmp_path, "a smart shop", client=firm)[1]] == [PASSED]
    assert [r.status for r in _leaks(tmp_path, "a shop for Smart", client=firm)[1]] == [FAILED]


def test_the_name_of_the_estimate_is_no_text_of_the_offer(tmp_path):
    _, results = _leaks(tmp_path, client=replace(CLIENT, name="Demo"))
    assert [r.status for r in results] == [PASSED]


def test_hours_of_the_computed_table_are_no_price(tmp_path):
    plan = {"settlement": "time-and-material", "items": (("WI-001", "build"), ("WI-002", "build")),
            "effort": (("SPEC-developer", "WI-001", "1000 / 1000 / 1000"), ("SPEC-tester", "WI-002", "10 / 10 / 10")),
            "results": (("1", "WI-001, WI-002"),)}
    offer = _offer(tmp_path, **plan)
    value = private(reserve=None)
    value = replace(value, prices={"to.SPEC-tester": D("1000")})
    assert [r.status for r in private_leaks(offer, value)] == [PASSED]
    text = offer.path.read_text(encoding="utf-8")
    _write(offer.path, text.replace("| 1000 | 1000 |", "| 1000 | 1000 | 1000 |"))  # changed by hand
    assert [r.status for r in private_leaks(load_offer(offer.path), value)] == [FAILED]


# --- a column of markers whose role works with AI --------------------------------------------------------

@pytest.mark.parametrize("cell,status", [
    ("{{rate.SPEC-developer+ai}}", PASSED), ("{{rate.SPEC-developer+native}}", PASSED),
    ("{{rate.SPEC-developer}}", PASSED), ("{{rate.SPEC-developer+180}}", FAILED), ("180", FAILED)])
def test_a_rate_column_may_hold_markers_with_a_mode(tmp_path, cell, status):
    offer = _offer(tmp_path, f"| Role | Hourly rate | Hours |\n|---|---|---|\n| developer | {cell} | 12 |")
    assert {found for found, _place in _check(tmp_path, offer.path)} == {status}
