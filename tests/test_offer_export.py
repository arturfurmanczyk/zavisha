"""The check of the finished file and the export of an offer (C1). All names, rates and amounts are made up."""
import os
import re
import subprocess
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import docx
import openpyxl
import pytest

from test_offer_checks import DOMAIN, RATES, TODAY, change, checks, path_of, scene, state, write
from test_offer_new import no_outer_repository  # noqa: F401
from zavisha_core import estimate_export
from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_digest import content_digest, set_meta
from zavisha_core.offer_computed import refresh
from zavisha_core.offer_edit import set_private, set_settings
from zavisha_core.offer_export import export_offer, look
from zavisha_core.offer_letterhead import letterhead_digest, letterhead_path, take_letterhead
from zavisha_core.offer_private import load_private, private_path, save_private, seal
from zavisha_core.outgoing_check import file_texts
from zavisha_core.results import CheckStatus

PASSED, FAILED, UNVERIFIED = CheckStatus.PASSED, CheckStatus.FAILED, CheckStatus.UNVERIFIED
AMOUNTS = ("131", "83")
PARTIES = ("Example Alfa", "Example Beta", "Alfa Street", "Beta Street")


def exports(root: Path) -> list[str]:
    base = root / "exports"
    return sorted(p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()) if base.is_dir() else []


def private_files(root: Path) -> list[str]:
    return sorted(p.name for p in (root / ".zavisha" / "estimate" / "offers").iterdir() if p.name != ".gitignore")


def said(results) -> str:
    return " | ".join(f"{r.status.value} {r.check_id} {r.message} {r.location or ''}" for r in results)


def all_passed(results) -> None:
    assert results and all(r.status is PASSED for r in results), said(results)


def code_in(results) -> str:
    found = re.search(r"code ([0-9a-f]{12})", said(results))
    assert found, said(results)
    return found.group(1)


def quiet(results, root: Path) -> None:
    """No amount of a rate and no party in any message."""
    for result in results:
        message = result.message.replace(str(root), "")
        assert not any(party in message for party in PARTIES), message
        assert not re.search(r"(?<![0-9a-f])(131|83)(?![0-9a-f])", message), message


def freeze(root: Path) -> None:
    path = path_of(root)
    text = set_meta(path.read_bytes().decode("utf-8"), "status", "approved")
    write(path, text)
    write(path, set_meta(text, "digest", f'"{content_digest(parse_artifact(path))}"'))


def texts(path: Path) -> str:
    return "\n".join(text for _, text in file_texts(path))


def folder(root: Path) -> Path:
    return root / "exports" / "estimates" / "offer" / "shop"


def set_term(root: Path, old: str, new: str) -> None:
    change(path_of(root), old, new)


def letterhead(root: Path, tmp_path: Path, *body: str, header: str = "Example letter paper") -> None:
    """Make a real Word file, take it as the letterhead and record it, as the command does."""
    document = docx.Document()
    document.sections[0].header.paragraphs[0].text = header
    for paragraph in body:
        document.add_paragraph(paragraph)
    source = tmp_path / "paper.docx"
    document.save(str(source))
    target = letterhead_path(root, "shop", 1)
    all_passed(take_letterhead(source, target))
    private = load_private(root, "shop", 1)
    all_passed(save_private(root, "shop", 1, replace(private, letterhead=letterhead_digest(target))))
    all_passed(set_private(root, "shop"))


# --- look ---------------------------------------------------------------------------------------------

# OFF-AC-11
def test_look_records_and_leaves_nothing_behind(tmp_path):
    root = scene(tmp_path)
    before = private_files(root)
    results = look(root, "shop")
    all_passed(results)  # no click for the preview picture of the empty template
    assert private_files(root) == before and not exports(root)
    private = load_private(root, "shop", 1)
    assert private.looked is not None and private.looked.code == "none" and private.looked.letterhead == "none"
    assert parse_artifact(path_of(root)).meta["pricing_seal"] == seal(private)
    assert state(root, "offer.outgoing") == {PASSED}
    assert state(root, "offer.pricing") == {PASSED}


def test_a_change_after_look_asks_for_a_new_one(tmp_path):
    root = scene(tmp_path)
    all_passed(look(root, "shop"))
    set_term(root, "within 14 days", "within 25 days")
    assert state(root, "offer.outgoing") == {UNVERIFIED}
    all_passed(look(root, "shop"))
    all_passed(set_private(root, "shop", party={"client": {"address": "3 Gamma Street, Gamma Town"}}))
    assert state(root, "offer.outgoing") == {UNVERIFIED}


def test_windows_line_endings_change_nothing(tmp_path):
    root = scene(tmp_path)
    all_passed(look(root, "shop"))
    path = path_of(root)
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert state(root, "offer.outgoing") == {PASSED}
    assert state(root, "offer.pricing") == {PASSED}


