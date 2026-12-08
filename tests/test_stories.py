"""User stories: load, render (en/pl), role resolution, OpenSpec scenarios, CLI that writes nothing."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from zavisha_core import stories as st
from zavisha_core.adapters.openspec import OpenSpecEngine
from zavisha_core.results import CheckStatus
from zavisha_core.spec_engine import structural_checks

REPO = Path(__file__).resolve().parents[1]
I18N = REPO / "core" / "zavisha_core" / "i18n"
FIXTURE = REPO / "tests" / "fixtures" / "openspec-project"
CHANGE = "add-task-reminders"
SCRIPT = REPO / "plugins" / "analyst" / "scripts" / "stories.py"

DOMAIN = """---
layer: domain
status: draft
---

# Domain

<!-- section: roles -->
## Roles

| ID | Role | Responsibility |
|----|------|----------------|
| ROLE-001 | shift manager | Plans the shift |
"""

STORIES = """---
layer: product
status: draft
artifact: user-stories
---

# User stories

<!-- section: stories -->
## Stories

| ID | As a | I want | So that | Priority | Source |
|----|------|--------|---------|----------|--------|
| US-001 | ROLE-001 | to see open orders on one screen | I can assign them before the shift starts | must | S-001#page-2 |
| US-002 | ROLE-009 | to export the order list | the list can be filed | could | S-001#page-3 |

<!-- section: acceptance-criteria -->
## Acceptance criteria

| ID | Story | Given | When | Then | Source |
|----|-------|-------|------|------|--------|
| AC-001 | US-001 | three orders are open | the manager opens the board | all three orders are listed | S-001#page-2 |
| AC-002 | US-001 | no order is open | the manager opens the board | an empty list is shown | S-001#page-2 |
| AC-003 | US-002 | an order list exists | the manager requests an export | a file with the list is produced | S-001#page-3 |
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "knowledge" / "analysis" / "user-stories").mkdir(parents=True)
    (tmp_path / "knowledge" / "domain.md").write_text(DOMAIN, encoding="utf-8", newline="\n")
    path = tmp_path / "knowledge" / "analysis" / "user-stories" / "board.md"
    path.write_text(STORIES, encoding="utf-8", newline="\n")
    return path


def test_load_and_render_en(project):
    stories, results = st.load_stories(project)
    assert [s.id for s in stories] == ["US-001", "US-002"]
    assert [c.id for c in stories[0].criteria] == ["AC-001", "AC-002"]
    assert stories[0].priority == "must"
    text = st.render(stories[:1], "en", I18N)
    assert "As a shift manager, I want to see open orders on one screen, so that I can assign them" in text
    assert "Given three orders are open" in text and "When the manager opens the board" in text
    assert "Then all three orders are listed" in text


def test_render_pl_uses_i18n(project):
    stories, _ = st.load_stories(project)
    text = st.render(stories[:1], "pl", I18N)
    assert "Jako shift manager chcę to see open orders on one screen, aby I can assign them" in text
    assert "Zakładając, że three orders are open" in text
    assert "Gdy the manager opens the board" in text and "Wtedy all three orders are listed" in text


def test_role_id_resolved_to_name(project):
    stories, results = st.load_stories(project)
    assert stories[0].role == "shift manager"
    # an unknown id is kept and reported, never a crash
    assert stories[1].role == "ROLE-009"
    bad = [r for r in results if r.check_id == "stories.role"]
    assert [r.status for r in bad] == [CheckStatus.FAILED] and "ROLE-009" in bad[0].message
    assert "As a ROLE-009" in st.render(stories[1:], "en", I18N)


def test_scenarios_pass_openspec_validate(project, tmp_path):
    stories, _ = st.load_stories(project)
    blocks = st.to_scenarios(stories, ["US-001"])
    assert blocks.startswith("#### Scenario: AC-001 all three orders are listed\n- **GIVEN** three orders are open")
    root = tmp_path / "oproject"
    shutil.copytree(FIXTURE, root)
    spec = root / "openspec" / "changes" / CHANGE / "specs" / "task-reminders" / "spec.md"
    spec.write_text("# Spec Delta\n\n## ADDED Requirements\n\n### Requirement: Open orders board\n"
                    "The system SHALL list every open order on one screen.\n\n" + blocks, encoding="utf-8", newline="\n")
    requirements = OpenSpecEngine().requirements(root, CHANGE)
    assert [len(r.scenarios) for r in requirements] == [2]
    by_id = {r.check_id: r.status for r in structural_checks(requirements)}
    assert by_id["spec.scenario-when-then"] is CheckStatus.PASSED
    assert by_id["spec.requirement-has-scenario"] is CheckStatus.PASSED


