"""What must not go out in an offer (K1), looked for in real Word files. All names, rates and amounts are made up."""
from __future__ import annotations

import datetime as dt
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import docx
import pytest
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from test_offer_price import KEY, build, private
from zavisha_core import offer_private
from zavisha_core.estimate_market import MARKET_REL, Market, Observation, _dump
from zavisha_core.estimate_rates import RATES_REL, load_rates
from zavisha_core.offer_margin import margins
from zavisha_core.offer_price import offer_price
from zavisha_core.offer_private import Party, PrivateOffer, private_path
from zavisha_core.offer_secrets import offer_secrets
from zavisha_core.outgoing_check import Secrets, file_texts, search, verdict
from zavisha_core.results import CheckResult, CheckStatus

D = Decimal
PLACES = ("paragraph 1", "table 1, row 1, cell 1", "header", "text box 1")
SCENARIOS = (("main", "SPEC-developer", "without-ai"), ("Faster path", "SPEC-developer", "ai"))
SELLER = Party("Example Alfa Sp. z o.o.", "ul. Testowa 1, 00-001 Miasto", "123-456-78-19", "Office, alfa@example.test")
CLIENT = Party("Example Beta S.A.", "ul. Druga 2, 00-002 Miasto", "PL 2345678901", "beta@example.test")
OTHER = Party("Wzorcowa Gamma Sp. z o.o.", "ul. Trzecia 3, 00-003 Osada", "345-678-90-12",
              "Jan Testowy, tel. +48 600 700 804, gamma@example.test")


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _keep(root: Path, slug: str, number: int, value: PrivateOffer) -> None:
    _write(private_path(root, slug, number), offer_private._dump(value))


def _rates(root: Path, own: str = "83") -> None:
    _write(root / RATES_REL, "sets:\n" + "".join(
        f"  {name}:\n    date: 2027-01-01\n    currency: PLN\n    amounts: net\n    rates:\n"
        f"      SPEC-developer: {rate}\n" for name, rate in (("client", "131"), ("own", own), ("third", "59"))))


def _market(root: Path) -> None:
    def seen(number: int, typical: str, per: str) -> Observation:
        return Observation(f"MR-00{number}", "SPEC-developer", "client-price", None, D(typical), None, per, "PLN",
                           "net", "PL", "report", f"Publisher {number}", f"https://example.com/{number}", "unknown",
                           dt.date(2027, 1, 1), "table")
    _write(root / MARKET_REL, _dump(Market((seen(1, "177", "hour"), seen(2, "1496", "day"), seen(3, "199", "hour")),
                                           hours_per_day=D(8))))


def other_offer(root: Path, party: Party = OTHER, slug: str = "bakery", **prices: str) -> None:
    """Another offer of the project with its private file."""
    text = (root / "knowledge/offers/shop/offer-r1.md").read_text(encoding="utf-8")
    _write(root / f"knowledge/offers/{slug}/offer-r1.md", text)
    value = private(reserve="0")
    _keep(root, slug, 1, replace(value, seller=SELLER, client=party,
                                 prices={"price.stage.1": D("7411"), "price.once": D("7411")},
                                 settings=replace(value.settings, amounts={"cap": D("8623")})))


def secrets_of(root: Path, *, kept=(), lang="en", settings=None, own="83", others=True, frozen=None, **kwargs):
    """The secrets of an offer: 11 h at 131, reserve 15 %, step 100, an own set at 83, one cost of each treatment."""
    fixed = kwargs.get("settlement", "fixed-price") == "fixed-price"
    kwargs = {"effort": (("SPEC-developer", "WI-001", "7 / 11 / 17"), ("SPEC-developer+ai", "WI-001", "2 / 3 / 5"),
                         ("ROLE-001", "WI-001", "21 / 22 / 23")),
              "scenarios": SCENARIOS,
              "costs": (("COST-001", "one-off", 211, 223, 239), ("COST-002", "one-off", 307, 311, 313),
                        ("COST-003", "one-off", 401, 409, 419), ("COST-004", "one-off", 503, 509, 521)),
              "treatments": (("COST-001", "included", "1") if fixed else ("COST-001", "internal"),
                             ("COST-002", "internal"), ("COST-003", "passed-on"), ("COST-004", "client-pays"),
                             ("ROLE-001", "client")), **kwargs}
    offer, est = build(root, **kwargs)
    _write(root / ".zavisha/config.yml", "language: en\n")
    _rates(root, own)
    _market(root)
    if others:
        other_offer(root)
    value = replace(private(**{"cost_set": "own", **({"reserve": "15", "step": "100"} if fixed else {"reserve": None}),
                               **(settings or {})}), seller=SELLER, client=CLIENT)
    value = replace(value, settings=replace(value.settings, amounts={"extra-hour": D("171")}))
    sets = load_rates(root)
    price = offer_price(offer, est, value, sets["client"])
    if frozen:
        offer.art.meta["status"] = "approved"
        value = replace(value, prices=frozen)
    return offer_secrets(root, offer, est, value, price, margins(offer, est, value, price, sets["own"]), lang, kept)


