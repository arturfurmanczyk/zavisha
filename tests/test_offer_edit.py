"""Changing a draft offer. All names, ids and numbers are made up."""
from datetime import date
from decimal import Decimal

import pytest

from test_offer_new import (AI_ROWS, EFFORT, ITEMS, approve, create, make_project, no_outer_repository,  # noqa: F401
                            passed, refused, snapshot, write_estimate)
from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_digest import set_meta
from zavisha_core.offer_edit import (leave_out, place, refresh_source, remove_stage, set_private, set_settings,
                                     set_stage, set_terms, treat)
from zavisha_core.offer_private import load_private, private_path, seal
from zavisha_core.offer_spec import load_offer
from zavisha_core.offer_terms import load_terms

RATES = """sets:
  client:
    date: '2027-01-01'
    currency: PLN
    amounts: net
    rates:
      SPEC-developer: '100'
  other-currency:
    date: '2027-01-01'
    currency: EUR
    amounts: net
    rates:
      SPEC-developer: '100'
  inside:
    date: '2027-01-01'
    currency: PLN
    amounts: net
    market: true
    rates:
      SPEC-developer: '70'
"""


def project(tmp_path, **estimate):
    root = make_project(tmp_path)
    write_estimate(root, **estimate)
    passed(create(root)[1])
    (root / ".zavisha" / "estimate").mkdir(parents=True, exist_ok=True)
    (root / ".zavisha" / "estimate" / "rates.yml").write_bytes(RATES.encode("utf-8"))
    return root


def path_of(root):
    return root / "knowledge" / "offers" / "shop" / "offer-r1.md"


def offer_of(root):
    offer = load_offer(path_of(root))
    return offer


def private_of(root):
    return load_private(root, "shop", 1)


def scope(root):
    return [(r.stage, r.text, r.covers) for r in offer_of(root).results]


def treatments(root):
    return {t.item: (t.treatment, t.stage, t.reason) for t in offer_of(root).treatments}


def freeze(root):
    approve(path_of(root))


# --- settings -----------------------------------------------------------------------------------------

# OFF-AC-5
def test_settings(tmp_path):
    root = project(tmp_path)
    passed(set_settings(root, "shop", settlement="fixed-price", rate_set="client", offer_date=date(2027, 2, 1),
                        valid_days=30))
    context = offer_of(root).context
    assert (context["Settlement"], context["Rate set"], context["Client rates confirmed"]) == (
        "fixed-price", "client", "")
    assert (context["Offer date"], context["Valid until"]) == ("2027-02-01", "2027-03-03")
    passed(set_settings(root, "shop", offer_date=date(2027, 2, 11)))
    assert offer_of(root).context["Valid until"] == "2027-03-13"


def test_market_or_estimate_named_set_needs_the_yes(tmp_path):
    root = project(tmp_path)
    before = snapshot(root)
    message = refused(set_settings(root, "shop", rate_set="inside"), "market")
    assert "70" not in message
    assert snapshot(root) == before
    passed(set_settings(root, "shop", rate_set="inside", client_confirmed=True))
    assert offer_of(root).context["Client rates confirmed"] == "yes"
    refused(set_settings(root, "shop", rate_set="inside"), "market")


def test_set_named_by_the_estimate_needs_the_yes(tmp_path):
    root = project(tmp_path, rate_set="client")
    refused(set_settings(root, "shop", rate_set="client"), "estimate")
    passed(set_settings(root, "shop", rate_set="client", client_confirmed=True))


# OFF-AC-5
def test_wrong_settings_change_nothing(tmp_path):
    root = project(tmp_path)
    before = snapshot(root)
    refused(set_settings(root, "shop"), "name what")
    refused(set_settings(root, "shop", settlement="per-day"))
    refused(set_settings(root, "shop", rate_set="other-currency"), "currency")
    refused(set_settings(root, "shop", rate_set="nothing"))
    refused(set_settings(root, "shop", valid_days=30), "date")
    refused(set_settings(root, "shop", offer_date=date(2027, 2, 1), valid_days=0))
    refused(set_settings(root, "shop", client_confirmed=True), "rate set")
    assert snapshot(root) == before


# OFF-AC-18
def test_ai_answer_only_when_priced_work_uses_ai(tmp_path):
    root = project(tmp_path)
    before = snapshot(root)
    refused(set_settings(root, "shop", ai="yes"), "AI")
    assert snapshot(root) == before


