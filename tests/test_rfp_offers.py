"""The store of offers: `.zavisha/estimate/rfp/<slug>/offers.yml`. All firms, names and numbers are made up."""
import datetime as dt
import subprocess
from dataclasses import replace
from decimal import Decimal

import pytest

from test_rfp_spec import fill, write
from zavisha_core import rfp_offers as store
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.rfp_offers import (Exclusion, Extra, Offers, Question, Score, Sent, Value, Version, add_offer,
                                     add_version, confirm_values, known_names, known_prices, load_offers,
                                     propose_item, proposed,
                                     merge_values, save_offers, set_score, set_value)

SLUG = "portal"
TODAY = dt.date(2027, 3, 1)
TEXT = ("The order part costs 10 000 PLN net. Care is included in the ordering part.\n"
        "It takes 40 hours. The second price is 1.500 PLN. We give 12 months of warranty.\n"
        "Testing from 3 000 PLN.\n")


def d(number) -> Decimal:
    return Decimal(str(number))


def price(amount, **kwargs) -> Value:
    return Value("price", amount=d(amount), **kwargs)


def version(number=1, round_number=1, **kwargs) -> Version:
    return Version(number, TODAY, round_number, **kwargs)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_bytes(b".zavisha/estimate/\n")
    write(tmp_path, fill().replace("status: draft", "status: approved"))
    return tmp_path


def offers_file(root):
    return root / ".zavisha" / "estimate" / "rfp" / SLUG / "offers.yml"


def ok(result: CheckResult) -> None:
    assert result.status is CheckStatus.PASSED, result.message


def refused(result: CheckResult) -> None:
    assert result.status is not CheckStatus.PASSED, result.message


def loaded(root) -> Offers:
    offers = load_offers(root, SLUG)
    assert isinstance(offers, Offers), offers
    return offers


def newest(root, offer="OFF-A") -> Version:
    return next(o for o in loaded(root).offers if o.id == offer).versions[-1]


def with_offer(root, **kwargs) -> None:
    ok(add_offer(root, SLUG, "Example Alfa"))
    ok(add_version(root, SLUG, "OFF-A", version(**kwargs), carry=False))


# --- the file -------------------------------------------------------------------------------------------------

def test_no_file_is_no_offers(tmp_path):
    offers = load_offers(tmp_path, SLUG)
    assert offers.offers == () and offers.scores == () and offers.questions == () and offers.sent == ()


# RFP-AC-9
def test_ids_go_in_order_and_messages_hold_no_name(project):
    first, second = add_offer(project, SLUG, "Example Alfa"), add_offer(project, SLUG, "Example Beta")
    ok(first), ok(second)
    assert "OFF-A" in first.message and "OFF-B" in second.message
    again = add_offer(project, SLUG, "example  ALFA")
    refused(again)
    assert "alfa" not in (first.message + again.message).lower()
    refused(add_offer(project, SLUG, "  "))
    assert [(o.id, o.name) for o in loaded(project).offers] == [("OFF-A", "Example Alfa"), ("OFF-B", "Example Beta")]


# RFP-AC-9
def test_file_git_does_not_ignore_is_not_written(project):
    (project / ".gitignore").write_bytes(b"")
    result = add_offer(project, SLUG, "Example Alfa")
    refused(result)
    assert not offers_file(project).exists()


@pytest.mark.parametrize("slug", ["", "..", "a/b", "Portal"])
def test_bad_slug_is_refused(project, slug):
    refused(add_offer(project, slug, "Example Alfa"))
    assert isinstance(load_offers(project, slug), CheckResult)


def test_everything_survives_saving(project):
    value = Value("unclear", words="a price\nof two lines: 5", origin="document", status="confirmed", by="ROLE-001",
                  day=TODAY, place="page 2", quote="a quote", carried_from=1, differs=True,
                  form=price("10.5", hours=d(3)))
    one = version(digests={"form": "ab" * 32}, price_kind="fixed",
                  parts={"PART-001": value, "PART-002": Value("included", included_in="PART-001")},
                  extras=(Extra("Hosting", "yearly", "first", price(12)),),
                  exclusions=(Exclusion("no tests", "PART-001"), Exclusion("we get access", "", "assumption", 1)),
                  answers={"REQ-001": Value("yes")}, terms={"TQ-001": Value("yes", words="12 months")},
                  unread=("picture on page 2",), valid_until=dt.date(2027, 5, 1), firm_totals={"all": d("22.5")})
    offers = Offers((store.Offer("OFF-A", "Example Alfa", (one,)),),
                    (Score("OFF-A", 1, "CRIT-001", d("2.5"), "ROLE-001", TODAY),),
                    (Question("OFF-A", 1, "PART-001", "Which holds?", True, False),),
                    (Sent("OFF-A", 1, TODAY),))
    ok(save_offers(project, SLUG, offers))
    assert loaded(project) == offers


