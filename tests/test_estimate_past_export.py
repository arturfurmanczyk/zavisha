"""Export of past work (AC-35): the workbook only, marked as a draft while hours are proposed."""
from __future__ import annotations

from pathlib import Path

import openpyxl
import pytest

from test_estimate_cli import Project, _fill
from test_estimate_export import CONFIRMED, ESTIMATE, OUT, PROPOSED, RATES, SOURCE, _git, _names, _tree, _write
from zavisha_core.estimate_export import export
from zavisha_core.estimate_people import specialisations
from zavisha_core.estimate_rates import RATES_REL
from zavisha_core.estimate_spec import PRIVATE_CALCULATION
from zavisha_core.i18n import text
from zavisha_core.results import CheckStatus

PAST = (ESTIMATE
        .replace("| Rate set | base |", "| Rate set | base |\n| Basis | past work |\n| Covered | the order form |")
        .replace("| Licence | yearly |", "| Licence | one-off |")
        .replace("REQ-001", "done")
        .replace("| ROLE-001 | WI-001 |", "| SPEC-developer | WI-001 |"))


@pytest.fixture(autouse=True)
def no_outer_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def _project(tmp_path: Path, estimate: str = PAST, lang: str = "en", rates: bool = True) -> Path:
    """A project with one round of past work and no cost case."""
    root = tmp_path.resolve() / "p"
    root.mkdir()
    _git(root, "init")
    _write(root / ".gitignore", ".zavisha/estimate/\nexports/estimates/\n")
    _write(root / ".zavisha" / "config.yml", f"language: {lang}\n")
    if rates:
        _write(root / RATES_REL, RATES.replace("ROLE-001", "SPEC-developer"))
    _write(root / SOURCE / "estimate-r1.md", estimate)
    return root


def _cells(path: Path) -> list[str]:
    workbook = openpyxl.load_workbook(path)
    return [str(cell.value) for sheet in workbook.worksheets for row in sheet.iter_rows() for cell in row]


# AC-35
@pytest.mark.parametrize("rates", [True, False])
@pytest.mark.parametrize("lang, prefix", [("en", "DRAFT-"), ("pl", "ROBOCZE-")])
def test_ac_35_proposed_hours_give_a_marked_draft(tmp_path, rates, lang, prefix):
    assert CONFIRMED in PAST
    root = _project(tmp_path, PAST.replace(CONFIRMED, PROPOSED), lang, rates)
    results = export(root, "demo", 1, kinds=("xlsx",))
    assert results[-1].status is CheckStatus.PASSED, results
    assert "as a draft, hours are not all confirmed" in results[-1].message
    assert _names(root) == [f"{prefix}estimate-r1.xlsx"]
    path = root / OUT / f"{prefix}estimate-r1.xlsx"
    words = text("estimate.xlsx.past_draft", lang)
    first = openpyxl.load_workbook(path).worksheets[0]
    assert first["C1"].value == words and first.oddHeader.center.text == words
    assert specialisations(root, lang)["SPEC-developer"] in _cells(path)


# AC-35
@pytest.mark.parametrize("rates", [True, False])
@pytest.mark.parametrize("status", ["confirmed", "**confirmed**"])
def test_ac_35_confirmed_hours_give_no_mark(tmp_path, rates, status):
    root = _project(tmp_path, PAST.replace("| confirmed |", f"| {status} |"), rates=rates)
    results = export(root, "demo", 1, kinds=("xlsx",))
    assert results[-1].status is CheckStatus.PASSED, results
    assert "draft" not in results[-1].message
    assert _names(root) == ["estimate-r1.xlsx"]
    first = openpyxl.load_workbook(root / OUT / "estimate-r1.xlsx").worksheets[0]
    assert first["C1"].value is None and first.oddHeader.center.text is None
    assert specialisations(root, "en")["SPEC-developer"] in _cells(root / OUT / "estimate-r1.xlsx")


# AC-35
@pytest.mark.parametrize("kinds", [("docx",), ("docx", "xlsx")])
def test_ac_35_word_file_is_refused_before_the_cost_case_is_looked_for(tmp_path, kinds):
    root = _project(tmp_path)
    before = _tree(root)
    results = export(root, "demo", 1, kinds=kinds)
    assert [r.status for r in results] == [CheckStatus.FAILED]
    assert PRIVATE_CALCULATION in results[0].message
    assert _tree(root) == before


# AC-35
def test_ac_35_command_writes_the_workbook_only_and_refuses_word(tmp_path):
    project = Project(tmp_path)
    project.run("new", "--slug", "demo", "--estimated", "Order portal", "--currency", "PLN", "--basis", "past-work",
                "--covered", "the order form")
    _fill(project)
    project.run("totals", "--slug", "demo")
    refused = project.run("export", "--slug", "demo", "--only", "docx", code=1)
    assert PRIVATE_CALCULATION in refused
    assert not (project.root / "exports").exists()
    written = project.run("export", "--slug", "demo", code=2)  # no rates file: unverified
    assert "as a draft, hours are not all confirmed" in written
    assert project.exports() == ["DRAFT-estimate-r1.xlsx"]
