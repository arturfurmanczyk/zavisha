import importlib.util
from datetime import date
from pathlib import Path

import pytest

from zavisha_core.artifact import SECTION_RE
from zavisha_core.estimate_new import create_cost_case, create_estimate
from zavisha_core.estimate_spec import ESTIMATE_ARTIFACTS, KINDS, ROUND_SECTIONS, Estimate, load_estimate
from zavisha_core.i18n import lint_i18n
from zavisha_core.paths import DEFAULT_I18N_DIR
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "estimate" / "templates" / "estimate"
NOW = date(2026, 12, 23)


def make_project(tmp_path, language="en"):
    root = tmp_path / "project"
    (root / ".zavisha").mkdir(parents=True)
    (root / ".zavisha" / "config.yml").write_text(f"language: {language}\n", encoding="utf-8")
    return root


def new_estimate(root, slug="Portal", **kwargs):
    values = {"estimated": "Customer portal", "currency": "PLN", **kwargs}
    return create_estimate(root, slug, TEMPLATES, NOW, **values)


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}


def sections(path):
    return [m.group(1) for m in SECTION_RE.finditer(path.read_text(encoding="utf-8"))]


def assert_passed(results):
    assert all(r.status is CheckStatus.PASSED for r in results), results


def assert_refused(results, check_id):
    assert [(r.check_id, r.status) for r in results] == [(check_id, CheckStatus.FAILED)]


# AC-3
@pytest.mark.parametrize("name", ["estimate", "cost-case"])
def test_ac3_template_has_every_section_in_order(name):
    expected = list(ESTIMATE_ARTIFACTS[name].sections)
    expected[-1:-1] = ROUND_SECTIONS[name]
    assert sections(TEMPLATES / f"{name}.md") == expected
    assert "\u2014" not in (TEMPLATES / f"{name}.md").read_text(encoding="utf-8")


# AC-3
@pytest.mark.parametrize("language, title, heading", [
    ("en", "# Effort estimate", "## Work items"),
    ("pl", "# Oszacowanie pracochłonności", "## Elementy prac"),
])
def test_ac3_create_estimate(tmp_path, language, title, heading):
    root = make_project(tmp_path, language)
    path, results = new_estimate(root)
    assert_passed(results)
    assert path == root / "knowledge" / "estimates" / "portal" / "estimate-r1.md"
    text = path.read_text(encoding="utf-8")
    assert title in text and heading in text
    assert "date: 2026-12-23\n" in text
    assert b"\r\n" not in path.read_bytes()
    assert sections(path) == list(ESTIMATE_ARTIFACTS["estimate"].sections)
    estimate = load_estimate(path)
    assert isinstance(estimate, Estimate)
    assert estimate.context == {"Estimated": "Customer portal", "Round": "1", "Currency": "PLN", "Amounts": "net",
                                "Running years": "3", "Hours per day": "8", "Way of working": "", "Rate set": ""}
    assert [c.kind for c in estimate.coverage] == list(KINDS)
    assert all(c.items == () and c.reason == "" for c in estimate.coverage)
    assert estimate.items == estimate.effort == estimate.costs == estimate.not_estimated == estimate.totals == []
    index = (root / "knowledge" / "index.md").read_text(encoding="utf-8")
    assert "estimates/portal/estimate-r1.md" in index


# AC-3
def test_ac3_user_values_stay_in_their_cells(tmp_path):
    root = make_project(tmp_path)
    path, results = new_estimate(root, estimated="A | B\r\nand C", way_of_working="pairs\nwith \\1 review",
                                 amounts="gross", running_years=5, hours_per_day=7)
    assert_passed(results)
    context = load_estimate(path).context
    assert context["Estimated"] == "A | B and C"
    assert context["Way of working"] == "pairs with \\1 review"
    assert (context["Amounts"], context["Running years"], context["Hours per day"]) == ("gross", "5", "7")


# AC-3
@pytest.mark.parametrize("slug, currency", [("", "PLN"), ("!!!", "PLN"), ("portal", "pln"), ("portal", "PL"),
                                            ("portal", "PLNN"), ("portal", "")])
