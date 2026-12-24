"""Specialisation codes in the checks, the confirmation, the feedback and the command line (AC-28)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_checks import check_estimate_artifact
from zavisha_core.estimate_confirm import confirm
from zavisha_core.estimate_rounds import add_feedback
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
RATE = "987.65"
CONFIG = 'language: en\nestimate:\n  extra_specialisations:\n    - id: SPEC-lawyer\n      name: "lawyer"\n'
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


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))


def _replace(path: Path, old: str, new: str) -> None:
    content = path.read_bytes().decode("utf-8")
    assert old in content, old
    _write(path, content.replace(old, new, 1))


class Project:
    """A temporary project with a git repository, and a copy of the plugin with the current core as its `lib`.

    `knowledge/domain.md` does not exist: no id is defined there."""

    def __init__(self, tmp_path: Path) -> None:
        base = tmp_path.resolve()
        plugin = base / "plugin"
        shutil.copytree(REPO / "core" / "zavisha_core", plugin / "lib" / "zavisha_core",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / "plugins" / "estimate" / "templates", plugin / "templates")
        (plugin / "scripts").mkdir()
        source = REPO / "plugins" / "estimate" / "scripts" / "estimate.py"
        self.script = Path(shutil.copy(source, plugin / "scripts" / "estimate.py"))
        self.env = {k: v for k, v in os.environ.items()
                    if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "CLAUDE_PROJECT_DIR", "PYTHONPATH")}
        self.env["GIT_CEILING_DIRECTORIES"] = base.as_posix()
        self.root = base / "p"
        self.root.mkdir()
        subprocess.run(["git", "-C", str(self.root), "init"], check=True, capture_output=True)
        _write(self.root / ".gitignore", ".zavisha/estimate/\nexports/estimates/\n")
        _write(self.root / ".zavisha" / "config.yml", CONFIG)
        _write(self.root / "knowledge" / "analysis" / "requirements.md", FRONT + (
            "<!-- section: functional -->\n\n| ID | Requirement | Priority | Source |\n|----|----|----|----|\n"
            "| REQ-001 | Take orders | must | S-001 |\n"))

    def run(self, *args: str, code: int = 0) -> str:
        done = subprocess.run([sys.executable, str(self.script), *args, "--root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", cwd=self.script.parent,
                              env=self.env, timeout=120)
        output = done.stdout + done.stderr
        assert "Traceback" not in output and RATE not in output, output
        assert done.returncode == code, output
        return output

    @property
    def estimate(self) -> Path:
        return self.root / "knowledge" / "estimates" / "demo" / "estimate-r1.md"

    def new(self) -> Path:
        """An estimate with one item and two effort rows: a catalog code and an own code of the project."""
        self.run("new", "--slug", "demo", "--estimated", "Order portal", "--currency", "PLN")
        path = self.estimate
        _replace(path, "owner: TBD", "owner: ROLE-002")
        _replace(path, "sources: []", "sources: [S-001]")
        _replace(path, "| WI-NNN | <work item> | <kind> | <first or later> | <REQ-, NFR- or MVP- ids> | <source> |",
                 "| WI-001 | Order form | build | first | REQ-001 | S-001 |")
        _replace(path, "| <ROLE-NNN> | WI-NNN | <low / likely / high> | <reason> | <low / likely / high> | "
                       "<proposed or confirmed> | <ROLE- or STK- id> |",
                 "| SPEC-developer | WI-001 | 8 / 16 / 24 | depends on form size |  | proposed |  |\n"
                 "| SPEC-lawyer | WI-001 | 5 / 10 / 15 | depends on review depth |  | proposed |  |")
        _replace(path, "| COST-NNN | <cost> | <one-off or yearly> | <first or later> | <low> | <likely> | <high> | "
                       "<source> |\n", "")
        _replace(path, "| build | none |  |", "| build | WI-001 |  |")
        content = path.read_bytes().decode("utf-8")
        _write(path, content.replace("| none |  |", "| none | not needed here |"))
        return path


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path)


def _checked(project: Project) -> list:
    return check_estimate_artifact(parse_artifact(project.estimate), project.root, "en")


# AC-28
def test_ac_28_codes_pass_all_checks_and_confirm_through_the_command_line(project):
    project.new()
    project.run("confirm", "--slug", "demo", "--rows", "SPEC-developer:WI-001,SPEC-lawyer:WI-001", "--by",
                "SPEC-developer")
    project.run("totals", "--slug", "demo")
    output = project.run("check", "--slug", "demo")
    assert "| failed |" not in output and "| unverified |" not in output
    assert not (project.root / "knowledge" / "domain.md").exists()


# AC-28
def test_ac_28_an_unknown_code_fails_the_checks(project):
    path = project.new()
    _replace(path, "| SPEC-lawyer | WI-001 | 5 / 10 / 15 | depends on review depth |  | proposed |  |",
             "| SPEC-nobody | WI-001 | 5 / 10 / 15 | depends on review depth | 5 / 10 / 15 | confirmed | "
             "SPEC-ghost |")
    failed = [(r.check_id, r.message) for r in _checked(project) if r.status is CheckStatus.FAILED]
    assert ("estimate.range", "SPEC-nobody / WI-001: Role must be a ROLE- or STK- id or a known specialisation code"
            ) in failed
    assert ("estimate.confirmed", "SPEC-nobody / WI-001: Confirmed by must be exactly one ROLE- or STK- id or a "
                                  "known specialisation code") in failed


# AC-28
@pytest.mark.parametrize(("role", "by"), [("SPEC-developer", "SPEC-nobody"), ("SPEC-developer", "ROLE-001"),
                                          ("SPEC-nobody", "SPEC-developer")])
def test_ac_28_an_unknown_code_fails_confirm_and_writes_nothing(project, role, by):
    path = project.new()
    _replace(path, "| SPEC-developer |", f"| {role} |")
    before = path.read_bytes()
    results = confirm(path, [(role, "WI-001")], by)
    assert len(results) == 1 and results[0].status is CheckStatus.FAILED
    assert path.read_bytes() == before


# AC-28
def test_ac_28_feedback_takes_a_known_code_only(project):
    path = project.new()
    before = path.read_bytes()
    [result] = add_feedback(path, "Too small", "SPEC-nobody", "open")
    assert result.status is CheckStatus.FAILED
    assert "the role must be a ROLE- or STK- id or a specialisation code" in result.message
    assert path.read_bytes() == before
    project.run("feedback", "add", "--slug", "demo", "--text", "Too small", "--role", "SPEC-lawyer", "--outcome",
                "open")


# AC-28
def test_ac_28_rates_of_codes(project):
    project.new()
    project.run("rates", "set", "--set", "base", "--currency", "PLN", f"SPEC-developer={RATE}")
    assert "with a rate: SPEC-developer; without a rate: SPEC-lawyer" in project.run("rates", "status")
    project.run("rates", "set", "--set", "base", f"SPEC-nobody={RATE}", code=1)


# AC-28
def test_ac_28_specialisations_list_and_add(project):
    listed = project.run("specialisations", "list")
    assert "SPEC-analyst: analyst (built-in)" in listed and "SPEC-lawyer: lawyer (project)" in listed
    assert "SPEC-analyst: analityk (built-in)" in project.run("specialisations", "list", "--lang", "pl")
    assert "added SPEC-writer" in project.run("specialisations", "add", "--code", "SPEC-writer", "--name", "writer")
    assert "SPEC-writer: writer (project)" in project.run("specialisations", "list")
    config = project.root / ".zavisha" / "config.yml"
    before = config.read_bytes()
    project.run("specialisations", "add", "--code", "SPEC-writer", "--name", "again", code=1)
    project.run("specialisations", "add", "--code", "ROLE-001", "--name", "wrong", code=1)
    project.run("specialisations", "list", "--lang", "english", code=2)
    assert config.read_bytes() == before
