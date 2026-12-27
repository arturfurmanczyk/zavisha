"""The checks of a request for proposal: one broken file per check. All names and numbers are made up."""
import subprocess
from datetime import date
from decimal import Decimal

import pytest

from test_rfp_new import (NON_FUNCTIONAL, make_project, new_request, set_approved, write_requirements)
from zavisha_core import rfp_checks, rfp_export
from zavisha_core.artifact import parse_artifact
from zavisha_core.gates import run_b1
from zavisha_core.results import CheckStatus
from zavisha_core.rfp_checks import check_request, undecided_names
from zavisha_core.rfp_offers import Offer, Offers, Value, Version, _dump, add_offer
from zavisha_core.rfp_spec import load_request

KINDS = ("build", "integration", "data-migration", "testing", "security", "deployment", "training",
         "business-time", "management", "maintenance")
BAD = (CheckStatus.FAILED, CheckStatus.ERROR)

PARTS = ["| PART-001 | Ordering | Screens of orders | one-off | first | REQ-001, REQ-002, NFR-001, NFR-002 |"]
SIDES = [f"| {kind} | PART-001 | |" for kind in KINDS]
TERMS = ["| TQ-001 | what warranty do you give? | 12 months |"]
CRITERIA = ["| CRIT-001 | price | 30 | yes |", "| CRIT-002 | dates | 30 | yes |", "| CRIT-003 | warranty | 40 | no |"]
TABLES = {"parts": PARTS, "our-side": SIDES, "terms": TERMS, "criteria": CRITERIA, "work-mapping": [],
          "confidential": []}


def rows(path, section, new):
    """`new` in place of the body rows of the table of one section."""
    lines = path.read_text(encoding="utf-8").split("\n")
    start = lines.index(f"<!-- section: {section} -->")
    head = next(i for i in range(start, len(lines)) if lines[i].startswith("|"))
    end = head + 2
    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    lines[head + 2:end] = new
    path.write_bytes("\n".join(lines).encode("utf-8"))


def replace(path, old, new):
    text = path.read_bytes().decode("utf-8")
    assert old in text, old
    path.write_bytes(text.replace(old, new, 1).encode("utf-8"))


def build(tmp_path, **kwargs):
    """A project with a filled request that passes every check."""
    root = make_project(tmp_path)
    path, _ = new_request(root, **kwargs)
    for section, table in TABLES.items():
        rows(path, section, table)
    replace(path, "Who asks and why, and what exists today, written for someone outside the company.",
            "the shop takes orders by phone and wants them online.")
    replace(path, "- In: <item>", "- In: taking orders")
    replace(path, "- Out: <item>", "- Out: payments")
    return root, path


def check(root, path):
    return check_request(parse_artifact(path), root, "en")


def problems(root, path):
    """The rfp.* rows that stop an approval, as {check_id: [message]}."""
    found: dict = {}
    for row in check(root, path):
        if row.check_id.startswith("rfp.") and row.status in BAD:
            found.setdefault(row.check_id, []).append(row.message)
    return found


def remarks(root, path):
    return [r for r in check(root, path) if r.status is CheckStatus.UNVERIFIED]


def test_a_filled_request_passes(tmp_path):
    root, path = build(tmp_path)
    assert problems(root, path) == {}
    assert not remarks(root, path)
    passed = {r.check_id for r in check(root, path) if r.status is CheckStatus.PASSED}
    assert {"rfp.source", "rfp.coverage", "rfp.parts", "rfp.criteria", "rfp.context", "rfp.mapping",
            "rfp.confidential"} <= passed


def test_source_fails_when_a_draft_differs(tmp_path):
    root, path = build(tmp_path)
    replace(path, "A buyer places an order", "A buyer places many orders")
    assert list(problems(root, path)) == ["rfp.source"]


def test_source_fails_without_approved_requirements(tmp_path):
    root, path = build(tmp_path)
    write_requirements(root, status="draft")
    message = problems(root, path)["rfp.source"][0]
    assert "/analyst:requirements-spec" in message


def test_an_approved_request_whose_requirements_changed_gets_a_remark(tmp_path):
    root, path = build(tmp_path)
    set_approved(path)
    write_requirements(root, non_functional=NON_FUNCTIONAL[:1])
    assert problems(root, path) == {}
    assert [r.check_id for r in remarks(root, path)] == ["rfp.source"]
    assert "NFR-002" in remarks(root, path)[0].message