def test_a_kept_party_name_is_blanked_in_the_messages(tmp_path):
    root = scene(tmp_path)
    letterhead(root, tmp_path, "Prepared for Example Beta Trading.")
    results = look(root, "shop")
    code = code_in(results)
    quiet(results, root)
    all_passed(look(root, "shop", confirm=code))


def test_look_needs_every_term(tmp_path):
    root = scene(tmp_path, terms={"payment": "no data"})
    before = path_of(root).read_bytes()
    results = look(root, "shop")
    assert FAILED in {r.status for r in results}, said(results)
    assert path_of(root).read_bytes() == before and load_private(root, "shop", 1).looked is None


def test_look_needs_a_price(tmp_path):
    root = scene(tmp_path, price=False)
    results = look(root, "shop")
    assert FAILED in {r.status for r in results}, said(results)
    assert load_private(root, "shop", 1).looked is None


def test_look_refuses_an_approved_offer_and_changes_nothing(tmp_path):
    root = scene(tmp_path)
    all_passed(look(root, "shop"))
    freeze(root)
    before = path_of(root).read_bytes(), private_path(root, "shop", 1).read_bytes()
    assert FAILED in {r.status for r in look(root, "shop")}
    assert (path_of(root).read_bytes(), private_path(root, "shop", 1).read_bytes()) == before


# --- planted secrets and codes -----------------------------------------------------------------------

# OFF-AC-11, OFF-AC-14
@pytest.mark.parametrize("planted", ["buyer at 83 PLN", "buyer COST-001", "buyer knowledge/domain.md"])
def test_a_planted_secret_leaves_no_file(tmp_path, planted):
    root = scene(tmp_path)
    write(root / "knowledge" / "domain.md", DOMAIN.replace("shop owner", planted))
    before = private_files(root)
    for results in (look(root, "shop"), export_offer(root, "shop")):
        assert FAILED in {r.status for r in results}, said(results)
        quiet(results, root)
    assert not exports(root) and not (root / "exports").exists()
    assert private_files(root) == before
    assert load_private(root, "shop", 1).looked is None


def test_unreadable_rates_stop_everything(tmp_path):
    root = scene(tmp_path)
    write(root / ".zavisha" / "estimate" / "rates.yml", "sets: [83\n")
    for results in (look(root, "shop"), export_offer(root, "shop")):
        assert {r.status for r in results} & {FAILED, CheckStatus.ERROR}, said(results)
        quiet(results, root)
    assert not exports(root)


def test_a_set_of_own_costs_that_is_gone_stops(tmp_path):
    root = scene(tmp_path)
    write(root / ".zavisha" / "estimate" / "rates.yml", RATES.split("  own:")[0])
    results = export_offer(root, "shop")
    assert {r.status for r in results} & {FAILED}, said(results)
    assert not exports(root)


# OFF-AC-12
def test_a_code_covers_exactly_the_places_shown(tmp_path):
    root = scene(tmp_path, terms={"payment": "Payment within 14 days, margin included.", "other": "A reserve."})
    results = look(root, "shop")
    code = code_in(results)
    quiet(results, root)
    set_term(root, "within 14 days,", "within 14 days, contingency and")
    again = look(root, "shop", confirm=code)
    assert code_in(again) != code
    assert load_private(root, "shop", 1).looked is None


def test_one_code_serves_look_the_draft_and_the_final_file(tmp_path):
    root = scene(tmp_path, terms={"payment": "Payment within 14 days, margin included."})
    code = code_in(look(root, "shop"))
    all_passed(look(root, "shop", confirm=code))
    assert load_private(root, "shop", 1).looked.code == code
    draft = export_offer(root, "shop", confirm=code)
    all_passed(draft)
    freeze(root)
    all_passed(export_offer(root, "shop", confirm=code))
    all_passed(export_offer(root, "shop", overwrite=True))  # the code of the look is kept in the private file
    assert exports(root) == sorted([
        "estimates/offer/shop/confidential/DRAFT-offer-pricing-r1.xlsx", "estimates/offer/shop/to-send/DRAFT-offer-r1.docx",
        "estimates/offer/shop/confidential/offer-pricing-r1.xlsx", "estimates/offer/shop/to-send/offer-r1.docx"])


def test_a_draft_without_a_code_writes_nothing(tmp_path):
    root = scene(tmp_path, terms={"payment": "Payment within 14 days, margin included."})
    results = export_offer(root, "shop")
    code = code_in(results)
    assert not exports(root)
    all_passed(export_offer(root, "shop", confirm=code))


NEW_RATE = ("  later:\n    date: '2027-01-02'\n    currency: PLN\n    amounts: net\n    rates:\n"
            "      SPEC-developer: '17'\n")