_BOX = ('<w:r {ns}><w:pict><v:shape xmlns:v="urn:schemas-microsoft-com:vml"><v:textbox><w:txbxContent><w:p><w:r><w:t>'
        '{text}</w:t></w:r></w:p></w:txbxContent></v:textbox></v:shape></w:pict></w:r>')


def look(tmp_path: Path, secrets, text: str):
    """What is found in a Word file that holds the text in a paragraph, a table cell, a header and a text box."""
    assert isinstance(secrets, Secrets), secrets
    document = docx.Document()
    document.add_paragraph(text)
    document.add_table(1, 1).cell(0, 0).text = text
    document.sections[0].header.paragraphs[0].text = text
    document.add_paragraph()._p.append(parse_xml(_BOX.format(ns=nsdecls("w"), text=text)))
    path = tmp_path / "made.docx"
    document.save(str(path))
    return [f for f in search(file_texts(path), secrets) if f.kind != "picture"]  # the preview of the empty template


def _everywhere(found, kind: str, refused: bool) -> bool:
    return all(any(f.kind == kind and f.refused is refused and f.place.startswith(place) for f in found)
               for place in PLACES)


# --- amounts --------------------------------------------------------------------------------------------

AMOUNTS = {
    "client's rate at a fixed price": "131", "own rate": "83", "rate of a third set": "59",
    "market rate as given": "1496", "market rate per hour": "187", "lowest of the market": "177",
    "highest of the market": "199", "mean of the market": "187.67",
    "own cost, low": "1099", "own cost, likely": "1447", "own cost, high": "1963",
    "margin, low": "801", "margin, likely": "453", "margin, high": "63",
    "reserve": "216.15", "labour, low": "917", "labour, likely": "1441", "labour, high": "2227",
    "before rounding": "1880.15", "lowest case": "1128", "likely case": "1664", "highest case": "2466",
    "included cost": "223", "internal cost": "311", "highest value of a passed-on cost": "419",
    "cost the client buys": "509", "price of another offer": "7411", "named amount of another offer": "8623",
    "other scenario": "393",
}


# OFF-AC-11
def test_every_internal_amount_is_refused_everywhere(tmp_path):
    secrets = secrets_of(tmp_path)
    missed = [name for name, amount in AMOUNTS.items()
              if not _everywhere(look(tmp_path, secrets, f"It is {amount} PLN."), "amount", True)]
    assert missed == []


# OFF-AC-11
@pytest.mark.parametrize("name", ["own cost, likely", "margin, likely", "market rate as given",
                                  "price of another offer"])
def test_the_same_number_alone_is_asked(tmp_path, name):
    found = look(tmp_path, secrets_of(tmp_path), f"It is {AMOUNTS[name]} here")
    assert _everywhere(found, "amount-alone", False) and not any(f.refused for f in found)


# OFF-AC-11
@pytest.mark.parametrize("amount", ["1900", "171", "409"])  # stage and total, named amount, passed-on cost
def test_what_the_client_sees_passes(tmp_path, amount):
    assert look(tmp_path, secrets_of(tmp_path), f"It is {amount} PLN.") == []


# OFF-AC-11
def test_numbers_of_the_problem_frame_pass_as_the_client_said_them(tmp_path):
    _write(tmp_path / "knowledge/analysis/problems/p.md", "The budget is 1447 PLN. There are 2466 orders by 83 "
           "people.\n")
    secrets = secrets_of(tmp_path)
    assert look(tmp_path, secrets, "A budget of 1447 PLN for 2466 orders") == []
    # A small number without a currency is no amount the client named: an equal own rate stays a secret.
    assert _everywhere(look(tmp_path, secrets, "It is 83 PLN."), "amount", True)


