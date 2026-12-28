"""Creating an offer from an approved estimate. All names, ids and numbers are made up."""
import subprocess
from datetime import date
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact
from zavisha_core.commercial_terms import topics
from zavisha_core.estimate_digest import content_digest, set_meta
from zavisha_core.estimate_spec import PRIVATE_CALCULATION
from zavisha_core.offer_new import create_offer
from zavisha_core.offer_private import load_private, private_path, seal
from zavisha_core.offer_spec import load_offer
from zavisha_core.offer_terms import remember_terms
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "estimate" / "templates" / "offer"
NOW = date(2027, 2, 1)
IGNORE = ".zavisha/estimate/\nexports/estimates/\n"
AI_ROWS = ["| SPEC-developer+native | WI-001 | 1 / 2 / 3 | fast |  | proposed |  |"]


@pytest.fixture(autouse=True)
def no_outer_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


ITEMS = ["| WI-001 | Order form | build | first | REQ-001 | S-001 |",
         "| WI-002 | Reports | build | later | REQ-002 | S-001 |",
         "| WI-003 | Care after the start | maintenance | first | REQ-003 | S-001 |",
         "| WI-004 | Acceptance tests by your staff | business-time | first | REQ-004 | S-001 |"]
EFFORT = ["| SPEC-developer | WI-001 | 10 / 20 / 30 | hand |  | proposed |  |",
          "| SPEC-developer | WI-002 | 10 / 20 / 30 | hand |  | proposed |  |",
          "| SPEC-developer | WI-003 | 1 / 2 / 3 | hand |  | proposed |  |",
          "| ROLE-001 | WI-004 | 1 / 2 / 3 | hand |  | proposed |  |",
          "| ROLE-002 | WI-001 | 1 / 2 / 3 | hand |  | proposed |  |"]
COSTS = ["| COST-001 | Hosting of the test server | one-off | first | 100 | 200 | 300 | price |",
         "| COST-002 | Monthly tool licence | yearly | first | 10 | 20 | 30 | price |",
         "| COST-003 | Store account | one-off | first | no data | no data | no data | none |"]


def make_project(tmp_path: Path, language: str = "en") -> Path:
    root = tmp_path / "p"
    root.mkdir()
    subprocess.run(["git", "-C", str(root), "init"], check=True, capture_output=True)
    (root / ".gitignore").write_bytes(IGNORE.encode("utf-8"))
    (root / ".zavisha").mkdir()
    (root / ".zavisha" / "config.yml").write_bytes(f"language: {language}\n".encode("utf-8"))
    return root


def write_estimate(root: Path, round_number: int = 1, *, slug: str = "portal", approved: bool = True,
                   items: list[str] = ITEMS, effort: list[str] = EFFORT, costs: list[str] = COSTS,
                   scenarios: list[str] | None = None, basis: str = "", currency: str = "PLN",
                   rate_set: str = "") -> Path:
    context = [f"| Currency | {currency} |", "| Amounts | net |", f"| Rate set | {rate_set} |"]
    context += [f"| Basis | {basis} |"] if basis else []
    content = "---\nartifact: estimate\ninputs: []\nstatus: draft\n---\n" + "".join([
        _table("context", "| Field | Value |", context),
        _table("scenarios", "| Scenario | Specialisation | Mode |", scenarios) if scenarios else "",
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |", items),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |", effort),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source |", costs),
    ])
    path = root / "knowledge" / "estimates" / slug / f"estimate-r{round_number}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))
    if approved:
        approve(path)
    return path


def approve(path: Path) -> None:
    text = set_meta(path.read_bytes().decode("utf-8"), "status", "approved")
    path.write_bytes(text.encode("utf-8"))
    digest = content_digest(parse_artifact(path))
    path.write_bytes(set_meta(text, "digest", f'"{digest}"').encode("utf-8"))


def create(root: Path, **extra):
    arguments = {"title": "Customer portal", **extra}
    return create_offer(root, "portal", arguments.pop("slug", "shop"), TEMPLATES, NOW, **arguments)


def passed(results):
    assert all(r.status is CheckStatus.PASSED for r in results), results


def refused(results, fragment: str = "") -> str:
    message = " ".join(r.message for r in results if r.status is not CheckStatus.PASSED)
    assert message and fragment in message, results
    return message


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*")
            if p.is_file() and ".git" not in p.relative_to(root).parts}


# OFF-AC-1
def test_creates_offer_and_private_file(tmp_path):
    root = make_project(tmp_path)
    estimate = write_estimate(root)
    path, results = create(root)
    passed(results)
    assert path == root / "knowledge" / "offers" / "shop" / "offer-r1.md"
    offer = load_offer(path)
    private = load_private(root, "shop", 1)
    assert offer.art.meta["estimate"] == "knowledge/estimates/portal/estimate-r1.md"
    assert offer.art.meta["estimate_digest"] == parse_artifact(estimate).meta["digest"]
    assert offer.art.meta["pricing_seal"] == seal(private)
    assert offer.art.meta["status"] == "draft"
    assert offer.context["Title"] == "Customer portal"
    assert offer.context["Scenario"] == "main"
    assert (offer.context["Currency"], offer.context["Amounts"]) == ("PLN", "net")
    assert offer.context["AI"] == "not used in this scenario"
    assert offer.context["Settlement"] == offer.context["Offer date"] == ""
    assert "section: changes" not in path.read_text(encoding="utf-8")
    assert "offers/shop/offer-r1.md" in (root / "knowledge" / "index.md").read_text(encoding="utf-8")


