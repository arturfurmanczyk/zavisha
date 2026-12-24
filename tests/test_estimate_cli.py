"""The estimate script run as a process (AC-20): a full pass through two rounds, and wrong arguments."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from zavisha_core.approval import approve
from zavisha_core.results import CheckStatus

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

    def approve(self, name: str) -> None:
        path = self.file(name)
        results = approve(path, "ROLE-002", "", datetime.now(), self.root / "knowledge" / "log.md")
        assert any(r.check_id == "approval.approve" and r.status is CheckStatus.PASSED for r in results), results

    def own(self, name: str) -> None:
        _replace(self.file(name), "owner: TBD", "owner: ROLE-002")
        _replace(self.file(name), "sources: []", "sources: [S-001]")

    def exports(self) -> list[str]:
        return sorted(p.name for p in (self.root / "exports" / "estimates" / "demo").iterdir())


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path)


def _new(project: Project) -> None:
    project.run("new", "--slug", "demo", "--estimated", "Order portal", "--currency", "PLN",
                "--way-of-working", "pairs | with review")


def _fill(project: Project) -> None:
    path = project.file("estimate-r1.md")
    project.own("estimate-r1.md")
    _replace(path, "| WI-NNN | <work item> | <kind> | <first or later> | <REQ-, NFR- or MVP- ids> | <source> |",
             "| WI-001 | Order form | build | first | REQ-001 | S-001 |")
    _replace(path, "| <ROLE-NNN> | WI-NNN | <low / likely / high> | <reason> | <low / likely / high> | "
                   "<proposed or confirmed> | <ROLE- or STK- id> |",
             "| ROLE-001 | WI-001 | 8 / 16 / 24 | depends on form size |  | proposed |  |\n"
             "| ROLE-002 | WI-001 | 5 / 10 / 15 | depends on review depth |  | proposed |  |")
    _replace(path, "| COST-NNN | <cost> | <one-off or yearly> | <first or later> | <low> | <likely> | <high> | "
                   "<source> |\n", "")
    _replace(path, "| build | none |  |", "| build | WI-001 |  |")
    content = path.read_bytes().decode("utf-8")
    _write(path, content.replace("| none |  |", "| none | not needed here |"))


# AC-20
def test_ac_20_full_pass_through_two_rounds(project):
    _new(project)
    _fill(project)
    assert "2 proposed, 0 confirmed" in project.run("status", "--slug", "demo")
    project.run("confirm", "--slug", "demo", "--rows", "ROLE-001:WI-001", "--by", "ROLE-003", "--hours",
                "10 / 20 / 30")
    project.run("confirm", "--slug", "demo", "--rows", "ROLE-002:WI-001", "--by", "ROLE-003")
    without = project.run("rates", "status")
    assert "without a rate: ROLE-001, ROLE-002" in without
    project.run("rates", "set", "--set", "base", "--currency", "PLN", f"ROLE-001={RATES[0]}")
    assert "with a rate: ROLE-001; without a rate: ROLE-002" in project.run("rates", "status")
    project.run("rates", "set", "--set", "base", f"ROLE-002={RATES[1]}")
    project.run("use-rates", "--slug", "demo", "--set", "base")
    project.run("totals", "--slug", "demo")
    assert "covered:" in project.file("estimate-r1.md").read_text(encoding="utf-8")
    project.run("cost-case", "--slug", "demo")
    project.run("cost-case", "--slug", "demo")  # the second time it is refreshed
    project.own("cost-case-r1.md")
    checked = project.run("check", "--slug", "demo", code=2)  # the cost case waits for the approved estimate
    assert "| failed |" not in checked and "cost-case.source" in checked and "estimate.coverage" in checked

    project.approve("estimate-r1.md")
    project.approve("cost-case-r1.md")
    project.run("export", "--slug", "demo")
    assert project.exports() == ["cost-case-r1.docx", "estimate-r1.xlsx"]
    project.run("export", "--slug", "demo", code=2)  # nothing is replaced without being asked
    project.run("export", "--slug", "demo", "--only", "xlsx", "--overwrite")
    lock = project.root / "exports" / "estimates" / "demo" / ".~lock.estimate-r1.xlsx#"
    lock.write_text("", encoding="utf-8")
    status = project.run("status", "--slug", "demo")
    assert ".~lock" not in status
    lock.unlink()
    assert "status: approved" in status and "0 proposed, 2 confirmed" in status and "estimate-r1.xlsx" in status
    # The set is used by an approved round, so a rate in it cannot change.
    project.run("rates", "set", "--set", "base", f"ROLE-001={RATES[1]}", code=1)
    project.run("use-rates", "--slug", "demo", "--set", "base", code=1)

    project.run("revise", "--slug", "demo", "--sent", "yes")
    project.run("feedback", "add", "--slug", "demo", "--text", "The form is larger", "--role", "ROLE-001",
                "--outcome", "open")
    assert "open feedback: FB-001" in project.run("status", "--slug", "demo")
    project.run("feedback", "set", "--slug", "demo", "--id", "FB-001", "--outcome", "accepted")
    project.run("confirm", "--slug", "demo", "--rows", "ROLE-001:WI-001", "--by", "ROLE-003", "--hours",
                "12 / 24 / 36")
    project.run("changes", "--slug", "demo", "--cause", "WI-001=FB-001")
    assert "FB-001" in project.file("estimate-r2.md").read_text(encoding="utf-8")
    project.run("cost-case", "--slug", "demo")
    project.run("export", "--slug", "demo")
    assert project.exports() == ["DRAFT-cost-case-r2.docx", "DRAFT-estimate-r2.xlsx", "cost-case-r1.docx",
                                 "estimate-r1.xlsx"]
    assert "| failed |" not in project.run("check", "--slug", "demo", "--round", "1")


# AC-20
@pytest.mark.parametrize("args", [
    (),
    ("unknown",),
    (RATES[0],),
    ("new", "--slug", "other"),
    ("revise", "--slug", "demo"),
    ("revise", "--slug", "demo", "--sent", "maybe"),
    ("status", "--slug", "demo", RATES[0]),
    ("rates", "set", "--set", "base", "--amounts", RATES[0]),
    ("check", "--slug", "demo", "--round", "0"),
    ("export", "--slug", "demo", "--only", "pdf"),
])
def test_ac_20_wrong_arguments_give_an_error_without_their_values(project, args):
    _new(project)
    before = project.file("estimate-r1.md").read_bytes()
    code, output = project.process(*args)
    assert code == 2 and "estimate.command" in output
    assert project.file("estimate-r1.md").read_bytes() == before


# AC-20
@pytest.mark.parametrize("args", [
    ("status", "--slug", "missing"),
    ("status", "--slug", "../.."),
    ("check", "--slug", "demo", "--round", "7"),
    ("confirm", "--slug", "demo", "--rows", "ROLE-001", "--by", "ROLE-003"),
    ("rates", "set", "--set", "base", "--currency", "PLN", RATES[0]),
    ("rates", "set", "--set", "base", "--currency", "PLN", f"{RATES[0]}=ROLE-001"),
    ("changes", "--slug", "demo", "--cause", "WI-001"),
    ("use-rates", "--slug", "demo", "--set", RATES[0]),
    ("new", "--slug", "demo", "--estimated", "Again", "--currency", "PLN"),
])
def test_ac_20_refused_commands_fail_and_change_nothing(project, args):
    _new(project)
    before = project.file("estimate-r1.md").read_bytes()
    project.run(*args, code=1)
    assert project.file("estimate-r1.md").read_bytes() == before
    assert not (project.root / ".zavisha" / "estimate" / "rates.yml").exists()


# AC-20
@pytest.mark.parametrize("args", [
    ("status", "--slug", RATES[0]),
    ("totals", "--slug", RATES[0]),
    ("revise", "--slug", RATES[0], "--sent", "no"),
    ("new", "--slug", "other", "--estimated", "Other", "--currency", RATES[0]),
    ("confirm", "--slug", "demo", "--rows", "ROLE-001:WI-001", "--by", RATES[0]),
    ("confirm", "--slug", "demo", "--rows", f"{RATES[0]}:WI-001", "--by", "ROLE-003"),
    ("confirm", "--slug", "demo", "--rows", f"ROLE-001:{RATES[0]}", "--by", "ROLE-003"),
    ("confirm", "--slug", "demo", "--rows", "ROLE-001:WI-001", "--by", "ROLE-003", "--hours", RATES[0]),
    ("confirm", "--slug", "demo", "--rows", "ROLE-001:WI-001", "--by", "ROLE-003", "--hours", f"{RATES[0]} / 1 / 2"),
    ("feedback", "set", "--slug", "demo", "--id", RATES[0], "--outcome", "accepted"),
    ("changes", "--slug", "demo", "--cause", f"{RATES[0]}=FB-001"),
])
def test_ac_20_a_value_in_the_wrong_place_is_not_repeated(project, args):
    _new(project)
    before = project.file("estimate-r1.md").read_bytes()
    code, output = project.process(*args, "--root", str(project.root))  # `process` asserts that no rate is shown
    assert code != 0 and "estimate." in output
    assert project.file("estimate-r1.md").read_bytes() == before


# AC-20
def test_ac_20_root_comes_from_the_option_the_variable_or_the_current_folder(project, tmp_path):
    _new(project)
    status = ("status", "--slug", "demo")
    assert project.process(*status, cwd=project.root)[0] == 0
    assert project.process(*status, env={"CLAUDE_PROJECT_DIR": str(project.root)})[0] == 0
    assert project.process(*status, "--root", str(project.root), env={"CLAUDE_PROJECT_DIR": str(tmp_path)})[0] == 0
    assert project.process(*status, "--root", str(tmp_path / "nowhere"))[0] == 2


# AC-20
def test_ac_20_broken_file_gives_no_traceback(project):
    _new(project)
    _write(project.file("estimate-r1.md"), "no frontmatter\n")
    assert project.process("status", "--slug", "demo", "--root", str(project.root))[0] != 0
    _write(project.root / ".zavisha" / "estimate" / "rates.yml", f'sets: {{base: "{RATES[0]}\n')
    assert project.process("rates", "status", "--root", str(project.root))[0] == 2


# AC-20
def test_ac_20_header_names_the_dependencies():
    header = SCRIPT.read_text(encoding="utf-8").split("# ///")[1]
    for dependency in ("pyyaml>=6", "jsonschema>=4", "openpyxl>=3.1.5", "python-docx>=1.2.0"):
        assert f'"{dependency}"' in header


# AC-20
def test_ac_20_a_refused_revision_shows_no_passed_line(project):
    _new(project)
    _fill(project)
    project.run("totals", "--slug", "demo")
    _replace(project.root / "knowledge" / "analysis" / "requirements.md", "Take orders", "Take larger orders")
    _replace(project.root / "knowledge" / "analysis" / "requirements.md", "status: approved", "status: draft")
    output = project.run("revise", "--slug", "demo", "--sent", "yes", code=1)
    assert "approve the changed requirements first" in output and "| passed |" not in output