@pytest.mark.parametrize("content", [
    "offers: [", "- a list", "offers: {a: b}", "offers:\n- id: OFF-A\n  name: Example Alfa\n  colour: red\n",
    "offers:\n- id: OFF-A\n  name: Example Alfa\n  versions:\n  - number: '1'\n    received: '2027-03-01'\n"
    "    round: '1'\n    parts:\n      PART-001:\n        state: price\n        amount: '77777x'\n",
    "offers:\n- id: OFF-A\n  name: Example Alfa\n  versions:\n  - number: '1'\n    received: '2027-03-01'\n"
    "    round: '1'\n    parts:\n      PART-001:\n        state: cheap\n",
])
def test_malformed_file_is_refused_and_left(project, content):
    path = offers_file(project)
    path.parent.mkdir(parents=True)
    path.write_bytes(content.encode("utf-8"))
    result = load_offers(project, SLUG)
    assert isinstance(result, CheckResult)
    assert "77777" not in result.message and "Alfa" not in result.message
    refused(add_offer(project, SLUG, "Example Beta"))
    refused(save_offers(project, SLUG, Offers()))
    assert path.read_bytes() == content.encode("utf-8")
    assert isinstance(known_prices(project), CheckResult)
    assert isinstance(known_names(project), CheckResult)


def test_repr_holds_no_price_name_or_words(project):
    with_offer(project, parts={"PART-001": price(987654, words="secretword", quote="secretword")},
               extras=(Extra("secretword", "one-off", "first", price(987654)),),
               exclusions=(Exclusion("secretword", ""),), firm_totals={"all": d(987654)})
    text = repr(loaded(project))
    assert "987654" not in text and "secretword" not in text and "Example Alfa" not in text


# --- versions -------------------------------------------------------------------------------------------------

def test_version_needs_an_approved_round(project):
    ok(add_offer(project, SLUG, "Example Alfa"))
    refused(add_version(project, SLUG, "OFF-A", version(round_number=2), carry=False))
    write(project, fill(), round_number=2)
    refused(add_version(project, SLUG, "OFF-A", version(round_number=2), carry=False))
    refused(add_version(project, SLUG, "OFF-B", version(), carry=False))
    assert loaded(project).offers[0].versions == ()


# RFP-AC-11
def test_new_version_leaves_the_old_and_carries_only_on_choice(project):
    with_offer(project, price_kind="fixed", parts={"PART-001": price(100), "PART-002": price(50)},
               extras=(Extra("Hosting", "yearly", "first", price(12)),),
               exclusions=(Exclusion("no tests", ""),), answers={"REQ-001": Value("yes")})
    ok(set_score(project, SLUG, "OFF-A", "CRIT-001", d(4), "ROLE-001", TODAY))
    before = newest(project)
    ok(add_version(project, SLUG, "OFF-A", version(parts={"PART-001": price(90), "PART-002": Value("missing")}),
                   carry=False))
    second = newest(project)
    assert second.number == 2 and second.parts["PART-002"].state == "missing" and second.extras == ()
    ok(add_version(project, SLUG, "OFF-A", version(parts={"PART-001": price(80)}), carry=True))
    offers = loaded(project)
    assert offers.offers[0].versions[0] == before
    third = offers.offers[0].versions[2]
    assert third.parts["PART-001"].amount == d(80) and third.parts["PART-001"].origin == "form"
    # PART-002 is missing in version 2, so there is nothing to carry from it
    assert "PART-002" not in third.parts or third.parts["PART-002"].state == "missing"
    assert [s.version for s in offers.scores] == [1]


# RFP-AC-11
def test_carried_values_are_marked_with_their_first_version(project):
    with_offer(project, price_kind="fixed", parts={"PART-001": price(100), "PART-002": price(50)},
               extras=(Extra("Hosting", "yearly", "first", price(12)),), exclusions=(Exclusion("no tests", ""),),
               terms={"TQ-001": Value("yes", words="12 months")}, unread=("picture on page 2",))
    ok(add_version(project, SLUG, "OFF-A", version(parts={"PART-002": Value("missing")}), carry=True))
    ok(add_version(project, SLUG, "OFF-A", version(parts={"PART-001": price(80)}), carry=True))
    third = newest(project)
    carried = third.parts["PART-002"]
    assert (carried.amount, carried.origin, carried.carried_from) == (d(50), "carried", 1)
    assert third.price_kind == "fixed" and third.unread == ("picture on page 2",)
    assert [(e.name, e.value.carried_from) for e in third.extras] == [("Hosting", 1)]
    assert [(e.text, e.carried_from) for e in third.exclusions] == [("no tests", 1)]
    assert third.terms["TQ-001"].carried_from == 1


