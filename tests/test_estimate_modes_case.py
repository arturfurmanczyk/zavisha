from __future__ import annotations

import datetime as dt
from decimal import Decimal
from pathlib import Path

from zavisha_core.artifact import parse_artifact, parse_text
from zavisha_core.estimate_checks import check_estimate_artifact
from zavisha_core.estimate_cost_case import computed_sections, refresh
from zavisha_core.estimate_docx import build_document
from zavisha_core.estimate_rates import RateSet
from zavisha_core.estimate_spec import load_estimate
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.work_log_fit import fit, from_estimate

ITEM = "| WI-001 | Order form | build | first | REQ-001 | S-001 |"
HAND = "| SPEC-developer | WI-001 | 4 / 8 / 12 | depends on form size |  | proposed |  |"
AI = "| SPEC-developer+ai | WI-001 | 2 / 4 / 6 | depends on form size |  | proposed |  |"
NATIVE = "| SPEC-developer+native | WI-001 | 1 / 2 / 3 | depends on form size |  | proposed |  |"
ROLE = "| ROLE-001 | WI-001 | 10 / 20 / 30 | depends on the form |  | proposed |  |"
HAND_LAB = "| SPEC-lab | WI-001 | 4 / 8 / 12 | depends on form size |  | proposed |  |"
MAIN_HAND = "| main | SPEC-developer | without-ai |"
MAIN_AI = "| main | SPEC-developer | ai |"
MAIN_LAB = "| main | SPEC-lab | without-ai |"
FAST_NATIVE = "| fast | SPEC-developer | native |"
OWN_SPEC = 'estimate:\n  extra_specialisations:\n    - id: SPEC-lab\n      name: "Lab engineer"\n'
SECTIONS = ("decision", "cost-options", "range-drivers")
CONTEXT_ROW = "| Running years | 4 |"
PRICED_CONTEXT = "| Running years | 4 |\n| Currency | PLN |\n| Amounts | net |"


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _estimate(root: Path, slug: str, effort: tuple[str, ...], scenarios: tuple[str, ...] = ()) -> Path:
    """An approved estimate of round 1; the scenario rows come first in the file when there are any."""
    parts = [_table("scenarios", "| Scenario | Specialisation | Mode |", list(scenarios))] if scenarios else []
    parts += [
        _table("context", "| Field | Value |", ["| Running years | 4 |"]),
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |", [ITEM]),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |", list(effort)),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source |", []),
        _table("feedback", "| ID | Feedback | Role | Outcome | Reason |", []),
        _table("changes", "| Change | Item | Difference | Unit | Cause |", []),
    ]
    text = "---\nartifact: estimate\nstatus: approved\n---\n" + "".join(parts)
    return _write(root / "knowledge" / "estimates" / slug / "estimate-r1.md", text)


def _priced(root: Path, effort: tuple[str, ...], scenarios: tuple[str, ...] = ()):
    """An approved estimate with its currency and amounts, loaded."""
    path = _estimate(root, "demo", effort, scenarios)
    _write(path, path.read_text(encoding="utf-8").replace(CONTEXT_ROW, PRICED_CONTEXT, 1))
    return load_estimate(path)


def _rates() -> RateSet:
    return RateSet("base", dt.date(2026, 1, 1), "PLN", "net", {"ROLE-001": Decimal("150")})


def _cost_case(root: Path, body: str):
    return parse_text(f"---\nartifact: cost-case\nstatus: draft\n---\n{body}", root / "cost-case-r1.md")


def _case(root: Path, slug: str) -> Path:
    body = "".join(f"<!-- section: {s} -->\n## {s}\n\nWritten by hand: {s}.\n\n" for s in SECTIONS)
    return _write(root / "knowledge" / "estimates" / slug / "cost-case-r1.md",
                  f"---\nartifact: cost-case\nstatus: draft\n---\n{body}")


def _check(root: Path, path: Path) -> list[CheckResult]:
    results = check_estimate_artifact(parse_artifact(path), root, "en")
    return [r for r in results if r.check_id == "cost-case.source"]


# AC-63
def test_scenarios_add_one_modes_line_to_the_options_and_change_nothing_else(tmp_path):
    plain = computed_sections(load_estimate(_estimate(tmp_path, "plain", (HAND,))), "en")
    named = computed_sections(load_estimate(_estimate(tmp_path, "demo", (HAND,), (MAIN_HAND,))), "en")
    assert "Mode of each specialisation" not in "".join(plain.values())
    assert named["cost-options"] == f"{plain['cost-options']}\n\nMode of each specialisation: developer (without AI)."
    assert named["range-drivers"] == plain["range-drivers"]


# AC-63
def test_modes_line_and_drivers_name_only_the_main_scenario(tmp_path):
    est = load_estimate(_estimate(tmp_path, "demo", (AI, NATIVE), (MAIN_AI, FAST_NATIVE)))
    parts = computed_sections(est, "en")
    assert parts["cost-options"].endswith("Mode of each specialisation: developer (with AI's help).")
    assert "AI-Native" not in parts["cost-options"]
    assert "| Hours of own people | 2 / 4 / 6 | 0 |" in parts["cost-options"]
    assert "| WI-001 Order form | depends on form size | SPEC-developer+ai |" in parts["range-drivers"]