@pytest.mark.parametrize("sides", [
    SIDES[1:],                                                        # a kind without an answer
    SIDES[1:] + ["| build | our side | |"],                           # left out without a reason
    SIDES[1:] + ["| build | PART-009 | |"],                           # a part that is not there
    SIDES[1:] + ["| build | nowhere | why |"],
    SIDES + ["| build | PART-001 | |"],                               # twice
    SIDES + ["| REQ-001 | our side | we do it |"],                    # covered by a part too
    SIDES + ["| REQ-009 | our side | we do it |"],                    # not a requirement of the request
])
def test_coverage_fails(tmp_path, sides):
    root, path = build(tmp_path)
    rows(path, "our-side", sides)
    assert list(problems(root, path)) == ["rfp.coverage"]


def test_coverage_needs_every_requirement(tmp_path):
    root, path = build(tmp_path)
    rows(path, "parts", ["| PART-001 | Ordering | Screens | one-off | first | REQ-001, NFR-001, NFR-002 |"])
    assert list(problems(root, path)) == ["rfp.coverage"]
    rows(path, "our-side", SIDES + ["| REQ-002 | not needed | the shop has it |"])
    assert problems(root, path) == {}
    rows(path, "our-side", SIDES + ["| REQ-002 | not needed | |"])
    assert list(problems(root, path)) == ["rfp.coverage"]


@pytest.mark.parametrize("parts", [
    [PARTS[0].replace("one-off", "monthly")],
    [PARTS[0].replace("| first |", "| soon |")],
    [PARTS[0].replace("NFR-002", "NFR-002, REQ-777")],
    [PARTS[0].replace("PART-001", "P1")],
    PARTS + PARTS,
])
def test_parts_fail(tmp_path, parts):
    root, path = build(tmp_path)
    rows(path, "parts", parts)
    assert "rfp.parts" in problems(root, path)


def test_parts_fail_when_there_is_none(tmp_path):
    root, path = build(tmp_path)
    rows(path, "parts", [])
    assert "rfp.parts" in problems(root, path)


def test_a_doubled_term_question_fails(tmp_path):
    root, path = build(tmp_path)
    rows(path, "terms", TERMS + TERMS)
    assert "rfp.parts" in problems(root, path)


def test_sixteen_parts_give_a_remark_not_a_failure(tmp_path):
    root, path = build(tmp_path)
    rows(path, "parts", PARTS + [f"| PART-{n:03d} | Extra {n} | more | one-off | later | |" for n in range(2, 17)])
    assert problems(root, path) == {}
    assert [r.check_id for r in remarks(root, path)] == ["rfp.parts"]


@pytest.mark.parametrize("weights, passes", [
    (("30", "30", "40"), True), (("30", "30", "30"), False), (("50", "", "50"), False), (("", "", ""), True),
])
def test_criteria_weights(tmp_path, weights, passes):
    root, path = build(tmp_path)
    rows(path, "criteria", [f"| CRIT-00{n} | name {n} | {w} | yes |" for n, w in enumerate(weights, 1)])
    assert ("rfp.criteria" not in problems(root, path)) is passes


@pytest.mark.parametrize("old, new", [
    ("| Currency | PLN |", "| Currency | |"),
    ("| Currency | PLN |", "| Currency | <currency> |"),
    ("| Answer by | 2027-02-01 |", "| Answer by | <date> |"),
    ("| Answer by | 2027-02-01 |", "| Answer by | |"),
    ("| Amounts | net |", "| Amounts | netto |"),
    ("| Valid for days | 60 |", "| Valid for days | |"),
    ("| Round | 1 |", "| Round | 2 |"),
])
def test_context_fails(tmp_path, old, new):
    root, path = build(tmp_path)
    replace(path, old, new)
    assert list(problems(root, path))[0] == "rfp.context"


ESTIMATE = """---
artifact: estimate
---

<!-- section: context -->

| Field | Value |
|-------|-------|
| Currency | PLN |

<!-- section: work-items -->

| ID | Work item | Kind | Release | Covers | Source |
|----|-----------|------|---------|--------|--------|
| WI-001 | Order form | build | first | REQ-001 | S-001 |
| WI-002 | Order list | build | first | REQ-002 | S-001 |

<!-- section: other-costs -->

| ID | Cost | Kind | Release | Low | Likely | High | Source |
|----|------|------|---------|-----|--------|------|--------|
| COST-001 | Licence | yearly | first | 1 | 2 | 3 | page |
"""


