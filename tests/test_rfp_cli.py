"""The rfp script run as a process: the commands of a request and of its offers. All names and numbers are made up."""
from __future__ import annotations

import re
import shutil
import subprocess
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from test_estimate_cli import Project
from test_rfp_checks import KINDS, replace, rows
from zavisha_core.approval import approve
from zavisha_core.results import CheckStatus
from zavisha_core.rfp_offers import Exclusion, Extra, Value, Version, add_version, load_offers

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "plugins" / "estimate" / "scripts"
REQUEST = "knowledge/rfps/demo/rfp-r1.md"
NEW = ("new", "--slug", "demo", "--subject", "Order portal", "--currency", "PLN", "--answer-by", "2027-01-20",
       "--valid-days", "30")
FIRM = "Example Alfa"
WORDS = "screens cost 45000 PLN"
TEXT = (f"{WORDS}. Hosting is 1200 PLN a year. Migration of data is not included. "
        "The warranty is 24 months. The price is fixed.\n")


class Portal(Project):
    """The project of the estimate tests with the two scripts of a request, and `raw/` ignored by git."""

    def __init__(self, tmp_path: Path) -> None:
        super().__init__(tmp_path)
        scripts = self.script.parent
        self.estimate = self.script
        self.script = Path(shutil.copy(SCRIPTS / "rfp.py", scripts / "rfp.py"))
        if (SCRIPTS / "offer_import.py").is_file():
            self.importer = Path(shutil.copy(SCRIPTS / "offer_import.py", scripts / "offer_import.py"))
        ignored = self.root / ".gitignore"
        ignored.write_bytes(ignored.read_bytes() + b"raw/\n.zavisha/feedback/\n")

    @property
    def request(self) -> Path:
        return self.root / REQUEST

    def read(self) -> str:
        return self.request.read_text(encoding="utf-8")

    def commit(self) -> None:
        for args in (("add", "-A"), ("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x")):
            subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

    def fill(self) -> None:
        """What the skill writes into a new request: owner, sources, parts and the other tables."""
        path = self.request
        replace(path, "owner: TBD", "owner: ROLE-002")
        replace(path, "sources: []", "sources: [S-001]")
        rows(path, "parts", ["| PART-001 | Ordering | Screens of orders | one-off | first | REQ-001 |",
                             "| PART-002 | Support | Help after start | yearly | first | |"])
        rows(path, "our-side", [f"| {kind} | PART-001 | |" for kind in KINDS])
        rows(path, "terms", ["| TQ-001 | what warranty do you give? | 12 months |"])
        rows(path, "criteria", ["| CRIT-001 | price | 60 | yes |", "| CRIT-002 | dates | 40 | yes |"])
        rows(path, "work-mapping", [])
        rows(path, "confidential", [])
        replace(path, "Who asks and why, and what exists today, written for someone outside the company.",
                "the shop takes orders by phone and wants them online.")
        replace(path, "- In: <item>", "- In: taking orders")
        replace(path, "- Out: <item>", "- Out: payments")

    def approve_request(self) -> None:
        results = approve(self.request, "ROLE-002", "", datetime.now(), self.root / "knowledge" / "log.md")
        assert any(r.check_id == "approval.approve" and r.status is CheckStatus.PASSED for r in results), results

    def offers(self):
        return load_offers(self.root, "demo")

    def folder(self) -> Path:
        return self.root / ".zavisha" / "estimate" / "rfp" / "demo"

    def export(self, *args: str) -> str:
        """`export`, confirming the places it asks about, as the user does after looking at them."""
        code, output = self.process(*args, "--root", str(self.root))
        codes = re.findall(r"with the code ([0-9a-f]+)", output)
        if not codes:
            assert code in (0, 2), output
            return output
        code, output = self.process(*args, "--confirm", ",".join(codes), "--root", str(self.root))
        assert code in (0, 2) and "| failed |" not in output, output
        return output

    def version(self, **kwargs) -> None:
        """A version of OFF-A added past the importer."""
        done = add_version(self.root, "demo", "OFF-A", Version(0, date(2027, 1, 8), 1, **kwargs), carry=False)
        assert done.status is CheckStatus.PASSED, done


@pytest.fixture
def portal(tmp_path: Path) -> Portal:
    return Portal(tmp_path)


def _made(portal: Portal) -> None:
    portal.run(*NEW)
    portal.fill()


def _offered(portal: Portal) -> None:
    """An approved request and one offer with a version read in a document, whose text is in the ignored folder."""
    _made(portal)
    portal.approve_request()
    portal.run("offer", "add", "--slug", "demo", "--name", FIRM)
    portal.version(digests={"document": "0" * 64})
    (portal.folder() / "OFF-A-v1.md").write_bytes(TEXT.encode("utf-8"))


