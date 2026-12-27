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