def test_nothing_is_carried_across_rounds(project):
    with_offer(project, parts={"PART-001": price(100)})
    write(project, fill().replace("status: draft", "status: approved"), round_number=2)
    refused(add_version(project, SLUG, "OFF-A", version(round_number=2), carry=True))
    ok(add_version(project, SLUG, "OFF-A", version(round_number=2), carry=False))


# --- form and document ----------------------------------------------------------------------------------------

def test_merge_of_equal_and_missing_values():
    form = price(100)
    document = price("100.00", origin="document", status="proposed", place="page 1", quote="100")
    merged = merge_values(form, document)
    assert (merged.state, merged.amount, merged.origin, merged.status) == ("price", d(100), "form", "read")
    assert merge_values(form, None) == form and merge_values(None, document) == document
    assert merge_values(Value("missing"), document) == document
    assert merge_values(form, Value("missing", origin="document")) == form
    assert merge_values(None, None).state == "missing"


def test_merge_takes_hours_only_one_of_them_gave():
    merged = merge_values(price(100), price(100, hours=d(5), origin="document", status="proposed"))
    assert merged.hours == d(5) and merged.status == "proposed" and not merged.differs


@pytest.mark.parametrize("other", [price(110), price(100, hours=d(5)), Value("not-offered"),
                                   Value("included", included_in="PART-001")])
def test_merge_of_different_values_is_unclear_and_shows_both(other):
    form = price(100, hours=d(4), words="the form remark")
    merged = merge_values(form, replace(other, origin="document", status="proposed", words="the letter remark"))
    assert merged.state == "unclear" and merged.differs and merged.amount is None and merged.hours is None
    assert "the form remark" in merged.words and "the letter remark" in merged.words and "100" in merged.words
    assert merged.form == form


def test_merge_of_texts_only_when_words_matter():
    form, document = Value("yes", words="12 months"), Value("yes", words="24 months", origin="document")
    assert merge_values(form, document).state == "yes"
    assert merge_values(form, document, words_matter=True).differs
    same = replace(document, words="12  Months")
    assert not merge_values(form, same, words_matter=True).differs


# --- set_value ------------------------------------------------------------------------------------------------

def proposal(state="price", **kwargs) -> Value:
    kwargs.setdefault("place", "page 1")
    return Value(state, **kwargs)


# RFP-AC-10
def test_value_from_a_document_is_proposed(project):
    with_offer(project)
    value = proposal(amount=d(10000), quote="costs 10 000 PLN", status="confirmed", by="ROLE-001", day=TODAY)
    ok(set_value(project, SLUG, "OFF-A", "PART-001", value, TEXT))
    stored = newest(project).parts["PART-001"]
    assert (stored.amount, stored.origin, stored.status, stored.by, stored.day) == (
        d(10000), "document", "proposed", "", None)


# RFP-AC-10
@pytest.mark.parametrize("value", [
    proposal(amount=d(10000), quote="costs 10 000 EUR"),                    # not in the text
    proposal(amount=d(10000), quote=""),
    proposal(amount=d(9000), quote="costs 10 000 PLN"),                     # not in the quote
    proposal(amount=d(10000), hours=d(41), quote="costs 10 000 PLN"),
    proposal(amount=d(10000), quote="costs 10 000 PLN", place=""),
    proposal(amount=d(-1), quote="costs 10 000 PLN"),
    proposal("price", quote="costs 10 000 PLN"),                            # a price without a number
    proposal("yes", quote="costs 10 000 PLN"),                              # an answer on a part
    proposal("included", quote="included in the ordering part"),            # in which part?
])
def test_value_without_support_is_refused(project, value):
    with_offer(project)
    result = set_value(project, SLUG, "OFF-A", "PART-001", value, TEXT)
    refused(result)
    assert "10000" not in result.message and "10 000" not in result.message
    assert newest(project).parts == {}


def test_included_and_answers(project):
    with_offer(project)
    ok(set_value(project, SLUG, "OFF-A", "PART-002", proposal("included", included_in="PART-001",
                                                                quote="included in the ordering part"), TEXT))
    ok(set_value(project, SLUG, "OFF-A", "REQ-001", proposal("yes", quote="The order part"), TEXT))
    ok(set_value(project, SLUG, "OFF-A", "TQ-001", proposal("yes", words="12 months",
                                                             quote="12 months of warranty"), TEXT))
    stored = newest(project)
    assert stored.parts["PART-002"].included_in == "PART-001"
    assert stored.answers["REQ-001"].state == "yes" and stored.terms["TQ-001"].words == "12 months"
    refused(set_value(project, SLUG, "OFF-A", "PART-009", proposal("missing", place=""), TEXT))
    refused(set_value(project, SLUG, "OFF-A", "REQ-009", proposal("yes", quote="The order part"), TEXT))
    refused(set_value(project, SLUG, "OFF-A", "CRIT-001", proposal("yes", quote="The order part"), TEXT))
    refused(set_value(project, SLUG, "OFF-A", "REQ-001", proposal(amount=d(10000), quote="10 000"), TEXT))
    refused(set_value(project, SLUG, "OFF-A", "PART-002", proposal("included", included_in="PART-002",
                                                                  quote="included in the ordering part"), TEXT))