# RFP-AC-1
def test_new_status_requirements_and_check(portal):
    output = portal.run(*NEW, "--years", "4", "--amounts", "gross")
    assert "created knowledge/rfps/demo/rfp-r1.md" in output
    assert "| Running years | 4 |" in portal.read() and "| Amounts | gross |" in portal.read()
    assert "copied 1 requirements" in portal.run("requirements", "--slug", "demo")
    portal.run("check", "--slug", "demo", code=1)
    portal.request.unlink()
    _made(portal)
    checked = portal.run("check", "--slug", "demo")
    assert "rfp.coverage" in checked and "| failed |" not in checked
    status = portal.run("status", "--slug", "demo")
    for line in ("newest round: 1", "status: draft", "sent: no", "parts: 2, requirements: 1", "offers: none",
                 "files to send: none"):
        assert line in status, status


# RFP-AC-1
def test_names_lists_candidates_and_records_decisions(portal):
    _made(portal)
    replace(portal.request, "- Out: payments", "- Out: the old system of Brightshop")
    listed = portal.run("names", "--slug", "demo", code=2)
    assert "Brightshop" in listed and "no decision" in listed
    portal.run("names", "--slug", "demo", "--decide", "Brightshop=replace:the old supplier")
    assert "| Brightshop | " in portal.read() and "| replace | the old supplier |" in portal.read()
    assert "replace" in portal.run("names", "--slug", "demo")
    portal.run("names", "--slug", "demo", "--decide", "Brightshop=keep")
    assert portal.read().count("| Brightshop |") == 1 and "| keep |  |" in portal.read()
    before = portal.request.read_bytes()
    portal.run("names", "--slug", "demo", "--decide", "Brightshop=perhaps", code=1)
    assert portal.request.read_bytes() == before
    portal.approve_request()
    portal.run("names", "--slug", "demo", "--decide", "Brightshop=keep", code=1)


# RFP-AC-4
def test_export_sent_next_round_and_changes(portal):
    _made(portal)
    portal.export("export", "--slug", "demo")
    folder = portal.root / "exports" / "estimates" / "rfp" / "demo" / "to-send"
    assert sorted(p.name for p in folder.iterdir()) == ["DRAFT-offer-form-r1.xlsx", "DRAFT-rfp-r1.docx"]
    portal.run("sent", "--slug", "demo", "--date", "2027-01-06", code=1)
    portal.approve_request()
    portal.export("export", "--slug", "demo")
    assert "| passed |" not in portal.export("export", "--slug", "demo")  # nothing is replaced without being asked
    portal.export("export", "--slug", "demo", "--overwrite")
    assert "marked as sent" in portal.run("sent", "--slug", "demo", "--date", "2027-01-06")
    status = portal.run("status", "--slug", "demo")
    assert "status: approved" in status and "sent: yes, 2027-01-06" in status and "offer-form-r1.xlsx" in status
    portal.run("changes", "--slug", "demo", code=1)
    portal.run("next-round", "--slug", "demo")
    replace(portal.root / "knowledge" / "rfps" / "demo" / "rfp-r2.md", "Help after start", "Help after the start")
    assert "1 changes since round 1" in portal.run("changes", "--slug", "demo")
    assert "status: draft" in portal.run("status", "--slug", "demo")


