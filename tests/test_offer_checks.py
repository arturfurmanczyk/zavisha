"""The checks of an offer (C2). All names, rates and amounts are made up."""
import datetime as dt
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from test_offer_new import (EFFORT, ITEMS, create, make_project, no_outer_repository, passed,  # noqa: F401
                            write_estimate)
from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_digest import content_digest, set_meta
from zavisha_core.gates import _analysis_checks
from zavisha_core.offer_checks import check_offer
from zavisha_core.offer_computed import refresh
from zavisha_core.offer_edit import set_private, set_settings, set_terms, treat
from zavisha_core.offer_private import private_path
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
IDS = ("offer.source", "offer.scope", "offer.treatments", "offer.settings", "offer.terms", "offer.pricing",
       "offer.private", "offer.outgoing", "estimate.no-rates", "offer.frozen")
TODAY = date.today()
RATES = """sets:
  client:
    date: '2027-01-01'
    currency: PLN
    amounts: net
    rates:
      SPEC-developer: '131'
      ROLE-002: '131'
  own:
    date: '2027-01-01'
    currency: PLN
    amounts: net
    rates:
      SPEC-developer: '83'
      ROLE-002: '83'
"""
DOMAIN = """---
artifact: domain
---
# Domain

<!-- section: roles -->

| ID | Role | Responsibility |
|----|------|----------------|
| ROLE-001 | shop owner | decides |
| ROLE-002 | tester | tests |
"""
SELLER = {"name": "Example Alfa", "address": "1 Alfa Street, Alfa Town"}
CLIENT = {"name": "Example Beta Trading", "address": "2 Beta Street, Beta Town"}
TOPICS = ("dates", "warranty", "maintenance", "acceptance", "code-rights", "subcontractors", "personal-data",
          "change-rate", "confidentiality", "liability", "other")


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def scene(tmp_path: Path, *, settlement: str = "fixed-price", terms: dict | None = None, price: bool = True,
          **estimate) -> Path:
    """A project with an approved estimate and a draft offer on which nothing is missing."""
    root = make_project(tmp_path)
    write(root / "knowledge" / "domain.md", DOMAIN)
    write_estimate(root, **estimate)
    passed(create(root)[1])
    write(root / ".zavisha" / "estimate" / "rates.yml", RATES)
    passed(set_settings(root, "shop", settlement=settlement, rate_set="client", offer_date=TODAY, valid_days=30))
    fixed = settlement == "fixed-price"
    passed(treat(root, "shop", "ROLE-001", "client"))
    passed(treat(root, "shop", "ROLE-002", "ours"))
    passed(treat(root, "shop", "COST-001", "included", "1") if fixed else treat(root, "shop", "COST-001", "internal"))
    passed(treat(root, "shop", "COST-002", "passed-on"))
    passed(treat(root, "shop", "COST-003", "client-pays"))
    values = {"payment": "Payment within 14 days.", **{topic: "left-out" for topic in TOPICS}, **(terms or {})}
    passed(set_terms(root, "shop", values, remember=False))
    passed(set_private(root, "shop", party={"seller": SELLER, "client": CLIENT},
                       settings={"cost_set": "own", **({"reserve": "10", "step": "100"} if fixed else {})}))
    if price:
        passed(refresh(root, "shop"))
    return root


def path_of(root: Path, number: int = 1) -> Path:
    return root / "knowledge" / "offers" / "shop" / f"offer-r{number}.md"


def change(path: Path, old: str, new: str) -> None:
    text = path.read_bytes().decode("utf-8")
    assert old in text, old
    path.write_bytes(text.replace(old, new, 1).encode("utf-8"))


def checks(root: Path, path: Path | None = None) -> list:
    path = path or path_of(root)
    return check_offer(parse_artifact(path), root, "en")


def states(results: list, check_id: str) -> set:
    return {r.status for r in results if r.check_id == check_id}


def state(root: Path, check_id: str) -> set:
    return states(checks(root), check_id)


def said(root: Path, check_id: str) -> str:
    return " ".join(r.message for r in checks(root) if r.check_id == check_id)


PASSED, FAILED, UNVERIFIED = CheckStatus.PASSED, CheckStatus.FAILED, CheckStatus.UNVERIFIED