# OFF-AC-18
def test_ai_answer(tmp_path):
    root = project(tmp_path, items=ITEMS[:2], effort=AI_ROWS + ["| SPEC-developer | WI-002 | 1 / 2 / 3 | a |  | proposed |  |"],
                   costs=[], scenarios=["| main | SPEC-developer | native |"])
    refused(set_settings(root, "shop", ai="maybe"))
    passed(set_settings(root, "shop", ai="yes"))
    assert offer_of(root).context["AI"] == "yes"
    passed(leave_out(root, "shop", ["WI-001"], "Later, with another budget holder"))
    assert offer_of(root).context["AI"] == "not used in this scenario"
    passed(place(root, "shop", ["WI-001"], "1"))
    assert offer_of(root).context["AI"] == ""


# --- stages and scope ---------------------------------------------------------------------------------

def test_stages(tmp_path):
    root = project(tmp_path)
    passed(set_stage(root, "shop", "4", "Extra | part", "once"))
    passed(set_stage(root, "shop", "1", "Start", "once"))
    assert [(s.number, s.name) for s in offer_of(root).stages] == [
        ("1", "Start"), ("2", "Later"), ("3", "Yearly maintenance"), ("4", "Extra | part")]
    passed(remove_stage(root, "shop", "4"))
    before = snapshot(root)
    refused(remove_stage(root, "shop", "2"), "WI-002")
    refused(remove_stage(root, "shop", "9"))
    refused(set_stage(root, "shop", "0", "x", "once"))
    refused(set_stage(root, "shop", "5", " ", "once"))
    refused(set_stage(root, "shop", "5", "x", "weekly"))
    refused(set_stage(root, "shop", "3", "Care", "once"), "WI-003")
    refused(set_stage(root, "shop", "5", "Care for 5000 PLN", "once"), "amount")
    assert snapshot(root) == before


# OFF-AC-2
def test_place_moves_and_splits_rows(tmp_path):
    root = project(tmp_path)
    passed(place(root, "shop", ["WI-002"], "1"))
    assert scope(root)[1] == ("1", "Reports", ("WI-002",))
    passed(place(root, "shop", ["WI-001", "WI-002"], "2"))
    assert [r[0] for r in scope(root)] == ["2", "2", "3", "1"]
    before = snapshot(root)
    refused(place(root, "shop", ["WI-003"], "1"), "WI-003")
    refused(place(root, "shop", ["WI-001"], "3"), "WI-001")
    refused(place(root, "shop", ["WI-009"], "1"), "WI-009")
    refused(place(root, "shop", ["WI-001"], "9"))
    refused(place(root, "shop", [], "1"))
    assert snapshot(root) == before


# OFF-AC-2
def test_leave_out_and_back(tmp_path):
    root = project(tmp_path)
    passed(leave_out(root, "shop", ["WI-002"], "Not needed yet"))
    assert [r[2] for r in scope(root)] == [("WI-001",), ("WI-003",), ("WI-004",)]
    assert treatments(root)["WI-002"] == ("left-out", "", "Not needed yet")
    before = snapshot(root)
    refused(leave_out(root, "shop", ["WI-001"], " "), "reason")
    refused(leave_out(root, "shop", ["WI-001"], "it costs 12 000 PLN"), "amount")
    assert snapshot(root) == before
    passed(place(root, "shop", ["WI-002"], "2"))
    assert "WI-002" not in treatments(root)
    assert scope(root)[-1] == ("2", "Reports", ("WI-002",))


# --- treatments ---------------------------------------------------------------------------------------

# OFF-AC-6
def test_treat(tmp_path):
    root = project(tmp_path)
    passed(treat(root, "shop", "COST-001", "included", stage="1"))
    passed(treat(root, "shop", "COST-002", "included", stage="3"))
    passed(treat(root, "shop", "COST-003", "client-pays"))
    passed(treat(root, "shop", "ROLE-001", "client"))
    passed(treat(root, "shop", "ROLE-002", "ours"))
    assert treatments(root)["COST-001"] == ("included", "1", "")
    assert treatments(root)["ROLE-001"] == ("client", "", "")
    before = snapshot(root)
    refused(treat(root, "shop", "COST-002", "included", stage="1"), "COST-002")
    refused(treat(root, "shop", "COST-001", "included", stage="3"), "COST-001")
    refused(treat(root, "shop", "COST-001", "included"), "stage")
    refused(treat(root, "shop", "COST-003", "passed-on"), "price")
    refused(treat(root, "shop", "COST-003", "included", stage="1"), "price")
    refused(treat(root, "shop", "COST-001", "ours"))
    refused(treat(root, "shop", "ROLE-001", "included", stage="1"))
    refused(treat(root, "shop", "WI-001", "internal"))
    refused(treat(root, "shop", "COST-009", "internal"), "COST-009")
    refused(treat(root, "shop", "COST-001", "internal", reason="paid 3 000 zł"), "amount")
    assert snapshot(root) == before