# OFF-AC-11
def test_reserve_of_zero_lets_the_likely_sum_pass(tmp_path):
    secrets = secrets_of(tmp_path, settings={"reserve": "0", "step": "1"})
    assert look(tmp_path, secrets, "It is 1664 PLN.") == []
    assert _everywhere(look(tmp_path, secrets, "It is 2466 PLN."), "amount", True)


# OFF-AC-11
def test_the_computed_price_behind_own_amounts_is_refused(tmp_path):
    secrets = secrets_of(tmp_path, settings={"own_stages": {"1": "2100"}})
    assert look(tmp_path, secrets, "It is 2100 PLN.") == []
    for amount in ("1900", "1880.15"):
        assert _everywhere(look(tmp_path, secrets, f"It is {amount} PLN."), "amount", True)


# OFF-AC-11
def test_hours_worked_show_the_rate_the_range_and_nothing_else(tmp_path):
    secrets = secrets_of(tmp_path, settlement="time-and-material", own="131")  # the own rate is the same
    assert look(tmp_path, secrets, "131 PLN per hour, from 917 PLN to 2227 PLN, 7 h to 17 h") == []
    for likely in ("1441", "59"):
        assert _everywhere(look(tmp_path, secrets, f"It is {likely} PLN."), "amount", True)
    assert _everywhere(look(tmp_path, secrets, "11 h"), "hours", False)
    assert _everywhere(look(tmp_path, secrets_of(tmp_path, own="131"), "It is 131 PLN."), "amount", True)


# OFF-AC-11
def test_sums_of_hours_worked_pass_and_their_likely_sum_does_not(tmp_path):
    secrets = secrets_of(tmp_path, settlement="time-and-material", items=(("WI-001", "build"), ("WI-002", "build")),
                         effort=(("SPEC-developer", "WI-001", "7 / 11 / 17"), ("ROLE-002", "WI-002", "1 / 2 / 3")),
                         results=(("1", "WI-001, WI-002"),), scenarios=(),
                         treatments=(*(((f"COST-00{n}", "internal")) for n in range(1, 5)), ("ROLE-002", "client")))
    assert look(tmp_path, secrets, "from 917 PLN to 2227 PLN, your people 1 h to 3 h") == []


# OFF-AC-11
def test_hours_are_asked_unless_they_are_the_clients_people(tmp_path):
    secrets = secrets_of(tmp_path)
    assert look(tmp_path, secrets, "Your people: 21 h to 23 h") == []
    for hours in ("11 h", "17 h", "22 h"):
        found = look(tmp_path, secrets, hours)
        assert _everywhere(found, "hours", False) and not any(f.refused for f in found)


# OFF-AC-11
def test_hours_of_the_clients_people_per_year_pass(tmp_path):
    secrets = secrets_of(tmp_path, items=(("WI-001", "build"), ("WI-002", "maintenance")),
                         effort=(("SPEC-developer", "WI-001", "7 / 11 / 17"), ("ROLE-001", "WI-002", "31 / 35 / 39")),
                         stages=(("1", "once"), ("2", "yearly")), results=(("1", "WI-001"), ("2", "WI-002")),
                         scenarios=())
    assert look(tmp_path, secrets, "Your people: 31 h to 39 h a year") == []


# OFF-AC-11
def test_sums_without_the_work_left_out_are_known(tmp_path):
    treatments = (*((f"COST-00{n}", "internal") for n in range(1, 5)), ("WI-002", "left-out"))
    secrets = secrets_of(tmp_path, items=(("WI-001", "build"), ("WI-002", "build"), ("WI-003", "build")),
                         effort=(("SPEC-developer", "WI-001", "7 / 11 / 17"),
                                 ("SPEC-developer", "WI-002", "90 / 100 / 110"),
                                 ("SPEC-developer", "WI-003", "20 / 30 / 40")),
                         results=(("1", "WI-001, WI-003"),), scenarios=(), treatments=treatments)
    assert _everywhere(look(tmp_path, secrets, "41 h"), "hours", False)
    assert _everywhere(look(tmp_path, secrets, "It is 2419 PLN."), "amount", True)  # 41 h at the third set