# OFF-AC-2
def test_a_complete_draft_waits_only_for_the_look(tmp_path):
    root = scene(tmp_path)
    results = checks(root)
    assert {r.check_id for r in results} == set(IDS), results
    for check_id in IDS:
        expected = {UNVERIFIED} if check_id == "offer.outgoing" else {CheckStatus.SKIPPED} \
            if check_id == "offer.frozen" else {PASSED}
        assert states(results, check_id) == expected, (check_id, results)


def test_hours_worked_pass_too(tmp_path):
    root = scene(tmp_path, settlement="time-and-material")
    results = checks(root)
    assert not {r.status for r in results} & {FAILED, CheckStatus.ERROR}, results


# OFF-AC-1
def test_source_fails_for_a_changed_estimate(tmp_path):
    root = scene(tmp_path)
    change(root / "knowledge/estimates/portal/estimate-r1.md", "Order form", "Order forms")
    assert FAILED in state(root, "offer.source")


def test_source_fails_for_a_newer_approved_round_and_remarks_a_draft_one(tmp_path):
    root = scene(tmp_path)
    write_estimate(root, 2, approved=False)
    results = checks(root)
    assert states(results, "offer.source") == {PASSED}
    assert "round 2" in " ".join(r.message for r in results if r.check_id == "offer.source")
    write_estimate(root, 2)
    assert FAILED in state(root, "offer.source")


def test_source_fails_for_a_computed_block_changed_by_hand(tmp_path):
    root = scene(tmp_path)
    change(path_of(root), "{{price.once}}", "{{price.stage.1}}")
    assert FAILED in state(root, "offer.source")


@pytest.mark.parametrize("old, new, expected", [
    ("| 2 | Reports | WI-002 |\n", "", UNVERIFIED),                      # in no stage
    ("| 2 | Reports | WI-002 |", "| 2 | Reports | WI-002, WI-001 |", FAILED),  # in two
    ("| 2 | Reports | WI-002 |", "| 2 | Reports | WI-002, WI-099 |", FAILED),
])
# OFF-AC-2
def test_scope(tmp_path, old, new, expected):
    root = scene(tmp_path)
    change(path_of(root), old, new)
    assert expected in state(root, "offer.scope"), checks(root)


@pytest.mark.parametrize("old, new, expected", [
    ("| COST-002 | passed-on |", "| COST-002 |  |", UNVERIFIED),
    ("| ROLE-002 | ours |", "| ROLE-002 |  |", UNVERIFIED),
    ("| ROLE-002 | ours |", "| ROLE-002 | included |", FAILED),
    ("| COST-003 | client-pays |", "| COST-003 | passed-on |", FAILED),  # a cost without a price
    ("| COST-001 | included | 1 |", "| COST-001 | included | 9 |", FAILED),
])
# OFF-AC-2
def test_treatments(tmp_path, old, new, expected):
    root = scene(tmp_path)
    change(path_of(root), old, new)
    assert expected in state(root, "offer.treatments"), checks(root)


@pytest.mark.parametrize("old, new, expected", [
    ("| Settlement | fixed-price |", "| Settlement |  |", UNVERIFIED),
    ("| Rate set | client |", "| Rate set | nothing |", FAILED),
    ("| Currency | PLN |", "| Currency | EUR |", FAILED),
    ("| AI | not used in this scenario |", "| AI | yes |", FAILED),
    ("| Valid until |", "| Valid until | soon |\n| Old |", FAILED),
])
# OFF-AC-5
def test_settings(tmp_path, old, new, expected):
    root = scene(tmp_path)
    change(path_of(root), old, new)
    assert expected in state(root, "offer.settings"), checks(root)


def test_an_estimate_named_set_without_the_yes_is_a_missing_decision(tmp_path):
    root = scene(tmp_path)
    write_estimate(root, slug="other", rate_set="client")
    assert state(root, "offer.settings") == {UNVERIFIED}


