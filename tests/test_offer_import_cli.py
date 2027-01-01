"""offer_import run as a process, and the whole way from requirements to the comparison. All names are made up."""
from __future__ import annotations

import subprocess
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import docx
import openpyxl
import pytest

from test_rfp_cli import FIRM, NEW, SCRIPTS, TEXT, Portal
from zavisha_core.approval import approve
from zavisha_core.results import CheckStatus

TODAY = date.today().isoformat()
YESTERDAY = (date.today() - timedelta(days=1)).isoformat()
OFFER = ("--slug", "demo", "--offer", "OFF-A")
FIRM_FILE = "raw/offers/Example-Alfa-offer"   # a file name often holds the name of the firm; it is never printed


@pytest.fixture
def portal(tmp_path: Path) -> Portal:
    return Portal(tmp_path)


def _import(portal: Portal, *args: str, code: int | None = 0) -> str:
    """offer_import with the root of the project from the variable: `--root` is what the guard of raw/ blocks."""
    portal.script, script = portal.importer, portal.script
    try:
        returned, output = portal.process(*args, env={"CLAUDE_PROJECT_DIR": str(portal.root)})
    finally:
        portal.script = script
    # UNVERIFIED (2): something of a document could not be read, or the form holds something left out
    assert returned == code if code else returned in (0, 2), output
    assert "Example-Alfa" not in output, output
    return output


def _approve(portal: Portal, path: Path | None = None) -> None:
    results = approve(path or portal.request, "ROLE-002", "", datetime.now(), portal.root / "knowledge" / "log.md")
    assert any(r.check_id == "approval.approve" and r.status is CheckStatus.PASSED for r in results), results


def _ready(portal: Portal) -> None:
    """An approved request with its exported form, and one offer."""
    portal.run(*NEW)
    portal.fill()
    _approve(portal)
    portal.export("export", "--slug", "demo")
    portal.run("offer", "add", "--slug", "demo", "--name", FIRM)
    (portal.root / "raw" / "offers").mkdir(parents=True)


def _form(portal: Portal, name: str = FIRM_FILE + ".xlsx", price: int = 45000, sheet: str = "") -> str:
    """The exported form, filled in by a firm."""
    book = openpyxl.load_workbook(portal.root / "exports" / "estimates" / "rfp" / "demo" / "to-send"
                                  / "offer-form-r1.xlsx")
    prices = book["Prices"]
    rows = {cell.value: cell.row for cell in prices["A"]}
    prices[f"B{rows['Kind of price']}"] = "fixed"
    prices[f"E{rows['PART-001']}"], prices[f"H{rows['PART-001']}"] = "yes", price
    needs = book["Requirements"]
    needs["E2"] = "yes"
    if sheet:
        book.create_sheet(sheet)
    book.save(portal.root / name)
    return name


def _letter(portal: Portal, name: str = FIRM_FILE + ".docx", extra: str = "") -> str:
    document = docx.Document()
    for line in (TEXT + extra).split(". "):
        document.add_paragraph(line)
    document.save(portal.root / name)
    return name


def _status(portal: Portal) -> set[str]:
    done = subprocess.run(["git", "-C", str(portal.root), "status", "--porcelain", "--untracked-files=all"],
                          check=True, capture_output=True, text=True)
    return set(done.stdout.splitlines())


# RFP-AC-9
def test_the_whole_way_from_requirements_to_the_comparison(portal):
    (portal.root / "knowledge" / "log.md").write_bytes(b"# Log\n")
    portal.commit()
    _ready(portal)
    portal.run("sent", "--slug", "demo", "--date", "2027-01-06")

    output = _import(portal, _form(portal), "--slug", "demo", "--offer", "OFF-A", "--received", "2027-01-08")
    assert "OFF-A: version 1 added" in output and "45000" not in output and FIRM not in output
    version = portal.offers().offers[0].versions[0]
    assert version.received == date(2027, 1, 8) and version.parts["PART-001"].amount == Decimal(45000)
    assert set(version.digests) == {"form"}

    portal.run("offer", "add", "--slug", "demo", "--name", "Example Beta")
    output = _import(portal, _letter(portal, "raw/offers/beta.docx"), "--slug", "demo", "--offer", "OFF-B",
                     code=None)
    assert "OFF-B: version 1 added" in output and "OFF-B-v1.md" in output and "incoming" not in output
    for word in ("45000", "Hosting", "warranty"):
        assert word not in output, word
    assert "Hosting is 1200 PLN" in (portal.folder() / "OFF-B-v1.md").read_text(encoding="utf-8")
    beta = ("--slug", "demo", "--offer", "OFF-B")
    portal.run("offer", "set", *beta, "--target", "PART-001", "--state", "price", "--amount", "45000", "--place",
               "paragraph 1", "--quote", "screens cost 45000 PLN")
    portal.run("offer", "propose", *beta, "--type", "exclusion", "--text", "migration of data", "--place",
               "paragraph 3", "--quote", "Migration of data is not included")
    portal.run("offer", "confirm", *beta, "--targets", "PART-001,EXCL-1", "--by", "ROLE-001")
    for offer in (OFFER, beta):
        portal.run("offer", "score", *offer, "--criterion", "CRIT-001", "--points", "4", "--by", "ROLE-001")
        portal.run("offer", "gaps", *offer)
        portal.export("offer", "export-questions", *offer)
    assert "PART-002: missing" in portal.run("offer", "gaps", *beta)
    portal.run("compare", "--slug", "demo")
    book = openpyxl.load_workbook(portal.root / "exports" / "estimates" / "rfp" / "demo" / "confidential"
                                  / "comparison-r1.xlsx")
    assert len(book.sheetnames) == 6

    # nothing of an offer or an exported file reaches git: the request, the index and the log of its approval
    assert _status(portal) == {" M knowledge/log.md", "?? knowledge/index.md", "?? knowledge/rfps/demo/rfp-r1.md"}