# OFF-AC-11
def test_thirty_days_are_asked_and_not_refused(tmp_path):
    found = look(tmp_path, secrets_of(tmp_path, own="30"), "Paid within 30 days")
    assert _everywhere(found, "amount-alone", False) and not any(f.refused for f in found)


# OFF-AC-11
def test_a_frozen_offer_shows_the_prices_it_was_frozen_with(tmp_path):
    secrets = secrets_of(tmp_path, frozen={"price.stage.1": D("2300"), "price.once": D("2300")})
    assert look(tmp_path, secrets, "It is 2300 PLN.") == []


# --- names ----------------------------------------------------------------------------------------------

# OFF-AC-11
@pytest.mark.parametrize("text", [
    "Wzorcowa Gamma Sp. z o.o.", "as for WZORCOWA GAMMA", "345-678-90-12", "NIP 3456789012", "PL3456789012",
    "ul. Trzecia 3", "00-003 Osada", "Jan Testowy", "gamma@example.test", "600700804", "600-700-804", "600.700.804",
    "345.678.90.12"])
def test_the_other_client_is_refused_and_never_shown(tmp_path, text):
    found = look(tmp_path, secrets_of(tmp_path), text)
    assert _everywhere(found, "other-firm", True)
    assert not any(c.isdigit() for f in found for c in f.around)
    said = " ".join(r.message for r in verdict(found, "offer.docx", None)) + repr(found)
    assert not any(word in said for word in ("Gamma", "GAMMA", "Trzecia", "Osada", "Testowy", "gamma@"))


# OFF-AC-11
@pytest.mark.parametrize("text", ["600 700 804", "+48 600 700 804", "345 678 90 12"])
def test_a_number_of_the_other_client_with_spaces_is_refused(tmp_path, text):
    found = look(tmp_path, secrets_of(tmp_path), f"Call {text}")
    assert _everywhere(found, "other-firm", True) and not any(c.isdigit() for f in found for c in f.around)


# OFF-AC-11
def test_parts_of_the_other_clients_numbers_and_address_are_no_words(tmp_path):
    assert look(tmp_path, secrets_of(tmp_path), "Stage 3 takes 12 weeks, room 804") == []


# OFF-AC-11
def test_an_ordinary_word_of_a_contact_is_asked(tmp_path):
    secrets_of(tmp_path, others=False)
    other_offer(tmp_path, Party("Wzorcowa Gamma", contact="Project lead; e-mail: gamma@example.test"))
    secrets = secrets_of(tmp_path, others=False)
    assert _everywhere(look(tmp_path, secrets, "Ask the project lead"), "other-firm-part", False)
    assert look(tmp_path, secrets, "Send an e-mail") == []


# OFF-AC-11
def test_a_firm_with_a_one_word_name_is_refused_whole_and_asked_alone(tmp_path):
    secrets_of(tmp_path, others=False)
    other_offer(tmp_path, Party("Smartex Sp. z o.o."))
    secrets = secrets_of(tmp_path, others=False)
    assert _everywhere(look(tmp_path, secrets, "Smartex Sp. z o.o."), "other-firm", True)
    found = look(tmp_path, secrets, "as for Smartex")
    assert _everywhere(found, "other-firm-like", False) and "Smartex" not in repr(found)


# OFF-AC-11
def test_the_same_client_in_another_offer_passes(tmp_path):
    secrets = secrets_of(tmp_path, others=False)
    other_offer(tmp_path, CLIENT)
    secrets = secrets_of(tmp_path, others=False)
    for text in (CLIENT.name, CLIENT.tax_number, CLIENT.contact, CLIENT.address, SELLER.name, SELLER.address):
        assert look(tmp_path, secrets, text) == [], text


# OFF-AC-11
def test_a_name_inside_the_name_of_this_client_is_asked(tmp_path):
    secrets_of(tmp_path, others=False)
    other_offer(tmp_path, Party(name="Beta"))
    found = look(tmp_path, secrets_of(tmp_path, others=False), CLIENT.name)
    assert found and not any(f.refused for f in found)


# OFF-AC-11
def test_an_empty_or_unknown_field_hides_no_word(tmp_path):
    secrets_of(tmp_path, others=False)
    other_offer(tmp_path, Party("Wzorcowa Gamma", "no data", "-", ""))
    assert look(tmp_path, secrets_of(tmp_path, others=False), "There is no data - yet") == []