@pytest.mark.parametrize("old, new, expected", [
    ("| payment | Payment within 14 days. |", "| payment | no data |", UNVERIFIED),
    ("| payment | Payment within 14 days. |\n", "", UNVERIFIED),
    ("Payment within 14 days.", "Extra hours: {{amount.extra}}.", UNVERIFIED),
    ("Payment within 14 days.", "For {{firm}}.", FAILED),
    ("| other | left-out |", "| travel | left-out |", FAILED),
])
# OFF-AC-17
def test_terms(tmp_path, old, new, expected):
    root = scene(tmp_path)
    change(path_of(root), old, new)
    assert expected in state(root, "offer.terms"), checks(root)


def test_pricing_without_a_price_is_unverified(tmp_path):
    root = scene(tmp_path, price=False)
    assert state(root, "offer.pricing") == {UNVERIFIED}
    assert state(root, "offer.source") == {PASSED}


def test_pricing_fails_for_another_seal_and_for_stale_prices(tmp_path):
    root = scene(tmp_path)
    change(path_of(root), 'pricing_seal: "', 'pricing_seal: "0')
    assert FAILED in state(root, "offer.pricing")
    passed(set_private(root, "shop"))
    assert state(root, "offer.pricing") == {PASSED}
    passed(set_private(root, "shop", settings={"reserve": "40"}))
    assert FAILED in state(root, "offer.pricing")


def test_remarks_are_passed_rows(tmp_path):
    root = scene(tmp_path)
    passed(set_private(root, "shop", settings={"own_total": "100", "step": "1"}))
    passed(refresh(root, "shop"))
    rows = [r for r in checks(root) if r.check_id == "offer.pricing"]
    assert {r.status for r in rows} == {PASSED}
    assert "below own cost" in " ".join(r.message for r in rows)
    assert "100" not in " ".join(r.message for r in rows)


def test_a_party_in_the_text_fails_private(tmp_path):
    root = scene(tmp_path)
    change(path_of(root), "Payment within 14 days.", "Example Beta Trading pays within 14 days.")
    assert state(root, "offer.private") == {FAILED}
    assert "Beta" not in said(root, "offer.private")


# OFF-AC-15
def test_without_the_private_file_three_checks_are_unverified(tmp_path):
    root = scene(tmp_path)
    private_path(root, "shop", 1).unlink()
    for check_id in ("offer.pricing", "offer.private", "offer.outgoing"):
        assert state(root, check_id) == {UNVERIFIED}, check_id


def test_a_malformed_private_file_never_passes(tmp_path):
    root = scene(tmp_path)
    write(private_path(root, "shop", 1), "key: 12345\n")
    for check_id in ("offer.pricing", "offer.private", "offer.outgoing"):
        assert not state(root, check_id) & {PASSED, CheckStatus.SKIPPED}, check_id
    assert "12345" not in " ".join(r.message for r in checks(root))


def test_an_amount_in_the_text_fails_no_rates(tmp_path):
    root = scene(tmp_path)
    change(path_of(root), "Payment within 14 days.", "Payment of 131 PLN per hour.")
    assert FAILED in state(root, "estimate.no-rates")


def test_frozen_fails_for_a_changed_approved_offer(tmp_path):
    root = scene(tmp_path)
    path = path_of(root)
    text = set_meta(path.read_bytes().decode("utf-8"), "status", "approved")
    write(path, text)
    write(path, set_meta(text, "digest", f'"{content_digest(parse_artifact(path))}"'))
    assert states(checks(root), "offer.frozen") == {PASSED}
    change(path, "Payment within 14 days.", "Payment within 30 days.")
    assert state(root, "offer.frozen") == {FAILED}


def test_a_file_that_is_no_offer_gives_its_format_error(tmp_path):
    root = scene(tmp_path)
    change(path_of(root), "| Stage | Name | Kind |", "| Stage | Kind |")
    [row] = checks(root)
    assert (row.check_id, row.status) == ("offer.format", CheckStatus.ERROR)


def test_import_loads_neither_docx_nor_openpyxl():
    code = ("import sys, zavisha_core.offer_checks; "
            "print(sorted(set(sys.modules) & {'docx', 'openpyxl'}))")
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO / "core", capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"


def test_the_gate_runs_the_checks_of_an_offer(tmp_path):
    root = scene(tmp_path)
    found = {r.check_id for r in _analysis_checks(root, path_of(root), "en")}
    assert set(IDS) <= found