# AC-63
def test_a_later_cost_of_another_scenario_adds_no_column(tmp_path):
    path = _estimate(tmp_path, "demo", (AI, NATIVE), (MAIN_AI, FAST_NATIVE))
    old = "| ID | Cost | Kind | Release | Low | Likely | High | Source |\n|---|---|---|---|---|---|---|---|\n"
    text = path.read_text(encoding="utf-8")
    assert old in text
    row = "| COST-001 | Agents | one-off | later | 1 | 2 | 3 | S-001 | {} |\n"
    new = "| ID | Cost | Kind | Release | Low | Likely | High | Source | Scenarios |\n|---|---|---|---|---|---|---|---|---|\n"
    header = {}
    for name in ("fast", "main"):
        _write(path, text.replace(old, new + row.format(name)))
        header[name] = computed_sections(load_estimate(path), "en")["cost-options"].splitlines()[0]
    assert header["main"].count("|") == header["fast"].count("|") + 1


# AC-63
def test_modes_line_names_an_own_specialisation_from_the_project_config(tmp_path):
    _write(tmp_path / ".zavisha" / "config.yml", OWN_SPEC)
    est = load_estimate(_estimate(tmp_path, "demo", (HAND_LAB,), (MAIN_LAB,)))
    assert computed_sections(est, "en")["cost-options"].endswith(
        "Mode of each specialisation: Lab engineer (without AI).")


# AC-63
def test_a_file_outside_the_estimates_folder_names_no_own_specialisation(tmp_path):
    _write(tmp_path / ".zavisha" / "config.yml", OWN_SPEC)
    path = _estimate(tmp_path, "demo", (HAND_LAB,), (MAIN_LAB,))
    loose = tmp_path / "loose" / "estimate-r1.md"
    _write(loose, path.read_text(encoding="utf-8"))
    parts = computed_sections(load_estimate(loose), "en")
    assert parts["cost-options"].endswith("Mode of each specialisation: SPEC-lab.")


# AC-63
def test_cost_case_stays_current_until_another_scenario_is_made_main(tmp_path):
    _estimate(tmp_path, "demo", (AI, NATIVE), (MAIN_AI, FAST_NATIVE))
    path = _case(tmp_path, "demo")
    assert [r.status for r in refresh(path)] == [CheckStatus.PASSED]
    assert [r.status for r in _check(tmp_path, path)] == [CheckStatus.PASSED]
    _estimate(tmp_path, "demo", (AI, NATIVE), (FAST_NATIVE, MAIN_AI))
    statuses = [r.status for r in _check(tmp_path, path)]
    assert statuses and set(statuses) == {CheckStatus.FAILED}


# AC-63
def test_fit_takes_the_hours_of_the_main_scenario_only(tmp_path):
    _estimate(tmp_path, "demo", (AI, NATIVE), (MAIN_AI, FAST_NATIVE))
    works = from_estimate(tmp_path, "demo", None)
    assert isinstance(works, list)
    assert [work.hours.text() for work in works] == ["2 / 4 / 6"]
    assert fit(Decimal(4), works) == [(works[0], "uncertain")]


# AC-63
def test_fit_refuses_an_item_whose_row_of_the_main_scenario_is_missing(tmp_path):
    _estimate(tmp_path, "demo", (NATIVE,), (MAIN_AI, FAST_NATIVE))
    result = from_estimate(tmp_path, "demo", None)
    assert isinstance(result, CheckResult)
    assert result.status is CheckStatus.FAILED
    assert result.message == "WI-001: a row of the main scenario is missing"


# AC-63
def test_missing_row_of_another_scenario_does_not_stop_fit(tmp_path):
    _estimate(tmp_path, "demo", (AI,), (MAIN_AI, FAST_NATIVE))
    works = from_estimate(tmp_path, "demo", ["WI-001"])
    assert isinstance(works, list)
    assert [work.hours.text() for work in works] == ["2 / 4 / 6"]


# AC-63
def test_amount_names_the_effort_codes_of_a_scenario_with_their_mode_word(tmp_path):
    est = _priced(tmp_path, (ROLE, HAND), (MAIN_HAND,))
    document = build_document(_cost_case(tmp_path, "# Cost case\n\n{{money.first.total}}\n"), est, _rates(), "en")
    texts = [p.text for p in document.paragraphs]
    assert any(text.endswith("without: SPEC-developer (developer (without AI))") for text in texts), texts


# AC-63
def test_amount_names_stay_bare_codes_without_scenarios_or_modes(tmp_path):
    est = _priced(tmp_path, (ROLE, HAND))
    document = build_document(_cost_case(tmp_path, "# Cost case\n\n{{money.first.total}}\n"), est, _rates(), "en")
    texts = [p.text for p in document.paragraphs]
    assert any(text.endswith("without: SPEC-developer") for text in texts), texts