# RFP-AC-10
def test_set_propose_confirm_score_show_and_gaps(portal):
    _offered(portal)
    offer = ("--slug", "demo", "--offer", "OFF-A")
    at = ("--place", "page 1")
    output = portal.run("offer", "set", *offer, "--target", "PART-001", "--state", "price", "--amount", "45000",
                        *at, "--quote", WORDS)
    assert "OFF-A PART-001: stored as price" in output and WORDS not in output
    portal.run("offer", "set", *offer, "--target", "TQ-001", "--state", "yes", *at, "--quote",
               "warranty is 24 months")
    portal.run("offer", "set", *offer, "--target", "price-kind", "--state", "yes", "--words", "fixed", *at,
               "--quote", "The price is fixed")
    portal.run("offer", "set", *offer, "--target", "PART-002", "--state", "price", "--amount", "999", *at, "--quote",
               WORDS, code=1)
    output = portal.run("offer", "propose", *offer, "--type", "extra", "--name", "Hosting", "--payment", "yearly",
                        "--release", "first", "--state", "price", "--amount", "1200", *at, "--quote",
                        "Hosting is 1200 PLN a year")
    assert "EXTRA-1: stored as price" in output
    exclusion = ("offer", "propose", *offer, "--type", "exclusion", *at, "--quote",
                 "Migration of data is not included")
    assert "EXCL-1" in portal.run(*exclusion, "--text", "migration", "--part", "PART-001")
    assert "EXCL-1" in portal.run(*exclusion, "--text", "migration of data", "--replaces", "EXCL-1")
    assert len(portal.offers().offers[0].versions[0].exclusions) == 1
    output = portal.run("offer", "confirm", *offer, "--targets", "PART-001,EXTRA-1,EXCL-1,price-kind", "--by",
                        "ROLE-001")
    assert "confirmed 4" in output
    portal.run("offer", "score", *offer, "--criterion", "CRIT-001", "--points", "4.5", "--by", "ROLE-001")
    portal.run("offer", "score", *offer, "--criterion", "CRIT-001", "--points", "7", "--by", "ROLE-001", code=1)
    assert portal.offers().scores[0].points == Decimal("4.5")

    status = portal.run("status", "--slug", "demo")
    assert "OFF-A: version 1" in status and "1 not confirmed" in status
    assert FIRM not in status and "Hosting" not in status
    shown = portal.run("offer", "show", "--slug", "demo")
    for said in (FIRM, "PART-001: price, amount 45000", WORDS, "page 1", "Hosting", "migration of data",
                 "confirmed by ROLE-001", "total all: 45000"):
        assert said in shown, said
    gaps = portal.run("offer", "gaps", *offer)
    assert "PART-002: missing" in gaps and "REQ-001: missing" in gaps and "PART-001:" not in gaps


# RFP-AC-21
def test_with_local_models_the_words_of_a_firm_are_not_printed(portal):
    _offered(portal)
    offer = ("--slug", "demo", "--offer", "OFF-A")
    portal.run("offer", "set", *offer, "--target", "PART-001", "--state", "unclear", "--place", "page 1", "--quote",
               WORDS)
    portal.run("offer", "propose", *offer, "--type", "extra", "--name", "Hosting", "--state", "price", "--amount",
               "1200", "--place", "page 1", "--quote", "Hosting is 1200 PLN a year")
    config = portal.root / ".zavisha" / "config.yml"
    config.write_bytes(b"language: en\nmodels:\n  sensitive_tasks: local\n")
    for command in ("show", "gaps"):
        output = portal.run("offer", command, *offer)
        assert "see the workbook" in output
        for hidden in (WORDS, "Hosting", "page 1"):
            assert hidden not in output, (command, hidden)
    assert "amount 1200" in portal.run("offer", "show", *offer)


# RFP-AC-16
def test_questions_and_comparison(portal):
    _offered(portal)
    offer = ("--slug", "demo", "--offer", "OFF-A")
    portal.run("offer", "questions", *offer, "--text", "Lost words", code=1)
    portal.run("offer", "add", "--slug", "demo", "--name", "Example Beta")
    assert "OFF-B: Example Beta, no version yet" in portal.run("offer", "show", "--slug", "demo")
    listed = portal.run("offer", "questions", *offer)
    assert "FORM" in listed and "PART-001:missing" in listed and "send" not in listed.casefold()
    assert "added OWN-1" in portal.run("offer", "questions", *offer, "--add", "When can you start?")
    portal.run("offer", "questions", *offer, "--edit", "OWN-1", "--text", "When could you start?")
    portal.run("offer", "questions", *offer, "--remove", "PART-001:missing")
    listed = portal.run("offer", "questions", *offer)
    assert "PART-001:missing, removed" in listed and "OWN-1, own" in listed and "could you" not in listed
    portal.export("offer", "export-questions", *offer)
    assert (portal.root / "exports" / "estimates" / "rfp" / "demo" / "to-send" / "A" / "questions-1.docx").is_file()
    portal.run("compare", "--slug", "demo")
    assert (portal.root / "exports" / "estimates" / "rfp" / "demo" / "confidential" / "comparison-r1.xlsx").is_file()
    portal.run("compare", "--slug", "demo", code=2)
    portal.run("compare", "--slug", "demo", "--overwrite")


