"""The offer to a client: template, reading one version and its source estimate. All names and numbers are made up."""
import importlib.util
import re
from pathlib import Path

import pytest

from zavisha_core.commercial_terms import topics
from zavisha_core.estimate_spec import PRIVATE_CALCULATION, Estimate
from zavisha_core.i18n import EN_TERMS, lint_i18n, text
from zavisha_core.offer_paths import is_offer_path, offer_files, offer_round
from zavisha_core.offer_spec import (AI_ANSWERS, COST_TREATMENTS, LEFT_OUT, OFFER_TYPE, OFFERS_REL, ROLE_TREATMENTS,
                                     SETTLEMENTS, STAGE_KINDS, Offer, all_offers, load_offer, source_estimate)
from zavisha_core.paths import DEFAULT_I18N_DIR
from zavisha_core.results import CheckResult, CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATE = REPO / "plugins" / "estimate" / "templates" / "offer" / "offer.md"

SECTIONS = ["context", "need", "stages", "scope", "price", "client-part", "excluded", "assumptions", "terms",
            "treatments", "changes", "open-questions"]
TERM_KEYS = [t.key for t in topics("en", request=False) if t.key != "ai"] + ["other"]

CONTEXT = {"Title": "Example shop", "Scenario": "main", "Settlement": "fixed-price", "Currency": "PLN",
           "Amounts": "net", "Rate set": "client-2027", "Client rates confirmed": "yes",
           "Offer date": "2027-02-01", "Valid until": "2027-03-01", "AI": "not used in this scenario"}
FILLED_ROWS = {
    "stages": ["| 1 | First release | once |", "| 2 | Care | Yearly |"],
    "scope": ["| 1 | Buyers place orders | WI-001, WI-002 |", "| 2 | Help after the start | none |"],
    "treatments": ["| COST-001 | included | 1 |  |", "| ROLE-001 | client |  | proposed: client |",
                   "| WI-003 | left-out |  | Not needed yet |"],
    "changes": ["| asks for less | STK-001 | open | nothing yet | remark |"],
    "open-questions": ["| Q-001 | Who owns the hosting? | TBD | open |"],
}
ESTIMATE_REL = "knowledge/estimates/demo/estimate-r1.md"


def fill(estimate: str = ESTIMATE_REL, context: dict[str, str] | None = None) -> str:
    """The template with its context values, the estimate and every placeholder row replaced."""
    content = TEMPLATE.read_text(encoding="utf-8")
    content = content.replace('estimate: ""', f'estimate: "{estimate}"')
    for field, value in (context or CONTEXT).items():
        content, count = re.subn(rf"^\| {re.escape(field)} \|[^|\n]*\|$", f"| {field} | {value} |", content, flags=re.M)
        assert count == 1, field
    lines, section, done = [], None, set()
    for line in content.split("\n"):
        marker = re.search(r"section: ([a-z-]+)", line)
        if marker:
            section = marker.group(1)
        if section in FILLED_ROWS and line.startswith("|") and ("<" in line or "-NNN" in line):
            if section not in done:
                lines += FILLED_ROWS[section]
                done.add(section)
            continue
        lines.append(line)
    assert done == set(FILLED_ROWS)
    return "\n".join(lines)


def write(root: Path, content: str, slug: str = "shop", number: int = 1) -> Path:
    path = root / "knowledge" / "offers" / slug / f"offer-r{number}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))
    return path


def loaded(path: Path) -> Offer:
    offer = load_offer(path)
    assert isinstance(offer, Offer), offer
    return offer


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


def write_estimate(root: Path, scenarios: bool = True, basis: str = "") -> Path:
    context = ["| Currency | PLN |", "| Amounts | net |"] + ([f"| Basis | {basis} |"] if basis else [])
    content = "---\nartifact: estimate\ninputs: []\n---\n" + "".join([
        _table("context", "| Field | Value |", context),
        _table("scenarios", "| Scenario | Specialisation | Mode |",
               ["| main | SPEC-developer | native |", "| by hand | SPEC-developer | without-ai |"]) if scenarios else "",
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |",
               ["| WI-001 | Order form | build | first | REQ-001 | S-001 |"]),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |",
               ["| SPEC-developer+native | WI-001 | 1 / 2 / 3 | fast |  | proposed |  |",
                "| SPEC-developer | WI-001 | 10 / 20 / 30 | hand |  | proposed |  |"]),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source | Scenarios |",
               ["| COST-001 | Agents | one-off | first | 100 | 100 | 100 | price | main |",
                "| COST-002 | Manual | one-off | first | 7 | 7 | 7 | price | by hand |"]),
    ])
    path = root / ESTIMATE_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))
    return path


# OFF-AC-10
def test_template_has_the_twelve_sections_in_order():
    content = TEMPLATE.read_text(encoding="utf-8")
    assert re.findall(r"<!--\s*section:\s*([a-z-]+)", content) == SECTIONS
    assert "\u2014" not in content
    assert OFFER_TYPE.sections == tuple(s for s in SECTIONS if s != "changes")
    assert OFFER_TYPE.path_pattern == "offers/{slug}/offer-r{round}.md"
    assert OFFERS_REL == "knowledge/offers"