def test_a_price_that_reads_two_ways_is_unclear(project):
    with_offer(project)
    for amount in ("1.5", "1500"):
        ok(set_value(project, SLUG, "OFF-A", "PART-001",
                     proposal(amount=d(amount), quote="price is 1.500 PLN"), TEXT))
        stored = newest(project).parts["PART-001"]
        assert stored.state == "unclear" and stored.amount is None and "1.500" in stored.words


def test_a_price_beside_not_offered_is_unclear(project):
    with_offer(project)
    ok(set_value(project, SLUG, "OFF-A", "PART-001",
                 proposal("not-offered", amount=d(3000), quote="from 3 000 PLN"), TEXT))
    stored = newest(project).parts["PART-001"]
    assert stored.state == "unclear" and stored.amount is None and "3 000" in stored.words


def test_document_against_the_form(project):
    with_offer(project, parts={"PART-001": price(9000), "PART-002": Value("missing")})
    ok(set_value(project, SLUG, "OFF-A", "PART-001", proposal("missing", place=""), TEXT))
    assert newest(project).parts["PART-001"].amount == d(9000)
    ok(set_value(project, SLUG, "OFF-A", "PART-001", proposal(amount=d(10000), quote="costs 10 000 PLN"), TEXT))
    stored = newest(project).parts["PART-001"]
    assert stored.state == "unclear" and stored.differs
    ok(set_value(project, SLUG, "OFF-A", "PART-002", proposal(amount=d(40), quote="takes 40 hours"), TEXT))
    assert newest(project).parts["PART-002"].amount == d(40)


def test_a_wrong_reading_can_be_corrected_to_agree_with_the_form(project):
    with_offer(project, parts={"PART-001": price(10000)})
    ok(set_value(project, SLUG, "OFF-A", "PART-001", proposal(amount=d(40), quote="takes 40 hours"), TEXT))
    assert newest(project).parts["PART-001"].differs
    ok(set_value(project, SLUG, "OFF-A", "PART-001", proposal(amount=d(10000), quote="10 000 PLN"), TEXT))
    stored = newest(project).parts["PART-001"]
    assert (stored.state, stored.amount, stored.differs) == ("price", d(10000), False)


def test_set_value_needs_a_version(project):
    ok(add_offer(project, SLUG, "Example Alfa"))
    refused(set_value(project, SLUG, "OFF-A", "PART-001", proposal(amount=d(10000), quote="10 000"), TEXT))


# --- confirmations and points ---------------------------------------------------------------------------------

def test_confirm_all_or_none(project):
    with_offer(project, parts={"PART-001": price(1, origin="document", status="proposed")},
               answers={"REQ-001": Value("yes", origin="document", status="proposed")})
    refused(confirm_values(project, SLUG, "OFF-A", ["PART-001", "PART-002"], "ROLE-001", TODAY))
    refused(confirm_values(project, SLUG, "OFF-A", ["PART-001"], "Jan", TODAY))
    refused(confirm_values(project, SLUG, "OFF-A", [], "ROLE-001", TODAY))
    assert newest(project).parts["PART-001"].status == "proposed"
    ok(confirm_values(project, SLUG, "OFF-A", ["PART-001", "REQ-001"], "ROLE-001", TODAY))
    stored = newest(project)
    for value in (stored.parts["PART-001"], stored.answers["REQ-001"]):
        assert (value.status, value.by, value.day) == ("confirmed", "ROLE-001", TODAY)


# RFP-AC-14
def test_points(project):
    with_offer(project)
    ok(set_score(project, SLUG, "OFF-A", "CRIT-001", d(3), "ROLE-001", TODAY))
    ok(set_score(project, SLUG, "OFF-A", "CRIT-001", d("4.5"), "STK-002", TODAY))
    assert [(s.points, s.by, s.version) for s in loaded(project).scores] == [(d("4.5"), "STK-002", 1)]
    for points, by, criterion in ((d("5.5"), "ROLE-001", "CRIT-001"), (d("-0.5"), "ROLE-001", "CRIT-001"),
                                  (d("2.3"), "ROLE-001", "CRIT-001"), (d(3), "Jan", "CRIT-001"),
                                  (d(3), "ROLE-001", "CRIT-009")):
        refused(set_score(project, SLUG, "OFF-A", criterion, points, by, TODAY))


# --- what must not leave --------------------------------------------------------------------------------------