def test_scenarios_unknown_id_error(project):
    stories, _ = st.load_stories(project)
    with pytest.raises(ValueError, match="US-099"):
        st.to_scenarios(stories, ["US-001", "US-099"])


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_cli_render_writes_nothing(project, tmp_path):
    root = project.parents[3]
    before = _tree(root)
    run = subprocess.run([sys.executable, str(SCRIPT), "render", str(project), "--lang", "pl", "--root", str(root)],
                         capture_output=True, text=True, encoding="utf-8")
    assert "Jako shift manager chcę" in run.stdout
    assert run.returncode == 1  # ROLE-009 is unknown: reported, not fatal to the rendering
    scen = subprocess.run([sys.executable, str(SCRIPT), "scenarios", str(project), "--ids", "US-001", "--root", str(root)],
                          capture_output=True, text=True, encoding="utf-8")
    assert "#### Scenario: AC-001" in scen.stdout
    assert scen.returncode == 0  # ROLE-009 belongs to US-002, which was not requested
    bad = subprocess.run([sys.executable, str(SCRIPT), "scenarios", str(project), "--ids", "US-077", "--root", str(root)],
                         capture_output=True, text=True, encoding="utf-8")
    assert bad.returncode == 2 and "US-077" in bad.stderr
    assert _tree(root) == before


def _write(project, extra_story="", extra_ac=""):
    marker = "\n<!-- section: acceptance-criteria -->"
    text = STORIES.replace(marker, extra_story + marker)
    project.write_text(text.rstrip("\n") + "\n" + extra_ac, encoding="utf-8", newline="\n")


def test_pl_polish_sentence(project):
    _write(project, "| US-003 | ROLE-001 | zatwierdzić grafik | zespół znał dyżury | should | S-001#page-4 |\n")
    stories, _ = st.load_stories(project)
    text = st.render([s for s in stories if s.id == "US-003"], "pl", I18N)
    assert "Jako shift manager chcę zatwierdzić grafik, aby zespół znał dyżury." in text
    (project.parents[2] / "domain.md").write_text(DOMAIN.replace("shift manager", "kierownik zmiany"),
                                                  encoding="utf-8", newline="\n")
    stories, _ = st.load_stories(project)
    text = st.render([s for s in stories if s.id == "US-003"], "pl", I18N)
    assert "Jako kierownik zmiany chcę zatwierdzić grafik, aby zespół znał dyżury." in text


def test_scenarios_dedup_ids_and_shared_ac(project):
    _write(project, "| US-003 | ROLE-001 | to print the board | it can be pinned | could | S-001#page-4 |\n",
           "| AC-004 | US-001, US-003 | the board is open | the manager prints it | a printout is produced | S-001#page-4 |\n")
    stories, _ = st.load_stories(project)
    out = st.to_scenarios(stories, ["US-003", "US-001", "US-003", "US-001"])
    assert out.count("#### Scenario: AC-004") == 1
    assert out.count("#### Scenario: AC-001") == 1
    assert out.index("AC-004") < out.index("AC-001")  # order of the first occurrence of each id is kept


def test_orphan_criterion_reported(project):
    _write(project, extra_ac="| AC-009 | US-099 | g | w | t | S-001#page-1 |\n")
    _, results = st.load_stories(project)
    orphan = [r for r in results if r.check_id == "stories.criterion-story"]
    assert [r.status for r in orphan] == [CheckStatus.FAILED] and "AC-009" in orphan[0].message


def test_scenarios_exit_code_only_for_requested_and_empty_story_warning(project):
    _write(project, "| US-003 | ROLE-001 | to print the board | it can be pinned | could | S-001#page-4 |\n",
           "| AC-009 | US-099 | g | w | t | S-001#page-1 |\n")
    root = project.parents[3]

    def run(ids):
        return subprocess.run([sys.executable, str(SCRIPT), "scenarios", str(project), "--ids", ids,
                               "--root", str(root)], capture_output=True, text=True, encoding="utf-8")

    ok = run("US-001")  # orphan AC and the unknown role of US-002 do not concern US-001
    assert ok.returncode == 0
    empty = run("US-003")
    assert empty.returncode == 0 and "US-003 has no acceptance criteria" in empty.stderr
    assert run("US-002").returncode == 1  # its role is unknown
    missing = subprocess.run([sys.executable, str(SCRIPT), "scenarios", str(project.with_name("none.md")),
                              "--ids", "US-001"], capture_output=True, text=True, encoding="utf-8")
    assert missing.returncode == 2


def test_unknown_role_name_reported_like_the_gate(project):
    _write(project, "| US-003 | Shift Manager | to print the board | it can be pinned | could | S-001#page-4 |\n"
                    "| US-004 | warehouse clerk | to print the board | it can be pinned | could | S-001#page-4 |\n")
    _, results = st.load_stories(project)
    bad = [r for r in results if r.check_id == "stories.role" and r.status is CheckStatus.FAILED]
    assert sorted(r.message.split(":", 1)[0] for r in bad) == ["US-002", "US-004"]
    assert "warehouse clerk" in next(r.message for r in bad if r.message.startswith("US-004"))