# OFF-AC-4
def test_time_and_material_refuses_what_a_fixed_price_has(tmp_path):
    root = project(tmp_path)
    passed(set_settings(root, "shop", settlement="time-and-material"))
    before = snapshot(root)
    refused(treat(root, "shop", "COST-001", "included", stage="1"), "time-and-material")
    for settings in ({"reserve": "10"}, {"step": "100"}, {"own_total": "5000"}, {"own_stages": {"1": "10"}}):
        message = refused(set_private(root, "shop", settings=settings), "time-and-material")
        assert "5000" not in message
    assert snapshot(root) == before
    passed(treat(root, "shop", "COST-001", "passed-on"))


def test_switching_to_time_and_material_needs_a_clean_offer(tmp_path):
    root = project(tmp_path)
    passed(treat(root, "shop", "COST-001", "included", stage="1"))
    passed(set_private(root, "shop", settings={"reserve": "10"}))
    before = snapshot(root)
    message = refused(set_settings(root, "shop", settlement="time-and-material"), "COST-001")
    assert "reserve" in message
    assert snapshot(root) == before


# --- terms --------------------------------------------------------------------------------------------

# OFF-AC-17
def test_terms(tmp_path):
    root = project(tmp_path)
    passed(set_terms(root, "shop", {"payment": "Within 14 days.\nBy transfer | only.",
                                    "liability": "Up to {{amount.liability}}.", "warranty": "left-out",
                                    "maintenance": "We answer within 4 hours."}, remember=False))
    texts = {t.topic: t.text for t in offer_of(root).terms}
    assert texts["payment"] == "Within 14 days. By transfer | only."
    assert texts["warranty"] == "left-out" and texts["dates"] == "no data"
    assert load_terms(root) == {}
    passed(set_terms(root, "shop", {"payment": "Within 7 days."}, remember=True))
    assert load_terms(root) == {"payment": "Within 7 days."}
    before = snapshot(root)
    refused(set_terms(root, "shop", {"price": "x"}, remember=False))
    refused(set_terms(root, "shop", {"payment": " "}, remember=False))
    message = refused(set_terms(root, "shop", {"liability": "Up to 50 000 PLN."}, remember=False), "amount")
    assert "50" not in message
    refused(set_terms(root, "shop", {"liability": "Up to {{price.once}}."}, remember=False))
    refused(set_terms(root, "shop", {}, remember=False))
    assert snapshot(root) == before


# --- private data and seal ----------------------------------------------------------------------------

# OFF-AC-15
def test_private_data_renews_the_seal(tmp_path):
    root = project(tmp_path)
    old = offer_of(root).art.meta["pricing_seal"]
    passed(set_private(root, "shop", party={"client": {"name": "Example Alfa", "address": "Street 1\nTown"}},
                       settings={"reserve": "15", "step": "100", "cost_set": "inside",
                                 "amounts": {"liability": "50 000"}}))
    private = private_of(root)
    assert private.client.name == "Example Alfa" and private.seller.name == ""
    assert private.settings.reserve == Decimal(15) and private.settings.step == Decimal(100)
    assert private.settings.amounts == {"liability": Decimal(50000)}
    meta = offer_of(root).art.meta
    assert meta["pricing_seal"] == seal(private) != old
    passed(set_private(root, "shop", party={"client": {"contact": "a contact"}}, settings={"reserve": ""}))
    private = private_of(root)
    assert private.client.name == "Example Alfa" and private.client.contact == "a contact"
    assert private.settings.reserve is None


# OFF-AC-3
def test_own_total_and_own_amounts_replace_each_other(tmp_path):
    root = project(tmp_path)
    passed(set_private(root, "shop", settings={"own_stages": {"1": "1000", "3": "200"}}))
    passed(set_private(root, "shop", settings={"own_total": "5000"}))
    settings = private_of(root).settings
    assert (settings.own_total, settings.own_stages) == (Decimal(5000), {})
    passed(set_private(root, "shop", settings={"own_stages": {"2": "300"}}))
    settings = private_of(root).settings
    assert (settings.own_total, settings.own_stages) == (None, {"2": Decimal(300)})
    refused(remove_stage(root, "shop", "2"))


@pytest.mark.parametrize("settings", [
    {"reserve": "101"}, {"reserve": "-1"}, {"step": "0"}, {"own_total": "12.500"}, {"own_stages": {"9": "10"}},
    {"amounts": {"Bad Name": "1"}}, {"cost_set": "nothing"}, {"cost_set": "other-currency"}, {"surprise": "1"},
    {"own_total": "10", "own_stages": {"1": "10"}},
])
def test_wrong_private_settings_change_nothing(tmp_path, settings):
    root = project(tmp_path)
    before = snapshot(root)
    message = refused(set_private(root, "shop", settings=settings))
    assert "12.500" not in message and "101" not in message
    assert snapshot(root) == before