def with_estimate(tmp_path, mapping):
    root = make_project(tmp_path)
    estimate = root / "knowledge" / "estimates" / "portal" / "estimate-r1.md"
    estimate.parent.mkdir(parents=True)
    estimate.write_text(ESTIMATE, encoding="utf-8")
    path, _ = new_request(root, estimate="portal r1")
    for section, table in TABLES.items():
        rows(path, section, table)
    rows(path, "parts", PARTS + ["| PART-002 | Care | help | yearly | later | |"])
    rows(path, "work-mapping", mapping)
    return root, path


def test_mapping_of_known_work_items_and_costs_passes(tmp_path):
    root, path = with_estimate(tmp_path, ["| PART-001 | WI-001, WI-002 | COST-001 |", "| PART-002 | none | none |"])
    assert "rfp.mapping" not in problems(root, path)


@pytest.mark.parametrize("mapping", [
    ["| PART-001 | WI-009 | none |"],
    ["| PART-001 | none | COST-009 |"],
    ["| PART-001 | WI-001 | none |", "| PART-002 | WI-001 | none |"],
    ["| PART-001 | none | COST-001 |", "| PART-002 | none | COST-001 |"],
    ["| PART-009 | WI-001 | none |"],
])
def test_mapping_fails(tmp_path, mapping):
    root, path = with_estimate(tmp_path, mapping)
    assert "rfp.mapping" in problems(root, path)


def test_mapping_of_a_cost_to_an_estimate_without_costs_fails(tmp_path):
    root, path = with_estimate(tmp_path, ["| PART-001 | WI-001 | COST-001 |"])
    estimate = root / "knowledge" / "estimates" / "portal" / "estimate-r1.md"
    estimate.write_text(ESTIMATE.split("<!-- section: other-costs -->")[0], encoding="utf-8")
    assert "rfp.mapping" in problems(root, path)


def test_mapping_without_an_estimate_must_be_empty(tmp_path):
    root, path = build(tmp_path)
    rows(path, "work-mapping", ["| PART-001 | WI-001 | none |"])
    assert "rfp.mapping" in problems(root, path)
    rows(path, "work-mapping", ["| PART-001 | none | none |"])
    assert problems(root, path) == {}


def test_a_missing_estimate_round_fails_the_mapping(tmp_path):
    root, path = build(tmp_path)
    replace(path, "| Estimate | none |", "| Estimate | portal r3 |")
    assert "rfp.mapping" in problems(root, path)


def test_a_name_without_a_decision_fails(tmp_path):
    root, path = build(tmp_path)
    replace(path, "the shop takes orders", "the shop of Example Alfa takes orders")
    assert list(problems(root, path)) == ["rfp.confidential"]
    assert "Example Alfa" in [t.term for t in undecided_names(load_request(path), root)]
    rows(path, "confidential", ["| Example Alfa | name | keep | |", "| Example | name | keep | |",
                                "| Alfa | name | keep | |"])
    assert problems(root, path) == {}


@pytest.mark.parametrize("decision, replacement", [("", ""), ("keep-internal", ""), ("maybe", ""), ("replace", "")])
def test_a_name_needs_a_usable_decision(tmp_path, decision, replacement):
    root, path = build(tmp_path)
    rows(path, "confidential", [f"| Example Alfa | name | {decision} | {replacement} |"])
    assert list(problems(root, path)) == ["rfp.confidential"]


def test_names_in_what_never_goes_out_are_not_asked_for(tmp_path):
    root, path = build(tmp_path)
    rows(path, "our-side", SIDES[1:] + ["| build | our side | the team of Example Alfa does it |"])
    rows(path, "criteria", CRITERIA[:2] + ["| CRIT-003 | ask Example Beta | 40 | no |"])
    assert problems(root, path) == {}


def test_approved_round_keeps_a_name_added_later_as_a_remark(tmp_path):
    root, path = build(tmp_path)
    replace(path, "the shop takes orders", "the shop of Example Alfa takes orders")
    set_approved(path)
    assert problems(root, path) == {}
    assert {r.check_id for r in remarks(root, path)} == {"rfp.confidential"}


