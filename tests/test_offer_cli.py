"""The offer script run as a process: the whole way to an approved offer and version 2. All names and numbers are
made up."""
from __future__ import annotations

import re
import shutil
import subprocess
from datetime import date, datetime
from pathlib import Path

import docx
import pytest

from test_estimate_cli import Project
from test_offer_new import EFFORT, ITEMS, write_estimate
from zavisha_core.approval import approve
from zavisha_core.offer_private import load_private, private_path
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "estimate" / "scripts" / "offer.py"
TODAY = date.today().isoformat()
OFFER = "knowledge/offers/shop/offer-r1.md"
CLIENT_RATE, OWN_RATE, RESERVE, NAMED, OWN_TOTAL = "917", "613", "17", "48213", "87341"
COSTS = ["| COST-001 | Hosting of the test server | one-off | first | 4111 | 4219 | 4327 | price |",
         "| COST-002 | Monthly tool licence | yearly | first | 5113 | 5227 | 5333 | price |",
         "| COST-003 | Store account | one-off | first | no data | no data | no data | none |"]
SELLER = ("Example Alfa Sp. z o.o.", "1 Alfa Street, Alfa Town", "1234567819", "alfa@example.test")
CLIENT = ("Example Beta Trading", "2 Beta Street, Beta Town", "2345678901", "beta@example.test")
PARTIES = (*SELLER, *CLIENT, "Example Alfa", "Example Beta", "Alfa Street", "Beta Street")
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
RATES = f"""sets:
  client:
    date: '2027-01-01'
    currency: PLN
    amounts: net
    rates:
      SPEC-developer: '{CLIENT_RATE}'
      ROLE-002: '{CLIENT_RATE}'
  own:
    date: '2027-01-01'
    currency: PLN
    amounts: net
    rates:
      SPEC-developer: '{OWN_RATE}'
      ROLE-002: '{OWN_RATE}'
"""
TOPICS = ("dates", "warranty", "maintenance", "acceptance", "code-rights", "subcontractors", "personal-data",
          "confidentiality", "liability", "other")


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


class Offers(Project):
    """The project of the estimate tests with the offer script, an approved estimate and rates."""

    def __init__(self, tmp_path: Path) -> None:
        super().__init__(tmp_path)
        self.script = Path(shutil.copy(SCRIPT, self.script.parent / "offer.py"))
        write(self.root / "knowledge" / "domain.md", DOMAIN)
        write_estimate(self.root, items=ITEMS, effort=EFFORT, costs=COSTS)
        write(self.root / ".zavisha" / "estimate" / "rates.yml", RATES)
        self.outputs: list[str] = []

    def process(self, *args: str, **kwargs) -> tuple[int, str]:
        code, output = super().process(*args, **kwargs)
        self.outputs.append(output.replace(str(self.root), "").replace(self.root.as_posix(), ""))
        return code, output

    def offer(self, command: str, *args: str, code: int = 0) -> str:
        return self.run(*command.split(), "--slug", "shop", *args, code=code)

    def path(self, number: int = 1) -> Path:
        return self.root / "knowledge" / "offers" / "shop" / f"offer-r{number}.md"

    def private(self, number: int = 1):
        value = load_private(self.root, "shop", number)
        assert not hasattr(value, "status"), value
        return value

    def agreed(self, *args: str, code: int = 0) -> str:
        """The command, confirming the places it asks about, as the user does after looking at them."""
        returned, output = self.process(*args, "--root", str(self.root))
        codes = re.findall(r"with the code ([0-9a-f]+)", output)
        if codes:
            returned, output = self.process(*args, "--confirm", ",".join(codes), "--root", str(self.root))
        assert returned == code, output
        return output

    def exports(self) -> list[str]:
        base = self.root / "exports" / "estimates" / "offer" / "shop"
        return sorted(p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()) if base.is_dir() else []

    def owner_and_sources(self, number: int = 1) -> None:
        """What the skill writes into the header of an offer."""
        text = self.path(number).read_bytes().decode("utf-8")
        text = text.replace("owner: TBD", "owner: ROLE-001").replace("sources: []", "sources: [S-001]")
        write(self.path(number), text)

    def approve_offer(self, number: int = 1) -> None:
        results = approve(self.path(number), "ROLE-001", "", datetime.now(), self.root / "knowledge" / "log.md")
        assert any(r.check_id == "approval.approve" and r.status is CheckStatus.PASSED for r in results), results

    def nothing_leaks(self, *versions: int) -> None:
        """No planted amount, party or key in an output, under `knowledge/` or in a line of git status."""
        numbers = {CLIENT_RATE, OWN_RATE, NAMED, OWN_TOTAL, "4219", "5227"}
        keys = set()
        for number in versions:
            private = self.private(number)
            keys.add(private.key)
            numbers |= {str(int(v)) for v in private.prices.values() if v >= 1000}
        status = subprocess.run(["git", "-C", str(self.root), "status", "--porcelain", "--untracked-files=all"],
                                check=True, capture_output=True, text=True, encoding="utf-8").stdout
        texts = {f"output {n}": text for n, text in enumerate(self.outputs)}
        texts |= {p.name: p.read_text(encoding="utf-8") for p in (self.root / "knowledge").rglob("*") if p.is_file()
                  and "offers" in p.parts}
        texts["git status"] = status
        for where, text in texts.items():
            joined = re.sub(r"(?<=\d)[ \u00a0,](?=\d{3}(?!\d))", "", text)
            for number in numbers:
                assert not re.search(rf"(?<![0-9A-Za-z]){number}(?![0-9A-Za-z])", joined), (where, number, text)
            assert not re.search(rf"(?<![0-9.]){RESERVE}(\.0+)?\s?%", text), (where, text)
            for word in (*PARTIES, *keys):
                assert word.casefold() not in text.casefold(), (where, word, text)