def test_known_prices_and_names(project):
    assert known_prices(project) == {} and known_names(project) == {}
    with_offer(project, parts={"PART-001": price(100), "PART-002": Value("unclear", words="from 3 000 PLN")},
               extras=(Extra("Hosting", "yearly", "first", price(12)),), firm_totals={"all": d(777)},
               terms={"TQ-002": Value("yes", words="150 PLN per hour")})
    ok(add_version(project, SLUG, "OFF-A", version(parts={"PART-001": price(90)}), carry=False))
    ok(add_offer(project, SLUG, "Example Beta"))
    prices = known_prices(project)
    assert prices[(SLUG, "OFF-A")] >= {d(100), d(3000), d(12), d(777), d(150), d(90)}
    assert prices[(SLUG, "OFF-B")] == frozenset()
    assert known_names(project) == {(SLUG, "OFF-A"): "Example Alfa", (SLUG, "OFF-B"): "Example Beta"}


# --- what a document holds beside parts and answers -----------------------------------------------------------

DOC = ("The price is an estimate. The price is fixed. The offer is valid until 1 May 2027.\n"
       "Hosting costs 1 200 PLN a year from the first release. Travel is billed at 500 PLN a day.\n"
       "The price excludes testing. We assume that you give us access.\n")


def reading(words="", quote="", state="yes", **kwargs) -> Value:
    kwargs.setdefault("place", "page 1")
    return Value(state, words=words, quote=quote, **kwargs)


def hosting(amount=1200, kind="yearly", release="first", name="Hosting", **kwargs) -> Extra:
    kwargs.setdefault("place", "page 1")
    kwargs.setdefault("quote", "Hosting costs 1 200 PLN a year")
    return Extra(name, kind, release, Value("price", amount=d(amount), **kwargs))


def excluded(text="testing is not in the price", part="PART-001", kind="exclusion",
             quote="The price excludes testing") -> Exclusion:
    return Exclusion(text, part, kind, source=reading(quote=quote))


def kind_of_price(words="fixed", quote="The price is fixed") -> Value:
    return reading(words, quote)


def test_price_kind_and_validity_from_a_document_stay_proposed(project):
    with_offer(project)
    ok(set_value(project, SLUG, "OFF-A", "price-kind", kind_of_price(), DOC))
    ok(set_value(project, SLUG, "OFF-A", "valid-until",
                 reading("2027-05-01", "valid until 1 May 2027"), DOC))
    stored = newest(project)
    assert stored.price_kind == "fixed" and stored.valid_until == dt.date(2027, 5, 1)
    assert stored.price_kind_read.status == stored.valid_until_read.status == "proposed"
    assert proposed(stored) == ["price-kind", "valid-until"]
    ok(confirm_values(project, SLUG, "OFF-A", ["price-kind", "valid-until"], "ROLE-001", TODAY))
    stored = newest(project)
    assert proposed(stored) == [] and stored.price_kind_read.by == "ROLE-001"
    assert stored.valid_until_read.day == TODAY


@pytest.mark.parametrize("target,value", [
    ("price-kind", reading("fixed", "The price is firm")),                    # not in the text
    ("price-kind", reading("cheap", "The price is fixed")),
    ("price-kind", reading("fixed", "The price is fixed", place="")),
    ("price-kind", reading("fixed", "The price is fixed", amount=d(1))),
    ("valid-until", reading("2027-05-02", "valid until 1 May 2027")),         # the day is not in the quote
    ("valid-until", reading("2027-06-01", "valid until 1 May 2027")),         # another month
    ("valid-until", reading("2028-05-01", "valid until 1 May 2027")),
    ("valid-until", reading("soon", "valid until 1 May 2027")),
])
def test_price_kind_or_validity_without_support_is_refused(project, target, value):
    with_offer(project)
    refused(set_value(project, SLUG, "OFF-A", target, value, DOC))
    assert newest(project) == version()


def test_price_kind_against_the_form(project):
    with_offer(project, price_kind="fixed", valid_until=dt.date(2027, 5, 1))
    ok(set_value(project, SLUG, "OFF-A", "price-kind", kind_of_price(), DOC))
    assert newest(project).price_kind == "fixed" and proposed(newest(project)) == []
    ok(set_value(project, SLUG, "OFF-A", "price-kind",
                 kind_of_price("estimate", "The price is an estimate"), DOC))
    stored = newest(project)
    assert stored.price_kind == "missing" and stored.price_kind_read.differs
    assert "fixed" in stored.price_kind_read.words and "estimate" in stored.price_kind_read.words
    ok(set_value(project, SLUG, "OFF-A", "price-kind", kind_of_price(), DOC))      # the reading is corrected
    assert newest(project).price_kind == "fixed" and not newest(project).price_kind_read.differs
    ok(set_value(project, SLUG, "OFF-A", "valid-until",
                 reading(state="unclear", quote="The offer is valid until"), DOC))
    stored = newest(project)
    assert stored.valid_until is None and stored.valid_until_read.differs
    assert "2027-05-01" in stored.valid_until_read.words


