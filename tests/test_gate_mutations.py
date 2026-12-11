from pathlib import Path

from zavisha_core.eval import gate_mutations as gm
from zavisha_core.results import CheckStatus

RESEARCH_CHECKS = ("analysis.source-kind", "analysis.source-duplicate", "analysis.theme-evidence",
                   "analysis.theme-breadth", "analysis.theme-not-conclusion")
TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "analyst" / "templates"


def test_reference_project_has_no_failure(tmp_path):
    paths = gm.build_reference(tmp_path, TEMPLATES)
    results = gm._check(paths, tmp_path)
    assert not [r for r in results if r.status is CheckStatus.FAILED], results
    # The one honest unknown (NFR-002, no data with an open question) is reported, not failed.
    assert [r.status for r in results if r.check_id == "analysis.nodata-question"] == [CheckStatus.UNVERIFIED]
    # The problem's cost is an honest unknown with an open question naming PROB-001: unverified, not failed.
    assert [r.status for r in results if r.check_id == "analysis.problem-cost"] == [CheckStatus.UNVERIFIED]
    assert [r.status for r in results if r.check_id == "knowledge.goal-problem"] == [CheckStatus.PASSED]
    assert len(paths) == 4
    assert gm.RESEARCH_REL in {p.relative_to(tmp_path).as_posix() for p in paths}
    research = [r for r in results if r.check_id in RESEARCH_CHECKS]
    assert {r.check_id for r in research} == set(RESEARCH_CHECKS)
    assert all(r.status is CheckStatus.PASSED for r in research), research


def test_every_mutation_applies_and_known_classes_are_caught():
    clean_alarms, outcomes = gm.run(TEMPLATES)
    assert len(outcomes) == len(gm.MUTATIONS)
    caught = {o.mutation.id: o.caught_by for o in outcomes}
    assert "analysis.nfr-measurable" in caught["M10"]
    assert "analysis.nfr-measurable" in caught["M11"]
    assert "analysis.nodata-question" in caught["M12"]
    assert "analysis.nfr-applies" in caught["M13"]
    assert "analysis.nfr-verification" in caught["M14"]
    assert "analysis.nfr-category" in caught["M15"]
    assert "analysis.story-negative" in caught["M07"]
    assert "analysis.req-orphan" in caught["M08"]
    assert "analysis.story-goal" in caught["M16"]
    assert "analysis.criterion-path" in caught["M17"]
    assert "analysis.req-goal" in caught["M18"]
    assert "analysis.req-threshold" in caught["M09"]
    assert "domain.state-exit" in caught["M19"]
    assert "domain.state-term" in caught["M20"]
    assert "knowledge.exclusion-source" in caught["M21"]
    assert "analysis.problem-evidence" in caught["M22"]
    assert "knowledge.goal-problem" in caught["M23"]
    assert "analysis.theme-breadth" in caught["M24"]
    assert "analysis.theme-not-conclusion" in caught["M25"]
    assert len(outcomes) == 25 and all(o.detected for o in outcomes)
    assert all(r.status is not CheckStatus.FAILED for r in clean_alarms)


def test_report_lists_every_mutation():
    clean_alarms, outcomes = gm.run(TEMPLATES)
    text = gm.report(clean_alarms, outcomes)
    for m in gm.MUTATIONS:
        assert f"| {m.id} |" in text
    assert text.startswith("Detected: ")


def test_goal_use_in_knowledge_lint(tmp_path):
    from zavisha_core.knowledge_checks import check_goal_use
    kdir = tmp_path / "knowledge"
    kdir.mkdir()
    (kdir / "product.md").write_text(
        "<!-- section: goals -->\n## Goals\n\n| ID | Change | Source |\n|----|--------|--------|\n"
        "| GOAL-001 | fewer conflicts | S-001 |\n| GOAL-002 | Example: placeholder | S-001 |\n"
        "| GOAL-003 | shorter queue | S-001 |\n", encoding="utf-8")
    (kdir / "stories.md").write_text("| US-001 | x | GOAL-001 |\n", encoding="utf-8")
    results = check_goal_use(kdir)
    assert [(r.status, "GOAL-003" in r.message) for r in results] == [(CheckStatus.UNVERIFIED, True)]
    (kdir / "product.md").unlink()
    assert [r.status for r in check_goal_use(kdir)] == [CheckStatus.SKIPPED]


def test_render_shows_criterion_path(tmp_path):
    from zavisha_core.stories import Criterion, Story, render
    story = Story("US-001", "organizer", "book a room", "avoid conflicts", "must", "S-001",
                  [Criterion("AC-002", "room taken", "I book", "booking refused", "S-001", "negative")])
    i18n_dir = TEMPLATES.parents[2] / "core" / "zavisha_core" / "i18n"
    assert "- AC-002 (negative)" in render([story], "en", i18n_dir)
