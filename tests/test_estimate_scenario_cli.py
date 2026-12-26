"""The scenario commands and the refusal to move hours between modes, run as processes (AC-60, AC-61)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "estimate" / "scripts" / "estimate.py"
RATES = ("987.65", "876.54")
SOURCE = "knowledge/estimates/demo"
FRONT = """---
artifact: requirements-spec
layer: product
version: "0.2"
date: 2026-12-01
owner: ROLE-002
review_by: 2027-06-01
status: approved
verified_by: ROLE-002/2026-12-01
ai_generated: true
sources: [S-001]
---
"""
WORK_ITEM = "| WI-NNN | <work item> | <kind> | <first or later> | <REQ-, NFR- or MVP- ids> | <source> |"
EFFORT_ROW = ("| <ROLE-NNN> | WI-NNN | <low / likely / high> | <reason> | <low / likely / high> | "
              "<proposed or confirmed> | <ROLE- or STK- id> |")
COST_ROW = "| COST-NNN | <cost> | <one-off or yearly> | <first or later> | <low> | <likely> | <high> | <source> |"


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))


def _replace(path: Path, old: str, new: str) -> None:
    content = path.read_bytes().decode("utf-8")
    assert old in content, old
    _write(path, content.replace(old, new, 1))


class Project:
    """A temporary project with a git repository, and a copy of the plugin with the current core as its `lib`."""

    def __init__(self, tmp_path: Path) -> None:
        base = tmp_path.resolve()
        plugin = base / "plugin"
        shutil.copytree(REPO / "core" / "zavisha_core", plugin / "lib" / "zavisha_core",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / "plugins" / "estimate" / "templates", plugin / "templates")
        (plugin / "scripts").mkdir()
        self.script = Path(shutil.copy(SCRIPT, plugin / "scripts" / "estimate.py"))
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "CLAUDE_PROJECT_DIR", "PYTHONPATH")}
        self.env["GIT_CEILING_DIRECTORIES"] = base.as_posix()
        self.root = base / "p"
        self.root.mkdir()
        subprocess.run(["git", "-C", str(self.root), "init"], check=True, capture_output=True)
        _write(self.root / ".gitignore", ".zavisha/estimate/\nexports/estimates/\n")
        _write(self.root / ".zavisha" / "config.yml", "language: en\n")
        _write(self.root / "knowledge" / "analysis" / "requirements.md", FRONT + (
            "<!-- section: functional -->\n\n| ID | Requirement | Priority | Source |\n|----|----|----|----|\n"
            "| REQ-001 | Take orders | must | S-001 |\n"))
        _write(self.root / "knowledge" / "domain.md", "<!-- section: roles -->\n\n| ID | Role |\n|----|----|\n"
               "| ROLE-001 | Developer |\n| ROLE-002 | Owner |\n| ROLE-003 | Lead |\n")

    def process(self, *args: str, cwd: Path | None = None, env: dict | None = None) -> tuple[int, str]:
        done = subprocess.run([sys.executable, str(self.script), *args], capture_output=True, text=True,
                              encoding="utf-8", cwd=cwd or self.script.parent, env={**self.env, **(env or {})},
                              timeout=120)
        output = done.stdout + done.stderr
        assert "Traceback" not in output, output
        for rate in RATES:
            assert rate not in output and rate.replace(".", ",") not in output
        return done.returncode, output

    def run(self, *args: str, code: int = 0) -> str:
        returned, output = self.process(*args, "--root", str(self.root))
        assert returned == code, output
        return output

    def file(self, name: str) -> Path:
        return self.root / SOURCE / name

    def own(self, name: str) -> None:
        _replace(self.file(name), "owner: TBD", "owner: ROLE-002")
        _replace(self.file(name), "sources: []", "sources: [S-001]")


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path)


def _new(project: Project) -> None:
    project.run("new", "--slug", "demo", "--estimated", "Order portal", "--currency", "PLN",
                "--way-of-working", "pairs | with review")


def _fill(project: Project) -> None:
    """One work item, a developer row without AI, an architect row with AI, and one cost."""
    path = project.file("estimate-r1.md")
    project.own("estimate-r1.md")
    _replace(path, WORK_ITEM, "| WI-001 | Order form | build | first | REQ-001 | S-001 |")
    _replace(path, EFFORT_ROW, "| SPEC-developer | WI-001 | 8 / 16 / 24 | depends on form size |  | proposed |  |\n"
             "| SPEC-architect+ai | WI-001 | 2 / 4 / 6 | review with AI |  | proposed |  |")
    _replace(path, COST_ROW, "| COST-001 | Hosting | yearly | first | 1 | 2 | 3 | S-001 |")


def _ready(project: Project) -> None:
    """An estimate with the scenarios main (developer without AI) and ai (developer with AI), and all their rows."""
    _new(project)
    _fill(project)
    project.run("scenario", "set", "--slug", "demo", "--name", "main", "--mode", "SPEC-developer=without-ai")
    project.run("scenario", "set", "--slug", "demo", "--name", "ai", "--mode", "SPEC-developer=ai")
    project.run("effort", "set", "--slug", "demo", "--item", "WI-001", "--role", "SPEC-developer+ai",
                "--proposed", "4 / 8 / 12", "--reason", "with AI's help on the form")


# AC-60
def test_ac_60_each_scenario_command_runs_and_its_result_is_listed(project):
    _new(project)
    _fill(project)
    assert "no scenarios" in project.run("scenario", "list", "--slug", "demo")

    assert "scenario 'main' is added" in project.run(
        "scenario", "set", "--slug", "demo", "--name", "main", "--mode", "SPEC-developer=without-ai")
    listed = project.run("scenario", "list", "--slug", "demo")
    assert "main (main): SPEC-developer without-ai, SPEC-architect ai; missing rows: none" in listed

    assert "missing rows: SPEC-developer+ai / WI-001" in project.run(
        "scenario", "set", "--slug", "demo", "--name", "ai", "--mode", "SPEC-developer=ai")
    assert "ai: SPEC-developer ai, SPEC-architect ai; missing rows: SPEC-developer+ai / WI-001" in project.run(
        "scenario", "list", "--slug", "demo")
    project.run("effort", "set", "--slug", "demo", "--item", "WI-001", "--role", "SPEC-developer+ai",
                "--proposed", "4 / 8 / 12", "--reason", "with AI's help on the form")

    assert "COST-001 belongs to: main" in project.run(
        "scenario", "cost", "--slug", "demo", "--cost", "COST-001", "--names", "main")
    assert "scenario 'ai' is now the main one" in project.run("scenario", "main", "--slug", "demo", "--name", "ai")
    assert "ai (main): SPEC-developer ai, SPEC-architect ai; missing rows: none" in project.run(
        "scenario", "list", "--slug", "demo")

    # the hours of a complete scenario are its own, not those of the main one
    listed = project.run("scenario", "list", "--slug", "demo")
    assert "missing rows: none; hours 6 / 12 / 18 h" in listed  # ai: 4 / 8 / 12 and 2 / 4 / 6
    assert listed.count("; hours ") == 2 and "business time" not in listed

    # --preview: the removal is described and nothing is written
    before = project.file("estimate-r1.md").read_bytes()
    preview = project.run("scenario", "remove", "--slug", "demo", "--name", "main", "--preview")
    assert "nothing is written" in preview and "would remove: SPEC-developer / WI-001" in preview
    assert "would remove costs: COST-001" in preview
    assert project.file("estimate-r1.md").read_bytes() == before

    removed = project.run("scenario", "remove", "--slug", "demo", "--name", "main")
    assert "scenario 'main' is removed" in removed and "removed costs: COST-001" in removed

    # the main scenario cannot be removed
    refused = project.run("scenario", "remove", "--slug", "demo", "--name", "ai", code=1)
    assert "the main scenario cannot be removed" in refused


# AC-60
def test_ac_60_cost_belongs_to_named_scenarios_or_to_all(project):
    _ready(project)
    assert "COST-001 belongs to: ai" in project.run(
        "scenario", "cost", "--slug", "demo", "--cost", "COST-001", "--names", " ai ")
    assert "COST-001 belongs to all scenarios" in project.run(
        "scenario", "cost", "--slug", "demo", "--cost", "COST-001", "--names", "main, ai")
    assert "COST-001 belongs to all scenarios" in project.run(
        "scenario", "cost", "--slug", "demo", "--cost", "COST-001", "--names", "all")
    assert "there is no cost COST-009" in project.run(
        "scenario", "cost", "--slug", "demo", "--cost", "COST-009", "--names", "all", code=1)
    assert "there is no scenario 'nowhere'" in project.run(
        "scenario", "cost", "--slug", "demo", "--cost", "COST-001", "--names", "nowhere", code=1)


# AC-60
def test_ac_60_a_preview_of_a_change_writes_nothing(project):
    _ready(project)
    before = project.file("estimate-r1.md").read_bytes()
    preview = project.run("scenario", "set", "--slug", "demo", "--name", "ai", "--mode", "SPEC-developer=native",
                          "--preview")
    assert "nothing is written" in preview
    assert project.file("estimate-r1.md").read_bytes() == before


# AC-60
@pytest.mark.parametrize("entries, message", [
    (["SPEC-developer"], "--mode: entry 1 must be SPEC-code=mode"),
    (["SPEC-developer=zzsecret"], "--mode: entry 1 must be SPEC-code=mode, where mode is"),
    (["SPEC-developer=ai", "SPEC-developer=native"], "--mode: entry 2 must be SPEC-code=mode"),
])
def test_ac_60_a_wrong_mode_is_refused_without_its_value(project, entries, message):
    _ready(project)
    before = project.file("estimate-r1.md").read_bytes()
    output = project.run("scenario", "set", "--slug", "demo", "--name", "ai", "--mode", *entries, code=1)
    assert message in output and "zzsecret" not in output and "SPEC-developer=native" not in output
    assert project.file("estimate-r1.md").read_bytes() == before


# AC-60
def test_ac_60_a_wrong_cost_id_is_an_error_and_changes_nothing(project):
    _ready(project)
    before = project.file("estimate-r1.md").read_bytes()
    output = project.run("scenario", "cost", "--slug", "demo", "--cost", "COST-x1", "--names", "all", code=2)
    assert "estimate.command" in output
    assert project.file("estimate-r1.md").read_bytes() == before


# AC-61
@pytest.mark.parametrize("source, target", [
    ("SPEC-developer+ai", "SPEC-developer+native"),
    ("SPEC-developer+native", "SPEC-developer+ai"),
    ("SPEC-developer", "SPEC-developer+ai"),
    ("SPEC-developer+ai", "SPEC-developer"),
])
def test_ac_61_hours_are_not_moved_between_modes_of_one_specialisation(project, source, target):
    _ready(project)
    before = project.file("estimate-r1.md").read_bytes()
    output = project.run("effort", "replace", "--slug", "demo", "--items", "WI-001", "--from", source,
                         "--to", target, code=1)
    assert ("hours are not moved between modes of one specialisation; propose new rows with `effort set` "
            "and change the scenario with `scenario set`") in output
    assert project.file("estimate-r1.md").read_bytes() == before


# AC-61
def test_ac_61_hours_still_move_from_one_specialisation_to_another(project):
    _ready(project)
    output = project.run("effort", "replace", "--slug", "demo", "--items", "WI-001", "--from", "SPEC-developer+ai",
                         "--to", "SPEC-architect+ai")
    assert "rows are now proposed" in output


# AC-74
def test_ac_74_confirm_takes_whole_items_in_every_scenario(tmp_path):
    from zavisha_core.estimate_confirm import waiting_rows
    from zavisha_core.estimate_spec import load_estimate
    path = tmp_path / "knowledge" / "estimates" / "demo" / "estimate-r1.md"
    rows = ["| SPEC-developer | WI-001 | 1 / 2 / 3 | r |  | proposed |  |",
            "| SPEC-developer+ai | WI-001 | 1 / 1 / 2 | r |  | proposed |  |",
            "| SPEC-developer+native | WI-001 | 1 / 1 / 2 | r |  | proposed |  |",
            "| SPEC-tester | WI-001 | 1 / 2 / 3 | r | 1 / 2 / 3 | confirmed | ROLE-001 |",
            "| SPEC-developer | WI-002 | 1 / 2 / 3 | r |  | proposed |  |"]
    _write(path, "\n".join([
        "---", "artifact: estimate", "status: draft", "---", "<!-- section: scenarios -->",
        "| Scenario | Specialisation | Mode |", "|---|---|---|",
        "| main | SPEC-developer | without-ai |", "| main | SPEC-tester | without-ai |",
        "| x | SPEC-developer | ai |", "| x | SPEC-tester | without-ai |", "<!-- section: effort -->",
        "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |", "|---|---|---|---|---|---|---|",
        *rows, ""]))
    # neither the confirmed row nor the row that no scenario counts
    assert waiting_rows(load_estimate(path), ["WI-001"]) == [("SPEC-developer", "WI-001"),
                                                             ("SPEC-developer+ai", "WI-001")]


# AC-74
def test_ac_74_items_are_confirmed_by_the_command(project):
    _ready(project)
    refused = project.run("confirm", "--slug", "demo", "--items", "WI-001,WI-002", "--by", "ROLE-003", code=1)
    assert "no row waits for an answer in: WI-002" in refused
    refused = project.run("confirm", "--slug", "demo", "--items", "WI-001", "--by", "ROLE-003", "--hours", "1 / 2 / 3",
                          code=1)
    assert "--hours needs --rows with one row" in refused
    done = project.run("confirm", "--slug", "demo", "--items", "WI-001", "--by", "ROLE-003")
    assert "3 accepted as proposed, 0 corrected, 0 still proposed" in done