def test_template_frontmatter_and_columns():
    content = TEMPLATE.read_text(encoding="utf-8")
    for line in ('artifact: offer', 'estimate: ""', 'estimate_digest: ""', 'pricing_seal: ""'):
        assert f"\n{line}\n" in content, line
    for header in ("| Field | Value |", "| Stage | Name | Kind |", "| Stage | Result | Covers |", "| Topic | Text |",
                   "| Item | Treatment | Stage | Reason |",
                   "| What the client said | Role | Outcome | What changed | Cause |"):
        assert header in content, header


# OFF-AC-19
def test_template_loads_after_filling(tmp_path):
    offer = loaded(write(tmp_path, fill()))
    assert offer.context == CONTEXT
    assert (offer.round, offer.settlement) == (1, "fixed-price")
    assert offer.estimate_path == (tmp_path / ESTIMATE_REL).resolve()
    assert [(s.number, s.name, s.kind) for s in offer.stages] == [("1", "First release", "once"),
                                                                 ("2", "Care", "yearly")]
    assert [(r.stage, r.text, r.covers) for r in offer.results] == [
        ("1", "Buyers place orders", ("WI-001", "WI-002")), ("2", "Help after the start", ())]
    assert [t.topic for t in offer.terms] == TERM_KEYS
    assert {t.text for t in offer.terms} == {"no data"}
    assert [(t.item, t.treatment, t.stage, t.reason) for t in offer.treatments] == [
        ("COST-001", "included", "1", ""), ("ROLE-001", "client", "", "proposed: client"),
        ("WI-003", LEFT_OUT, "", "Not needed yet")]
    assert all(row.line > 0 for row in (offer.stages[0], offer.results[0], offer.terms[0], offer.treatments[0]))


def test_an_unfilled_setting_is_empty(tmp_path):
    offer = loaded(write(tmp_path, fill(context={"Title": "Example shop"})))
    assert offer.settlement == ""
    assert offer.context["Settlement"] == ""


def test_constants():
    assert SETTLEMENTS == ("fixed-price", "time-and-material")
    assert STAGE_KINDS == ("once", "yearly")
    assert COST_TREATMENTS == ("included", "passed-on", "client-pays", "internal")
    assert ROLE_TREATMENTS == ("ours", "client")
    assert LEFT_OUT == "left-out"
    assert AI_ANSWERS == ("yes", "no", "not used in this scenario")


def test_unknown_settlement_names_the_line(tmp_path):
    content = fill().replace("| Settlement | fixed-price |", "| Settlement | per-day |")
    path = write(tmp_path, content)
    line = next(n for n, row in enumerate(content.split("\n"), 1) if "per-day" in row)
    result = load_offer(path)
    assert isinstance(result, CheckResult)
    assert (result.check_id, result.status) == ("offer.format", CheckStatus.ERROR)
    assert result.location == f"{path}:{line}"


@pytest.mark.parametrize("estimate", ["../x.md", "knowledge/../../x.md", "C:/x.md", "/x.md", ""])
def test_estimate_outside_the_project_is_refused(tmp_path, estimate):
    result = load_offer(write(tmp_path / "project", fill(estimate)))
    assert isinstance(result, CheckResult)
    assert (result.check_id, result.status) == ("offer.format", CheckStatus.ERROR)


def test_broken_files_give_a_result(tmp_path):
    missing = load_offer(write(tmp_path, fill().replace("| Item | Treatment | Stage | Reason |",
                                                        "| Item | Treatment | Stage |")))
    assert isinstance(missing, CheckResult) and missing.check_id == "offer.format" and "Reason" in missing.message
    other = load_offer(write(tmp_path, fill().replace("artifact: offer", "artifact: estimate"), "other"))
    assert isinstance(other, CheckResult) and other.check_id == "offer.format"
    assert isinstance(load_offer(tmp_path / "knowledge" / "offers" / "none" / "offer-r1.md"), CheckResult)
    elsewhere = tmp_path / "offer-r1.md"
    elsewhere.write_bytes(fill().encode("utf-8"))
    assert isinstance(load_offer(elsewhere), CheckResult)


def test_all_offers_by_slug_and_number(tmp_path):
    assert all_offers(tmp_path) == []
    for slug, number in (("shop", 10), ("shop", 2), ("app", 1)):
        write(tmp_path, fill(), slug, number)
    write(tmp_path, "broken", "zoo")
    found = all_offers(tmp_path)
    assert [(o.path.parent.name, o.path.name) for o in found[:3]] == [
        ("app", "offer-r1.md"), ("shop", "offer-r2.md"), ("shop", "offer-r10.md")]
    assert isinstance(found[3], CheckResult)