@pytest.fixture
def offers(tmp_path: Path) -> Offers:
    return Offers(tmp_path)


def _created(offers: Offers) -> str:
    return offers.offer("new", "--estimate", "portal", "--title", "Customer portal")


def _filled(offers: Offers, settlement: str = "fixed-price") -> None:
    """Everything a person answers, up to the price."""
    fixed = settlement == "fixed-price"
    _created(offers)
    offers.offer("settings", "--settlement", settlement, "--offer-date", TODAY, "--valid-days", "30")
    offers.offer("settings", "--rate-set", "client")
    offers.offer("treat", "--item", "ROLE-001", "--treatment", "client")
    offers.offer("treat", "--item", "ROLE-002", "--treatment", "ours")
    if fixed:
        offers.offer("treat", "--item", "COST-001", "--treatment", "included", "--stage", "1")
    else:
        offers.offer("treat", "--item", "COST-001", "--treatment", "internal")
    offers.offer("treat", "--item", "COST-002", "--treatment", "passed-on")
    offers.offer("treat", "--item", "COST-003", "--treatment", "client-pays")
    terms = ["--term", "payment=Payment within 14 days.", "--term",
             "change-rate=One further hour costs {{amount.extra-hour}}."]
    for topic in TOPICS:
        terms += ["--term", f"{topic}=left-out"]
    offers.offer("terms set", *terms, "--remember")
    for who, party in (("seller", SELLER), ("client", CLIENT)):
        offers.offer("party", "--who", who, "--name", party[0], "--address", party[1], "--tax-number", party[2],
                     "--contact", party[3])
    offers.offer("amount", "--name", "extra-hour", "--value", NAMED)
    priced = ["--reserve", RESERVE, "--step", "100"] if fixed else []
    offers.offer("price", *priced, "--cost-set", "own")


# H1
@pytest.mark.parametrize("settlement", ["fixed-price", "time-and-material"])
def test_the_whole_way_to_an_approved_offer_and_version_two(offers, settlement):
    fixed = settlement == "fixed-price"
    _filled(offers, settlement)
    listed = offers.offer("terms list")
    assert "Payment within 14 days." in listed and "left-out" in listed
    offers.offer("stage set", "--number", "2", "--name", "Second release", "--kind", "once")
    offers.offer("leave-out", "--items", "WI-002", "--reason", "Not needed now", code=0)
    offers.offer("place", "--items", "WI-002", "--stage", "2")
    offers.offer("refresh")
    offers.owner_and_sources()
    assert "failed" not in offers.offer("check", code=2)

    assert "was looked at" in offers.agreed("look", "--slug", "shop")
    offers.agreed("export", "--slug", "shop")
    assert offers.exports() == ["confidential/DRAFT-offer-pricing-r1.xlsx", "to-send/DRAFT-offer-r1.docx"]
    offers.approve_offer()
    final = offers.agreed("export", "--slug", "shop")
    assert "never attach" in final and "to-send/offer-r1.docx" in offers.exports()
    frozen = offers.path().read_bytes()
    assert "status: approved" in offers.offer("status")

    offers.offer("revise", "--sent", "no")
    offers.offer("remark", "--text", "The client asks for a lower price", "--role", "ROLE-001", "--outcome",
                 "accepted")
    offers.offer("settings", "--valid-days", "30")
    if fixed:
        offers.offer("price", "--own-total", OWN_TOTAL)
    else:
        offers.offer("stage set", "--number", "2", "--name", "Later work", "--kind", "once")
        offers.offer("price")
    cause = "settings=The client asks" if fixed else "stage:2=The client asks"
    assert "differences since version 1" in offers.offer("changes", "--cause", cause)
    assert offers.path().read_bytes() == frozen
    offers.owner_and_sources(2)
    offers.offer("check", code=2)
    offers.agreed("look", "--slug", "shop")
    offers.agreed("export", "--slug", "shop")
    offers.approve_offer(2)
    offers.agreed("export", "--slug", "shop")
    offers.agreed("export", "--slug", "shop", "--round", "1", "--overwrite")
    assert "version 2" in offers.offer("status")
    offers.nothing_leaks(1, 2)