def test_extra_cost_from_a_document(project):
    with_offer(project)
    ok(propose_item(project, SLUG, "OFF-A", hosting(), DOC))
    stored = newest(project).extras[0]
    assert (stored.name, stored.kind, stored.release, stored.value.amount) == ("Hosting", "yearly", "first", d(1200))
    assert (stored.value.origin, stored.value.status) == ("document", "proposed")
    assert proposed(newest(project)) == ["EXTRA-1"]
    ok(propose_item(project, SLUG, "OFF-A", hosting(500, kind="", quote="billed at 500 PLN a day"), DOC))
    assert [(e.kind, e.value.amount) for e in newest(project).extras] == [("", d(500))]   # the same cost, read again
    ok(confirm_values(project, SLUG, "OFF-A", ["EXTRA-1"], "ROLE-001", TODAY))
    assert proposed(newest(project)) == []
    refused(confirm_values(project, SLUG, "OFF-A", ["EXTRA-2"], "ROLE-001", TODAY))
    refused(confirm_values(project, SLUG, "OFF-A", ["EXTRA-0"], "ROLE-001", TODAY))


@pytest.mark.parametrize("item", [
    hosting(quote="Hosting costs 1 200 EUR a year"),
    hosting(1300),
    hosting(quote=""),
    hosting(place=""),
    hosting(name=" "),
    hosting(kind="monthly"),
    hosting(release="soon"),
    excluded(quote="not in the text"),
    excluded(text=""),
    excluded(part="PART-009"),
    excluded(kind="remark"),
    excluded(text="testing above 999 PLN is not in the price"),
    Exclusion("testing is not in the price"),                       # no place and no quote
])
def test_item_without_support_is_refused(project, item):
    with_offer(project)
    result = propose_item(project, SLUG, "OFF-A", item, DOC)
    refused(result)
    assert "1200" not in result.message and "Hosting" not in result.message and "testing" not in result.message
    assert newest(project) == version()


def test_extra_cost_against_the_form(project):
    with_offer(project, extras=(Extra("Hosting", "yearly", "first", price(1200)),))
    ok(propose_item(project, SLUG, "OFF-A", hosting(name="hosting"), DOC))
    assert proposed(newest(project)) == [] and len(newest(project).extras) == 1
    ok(propose_item(project, SLUG, "OFF-A", hosting(500, quote="billed at 500 PLN a day"), DOC))
    stored = newest(project).extras
    assert len(stored) == 1 and stored[0].value.differs and stored[0].value.state == "unclear"
    assert stored[0].value.form.amount == d(1200)
    ok(propose_item(project, SLUG, "OFF-A", hosting(), DOC))
    assert newest(project).extras[0].value.amount == d(1200)


def test_extra_kind_that_differs_from_the_form_is_unclear(project):
    with_offer(project, extras=(Extra("Hosting", "one-off", "first", price(1200)),))
    ok(propose_item(project, SLUG, "OFF-A", hosting(), DOC))
    stored = newest(project).extras[0]
    assert stored.kind == "one-off" and stored.value.differs and "yearly" in stored.value.words


def test_extra_kind_the_form_left_empty_is_proposed(project):
    with_offer(project, extras=(Extra("Hosting", "", "first", price(1200)),))
    ok(propose_item(project, SLUG, "OFF-A", hosting(), DOC))
    stored = newest(project).extras[0]
    assert stored.kind == "yearly" and stored.value.amount == d(1200) and stored.value.status == "proposed"
    ok(propose_item(project, SLUG, "OFF-A", hosting(kind="one-off"), DOC))         # the reading is corrected
    assert newest(project).extras[0].kind == "one-off" and not newest(project).extras[0].value.differs


def test_assumptions_and_exclusions_from_a_document(project):
    with_offer(project, exclusions=(Exclusion("Training", ""),))
    ok(propose_item(project, SLUG, "OFF-A", excluded(), DOC))
    ok(propose_item(project, SLUG, "OFF-A",
                    excluded("you give access", "", "assumption", "We assume that you give us access"), DOC))
    ok(propose_item(project, SLUG, "OFF-A", excluded("training", "", quote="The price excludes testing"), DOC))
    stored = newest(project)
    assert [(e.text, e.kind) for e in stored.exclusions] == [
        ("Training", "exclusion"), ("testing is not in the price", "exclusion"), ("you give access", "assumption")]
    assert stored.exclusions[0].source is None and proposed(stored) == ["EXCL-2", "EXCL-3"]
    ok(propose_item(project, SLUG, "OFF-A", excluded("no tests at all"), DOC, replaces="EXCL-2"))
    assert newest(project).exclusions[1].text == "no tests at all" and len(newest(project).exclusions) == 3
    refused(propose_item(project, SLUG, "OFF-A", excluded(), DOC, replaces="EXCL-1"))     # from the form
    refused(propose_item(project, SLUG, "OFF-A", excluded(), DOC, replaces="EXTRA-1"))
    refused(confirm_values(project, SLUG, "OFF-A", ["EXCL-1"], "ROLE-001", TODAY))
    ok(confirm_values(project, SLUG, "OFF-A", ["EXCL-2", "EXCL-3"], "ROLE-001", TODAY))
    assert proposed(newest(project)) == []
    refused(propose_item(project, SLUG, "OFF-A", excluded(), DOC, replaces="EXCL-2"))     # a person confirmed it