@pytest.mark.parametrize("currency, words", [
    ("PLN", "prices are given in PLN, never in EUR or USD"),
    ("EUR", "prices are given in EUR, not in PLN"),
    ("SAR", "prices are given in SAR"),
])
def test_a_currency_is_no_name(tmp_path, currency, words):
    root, path = build(tmp_path, currency=currency)
    replace(path, "the shop takes orders", f"the shop takes orders; {words}")
    assert problems(root, path) == {}


@pytest.mark.parametrize("currency, words, term", [
    ("PLN", "we pay in PLN EUR or CHF", "PLN EUR"),         # the export refuses two codes side by side
])
def test_a_currency_the_export_takes_for_a_name_needs_a_row(tmp_path, currency, words, term):
    root, path = build(tmp_path, currency=currency)
    replace(path, "the shop takes orders", f"the shop takes orders; {words}")
    assert any(f"'{term}'" in message for message in stopped_messages(root, path))
    rows(path, "confidential", [f"| {term} | name | keep | |"])
    assert problems(root, path) == {}


HIDDEN = ["| Brightshop | name | replace | the shop |"]


@pytest.mark.parametrize("section, old, new", [
    ("context", "Example portal", "portal of the Brightshop"),
    ("background", "the shop takes orders", "the Brightshop takes orders"),
    ("background", "the shop takes orders", "the shop at brightshop.example takes orders"),
    ("scope", "- Out: payments", "- Out: payments of Brightshop"),
    ("parts", "Screens of orders", "Screens of Brightshop orders"),
    ("requirements", "A buyer places an order", "A buyer places a Brightshop order"),
    ("terms", "12 months", "as for Brightshop"),
    ("criteria", "| dates |", "| dates of Brightshop |"),
])
def test_a_hidden_name_that_goes_out_fails_the_draft(tmp_path, section, old, new):
    root, path = build(tmp_path)
    rows(path, "confidential", HIDDEN)
    replace(path, old, new)
    failed = problems(root, path)["rfp.confidential"]
    assert any(f"'{section}'" in message and "brightshop" in message.lower() for message in failed), failed


def test_a_hidden_name_split_over_two_lines_is_found(tmp_path):
    root, path = build(tmp_path)
    rows(path, "confidential", ["| Bright Shop | name | replace | the shop |"])
    replace(path, "the shop takes orders", "the Bright\nShop takes orders")
    assert any("'background'" in m for m in problems(root, path)["rfp.confidential"])


def test_a_hidden_amount_that_goes_out_fails_the_draft(tmp_path):
    root, path = build(tmp_path)
    rows(path, "confidential", ["| 90 000 PLN | amount | replace | the budget |"])
    replace(path, "12 months", "12 months, within 90 000 PLN")
    assert any("'terms'" in m for m in problems(root, path)["rfp.confidential"])


def test_a_hidden_name_in_what_never_goes_out_passes(tmp_path):
    root, path = build(tmp_path)
    rows(path, "confidential", HIDDEN)
    rows(path, "our-side", SIDES[1:] + ["| build | our side | the Brightshop team does it |"])
    rows(path, "criteria", CRITERIA[:2] + ["| CRIT-003 | ask Brightshop | 40 | no |"])
    replace(path, "- Out: payments", "- Out: payments <!-- Brightshop -->")
    assert problems(root, path) == {}


def test_an_approved_round_with_a_hidden_name_gets_a_remark(tmp_path):
    root, path = build(tmp_path)
    rows(path, "confidential", HIDDEN)
    replace(path, "- Out: payments", "- Out: payments of Brightshop")
    set_approved(path)
    assert problems(root, path) == {}
    assert {r.check_id for r in remarks(root, path)} == {"rfp.confidential"}


def test_frozen_fails_when_an_approved_round_is_edited(tmp_path):
    root, path = build(tmp_path)
    set_approved(path)
    replace(path, "taking orders", "taking all orders")
    failed = problems(root, path)
    assert list(failed) == ["rfp.frozen"] and "/estimate:rfp" in failed["rfp.frozen"][0]


def test_a_broken_table_is_reported_not_raised(tmp_path):
    root, path = build(tmp_path)
    rows(path, "criteria", ["| CRIT-001 | price | 30% | yes |"])
    assert "rfp.format" in problems(root, path)