def test_ac3_estimate_refused_for_wrong_input(tmp_path, slug, currency):
    root = make_project(tmp_path)
    before = snapshot(root)
    _path, results = new_estimate(root, slug, currency=currency)
    assert_refused(results, "estimate.create")
    assert snapshot(root) == before


# AC-3
@pytest.mark.parametrize("existing", ["estimate-r1.md", "estimate-r2.md"])
def test_ac3_estimate_refused_when_a_round_exists(tmp_path, existing):
    root = make_project(tmp_path)
    folder = root / "knowledge" / "estimates" / "portal"
    folder.mkdir(parents=True)
    (folder / existing).write_text("kept\n", encoding="utf-8")
    before = snapshot(root)
    _path, results = new_estimate(root)
    assert_refused(results, "estimate.create")
    assert snapshot(root) == before


# AC-3
@pytest.mark.parametrize("language, title, heading", [
    ("en", "# Cost case", "## Changes since the last round"),
    ("pl", "# Uzasadnienie kosztów", "## Zmiany od poprzedniej rundy"),
])
def test_ac3_create_cost_case(tmp_path, language, title, heading):
    root = make_project(tmp_path, language)
    estimate, _results = new_estimate(root)
    path, results = create_cost_case(root, "Portal", 1, TEMPLATES, NOW)
    assert_passed(results)
    assert path == estimate.with_name("cost-case-r1.md")
    text = path.read_text(encoding="utf-8")
    assert title in text and heading not in text
    assert "estimate: estimate-r1.md\n" in text
    assert 'estimate_digest: ""\n' in text
    assert sections(path) == list(ESTIMATE_ARTIFACTS["cost-case"].sections)

    estimate.with_name("estimate-r2.md").write_bytes(estimate.read_bytes())
    second, results = create_cost_case(root, "portal", 2, TEMPLATES, NOW)
    assert_passed(results)
    text = second.read_text(encoding="utf-8")
    assert heading in text and "estimate: estimate-r2.md\n" in text
    assert sections(second)[-2:] == ["round-changes", "open-questions"]
    index = (root / "knowledge" / "index.md").read_text(encoding="utf-8")
    assert "estimates/portal/cost-case-r1.md" in index and "estimates/portal/cost-case-r2.md" in index


# AC-3
@pytest.mark.parametrize("slug, round_number", [("portal", 2), ("other", 1), ("", 1), ("portal", 0)])
def test_ac3_cost_case_refused_without_its_estimate(tmp_path, slug, round_number):
    root = make_project(tmp_path)
    new_estimate(root)
    before = snapshot(root)
    _path, results = create_cost_case(root, slug, round_number, TEMPLATES, NOW)
    assert_refused(results, "cost-case.create")
    assert snapshot(root) == before


# AC-3
def test_ac3_cost_case_is_not_overwritten(tmp_path):
    root = make_project(tmp_path)
    new_estimate(root)
    create_cost_case(root, "portal", 1, TEMPLATES, NOW)
    before = snapshot(root)
    _path, results = create_cost_case(root, "portal", 1, TEMPLATES, NOW)
    assert_refused(results, "cost-case.create")
    assert snapshot(root) == before


# AC-3
def test_ac3_i18n_lint_passes_with_the_estimate_templates():
    spec = importlib.util.spec_from_file_location("check_all", REPO / "scripts" / "check_all.py")
    check_all = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check_all)
    assert TEMPLATES in check_all.I18N_TEMPLATE_DIRS
    results = lint_i18n(check_all.I18N_TEMPLATE_DIRS, DEFAULT_I18N_DIR)
    assert results
    assert [r for r in results if r.status is CheckStatus.FAILED] == []


def test_a_slug_taken_by_the_requests_is_refused(tmp_path):
    root = make_project(tmp_path)
    before = snapshot(root)
    path, results = new_estimate(root, slug="RFP")
    assert_refused(results, "estimate.create")
    assert "requests for proposal" in results[0].message
    assert snapshot(root) == before

def test_a_slug_taken_by_the_offers_is_refused(tmp_path):
    root = make_project(tmp_path)
    before = snapshot(root)
    _path, results = new_estimate(root, slug="Offer")
    assert_refused(results, "estimate.create")
    assert "offers" in results[0].message
    assert snapshot(root) == before