# --- words and percentages ------------------------------------------------------------------------------

# OFF-AC-11
@pytest.mark.parametrize("text, lang", [("Our margin", "en"), ("nasza marża", "pl"), ("the Faster path", "en"),
                                        ("Old footer text", "en")])
def test_words_are_asked(tmp_path, text, lang):
    found = look(tmp_path, secrets_of(tmp_path, lang=lang, kept=("Old footer\ntext",)), text)
    assert _everywhere(found, "word", False) and not any(f.refused for f in found)


# OFF-AC-11
def test_the_main_scenario_is_no_word_to_ask_about(tmp_path):
    assert look(tmp_path, secrets_of(tmp_path), "The main page") == []


# OFF-AC-11
@pytest.mark.parametrize("share", ["15 %", "42.2%", "42,2 %", "23.8 %", "24%", "3.3 %"])
def test_the_reserve_and_the_margin_are_asked_with_a_percent_sign(tmp_path, share):
    found = look(tmp_path, secrets_of(tmp_path), f"It is {share}")
    assert _everywhere(found, "percent", False) and not any(f.refused for f in found)


def test_a_reserve_of_zero_is_no_percentage_to_ask_about(tmp_path):
    assert look(tmp_path, secrets_of(tmp_path, settings={"reserve": "0"}), "VAT 0 %") == []


# OFF-AC-11
@pytest.mark.parametrize("text", ["COST-001", "SPEC-developer", "REQ-001"])
def test_no_internal_id_may_go_out(tmp_path, text):
    assert _everywhere(look(tmp_path, secrets_of(tmp_path), text), "id", True)


# --- a source that cannot be read, and other versions ---------------------------------------------------

# OFF-AC-14
@pytest.mark.parametrize("rel", [RATES_REL, MARKET_REL, ".zavisha/estimate/offers/bakery-r1.yml",
                                 "knowledge/offers/bakery/offer-r1.md"])
def test_a_source_that_cannot_be_read_stops(tmp_path, rel):
    secrets_of(tmp_path)
    good = (tmp_path / rel).read_bytes()
    offer, est = build(tmp_path)
    value = private()
    price = offer_price(offer, est, value, load_rates(tmp_path)["client"])
    assert isinstance(offer_secrets(tmp_path, offer, est, value, price, None, "en", ()), Secrets)
    (tmp_path / rel).write_bytes(good[:20] + b"\n: [7411")
    result = offer_secrets(tmp_path, offer, est, value, price, None, "en", ())
    assert isinstance(result, CheckResult) and result.status is CheckStatus.ERROR
    assert "7411" not in result.message


# OFF-AC-14
def test_a_missing_private_file_of_another_offer_stops(tmp_path):
    secrets_of(tmp_path)
    private_path(tmp_path, "bakery", 1).unlink()
    result = secrets_of(tmp_path, others=False)
    assert isinstance(result, CheckResult) and "bakery-r1.yml" in result.location


# OFF-AC-8
def test_margins_left_out_by_mistake_stop(tmp_path):
    secrets_of(tmp_path)
    offer, est = build(tmp_path)
    value = private(cost_set="own")
    price = offer_price(offer, est, value, load_rates(tmp_path)["client"])
    assert isinstance(offer_secrets(tmp_path, offer, est, value, price, None, "en", ()), CheckResult)


# OFF-AC-11
def test_an_older_version_of_this_offer_is_not_another_one(tmp_path):
    old = Party("Dawna Delta", tax_number="4567890123")
    text = secrets_of(tmp_path) and (tmp_path / "knowledge/offers/shop/offer-r1.md").read_text(encoding="utf-8")
    _write(tmp_path / "knowledge/offers/shop/offer-r2.md", text)
    _keep(tmp_path, "shop", 2, PrivateOffer(client=old, prices={"price.once": D("6151")}, key=KEY))
    secrets = secrets_of(tmp_path)
    assert look(tmp_path, secrets, "Dawna Delta") == []
    assert not any(f.refused for f in look(tmp_path, secrets, "It is 6151 PLN."))


# OFF-AC-14
def test_repr_holds_nothing(tmp_path):
    said = repr(secrets_of(tmp_path))
    assert not any(word in said for word in ("Gamma", "7411", "1447", "42.2", "margin"))