def test_round_two_needs_the_changes_section(tmp_path):
    root, path = build(tmp_path)
    second = path.parent / "rfp-r2.md"
    second.write_bytes(path.read_bytes().replace(b"| Round | 1 |", b"| Round | 2 |"))
    failed = [r for r in check(root, second) if r.status is CheckStatus.FAILED]
    assert [r.check_id for r in failed] == ["section.changes"]


def test_the_gate_runs_the_checks(tmp_path):
    root, path = build(tmp_path)
    rows(path, "parts", [])
    ids = {r.check_id for r in run_b1(root, [path], None) if r.status is CheckStatus.FAILED}
    assert "rfp.parts" in ids


# --- rfp.no-secrets (RFP-AC-5) --------------------------------------------------------------------------------

NO_SECRETS = "rfp.no-secrets"
RATES = """sets:
  main:
    date: 2026-12-01
    currency: PLN
    amounts: net
    rates:
      ROLE-001: "123"
"""


def with_rates(root):
    (root / ".zavisha" / "estimate").mkdir(parents=True, exist_ok=True)
    (root / ".zavisha" / "estimate" / "rates.yml").write_bytes(RATES.encode("utf-8"))


def with_price(root, *amounts):
    parts = {f"PART-00{n}": Value("price", amount=Decimal(a)) for n, a in enumerate(amounts, 1)}
    offer = Offer("OFF-A", "Example Omega", (Version(1, date(2027, 1, 9), 1, parts=parts),))
    folder = root / ".zavisha" / "estimate" / "rfp" / "orders"
    folder.mkdir(parents=True)
    (folder / "offers.yml").write_text(_dump(Offers((offer,))), encoding="utf-8")


def secrets_rows(root, path):
    return [r for r in check(root, path) if r.check_id == NO_SECRETS]


def scope(path, line):
    replace(path, "- Out: payments", f"- Out: payments\n- {line}")


def test_no_secrets_passes(tmp_path):
    root, path = build(tmp_path)
    with_rates(root)
    assert [r.status for r in secrets_rows(root, path)] == [CheckStatus.PASSED]


# RFP-AC-5
def test_a_rate_with_a_currency_fails(tmp_path):
    root, path = build(tmp_path)
    with_rates(root)
    scope(path, "the work costs 123 PLN")
    found = secrets_rows(root, path)
    assert [r.status for r in found] == [CheckStatus.FAILED]
    assert "123" not in found[0].message


# RFP-AC-5
def test_a_price_of_an_offer_with_a_currency_fails(tmp_path):
    root, path = build(tmp_path)
    with_price(root, "45600")
    scope(path, "we were told 45 600 PLN")
    found = secrets_rows(root, path)
    assert [r.status for r in found] == [CheckStatus.FAILED]
    assert "45" not in found[0].message.replace("RFP", "")


# RFP-AC-5
def test_a_number_alone_is_a_remark(tmp_path):
    root, path = build(tmp_path)
    with_rates(root)
    with_price(root, "45600")
    scope(path, "we count 123 boxes and 45600 labels")
    found = secrets_rows(root, path)
    assert {r.status for r in found} == {CheckStatus.UNVERIFIED}
    assert len(found) == 2 and not any("123" in r.message or "45600" in r.message for r in found)


def test_hidden_parts_of_the_file_are_searched_too(tmp_path):
    root, path = build(tmp_path)
    with_rates(root)
    rows(path, "work-mapping", ["| x | 123 PLN | |"])
    assert CheckStatus.FAILED in [r.status for r in secrets_rows(root, path)]


def test_a_broken_rates_file_is_a_remark(tmp_path):
    root, path = build(tmp_path)
    with_rates(root)
    (root / ".zavisha" / "estimate" / "rates.yml").write_bytes(b"sets: [")
    assert [r.status for r in secrets_rows(root, path)] == [CheckStatus.UNVERIFIED]


def test_offers_that_cannot_be_read_stop_as_at_the_export(tmp_path):
    root, path = build(tmp_path)
    with_rates(root)
    with_price(root, "1")
    (root / ".zavisha" / "estimate" / "rfp" / "orders" / "offers.yml").write_bytes(b"offers: [")
    assert {r.status for r in secrets_rows(root, path)} == {CheckStatus.UNVERIFIED, CheckStatus.FAILED}