def test_offer_paths(tmp_path):
    assert offer_round(Path("offer-r12.md")) == 12
    assert offer_round(Path("offer-r0.md")) is None
    assert offer_round(Path("estimate-r1.md")) is None
    assert is_offer_path(Path("x/knowledge/offers/shop/offer-r1.md"))
    assert not is_offer_path(Path("x/knowledge/offers/shop/notes.md"))
    assert not is_offer_path(Path("x/knowledge/offers/offer-r1.md"))
    assert not is_offer_path(Path("x/knowledge/estimates/shop/offer-r1.md"))
    for number in (10, 2):
        write(tmp_path, "x", number=number)
    folder = tmp_path / "knowledge" / "offers" / "shop"
    (folder / "notes.md").write_bytes(b"x")
    assert list(offer_files(folder)) == [2, 10]
    assert offer_files(folder / "missing") == {}


# OFF-AC-2
def test_scenario_view(tmp_path):
    write_estimate(tmp_path)
    offer = loaded(write(tmp_path, fill(context={**CONTEXT, "Scenario": "by hand"})))
    est = source_estimate(offer)
    assert isinstance(est, Estimate), est
    assert [row.role for row in est.effort] == ["SPEC-developer"]
    assert [cost.id for cost in est.costs] == ["COST-002"]


def test_scenario_that_is_unknown_or_not_named_is_refused(tmp_path):
    write_estimate(tmp_path)
    for name in ("third", ""):
        offer = loaded(write(tmp_path, fill(context={**CONTEXT, "Scenario": name})))
        result = source_estimate(offer)
        assert isinstance(result, CheckResult), name
        assert (result.check_id, result.status) == ("offer.source", CheckStatus.FAILED)


def test_estimate_without_scenarios_needs_no_name(tmp_path):
    write_estimate(tmp_path, scenarios=False)
    offer = loaded(write(tmp_path, fill(context={**CONTEXT, "Scenario": ""})))
    assert isinstance(source_estimate(offer), Estimate)


def test_missing_estimate_gives_a_result(tmp_path):
    result = source_estimate(loaded(write(tmp_path, fill())))
    assert isinstance(result, CheckResult)
    assert (result.check_id, result.status) == ("offer.source", CheckStatus.FAILED)


# OFF-AC-1
def test_past_work_is_refused(tmp_path):
    write_estimate(tmp_path, scenarios=False, basis="past work")
    result = source_estimate(loaded(write(tmp_path, fill())))
    assert isinstance(result, CheckResult)
    assert (result.check_id, result.status, result.message) == ("offer.source", CheckStatus.FAILED,
                                                                PRIVATE_CALCULATION)


def _check_all():
    spec = importlib.util.spec_from_file_location("check_all", REPO / "scripts" / "check_all.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_i18n_lint_passes_with_the_offer_template():
    check_all = _check_all()
    assert TEMPLATE.parent in check_all.I18N_TEMPLATE_DIRS
    results = lint_i18n(check_all.I18N_TEMPLATE_DIRS, DEFAULT_I18N_DIR)
    assert [r for r in results if r.status is CheckStatus.FAILED] == []


PLACEHOLDERS = re.compile(r"\{[a-z_]+\}")


# OFF-AC-10
def test_every_offer_string_has_polish_with_the_same_placeholders():
    keys = [k for k in EN_TERMS if k.startswith("offer.")]
    assert len(keys) > 80
    for key in keys:
        english, polish = EN_TERMS[key], text(key, "pl")
        assert polish.strip() and "\u2014" not in polish + english, key
        assert sorted(PLACEHOLDERS.findall(english)) == sorted(PLACEHOLDERS.findall(polish)), key


def test_fixed_sentences_of_the_design():
    assert text("offer.docx.forecast", "en") == "This is a forecast. Hours really worked are billed."
    assert text("offer.docx.forecast", "pl") == ("To jest prognoza. Rozliczane są godziny faktycznie "
                                                 "przepracowane.")
    assert text("offer.docx.ai", "en") == ("Part of the work is done with AI tools. A person checks the result and "
                                           "answers for it.")
    assert text("offer.docx.ai", "pl") == ("Część prac powstaje z pomocą narzędzi AI. Wynik sprawdza człowiek i to "
                                           "on za niego odpowiada.")
    assert text("offer.docx.replaces", "en") == "Version {number}, replaces version {old} of {date}"
    assert text("offer.docx.included", "en") == "included in the price"
    assert text("offer.docx.to_be_filled", "en") == "to be filled in"
    assert text("offer.draft_prefix", "en") == "DRAFT-"
    assert text("offer.draft_prefix", "pl") == "ROBOCZE-"


# OFF-AC-11
def test_words_to_ask_about():
    english = [w.strip() for w in text("offer.asked_words", "en").split(",")]
    polish = [w.strip() for w in text("offer.asked_words", "pl").split(",")]
    assert {"margin", "markup", "reserve", "contingency", "internal"} <= set(english)
    assert {"marża", "marży", "marżę", "narzut", "rezerwa", "rezerwy", "rezerwę", "wewnętrzny", "wewnętrzne",
            "wewnętrznych"} <= set(polish)
    for words in (english, polish):
        assert all(w and " " not in w for w in words) and len(set(words)) == len(words)