# H1
def test_status_names_what_is_missing_in_the_order_of_the_steps(offers):
    created = _created(offers)
    assert ".zavisha/estimate/offers" in created.replace("\\", "/")
    status = offers.offer("status")
    order = [status.index(words) for words in (
        "the settlement is not chosen", "ROLE-001 has no treatment", "the rate set for the client is not chosen",
        "no price is computed yet", "`Valid until` is empty", "the topic payment has no data",
        "the seller has no name", "the client has no name", "`owner` in the header",
        "the finished file was not looked at yet")]
    assert order == sorted(order), status
    assert "| failed |" not in status
    offers.nothing_leaks(1)


def test_a_hand_edit_of_the_private_file_renews_the_seal_of_a_draft(offers):
    _filled(offers)
    file = private_path(offers.root, "shop", 1)
    text = file.read_text(encoding="utf-8")
    write(file, text.replace(f"reserve: '{RESERVE}'", "reserve: '23'"))
    before = offers.private().prices
    said = offers.offer("status")
    assert "changed by hand" in said
    assert offers.private().prices != before
    assert "changed by hand" not in offers.offer("status")
    assert "does not match" not in offers.offer("check", code=2)


def test_revise_does_not_seal_a_sent_draft_again(offers):
    _filled(offers)
    file = private_path(offers.root, "shop", 1)
    write(file, file.read_text(encoding="utf-8").replace(f"reserve: '{RESERVE}'", "reserve: '23'"))
    before = offers.path().read_bytes(), file.read_bytes()
    assert "does not match the seal" in offers.offer("revise", "--sent", "yes", code=1)
    assert (offers.path().read_bytes(), file.read_bytes()) == before


def test_a_hand_edit_of_an_approved_offer_is_reported_and_not_sealed(offers):
    _filled(offers)
    offers.owner_and_sources()
    offers.agreed("look", "--slug", "shop")
    offers.approve_offer()
    before = offers.path().read_bytes()
    file = private_path(offers.root, "shop", 1)
    write(file, file.read_text(encoding="utf-8").replace(f"reserve: '{RESERVE}'", "reserve: '23'"))
    assert "no longer matches" in offers.offer("status", code=2)
    assert offers.path().read_bytes() == before


def test_letterhead_is_copied_recorded_and_sealed(offers, tmp_path):
    _filled(offers)
    document = docx.Document()
    document.sections[0].header.paragraphs[0].text = "Example letter paper"
    source = tmp_path / "paper.docx"
    document.save(str(source))
    assert "letterhead" in offers.offer("letterhead", "--from", str(source))
    assert offers.private().letterhead
    offers.owner_and_sources()
    offers.agreed("look", "--slug", "shop")
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    before = offers.private().letterhead
    offers.offer("letterhead", "--from", str(tmp_path / "notes.txt"), code=1)
    assert offers.private().letterhead == before


def test_refresh_takes_a_newer_round_and_names_what_needs_an_answer(offers):
    _filled(offers)
    extra = "| WI-005 | Search | build | first | REQ-005 | S-001 |"
    write_estimate(offers.root, 2, items=[*ITEMS, extra],
                   effort=[*EFFORT, "| SPEC-developer | WI-005 | 1 / 2 / 3 | hand |  | proposed |  |"], costs=COSTS)
    said = offers.offer("refresh", code=2)
    assert "WI-005" in said and "not computed" in said
    offers.offer("place", "--items", "WI-005", "--stage", "1")
    offers.offer("refresh")


def test_an_amount_in_a_remembered_term_is_not_shown(offers):
    _created(offers)
    offers.offer("party", "--who", "seller", "--name", SELLER[0])
    write(offers.root / ".zavisha" / "estimate" / "offer-terms.yml",
          f"payment: {NAMED} PLN at once\ndates: 'by {SELLER[0]}'\nwarranty: 'a share of {RESERVE}0 days'\n")
    said = offers.offer("terms list")
    assert NAMED not in said and SELLER[0] not in said
    assert "a share of 170 days" in said


@pytest.mark.parametrize("args", [
    ("price", "--reserve", "12.500"),
    ("price", "--own-total", f"{NAMED} PLN"),
    ("price", "--own-stage", NAMED),
    ("amount", "--name", NAMED, "--value", "1"),
    ("party", "--who", SELLER[0], "--name", "x"),
    ("party", "--who", "client"),
    ("settings", "--offer-date", NAMED),
    ("settings", "--settlement", NAMED),
    ("terms set", "--term", NAMED),
    ("changes", "--cause", NAMED),
    ("treat", "--item", "ROLE-001", "--treatment", SELLER[0]),
    ("check", "--round", "0"),
    ("price", "--reserv", "1"),
    ("unknown",),
])
def test_wrong_arguments_are_refused_without_their_values(offers, args):
    _created(offers)
    before = offers.path().read_bytes(), private_path(offers.root, "shop", 1).read_bytes()
    code, output = offers.process(*args[:1][0].split(), "--slug", "shop", *args[1:], "--root", str(offers.root))
    assert code in (1, 2), output
    assert NAMED not in output and SELLER[0] not in output and "12.500" not in output
    assert (offers.path().read_bytes(), private_path(offers.root, "shop", 1).read_bytes()) == before


def test_an_offer_that_is_not_there(offers):
    for args in (("status",), ("price",), ("export",), ("look",)):
        offers.offer(*args, code=1)
    offers.run("status", "--slug", "../..", code=1)