def test_no_rates_file_beside_an_estimate_is_a_remark(tmp_path):
    root, path = build(tmp_path)
    folder = root / "knowledge" / "estimates" / "shop"
    folder.mkdir(parents=True)
    (folder / "estimate-r1.md").write_text("---\nartifact: estimate\n---\n", encoding="utf-8")
    assert any("no rates file" in r.message or "cannot be read" in r.message for r in secrets_rows(root, path))


# RFP-AC-5
def test_an_approved_round_only_remarks(tmp_path):
    root, path = build(tmp_path)
    scope(path, "we were told 45600 PLN")
    with_price(root, "45600")
    replace(path, "status: draft", "status: approved\ndigest: abc")
    assert {r.status for r in secrets_rows(root, path)} == {CheckStatus.UNVERIFIED}


# --- what the export would refuse stops the draft ------------------------------------------------------------


def with_firm(root, name="Example Alfa"):
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)   # offers are kept only where git ignores them
    (root / ".gitignore").write_bytes(b".zavisha/estimate/\n")
    assert add_offer(root, "portal", name).status is CheckStatus.PASSED


def stopped_messages(root, path):
    return [message for messages in problems(root, path).values() for message in messages]


@pytest.mark.parametrize("words, said", [
    ("see WI-003", "internal id"),
    ("ask ROLE-001", "internal id"),
    ("see knowledge/analysis/requirements.md", "path"),
    ("hello {{name}} here", "placeholder"),
    ("write to anna.nowak@example.com today", "personal data"),
])
def test_what_the_export_refuses_fails_the_draft(tmp_path, words, said):
    root, path = build(tmp_path)
    replace(path, "- Out: payments", f"- Out: payments\n- {words}")
    found = stopped_messages(root, path)
    assert any(said in message and "'scope'" in message for message in found), found


@pytest.mark.parametrize("section, old, new", [
    ("parts", "Screens of orders", "Screens of orders as WI-003"),
    ("terms", "12 months", "12 months, see ROLE-001"),
    ("criteria", "| dates |", "| dates as in WI-004 |"),
])
def test_the_refused_place_names_its_section(tmp_path, section, old, new):
    root, path = build(tmp_path)
    replace(path, old, new)
    assert any(f"'{section}'" in message for message in stopped_messages(root, path))


def test_a_firm_that_sent_an_offer_fails_the_draft_without_being_named(tmp_path):
    root, path = build(tmp_path)
    with_firm(root)
    rows(path, "confidential", [f"| {word} | name | keep | |" for word in ("Example Alfa", "Example", "Alfa")])
    replace(path, "- Out: payments", "- Out: payments as Example Alfa does")
    found = stopped_messages(root, path)
    assert any("firm" in message and "'scope'" in message for message in found), found
    assert not any("Alfa" in row.message for row in check(root, path))


def test_no_message_names_a_firm_that_waits_for_a_decision(tmp_path):
    root, path = build(tmp_path)
    with_firm(root)
    replace(path, "- Out: payments", "- Out: payments as Example Alfa does")
    assert stopped_messages(root, path)
    assert not any("Alfa" in row.message for row in check(root, path))


def test_offers_that_cannot_be_read_fail_the_draft(tmp_path):
    root, path = build(tmp_path)
    folder = root / ".zavisha" / "estimate" / "rfp" / "portal"
    folder.mkdir(parents=True)
    (folder / "offers.yml").write_bytes(b"offers: [")
    assert any("offers cannot be read" in message for message in stopped_messages(root, path))


def test_what_the_export_only_asks_about_does_not_stop(tmp_path):
    root, path = build(tmp_path)
    replace(path, "- Out: payments", "- Out: payments up to 7 000 PLN")
    assert problems(root, path) == {}


def test_an_approved_round_keeps_what_the_export_refuses_as_a_remark(tmp_path):
    root, path = build(tmp_path)
    with_firm(root)
    rows(path, "confidential", [f"| {word} | name | keep | |" for word in ("Example Alfa", "Example", "Alfa")])
    replace(path, "- Out: payments", "- Out: payments as Example Alfa does, WI-003")
    set_approved(path)
    assert problems(root, path) == {}
    assert remarks(root, path) and not any("Alfa" in row.message for row in check(root, path))


def test_the_ids_allowed_out_are_those_of_the_export():
    assert rfp_checks._OUTWARD == rfp_export._OUTWARD