def with_cards(tmp_path: Path) -> Path:
    """A role whose name holds an amount of money that is no secret yet."""
    root = scene(tmp_path)
    write(root / "knowledge" / "domain.md", DOMAIN.replace("shop owner", "buyer of 17 PLN cards"))
    return root


# OFF-AC-12, OFF-AC-15
def test_a_rate_added_after_approval_asks_and_does_not_refuse(tmp_path):
    root = with_cards(tmp_path)
    all_passed(look(root, "shop", confirm=code_in(look(root, "shop"))))
    freeze(root)
    write(root / ".zavisha" / "estimate" / "rates.yml", RATES + NEW_RATE)
    results = export_offer(root, "shop")
    assert "a known rate" in said(results), said(results)
    code = code_in(results)
    quiet(results, root)
    assert not exports(root)
    all_passed(export_offer(root, "shop", confirm=code))


def test_a_new_secret_is_refused_when_the_offer_is_not_approved(tmp_path):
    root = with_cards(tmp_path)
    all_passed(look(root, "shop", confirm=code_in(look(root, "shop"))))
    write(root / ".zavisha" / "estimate" / "rates.yml", RATES + NEW_RATE)
    results = export_offer(root, "shop")
    assert FAILED in {r.status for r in results} and "code " not in said(results), said(results)
    assert not exports(root)


# --- what goes out -----------------------------------------------------------------------------------

def test_a_draft_is_marked_and_the_workbook_is_beside_it(tmp_path):
    root = scene(tmp_path, terms={"warranty": "no data"})  # a missing decision does not stop a draft
    all_passed(export_offer(root, "shop"))
    word = folder(root) / "to-send" / "DRAFT-offer-r1.docx"
    book = folder(root) / "confidential" / "DRAFT-offer-pricing-r1.xlsx"
    assert "DRAFT, not approved" in texts(word) and "to be filled in" in texts(word)
    workbook = openpyxl.load_workbook(book)
    assert any(c.value == "DRAFT, not approved" for c in workbook.worksheets[0][1])
    assert workbook.properties.lastModifiedBy is None


def test_the_approved_file_holds_the_amounts_of_the_private_file(tmp_path):
    root = scene(tmp_path)
    all_passed(look(root, "shop"))
    freeze(root)
    private = load_private(root, "shop", 1)
    write(root / ".zavisha" / "estimate" / "rates.yml", RATES.replace("'131'", "'151'"))
    results = export_offer(root, "shop")
    word = folder(root) / "to-send" / "offer-r1.docx"
    assert word.is_file(), said(results)
    shown = re.sub(r"[\s\u00a0,]", "", texts(word))
    assert str(int(private.prices["price.once"])) in shown
    assert not (folder(root) / "confidential").exists()  # its numbers would not be those of the offer
    assert [r.status for r in results if r.check_id == "offer.export" and "workbook" in r.message] == [UNVERIFIED]


def test_an_existing_file_is_replaced_only_with_a_yes(tmp_path):
    root = scene(tmp_path)
    all_passed(export_offer(root, "shop"))
    before = exports(root)
    results = export_offer(root, "shop")
    assert UNVERIFIED in {r.status for r in results}, said(results)
    all_passed(export_offer(root, "shop", overwrite=True))
    assert exports(root) == before


def test_a_target_open_in_another_program_keeps_both_files(tmp_path, monkeypatch):
    root = scene(tmp_path)
    all_passed(export_offer(root, "shop"))
    kept = {p: (root / "exports" / p).read_bytes() for p in exports(root)}
    real = os.replace

    def replace_but_the_workbook(source, target):
        if str(target).endswith(".xlsx") and Path(source).name.startswith("~export-") and not getattr(
                replace_but_the_workbook, "failed", False):
            replace_but_the_workbook.failed = True
            raise PermissionError()
        return real(source, target)

    monkeypatch.setattr(estimate_export.os, "replace", replace_but_the_workbook)
    all_passed(set_private(root, "shop", settings={"reserve": "20"}))
    all_passed(refresh(root, "shop"))
    results = export_offer(root, "shop", overwrite=True)
    assert "DRAFT-offer-pricing-r1.xlsx is open in another program" in said(results)
    assert {p: (root / "exports" / p).read_bytes() for p in exports(root)} == kept


def test_an_offer_past_its_dates_is_made_with_a_remark(tmp_path):
    root = scene(tmp_path)
    all_passed(set_settings(root, "shop", offer_date=TODAY - timedelta(days=40), valid_days=30))
    all_passed(look(root, "shop"))
    freeze(root)
    results = export_offer(root, "shop")
    all_passed(results)
    assert "Valid until" in said(results)
    assert (folder(root) / "to-send" / "offer-r1.docx").is_file()