# OFF-AC-2
def test_proposes_stages_scope_and_open_treatments(tmp_path):
    root = make_project(tmp_path)
    write_estimate(root)
    offer = load_offer(create(root)[0])
    assert [(s.number, s.name, s.kind) for s in offer.stages] == [
        ("1", "First release", "once"), ("2", "Later", "once"), ("3", "Yearly maintenance", "yearly")]
    assert [(r.stage, r.text, r.covers) for r in offer.results] == [
        ("1", "Order form", ("WI-001",)), ("2", "Reports", ("WI-002",)),
        ("3", "Care after the start", ("WI-003",)), ("1", "Acceptance tests by your staff", ("WI-004",))]
    assert [(t.item, t.treatment, t.stage, t.reason) for t in offer.treatments] == [
        ("COST-001", "", "", ""), ("COST-002", "", "", ""), ("COST-003", "", "", ""),
        ("ROLE-001", "", "", "proposed: client"), ("ROLE-002", "", "", "")]
    keys = [t.key for t in topics("en", request=False) if t.key != "ai"] + ["other"]
    assert [(t.topic, t.text) for t in offer.terms] == [(key, "no data") for key in keys]


def test_no_later_stage_without_later_work(tmp_path):
    root = make_project(tmp_path)
    write_estimate(root, items=ITEMS[:1], effort=EFFORT[:1], costs=[])
    offer = load_offer(create(root)[0])
    assert [s.number for s in offer.stages] == ["1"]
    assert offer.treatments == []


def test_polish_project(tmp_path):
    root = make_project(tmp_path, "pl")
    write_estimate(root)
    offer = load_offer(create(root)[0])
    assert offer.stages[0].name == "Pierwsze wydanie"


def test_remembered_terms_are_not_written(tmp_path):
    root = make_project(tmp_path)
    write_estimate(root)
    passed(remember_terms(root, {"payment": "Payable within 14 days."}))
    offer = load_offer(create(root)[0])
    assert {t.text for t in offer.terms} == {"no data"}


def test_scenario_with_ai_leaves_the_answer_open(tmp_path):
    root = make_project(tmp_path)
    write_estimate(root, effort=AI_ROWS, items=ITEMS[:1], costs=[],
                   scenarios=["| main | SPEC-developer | native |", "| by hand | SPEC-developer | without-ai |"])
    offer = load_offer(create(root, scenario="main")[0])
    assert (offer.context["Scenario"], offer.context["AI"]) == ("main", "")


def test_several_scenarios_need_a_name(tmp_path):
    root = make_project(tmp_path)
    write_estimate(root, scenarios=["| main | SPEC-developer | without-ai |", "| by hand | SPEC-developer | ai |"])
    before = snapshot(root)
    message = refused(create(root)[1])
    assert "main" in message and "by hand" in message
    refused(create(root, scenario="third")[1])
    assert snapshot(root) == before


# OFF-AC-1
def test_newest_round_must_be_approved_even_if_an_older_one_is(tmp_path):
    root = make_project(tmp_path)
    write_estimate(root, 1)
    write_estimate(root, 2, approved=False)
    before = snapshot(root)
    refused(create(root)[1], "estimate-r2")
    assert snapshot(root) == before


# OFF-AC-1
def test_changed_approved_round_is_refused(tmp_path):
    root = make_project(tmp_path)
    path = write_estimate(root)
    path.write_bytes(path.read_bytes().replace(b"Order form", b"Order page"))
    refused(create(root)[1], "digest")


# OFF-AC-1
def test_past_work_is_refused(tmp_path):
    root = make_project(tmp_path)
    write_estimate(root, basis="past work")
    refused(create(root)[1], PRIVATE_CALCULATION)


def test_missing_estimate_title_and_slug(tmp_path):
    root = make_project(tmp_path)
    refused(create(root)[1], "no estimate")
    write_estimate(root)
    refused(create(root, title="  ")[1], "title")
    refused(create(root, slug="!!!")[1])


def test_existing_offer_is_not_overwritten(tmp_path):
    root = make_project(tmp_path)
    write_estimate(root)
    passed(create(root)[1])
    before = snapshot(root)
    refused(create(root)[1], "already exists")
    assert snapshot(root) == before


def test_a_private_file_without_an_offer_is_not_overwritten(tmp_path):
    root = make_project(tmp_path)
    write_estimate(root)
    private = private_path(root, "shop", 1)
    private.parent.mkdir(parents=True)
    private.write_bytes(b"kept\n")
    refused(create(root)[1], "private file")
    assert private.read_bytes() == b"kept\n"
    assert not (root / "knowledge" / "offers").exists()


def test_no_offer_when_git_does_not_ignore_the_private_file(tmp_path):
    root = make_project(tmp_path)
    write_estimate(root)
    (root / ".gitignore").write_bytes(b"")
    before = snapshot(root)
    refused(create(root)[1])
    assert snapshot(root) == before


def test_no_private_file_when_the_offer_cannot_be_written(tmp_path, monkeypatch):
    root = make_project(tmp_path)
    write_estimate(root)
    before = snapshot(root)

    def broken(*_args):
        raise OSError("disk full")

    monkeypatch.setattr("zavisha_core.offer_new._add_to_index", broken)
    refused(create(root)[1])
    assert snapshot(root) == before