def test_wrong_party_changes_nothing(tmp_path):
    root = project(tmp_path)
    before = snapshot(root)
    refused(set_private(root, "shop", party={"broker": {"name": "Example Beta"}}))
    message = refused(set_private(root, "shop", party={"client": {"mail": "Example Beta"}}))
    assert "Beta" not in message
    assert snapshot(root) == before


# OFF-AC-15
def test_private_file_comes_back_when_the_offer_cannot_be_written(tmp_path, monkeypatch):
    root = project(tmp_path)
    before = snapshot(root)

    def broken(*_args):
        raise OSError("disk full")

    monkeypatch.setattr("zavisha_core.offer_edit.write_text", broken)
    refused(set_private(root, "shop", settings={"reserve": "15"}))
    assert snapshot(root) == before


def test_missing_private_file_is_refused(tmp_path):
    root = project(tmp_path)
    private_path(root, "shop", 1).unlink()
    refused(set_private(root, "shop", settings={"reserve": "15"}), "private file")


# --- frozen -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("call", [
    lambda root: set_settings(root, "shop", settlement="fixed-price"),
    lambda root: set_stage(root, "shop", "1", "x", "once"),
    lambda root: remove_stage(root, "shop", "1"),
    lambda root: place(root, "shop", ["WI-001"], "2"),
    lambda root: leave_out(root, "shop", ["WI-001"], "no"),
    lambda root: treat(root, "shop", "COST-001", "internal"),
    lambda root: set_terms(root, "shop", {"payment": "x"}, remember=True),
    lambda root: set_private(root, "shop", settings={"reserve": "1"}),
    lambda root: refresh_source(root, "shop"),
], ids=["settings", "stage", "remove", "place", "leave", "treat", "terms", "private", "refresh"])
def test_frozen_offer_is_not_changed(tmp_path, call):
    root = project(tmp_path)
    freeze(root)
    before = snapshot(root)
    refused(call(root), "approved or sent")
    assert snapshot(root) == before


def test_unknown_offer(tmp_path):
    root = make_project(tmp_path)
    refused(set_stage(root, "none", "1", "x", "once"), "no offer")


def test_line_endings_are_kept(tmp_path):
    root = project(tmp_path)
    path = path_of(root)
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    passed(set_settings(root, "shop", settlement="fixed-price"))
    data = path.read_bytes()
    assert data.count(b"\n") == data.count(b"\r\n")


# --- refresh ------------------------------------------------------------------------------------------

def test_refresh_takes_the_newest_approved_round(tmp_path):
    root = project(tmp_path)
    passed(treat(root, "shop", "COST-001", "included", stage="1"))
    passed(leave_out(root, "shop", ["WI-004"], "Their own staff tests"))
    items = [ITEMS[0], ITEMS[2], ITEMS[3], "| WI-005 | Export | build | first | REQ-005 | S-001 |"]
    effort = [row for row in EFFORT if "WI-002" not in row] + ["| SPEC-developer | WI-005 | 1 / 2 / 3 | a |  | proposed |  |"]
    write_estimate(root, 2, items=items, effort=effort,
                   costs=["| COST-001 | Hosting of the test server | one-off | first | no data | no data | no data | - |",
                          "| COST-004 | Certificate | one-off | first | 1 | 2 | 3 | price |"])
    write_estimate(root, 3, approved=False)
    seal_before = offer_of(root).art.meta["pricing_seal"]
    results = refresh_source(root, "shop")
    passed(results)
    message = " ".join(r.message for r in results)
    for ref in ("WI-005", "COST-004", "COST-001", "WI-002", "r3"):
        assert ref in message, ref
    offer = offer_of(root)
    assert offer.art.meta["estimate"].endswith("estimate-r2.md")
    assert offer.art.meta["estimate_digest"] == parse_artifact(
        root / "knowledge" / "estimates" / "portal" / "estimate-r2.md").meta["digest"]
    assert [r[2] for r in scope(root)] == [("WI-001",), ("WI-003",)]
    assert set(treatments(root)) == {"COST-001", "COST-004", "ROLE-001", "ROLE-002", "WI-004"}
    assert treatments(root)["COST-001"] == ("", "", "")
    assert treatments(root)["WI-004"][0] == "left-out"
    assert offer.art.meta["pricing_seal"] == seal_before


def test_refresh_on_the_newest_round_changes_nothing(tmp_path):
    root = project(tmp_path)
    before = snapshot(root)
    passed(refresh_source(root, "shop"))
    assert snapshot(root) == before


def test_refresh_refuses_a_changed_round(tmp_path):
    root = project(tmp_path)
    path = write_estimate(root, 2)
    path.write_bytes(set_meta(path.read_text(encoding="utf-8"), "date", "2027-01-01").encode("utf-8"))
    before = snapshot(root)
    refused(refresh_source(root, "shop"), "digest")
    assert snapshot(root) == before