def test_no_price_stops_a_draft(tmp_path):
    root = scene(tmp_path, price=False)
    results = export_offer(root, "shop")
    assert FAILED in {r.status for r in results}, said(results)
    assert not exports(root)


def test_a_missing_private_file_stops(tmp_path):
    root = scene(tmp_path)
    private_path(root, "shop", 1).unlink()
    for results in (look(root, "shop"), export_offer(root, "shop")):
        assert {r.status for r in results} - {PASSED}, said(results)
    assert not exports(root)


@pytest.mark.parametrize("slug, number", [("..", None), ("Shop", None), ("nothing", None), ("shop", 7)])
def test_a_wrong_name_or_version(tmp_path, slug, number):
    root = scene(tmp_path)
    assert [r.status for r in export_offer(root, slug, number)] == [FAILED]


# --- the letterhead ----------------------------------------------------------------------------------

# OFF-AC-13
def test_with_a_real_letterhead(tmp_path):
    root = scene(tmp_path)
    letterhead(root, tmp_path, "Thank you for the meeting.", "{{offer}}", "Kind regards")
    results = look(root, "shop")
    code = code_in(results)  # the text kept from the letterhead is shown
    assert "Thank you" in said(results)
    all_passed(look(root, "shop", confirm=code))
    assert load_private(root, "shop", 1).looked.letterhead == letterhead_digest(letterhead_path(root, "shop", 1))
    all_passed(export_offer(root, "shop", confirm=code))
    made = texts(folder(root) / "to-send" / "DRAFT-offer-r1.docx")
    assert "Example letter paper" in made and "Kind regards" in made and "{{offer}}" not in made


def test_a_new_letterhead_after_look_asks_for_a_new_look(tmp_path):
    root = scene(tmp_path)
    letterhead(root, tmp_path, header="First paper")
    all_passed_or_confirm(root)
    letterhead(root, tmp_path, header="Second paper")
    assert state(root, "offer.outgoing") == {UNVERIFIED}
    all_passed_or_confirm(root)
    assert state(root, "offer.outgoing") == {PASSED}


def all_passed_or_confirm(root: Path) -> None:
    results = look(root, "shop")
    if any(r.status is not PASSED for r in results):
        results = look(root, "shop", confirm=code_in(results))
    all_passed(results)


def test_a_missing_copy_of_the_letterhead_stops_with_its_name(tmp_path):
    root = scene(tmp_path)
    letterhead(root, tmp_path)
    letterhead_path(root, "shop", 1).unlink()
    for results in (look(root, "shop"), export_offer(root, "shop")):
        assert "shop-r1-letterhead.docx" in said(results) and FAILED in {r.status for r in results}
    assert not exports(root)


def test_a_changed_or_unrecorded_letterhead_stops(tmp_path):
    root = scene(tmp_path)
    letterhead(root, tmp_path)
    path = letterhead_path(root, "shop", 1)
    path.write_bytes(path.read_bytes() + b"x")
    assert FAILED in {r.status for r in export_offer(root, "shop")}
    all_passed(save_private(root, "shop", 1, replace(load_private(root, "shop", 1), letterhead="")))
    all_passed(set_private(root, "shop"))
    results = export_offer(root, "shop")
    assert FAILED in {r.status for r in results} and "letterhead" in said(results)
    assert not exports(root)


# OFF-AC-15
def test_an_approved_offer_with_a_changed_private_file_is_not_made(tmp_path):
    root = scene(tmp_path)
    all_passed(look(root, "shop"))
    freeze(root)
    private = load_private(root, "shop", 1)
    cheaper = {name: value - 1 for name, value in private.prices.items()}
    all_passed(save_private(root, "shop", 1, replace(private, prices=cheaper)))
    results = export_offer(root, "shop")
    assert FAILED in {r.status for r in results}, said(results)
    assert not exports(root)


# the names of roles stand in the Word file, but not in the offer: a new name is a new file
def test_a_renamed_role_asks_for_a_new_look(tmp_path):
    root = scene(tmp_path)
    all_passed(look(root, "shop"))
    write(root / "knowledge" / "domain.md", DOMAIN.replace("shop owner", "shop keeper"))
    assert state(root, "offer.outgoing") == {UNVERIFIED}
    all_passed(look(root, "shop"))
    assert state(root, "offer.outgoing") == {PASSED}


def test_a_secret_in_a_name_changed_after_approval_is_refused(tmp_path):
    root = scene(tmp_path)
    all_passed(look(root, "shop"))
    freeze(root)
    write(root / "knowledge" / "domain.md", DOMAIN.replace("shop owner", "buyer at 83 PLN"))
    results = export_offer(root, "shop")
    assert FAILED in {r.status for r in results} and "code " not in said(results), said(results)
    assert not exports(root)