def test_carried_readings_are_replaced_by_the_new_document(project):
    with_offer(project)
    ok(set_value(project, SLUG, "OFF-A", "price-kind", kind_of_price(), DOC))
    ok(set_value(project, SLUG, "OFF-A", "valid-until", reading("2027-05-01", "valid until 1 May 2027"), DOC))
    ok(propose_item(project, SLUG, "OFF-A", excluded(), DOC))
    ok(add_version(project, SLUG, "OFF-A", version(), carry=True))
    stored = newest(project)
    assert stored.price_kind == "fixed" and stored.price_kind_read.origin == "carried"
    assert stored.price_kind_read.carried_from == 1 and stored.valid_until_read.carried_from == 1
    assert stored.exclusions[0].source.carried_from == 1
    assert proposed(stored) == ["price-kind", "valid-until", "EXCL-1"]      # still nobody confirmed them
    ok(set_value(project, SLUG, "OFF-A", "price-kind",
                 kind_of_price("estimate", "The price is an estimate"), DOC))
    assert newest(project).price_kind == "estimate" and not newest(project).price_kind_read.differs


def test_new_readings_are_known_prices(project):
    with_offer(project)
    ok(propose_item(project, SLUG, "OFF-A", hosting(), DOC))
    ok(propose_item(project, SLUG, "OFF-A",
                    excluded("travel is extra", "", quote="Travel is billed at 500 PLN a day"), DOC))
    ok(set_value(project, SLUG, "OFF-A", "valid-until", reading("2027-05-01", "valid until 1 May 2027"), DOC))
    # the two amounts, and hosting for the four running years; the day `1 May 2027` is no price
    assert known_prices(project, exact=True)[(SLUG, "OFF-A")] == {d(1200), d(500), d(4800)}


def test_offers_stored_before_still_load(project):
    path = offers_file(project)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"offers:\n- id: OFF-A\n  name: Example Alfa\n  versions:\n  - number: '1'\n"
                     b"    received: '2027-03-01'\n    round: '1'\n    price_kind: fixed\n    extras:\n"
                     b"    - name: Hosting\n    exclusions:\n    - text: no tests\nscores: []\nquestions: []\n"
                     b"sent: []\n")
    stored = newest(project)
    assert stored.price_kind_read is None and stored.exclusions[0].source is None
    assert proposed(stored) == []


TWICE = "Hosting costs 5 000 PLN once and Hosting costs 1 200 PLN a year."


# RFP-AC-12
def test_a_one_off_and_a_yearly_cost_of_one_name_are_two_costs(project):
    with_offer(project)
    ok(propose_item(project, SLUG, "OFF-A", hosting(5000, "one-off", quote="Hosting costs 5 000 PLN once"), TWICE))
    ok(propose_item(project, SLUG, "OFF-A", hosting(), TWICE))
    assert [(e.kind, e.value.amount) for e in newest(project).extras] == [("one-off", d(5000)), ("yearly", d(1200))]
    refused(propose_item(project, SLUG, "OFF-A", hosting(kind=""), TWICE))     # which of the two is not said
    ok(propose_item(project, SLUG, "OFF-A", hosting(), TWICE))
    assert len(newest(project).extras) == 2


# RFP-AC-11
def test_a_new_version_restates_the_cost_of_the_same_kind(project):
    with_offer(project, extras=(Extra("Hosting", "one-off", "first", price(5000)),
                                Extra("Hosting", "yearly", "first", price(1200))))
    ok(add_version(project, SLUG, "OFF-A", version(extras=(Extra("Hosting", "yearly", "first", price(1300)),)),
                   carry=True))
    assert sorted((e.kind, e.value.amount) for e in newest(project).extras) == [
        ("one-off", d(5000)), ("yearly", d(1300))]