def test_a_document_of_the_same_day_joins_the_form(portal):
    _ready(portal)
    form = _form(portal)
    _import(portal, form, *OFFER)
    refused = _import(portal, _form(portal, "raw/offers/again.xlsx", 46000), *OFFER, "--same-version", code=1)
    assert "form first" in refused
    letter = _letter(portal)
    _import(portal, letter, *OFFER, "--same-version", "--received", YESTERDAY, code=1)
    output = _import(portal, letter, *OFFER, "--same-version", code=None)
    assert "version 1: the document is added" in output
    [version] = portal.offers().offers[0].versions
    assert set(version.digests) == {"form", "document"} and version.received.isoformat() == TODAY
    _import(portal, _letter(portal, "raw/offers/second.docx", "More."), *OFFER, "--same-version", code=1)
    portal.run("offer", "set", *OFFER, "--target", "PART-001", "--state", "price", "--amount", "46000", "--place",
               "p", "--quote", "screens cost 45000 PLN", code=1)
    output = portal.run("offer", "set", *OFFER, "--target", "PART-001", "--state", "unclear", "--place", "p",
                        "--quote", "screens cost 45000 PLN")
    assert "stored as unclear" in output
    assert portal.offers().offers[0].versions[0].parts["PART-001"].differs


def test_a_form_cannot_join_a_document(portal):
    _ready(portal)
    _import(portal, _letter(portal), *OFFER, code=None)
    before = (portal.folder() / "offers.yml").read_bytes()
    assert "form first" in _import(portal, _form(portal), *OFFER, "--same-version", code=1)
    assert (portal.folder() / "offers.yml").read_bytes() == before


def test_a_new_version_carries_only_on_request_and_a_file_is_imported_once(portal):
    _ready(portal)
    form = _form(portal)
    _import(portal, form, *OFFER)
    assert "already" in _import(portal, form, *OFFER, code=1)
    _import(portal, _letter(portal), *OFFER, "--carry", code=None)
    newest = portal.offers().offers[0].versions[-1]
    assert newest.number == 2 and newest.parts["PART-001"].origin == "carried"
    assert (portal.folder() / "OFF-A-v2.md").is_file()


def test_a_form_of_an_earlier_round_is_read_against_its_round(portal):
    _ready(portal)
    form = _form(portal)
    portal.run("next-round", "--slug", "demo")
    _approve(portal, portal.root / "knowledge" / "rfps" / "demo" / "rfp-r2.md")
    output = _import(portal, form, *OFFER)
    assert "round 1" in output
    assert portal.offers().offers[0].versions[0].round == 1


def test_a_changed_form_is_refused_without_the_words_of_the_firm(portal):
    _ready(portal)
    output = _import(portal, _form(portal, sheet="Alfa private"), *OFFER, code=1)
    assert "Alfa private" not in output and "sheet" in output
    assert not portal.offers().offers[0].versions


@pytest.mark.parametrize("args", [
    ("--slug", "demo", "--offer", "OFF-Z"),
    ("--slug", "missing", "--offer", "OFF-A"),
    ("--slug", "demo", "--offer", "OFF-A", "--round", "7"),
    ("--slug", "demo", "--offer", "OFF-A", "--same-version"),
])
def test_refused_imports_write_nothing(portal, args):
    _ready(portal)
    before = (portal.folder() / "offers.yml").read_bytes()
    _import(portal, _letter(portal), *args, code=1)
    assert (portal.folder() / "offers.yml").read_bytes() == before
    assert not list(portal.folder().glob("*.md"))


def test_only_a_file_of_raw_offers_is_read(portal):
    _ready(portal)
    _letter(portal, "Example-Alfa-offer.docx")
    _import(portal, "Example-Alfa-offer.docx", *OFFER, code=1)
    _import(portal, "raw/offers/none.docx", *OFFER, code=1)
    assert not list(portal.folder().glob("*.md"))


def test_nothing_is_written_where_git_would_keep_it(portal):
    _ready(portal)
    ignored = portal.root / ".gitignore"
    ignored.write_bytes(ignored.read_bytes().replace(b".zavisha/estimate/\n", b""))
    _import(portal, _letter(portal), *OFFER, code=1)
    assert not list(portal.folder().glob("*.md"))


def test_privacy_never_refuses_before_anything_is_read(portal):
    _ready(portal)
    (portal.root / ".zavisha" / "config.yml").write_bytes(b"language: en\nprivacy:\n  mode: never\n")
    _import(portal, _form(portal), *OFFER, code=2)
    assert not portal.offers().offers[0].versions


@pytest.mark.parametrize("args", [(), ("raw/offers/a.docx", "--slug", "demo"),
                                  ("raw/offers/a.docx", "--slu", "demo", "--offer", "OFF-A"),
                                  ("raw/offers/a.docx", "--slug", "demo", "--offer", "secretword")])
def test_wrong_arguments_give_an_error_without_their_values(portal, args):
    output = _import(portal, *args, code=2)
    assert "rfp.import" in output and "secretword" not in output


def test_header_names_the_dependencies():
    header = (SCRIPTS / "offer_import.py").read_text(encoding="utf-8").split("# ///")[1]
    for dependency in ("pyyaml>=6", "jsonschema>=4", "pymupdf", "python-docx", "openpyxl"):
        assert f'"{dependency}' in header
    assert "python-pptx" not in header