def test_questions_sent_are_recorded_once(portal):
    received = date.today() - timedelta(days=3)
    day, other = received + timedelta(days=1), received + timedelta(days=2)
    _made(portal)
    portal.approve_request()
    portal.run("offer", "add", "--slug", "demo", "--name", FIRM)
    offer = ("--slug", "demo", "--offer", "OFF-A")
    sent = ("offer", "sent", *offer, "--date")
    portal.run(*sent, day.isoformat(), code=1)  # no version yet
    done = add_version(portal.root, "demo", "OFF-A", Version(0, received, 1), carry=False)
    assert done.status is CheckStatus.PASSED, done
    before = (portal.folder() / "offers.yml").read_bytes()
    for args in (
        (*sent, (received - timedelta(days=1)).isoformat()),
        (*sent, (date.today() + timedelta(days=1)).isoformat()),
        ("offer", "sent", "--slug", "demo", "--offer", "OFF-Z", "--date", day.isoformat()),
    ):
        portal.run(*args, code=1)
    portal.run(*sent, "2026-02-30", code=2)
    assert (portal.folder() / "offers.yml").read_bytes() == before
    assert "questions sent" not in portal.run("status", "--slug", "demo")

    output = portal.run(*sent, day.isoformat())
    assert f"OFF-A: questions of version 1 sent on {day}" in output
    assert FIRM not in output and "offers.yml" not in output
    [record] = portal.offers().sent
    assert (record.offer, record.version, record.day) == ("OFF-A", 1, day)
    assert f"questions sent on {day}" in portal.run("status", "--slug", "demo")

    before = (portal.folder() / "offers.yml").read_bytes()
    assert "already" in portal.run(*sent, day.isoformat())
    refused = portal.run(*sent, other.isoformat(), code=1)
    assert day.isoformat() in refused and other.isoformat() not in refused
    assert (portal.folder() / "offers.yml").read_bytes() == before

    done = add_version(portal.root, "demo", "OFF-A", Version(0, received, 1), carry=False)
    assert done.status is CheckStatus.PASSED, done
    assert "questions sent" not in portal.run("status", "--slug", "demo")  # the new version has none sent yet
    listed = portal.run("offer", "questions", *offer)
    for about in re.findall(r"OFF-A (\S+)", listed):
        portal.run("offer", "questions", *offer, "--remove", about)
    before = (portal.folder() / "offers.yml").read_bytes()
    assert "no question" in portal.run(*sent, other.isoformat(), code=1)
    assert (portal.folder() / "offers.yml").read_bytes() == before


def test_commands_that_are_refused_change_nothing(portal):
    _offered(portal)
    before = (portal.folder() / "offers.yml").read_bytes()
    request = portal.read()
    offer = ("--slug", "demo", "--offer", "OFF-A")
    for args in (
        NEW,
        ("status", "--slug", "missing"),
        ("status", "--slug", "../demo"),
        ("check", "--slug", "demo", "--round", "7"),
        ("offer", "add", "--slug", "other", "--name", FIRM),
        ("offer", "add", "--slug", "demo", "--name", FIRM.upper()),
        ("offer", "show", "--slug", "demo", "--offer", "OFF-Z"),
        ("offer", "confirm", *offer, "--targets", "PART-001", "--by", "ROLE-001"),
        ("offer", "set", "--slug", "demo", "--offer", "OFF-Z", "--target", "PART-001", "--state", "price",
         "--place", "p", "--quote", "q"),
    ):
        portal.run(*args, code=1)
    assert (portal.folder() / "offers.yml").read_bytes() == before and portal.read() == request
    (portal.folder() / "OFF-A-v1.md").unlink()
    output = portal.run("offer", "set", *offer, "--target", "PART-001", "--state", "price", "--amount", "45000",
                        "--place", "page 1", "--quote", WORDS, code=1)
    assert "no text of a document" in output


@pytest.mark.parametrize("args", [
    (),
    ("unknown",),
    ("new", "--slug", "other"),
    (*NEW[:6], "secretword"),
    ("sent", "--slug", "demo", "--date", "secretword"),
    ("offer", "set", "--slug", "demo", "--offer", "OFF-A", "--target", "secretword", "--state", "price",
     "--place", "p", "--quote", "q"),
    ("offer", "score", "--slug", "demo", "--offer", "OFF-A", "--criterion", "CRIT-001", "--points", "secretword",
     "--by", "ROLE-001"),
    ("offer", "confirm", "--slug", "demo", "--offer", "OFF-A", "--targets", "secretword", "--by", "ROLE-001"),
    ("status", "--sl", "demo"),
])
def test_wrong_arguments_give_an_error_without_their_values(portal, args):
    code, output = portal.process(*args)
    assert code == 2 and "rfp.command" in output and "secretword" not in output


def test_a_broken_offers_file_gives_no_traceback(portal):
    _offered(portal)
    (portal.folder() / "offers.yml").write_bytes(f"offers: [{FIRM}\n".encode("utf-8"))
    for args in (("status", "--slug", "demo"), ("offer", "show", "--slug", "demo")):
        assert FIRM not in portal.run(*args, code=2)


def test_header_names_the_dependencies():
    header = (SCRIPTS / "rfp.py").read_text(encoding="utf-8").split("# ///")[1]
    for dependency in ("pyyaml>=6", "jsonschema>=4", "openpyxl>=3.1.5", "python-docx>=1.2.0"):
        assert f'"{dependency}"' in header