def test_placeholder_role_is_unknown(project):
    """A template `Example:` role row never resolves: the story fails like an unknown role."""
    (project.parents[2] / "domain.md").write_text(
        DOMAIN.replace("| ROLE-001 | shift manager | Plans the shift |",
                       "| ROLE-001 | Example: support agent | Decides on return requests |"),
        encoding="utf-8", newline="\n")
    stories, results = st.load_stories(project)
    assert stories[0].role == "ROLE-001"
    bad = [r for r in results if r.check_id == "stories.role" and r.status is CheckStatus.FAILED]
    assert any(r.message.startswith("US-001") for r in bad)
    assert "Example:" not in st.render(stories, "en", I18N)


def test_undecodable_file_is_an_error(project):
    project.write_bytes(b"\xff\xfe not utf-8 \xc3\x28")
    stories, results = st.load_stories(project)
    assert stories == [] and [r.status for r in results] == [CheckStatus.ERROR]
    run = subprocess.run([sys.executable, str(SCRIPT), "render", str(project), "--root", str(project.parents[3])],
                         capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 2 and "stories.load" in run.stderr and "Traceback" not in run.stderr


def _epic(eid, name, outcome="Orders are visible", priority="must"):
    from zavisha_core.epics import Epic
    return Epic(eid, name, outcome, "", priority, "S-001", Path("x.md"), 1)


def _two_stories():
    a = st.Story("US-001", "shift manager", "to see orders", "I can plan", "must", "S-001", epic="EP-001")
    b = st.Story("US-002", "shift manager", "to export", "it is filed", "could", "S-001")
    return [a, b]


def test_render_unchanged_without_epics(project):
    stories, _ = st.load_stories(project)
    assert st.render(stories, "en", I18N, None) == st.render(stories, "en", I18N)
    assert not any(l.startswith("## ") for l in st.render(stories, "en", I18N).splitlines())
    # epics given but no story cites one: still today's output
    assert st.render(stories, "en", I18N, [_epic("EP-001", "Board")]) == st.render(stories, "en", I18N)


def test_render_groups_by_epic_en():
    text = st.render(_two_stories(), "en", I18N, [_epic("EP-001", "Order board")])
    assert text.index("## EP-001 Order board (must)\n\nOutcome: Orders are visible") < text.index("### US-001")
    assert text.index("### US-001") < text.index("## No epic") < text.index("### US-002")


def test_render_groups_by_epic_pl():
    text = st.render(_two_stories(), "pl", I18N, [_epic("EP-001", "Order board")])
    assert "## Bez epiku" in text and "Rezultat: Orders are visible" in text


def test_render_epic_name_plain(tmp_path):
    from zavisha_core.epics import load_epics
    p = tmp_path / "e.md"
    p.write_text("<!-- section: epics -->\n## Epics\n\n| ID | Epic | Outcome | Goal | Priority | Source |\n"
                 "|----|------|---------|------|----------|--------|\n"
                 r"| EP-001 | **Order** \| board | o | G-1 | must | S-001 |" "\n", encoding="utf-8")
    text = st.render(_two_stories(), "en", I18N, load_epics(p))
    assert "## EP-001 Order | board (must)" in text


def test_render_epic_order_and_no_empty_group():
    stories = _two_stories()
    stories[1].epic = "EP-002"
    epics = [_epic("EP-002", "Second"), _epic("EP-001", "First"), _epic("EP-003", "Unused")]
    text = st.render(stories, "en", I18N, epics)
    assert text.index("## EP-002") < text.index("## EP-001")
    assert "EP-003" not in text and "No epic" not in text


def test_render_cited_epic_defined_elsewhere_after_table_epics():
    stories = _two_stories()
    stories[0].epic = "EP-009"
    stories[1].epic = "EP-001"
    text = st.render(stories, "en", I18N, [_epic("EP-001", "Here")], )
    assert text.index("## EP-001") < text.index("## EP-009")


def test_cli_render_groups_by_epic_from_other_file(project, tmp_path):
    folder = project.parent
    (folder / "epics.md").write_text(
        "<!-- section: epics -->\n## Epics\n\n| ID | Epic | Outcome | Goal | Priority | Source |\n"
        "|----|------|---------|------|----------|--------|\n"
        "| EP-001 | Order board | Orders are visible | G-1 | must | S-001 |\n", encoding="utf-8", newline="\n")
    project.write_text(STORIES.replace("| US-001 | ROLE-001 |", "| US-001 | ROLE-001 |", 1)
                       .replace("| Priority | Source |\n|----|------|--------|---------|----------|--------|",
                                "| Priority | Source | Epic |\n|----|------|--------|---------|----------|--------|------|")
                       .replace("S-001#page-2 |\n| US-002", "S-001#page-2 | EP-001 |\n| US-002")
                       .replace("S-001#page-3 |\n\n<!-- section: acc", "S-001#page-3 |  |\n\n<!-- section: acc"),
                       encoding="utf-8", newline="\n")
    root = project.parents[3]
    run = subprocess.run([sys.executable, str(SCRIPT), "render", str(project), "--root", str(root)],
                         capture_output=True, text=True, encoding="utf-8")
    assert "## EP-001 Order board (must)" in run.stdout and "## No epic" in run.stdout, run.stdout + run.stderr
