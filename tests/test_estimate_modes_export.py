"""Export of an estimate with scenarios (AC-67): missing rows, a broken table and codes at the general rate."""
from __future__ import annotations

from pathlib import Path

import docx
import openpyxl
import pytest

from test_estimate_export import (CONFIRMED, ESTIMATE, OUT, RATES, SECRET, _names, _project, _refused, _table,
                                  _write)
from test_estimate_past_export import _project as _past_project
from zavisha_core.estimate_export import export
from zavisha_core.estimate_rates import RATES_REL
from zavisha_core.results import CheckResult, CheckStatus

CONFIDENTIAL = "it holds rates and is confidential"
GENERAL = "general rate used for: SPEC-developer+ai"
MAIN_ROW = f"| SPEC-developer | WI-001 | 4 / 8 / 12 | depends on form size {CONFIRMED}"
AI_ROW = "| SPEC-developer+ai | WI-001 | 2 / 4 / 6 | depends on form size | 2 / 4 / 6 | confirmed | ROLE-002 |"


@pytest.fixture(autouse=True)
def no_outer_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def _estimate(complete: bool = True, mode: str = "ai") -> str:
    old = f"| ROLE-001 | WI-001 | 4 / 8 / 12 | depends on form size {CONFIRMED}"
    assert old in ESTIMATE
    rows = f"{MAIN_ROW}\n{AI_ROW}" if complete else MAIN_ROW
    return ESTIMATE.replace(old, rows) + _table("scenarios", "| Scenario | Specialisation | Mode |",
                                                ["| main | SPEC-developer | without-ai |",
                                                 f"| fast | SPEC-developer | {mode} |"])


def _scenario_project(tmp_path: Path, estimate: str, **options) -> Path:
    root = _project(tmp_path, estimate, **options)
    _write(root / RATES_REL, RATES.replace("ROLE-001", "SPEC-developer"))
    return root


def _messages(results: list[CheckResult]) -> list[str]:
    assert [r.status for r in results] == [CheckStatus.PASSED] * len(results), results
    assert SECRET not in repr(results)
    return [r.message for r in results]


# AC-67
def test_ac_67_approved_complete_file_is_no_draft_and_names_the_general_rate(tmp_path):
    root = _scenario_project(tmp_path, _estimate())
    assert _messages(export(root, "demo", 1)) == [
        "cost-case-r1.docx is written", f"estimate-r1.xlsx is written; {CONFIDENTIAL}; {GENERAL}"]
    assert _names(root) == ["cost-case-r1.docx", "estimate-r1.xlsx"]


# AC-67
def test_ac_67_code_with_its_own_rate_is_not_named(tmp_path):
    root = _scenario_project(tmp_path, _estimate())
    rates = RATES.replace("ROLE-001", "SPEC-developer").replace(
        f'"{SECRET}"', f'"{SECRET}", "SPEC-developer+ai": "{SECRET}"')
    _write(root / RATES_REL, rates)
    assert _messages(export(root, "demo", 1, kinds=("xlsx",))) == [f"estimate-r1.xlsx is written; {CONFIDENTIAL}"]


# AC-67
@pytest.mark.parametrize("approved, reason", [(("estimate", "cost-case"), "rows are missing"), ((), "not approved")])
def test_ac_67_one_missing_row_in_a_scenario_makes_a_draft(tmp_path, approved, reason):
    root = _scenario_project(tmp_path, _estimate(complete=False), approved=approved)
    messages = _messages(export(root, "demo", 1))
    assert _names(root) == ["DRAFT-cost-case-r1.docx", "DRAFT-estimate-r1.xlsx"]
    assert messages[0] == f"DRAFT-cost-case-r1.docx is written as a draft, {reason}"
    assert messages[1].startswith(f"DRAFT-estimate-r1.xlsx is written as a draft, {reason}; {CONFIDENTIAL}")
    assert docx.Document(str(root / OUT / "DRAFT-cost-case-r1.docx")).paragraphs[0].text == "DRAFT, not approved"
    first = openpyxl.load_workbook(root / OUT / "DRAFT-estimate-r1.xlsx").worksheets[0]
    assert first["C1"].value == "DRAFT, not approved"
    assert first.oddHeader.center.text == "DRAFT, not approved"


# AC-67
def test_ac_67_unknown_mode_is_refused_and_nothing_is_written(tmp_path):
    root = _scenario_project(tmp_path, _estimate(mode="turbo"))
    results = _refused(root, "estimate.scenarios")
    found = [r for r in results if r.check_id == "estimate.scenarios"]
    assert "Mode must be one of" in found[0].message
    assert "estimate-r1.md:" in found[0].location
    assert not (root / "exports").exists()


# AC-67
def test_ac_67_file_without_scenarios_gives_the_messages_of_before(tmp_path):
    root = _project(tmp_path)
    assert _messages(export(root, "demo", 1)) == [
        "cost-case-r1.docx is written", f"estimate-r1.xlsx is written; {CONFIDENTIAL}"]


# AC-67
def test_ac_67_past_work_with_a_missing_row_is_a_marked_draft(tmp_path):
    past = (_estimate(complete=False)
            .replace("| Rate set | base |", "| Rate set | base |\n| Basis | past work |\n| Covered | the form |")
            .replace("| Licence | yearly |", "| Licence | one-off |").replace("REQ-001", "done"))
    root = _past_project(tmp_path, past)  # without a cost case
    messages = _messages(export(root, "demo", 1, kinds=("xlsx",)))
    assert messages[-1].startswith("DRAFT-estimate-r1.xlsx is written as a draft, rows are missing;")
    first = openpyxl.load_workbook(root / OUT / "DRAFT-estimate-r1.xlsx").worksheets[0]
    assert first["C1"].value.startswith("DRAFT")