@pytest.mark.parametrize("quote,amount,state", [
    ("1,5 mln PLN", 1500000, "price"), ("12 tys. zł", 12000, "price"), ("12k PLN", 12000, "price"),
    ("10 000–12 000 PLN", 10000, "unclear"), ("10 000–12 000 PLN", 12000, "unclear"),
    ("od 10 000 PLN", 10000, "unclear"), ("from PLN 10 000", 10000, "unclear"), ("10 to 12 000 PLN", 12000, "unclear"),
    ("Etap 2 500 PLN", 2500, "unclear"), ("Etap 2 500 PLN", 500, "unclear"),
    ("cena 2 500 PLN", 2500, "price"), ("1-2 weeks, 5 000 PLN", 5000, "price"),
    ("1,5 mln PLN", "1.5", None), ("12 tys. zł", 12, None), ("12k PLN", 12, None),
])
def test_what_a_quoted_number_says(project, quote, amount, state):
    with_offer(project)
    result = set_value(project, SLUG, "OFF-A", "PART-001",
                       Value("price", amount=d(amount), place="page 1", quote=quote), quote)
    if state is None:
        refused(result)
    else:
        ok(result)
        assert newest(project).parts["PART-001"].state == state


# RFP-AC-5
def test_a_price_written_with_a_word_for_thousand_is_known(project):
    with_offer(project, terms={"TQ-001": Value("yes", words="support from 12 tys. PLN")})
    assert {d(12), d(12000)} <= known_prices(project, exact=True)[(SLUG, "OFF-A")]


# --- a price computed from numbers of the quote ----------------------------------------------------------------

PRICES = ("Sign-in and orders | 21 000 PLN\nInvoices | 3 200 PLN\nMessages | 2 500 PLN\nOffice panel | 8 400 PLN\n"
          "Care | 900 PLN a month\nWarehouse | from 9 000 to 16 000 PLN\nTests | 1.500 PLN\n")
THREE = "Sign-in and orders | 21 000 PLN [...] Messages | 2 500 PLN [...] Office panel | 8 400 PLN"


# RFP-AC-10
def test_a_sum_of_quoted_prices_is_computed_and_stays_proposed(project):
    with_offer(project)
    ok(set_value(project, SLUG, "OFF-A", "PART-001", proposal(calc="21000 + 2500 + 8400", quote=THREE), PRICES))
    stored = newest(project).parts["PART-001"]
    assert (stored.state, stored.amount, stored.calc, stored.status) == (
        "price", d(31900), "21000 + 2500 + 8400", "proposed")


# RFP-AC-10
@pytest.mark.parametrize("value", [
    proposal(calc="21000 + 2500 + 8500", quote=THREE),                                        # not in the quote
    proposal(calc="21000 + 21000", quote=THREE),                                              # one number twice
    proposal(calc="21000 + 2500", quote="Sign-in and orders | 21 000 PLN [...] Mail | 2 500"),  # not in the text
    proposal(calc="21000 + 2500", quote="Sign-in and orders | 21 000 PLN [...] "),
    proposal(calc="21000 - 2500", quote=THREE), proposal(calc="21000", quote=THREE),
    proposal(calc="21000 * 12", quote=THREE),                                                 # no monthly price
    proposal(calc="900 * 12", quote="900 PLN a month"),                                       # a one-off part
    proposal(calc="21000 + 2500", quote=THREE, amount=d(23500)),
    replace(proposal(calc="21000 + 2500", quote=THREE), state="unclear"),
])
def test_a_wrong_computation_is_refused(project, value):
    with_offer(project)
    before = offers_file(project).read_bytes()
    refused(set_value(project, SLUG, "OFF-A", "PART-001", value, PRICES))
    assert offers_file(project).read_bytes() == before


# RFP-AC-10
@pytest.mark.parametrize("calc,quote", [
    ("3200 + 9000", "Invoices | 3 200 PLN [...] from 9 000 to 16 000 PLN"),
    ("3200 + 1500", "Invoices | 3 200 PLN [...] Tests | 1.500 PLN")])
def test_a_sum_with_a_range_or_a_doubtful_number_is_unclear(project, calc, quote):
    with_offer(project)
    ok(set_value(project, SLUG, "OFF-A", "PART-001", proposal(calc=calc, quote=quote), PRICES))
    stored = newest(project).parts["PART-001"]
    assert (stored.state, stored.amount, stored.calc) == ("unclear", None, "")


# RFP-AC-10
@pytest.mark.parametrize("words", ["900 PLN a month", "900 PLN miesięcznie", "900 zł/mies.", "900 zł za miesiąc"])
def test_a_monthly_price_of_a_yearly_part_is_times_twelve(project, monkeypatch, words):
    with_offer(project)
    real = store._request_of

    def yearly(*args):
        found = real(*args)
        return replace(found, parts=tuple(replace(p, payment="yearly") for p in found.parts))

    monkeypatch.setattr(store, "_request_of", yearly)
    ok(set_value(project, SLUG, "OFF-A", "PART-001", proposal(calc="900 * 12", quote=words), f"Care: {words}."))
    assert newest(project).parts["PART-001"].amount == d(10800)
