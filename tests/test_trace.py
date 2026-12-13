import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from zavisha_core.changes import log_progress, new_change
from zavisha_core.results import CheckStatus
from zavisha_core.trace import (TraceUnavailable, build_matrix, find_change_dir, format_matrix, model_report,
                                run_trace, trace_checks)

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "openspec-project"
SCRIPT = REPO / "plugins" / "zavisha" / "scripts" / "trace.py"
CHANGE = "add-task-reminders"
DUE = "task-due-tomorrow"
OFF = "reminders-turned-off"
NOW = datetime(2026, 12, 4, 9, 30, 15)


def _by_id(results, check_id):
    return [r for r in results if r.check_id == check_id]


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    tasks = root / "openspec" / "changes" / CHANGE / "tasks.md"
    tasks.write_text(
        "# Tasks\n\n"
        f"- [ ] 1.1 Find open tasks due within 24 hours [scenario: {DUE}]\n"
        f"- [ ] 1.2 Honour the per-task opt-out [scenario: {OFF}]\n",
        encoding="utf-8")
    tests = root / "tests"
    tests.mkdir()
    (tests / "test_reminders.py").write_text(
        f'def test_due():\n    """scenario: {DUE}"""\n\n\ndef test_off():\n    # scenario: {OFF}\n',
        encoding="utf-8")
    (tests / "reminders.spec.ts").write_text(f"// [scenario: {DUE}]\n", encoding="utf-8")
    return root


def test_matrix_links(project):
    rows = {r.scenario: r for r in build_matrix(project, CHANGE)}
    assert set(rows) == {DUE, OFF}
    due = rows[DUE]
    assert due.requirement == "Due-soon reminder"
    assert len(due.tasks) == 1 and due.tasks[0].startswith(
        f"openspec/changes/{CHANGE}/tasks.md:3: - [ ] 1.1 Find open tasks")
    assert due.tests == ["tests/reminders.spec.ts:1", "tests/test_reminders.py:2"]
    assert rows[OFF].tests == ["tests/test_reminders.py:6"]
    rows_list, results = run_trace(project, CHANGE)
    assert all(r.status is CheckStatus.PASSED for r in results), results
    assert f"| Due-soon reminder | {DUE} |" in format_matrix(rows_list)


def test_missing_test_fails(project):
    (project / "tests" / "test_reminders.py").write_text("def test_due():\n    pass\n", encoding="utf-8")
    (project / "tests" / "reminders.spec.ts").unlink()
    _, results = run_trace(project, CHANGE)
    failed = _by_id(results, "trace.scenario-has-test")
    assert {r.status for r in failed} == {CheckStatus.FAILED}
    assert {DUE, OFF} == {s for s in (DUE, OFF) if any(s in r.message for r in failed)}
    assert _by_id(results, "trace.scenario-has-task")[0].status is CheckStatus.PASSED


def test_missing_task_fails(project):
    (project / "openspec" / "changes" / CHANGE / "tasks.md").write_text("# Tasks\n", encoding="utf-8")
    _, results = run_trace(project, CHANGE)
    assert [r.status for r in _by_id(results, "trace.scenario-has-task")] == [CheckStatus.FAILED] * 2


def test_orphan_tag_fails(project):
    (project / "tests" / "test_extra.py").write_text("# scenario: no-such-scenario\n", encoding="utf-8")
    with (project / "openspec" / "changes" / CHANGE / "tasks.md").open("a", encoding="utf-8") as fh:
        fh.write("- [ ] 1.3 Ghost [scenario: ghost-scenario]\n")
    _, results = run_trace(project, CHANGE)
    orphans = {r.message.split("'")[1]: r for r in _by_id(results, "trace.orphan-tag")}
    assert all(r.status is CheckStatus.FAILED for r in orphans.values())
    assert orphans["scenario: no-such-scenario"].location == "tests/test_extra.py:1"
    assert orphans["scenario: ghost-scenario"].location == f"openspec/changes/{CHANGE}/tasks.md:5"


def test_duplicate_scenario_slug_fails(project):
    spec = project / "openspec" / "changes" / CHANGE / "specs" / "task-reminders" / "spec.md"
    spec.write_text(spec.read_text(encoding="utf-8").replace("Reminders turned off", "Task due tomorrow"),
                    encoding="utf-8")
    _, results = run_trace(project, CHANGE)
    assert [r.status for r in _by_id(results, "trace.duplicate-scenario")] == [CheckStatus.FAILED]


def test_vendor_dirs_and_plans(project):
    vendor = project / "node_modules" / "pkg"
    vendor.mkdir(parents=True)
    (vendor / "x.test.js").write_text("// scenario: vendor-ghost\n", encoding="utf-8")
    plans = project / "docs" / "superpowers" / "plans"
    plans.mkdir(parents=True)
    (plans / "plan.md").write_text(f"### Task 1 of {CHANGE} [scenario: {OFF}]\n", encoding="utf-8")
    rows = {r.scenario: r for r in build_matrix(project, CHANGE)}
    assert "vendor-ghost" not in rows
    assert any(t.startswith("docs/superpowers/plans/plan.md:1:") for t in rows[OFF].tasks)


def test_main_specs_leave_tasks_unverified(tmp_path):
    root = tmp_path / "p"
    spec_dir = root / "openspec" / "specs" / "cap"
    spec_dir.mkdir(parents=True)
    (root / "openspec" / "config.yaml").write_text("schema: spec-driven\n", encoding="utf-8")
    (spec_dir / "spec.md").write_text(
        "## Requirements\n\n### Requirement: A\nThe system SHALL do A.\n\n#### Scenario: Do a\n"
        "- **WHEN** x\n- **THEN** y\n", encoding="utf-8")
    (root / "test_a.py").write_text("# scenario: do-a\n", encoding="utf-8")
    _, results = run_trace(root, None)
    assert _by_id(results, "trace.scenario-has-task")[0].status is CheckStatus.UNVERIFIED
    assert _by_id(results, "trace.scenario-has-test")[0].status is CheckStatus.PASSED


def test_model_report_counts(tmp_path):
    change_dir = new_change(tmp_path, "Reminders", "full", NOW)
    for stage, model in [("build", "sonnet"), ("specify", "opus"), ("build", "sonnet"), ("build", "haiku"),
                         ("explore", "sonnet")]:
        log_progress(change_dir, stage, "t", model, "ok", NOW)
    lines = model_report(change_dir).splitlines()
    assert lines[0] == "| Stage | Model | Tasks |"
    assert lines[2:] == ["| explore | sonnet | 1 |", "| specify | opus | 1 |", "| build | haiku | 1 |",
                         "| build | sonnet | 2 |"]
    empty = new_change(tmp_path, "Other", "full", NOW)
    assert "no progress recorded" in model_report(empty)


def test_find_change_dir_latest(tmp_path):
    first = new_change(tmp_path, "Reminders", "full", datetime(2026, 11, 1))
    latest = new_change(tmp_path, "Reminders", "full", NOW)
    assert find_change_dir(tmp_path, "reminders") == latest != first
    assert find_change_dir(tmp_path, "nothing") is None


def test_no_engine_dir_is_unverified(tmp_path):
    rows, results = run_trace(tmp_path, None)
    assert rows == []
    assert [(r.check_id, r.status) for r in results] == [("trace.engine", CheckStatus.UNVERIFIED)]
    with pytest.raises(TraceUnavailable):
        build_matrix(tmp_path, CHANGE)


def test_unknown_change_unverified_and_invalid_id_error(project):
    assert [r.status for r in run_trace(project, "nope")[1]] == [CheckStatus.UNVERIFIED]
    _, results = run_trace(project, "../evil")
    assert [r.status for r in results] == [CheckStatus.ERROR]


def _run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8")


def test_cli_matrix_and_exit_codes(project):
    ok = _run("--root", str(project), "--change", CHANGE)
    assert ok.returncode == 0, ok.stderr
    assert DUE in ok.stdout and "trace.orphan-tag" in ok.stdout
    (project / "tests" / "reminders.spec.ts").unlink()
    (project / "tests" / "test_reminders.py").write_text("", encoding="utf-8")
    assert _run("--root", str(project), "--change", CHANGE).returncode == 1
    assert _run("--root", str(project / "missing")).returncode == 2


def test_cli_models(project):
    change_dir = new_change(project, CHANGE, "full", NOW)
    log_progress(change_dir, "build", "t", "sonnet", "ok", NOW)
    out = _run("--root", str(project), "--change", CHANGE, "--models")
    assert out.returncode == 0 and "| build | sonnet | 1 |" in out.stdout
    assert _run("--root", str(project), "--change", "nothing", "--models").returncode == 2
    assert _run("--root", str(project), "--models").returncode == 2


# ---- fix round 1 ----

def _add_change(project, change_id, scenario):
    spec = project / "openspec" / "changes" / change_id / "specs" / "cap" / "spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text(
        "## ADDED Requirements\n\n### Requirement: Other\nThe system SHALL x.\n\n"
        f"#### Scenario: {scenario}\n- **WHEN** a\n- **THEN** b\n", encoding="utf-8")


def _plan(project, name, text):
    plans = project / "docs" / "superpowers" / "plans"
    plans.mkdir(parents=True, exist_ok=True)
    (plans / name).write_text(text, encoding="utf-8")


def test_plan_of_other_change_not_counted(project):
    (project / "openspec" / "changes" / CHANGE / "tasks.md").write_text("# Tasks\n", encoding="utf-8")
    _plan(project, "other.md", f"### Task 1 for add-other-thing [scenario: {DUE}]\n")
    _plan(project, "partial.md", f"### Task 1 for {CHANGE}-v2 [scenario: {OFF}] [scenario: ghost-x]\n")
    rows, results = run_trace(project, CHANGE)
    assert all(not r.tasks for r in rows)
    assert not _by_id(results, "trace.orphan-tag") or all(
        r.status is CheckStatus.PASSED for r in _by_id(results, "trace.orphan-tag"))


def test_plan_tag_of_other_change_is_not_orphan(project):
    _add_change(project, "add-other-thing", "Other scenario")
    _plan(project, "p.md", f"### Task 1 for {CHANGE} [scenario: other-scenario] [scenario: {OFF}]\n")
    rows, results = run_trace(project, CHANGE)
    assert all(r.status is CheckStatus.PASSED for r in _by_id(results, "trace.orphan-tag"))
    assert not any(r.scenario == "other-scenario" for r in rows)


def test_plan_typo_tag_is_orphan(project):
    _plan(project, "p.md", f"### Task 1 for {CHANGE} [scenario: reminders-turned-of]\n")
    _, results = run_trace(project, CHANGE)
    orphan = [r for r in _by_id(results, "trace.orphan-tag") if r.status is CheckStatus.FAILED]
    assert [r.location for r in orphan] == ["docs/superpowers/plans/p.md:1"]


def test_test_tag_of_main_spec_or_other_change_is_not_orphan(project):
    _add_change(project, "add-other-thing", "Other scenario")
    main = project / "openspec" / "specs" / "cap" / "spec.md"
    main.parent.mkdir(parents=True)
    main.write_text("## Requirements\n\n### Requirement: M\nThe system SHALL m.\n\n#### Scenario: Main one\n"
                    "- **WHEN** a\n- **THEN** b\n", encoding="utf-8")
    (project / "tests" / "test_more.py").write_text("# scenario: main-one\n# scenario: other-scenario\n",
                                                    encoding="utf-8")
    _, results = run_trace(project, CHANGE)
    assert [r.status for r in _by_id(results, "trace.orphan-tag")] == [CheckStatus.PASSED]


@pytest.mark.parametrize("line", [
    "# the scenario: when the user logs in",
    "x = 1  # myscenario: task-due-tomorrow",
    "scenario: task-due-tomorrow",              # no comment marker
    "# scenario: task_due",                     # slug glued to a word character
    "# scenario: ghost-tag_x",
])
def test_non_tags_are_ignored(project, line):
    (project / "tests" / "test_prose.py").write_text(line + "\n", encoding="utf-8")
    _, results = run_trace(project, CHANGE)
    assert all(r.status is CheckStatus.PASSED for r in _by_id(results, "trace.orphan-tag")), line


@pytest.mark.parametrize("line", [
    "# scenario: ghost-a", "// scenario: ghost-a.", "-- scenario: ghost-a, other", "/* scenario: ghost-a */",
    '"""scenario: ghost-a"""', "# see [scenario: ghost-a]", "<!-- scenario: ghost-a -->", "# (scenario: ghost-a)",
])
def test_real_tags_are_found(project, line):
    (project / "tests" / "test_tags.py").write_text(line + "\n", encoding="utf-8")
    _, results = run_trace(project, CHANGE)
    assert any(r.status is CheckStatus.FAILED and "ghost-a" in r.message
               for r in _by_id(results, "trace.orphan-tag")), line


def test_orphan_is_explicit_field(project):
    (project / "tests" / "test_x.py").write_text("# scenario: ghost-a\n", encoding="utf-8")
    rows = build_matrix(project, CHANGE)
    assert [r.orphan for r in rows] == [False, False, True]
    assert rows[-1].requirement == ""


def test_skipped_files_reported_unverified(project):
    (project / "tests" / "test_bin.py").write_bytes(b"\xff\xfe\x00bad")
    _, results = run_trace(project, CHANGE)
    skipped = _by_id(results, "trace.skipped")
    assert [r.status for r in skipped] == [CheckStatus.UNVERIFIED]
    assert "test_bin.py" in skipped[0].message and "1 file" in skipped[0].message


def test_missing_tasks_md_is_one_unverified(project):
    (project / "openspec" / "changes" / CHANGE / "tasks.md").unlink()
    _, results = run_trace(project, CHANGE)
    assert [r.status for r in _by_id(results, "trace.tasks")] == [CheckStatus.UNVERIFIED]
    assert not _by_id(results, "trace.scenario-has-task")


def test_directory_named_like_test_is_ignored(project):
    (project / "tests" / "test_dir.py").mkdir()
    _, results = run_trace(project, CHANGE)
    assert not _by_id(results, "trace.skipped")


def test_find_change_dir_numeric_suffix_order(tmp_path):
    base = tmp_path / ".zavisha" / "changes"
    for name in ("20260101-x", "20260101-x-2", "20260101-x-10"):
        (base / name).mkdir(parents=True)
    assert find_change_dir(tmp_path, "x").name == "20260101-x-10"


def test_cli_models_unreadable_progress_is_error(project):
    change_dir = new_change(project, CHANGE, "full", NOW)
    (change_dir / "progress.md").write_bytes(b"\xff\xfe\x00bad")
    out = _run("--root", str(project), "--change", CHANGE, "--models")
    assert out.returncode == 2 and "trace.models" in out.stdout


# --- goal report: GOAL -> US -> AC -> scenario ----------------------------------------------------------

def _goal_knowledge(root):
    k = root / "knowledge"
    (k / "analysis" / "user-stories").mkdir(parents=True, exist_ok=True)
    (k / "product.md").write_text(
        "<!-- section: goals -->\n## Goals\n\n| ID | Change | Source |\n|----|--------|--------|\n"
        "| GOAL-001 | fewer missed deadlines | S-001 |\n| GOAL-002 | shorter onboarding | S-001 |\n"
        "| GOAL-003 | Example: placeholder | S-001 |\n", encoding="utf-8")
    (k / "analysis" / "user-stories" / "reminders.md").write_text(
        "<!-- section: stories -->\n## Stories\n\n| ID | As a | Goal | Priority |\n|----|----|----|----|\n"
        "| US-001 | ROLE-001 | GOAL-001 | must |\n| US-002 | ROLE-001 |  | could |\n\n"
        "<!-- section: acceptance-criteria -->\n## Acceptance criteria\n\n"
        "| ID | Story | Path | Given |\n|----|----|----|----|\n"
        "| AC-001 | US-001 | happy | a task is due |\n| AC-002 | US-001 | negative | reminders are off |\n"
        "| AC-003 | US-002 | happy | x |\n", encoding="utf-8")


def test_goal_rows_trace_up_to_scenarios(tmp_path):
    from zavisha_core.trace import format_goal_rows, goal_rows
    _goal_knowledge(tmp_path)
    rows = goal_rows(tmp_path, ["ac-001-reminder-sent", "ac-0011-other", "task-due-tomorrow"])
    got = [(r.goal, r.story, r.criterion, r.path, r.scenarios) for r in rows]
    assert got == [
        ("GOAL-001", "US-001", "AC-001", "happy", ["ac-001-reminder-sent"]),
        ("GOAL-001", "US-001", "AC-002", "negative", []),
        ("GOAL-002", "", "", "", []),
        ("", "US-002", "AC-003", "happy", []),
    ]
    text = format_goal_rows(rows)
    assert "| problem | goal | epic | story | criterion | path | scenario |" in text
    assert "| - | GOAL-002 | - | (no story) | - | - | - |" in text
    assert "| - | (no goal) | - | US-002 | AC-003 | happy | - |" in text


def _epic_knowledge(root, epic_cell):
    _goal_knowledge(root)
    path = root / "knowledge" / "analysis" / "user-stories" / "reminders.md"
    text = path.read_text(encoding="utf-8")
    text = text.replace("| ID | As a | Goal | Priority |\n|----|----|----|----|\n"
                        "| US-001 | ROLE-001 | GOAL-001 | must |",
                        "| ID | As a | Goal | Epic | Priority |\n|----|----|----|----|----|\n"
                        f"| US-001 | ROLE-001 | GOAL-001 | {epic_cell} | must |")
    text = text.replace("| US-002 | ROLE-001 |  | could |", "| US-002 | ROLE-001 |  |  | could |")
    path.write_text(text, encoding="utf-8")


def test_goal_rows_epic_column(tmp_path):
    from zavisha_core.trace import format_goal_rows, goal_rows
    _epic_knowledge(tmp_path, "EP-002")
    rows = goal_rows(tmp_path, [])
    assert [(r.story, r.epic) for r in rows if r.story] == [
        ("US-001", "EP-002"), ("US-001", "EP-002"), ("US-002", "")]
    assert "| - | GOAL-001 | EP-002 | US-001 | AC-001 | happy | - |" in format_goal_rows(rows)


def test_goal_rows_placeholder_epic_is_dash(tmp_path):
    from zavisha_core.trace import format_goal_rows, goal_rows
    _epic_knowledge(tmp_path, "EP-NNN")
    rows = goal_rows(tmp_path, [])
    assert all(r.epic == "" for r in rows)
    assert "| - | GOAL-001 | - | US-001 | AC-001 | happy | - |" in format_goal_rows(rows)


def test_goal_rows_task_test_counts(tmp_path):
    from zavisha_core.trace import TraceRow, format_goal_rows, goal_rows
    _goal_knowledge(tmp_path)
    matrix = [TraceRow("R1", "ac-001-reminder-sent", ["t1", "t2"], ["a.py:1"]),
              TraceRow("R2", "ac-001-reminder-sent", ["t2", "t3"], ["a.py:1"])]
    rows = goal_rows(tmp_path, ["ac-001-reminder-sent"], matrix)
    assert rows[0].coverage == {"ac-001-reminder-sent": (3, 1)}
    assert "ac-001-reminder-sent (tasks 3, tests 1)" in format_goal_rows(rows)
    assert goal_rows(tmp_path, ["ac-001-reminder-sent"])[0].coverage == {}


def _problem_knowledge(root, problem_cell="PROB-001"):
    _goal_knowledge(root)
    k = root / "knowledge"
    (k / "product.md").write_text(
        "<!-- section: goals -->\n## Goals\n\n| ID | Problem | Change | Source |\n|----|----|----|----|\n"
        f"| GOAL-001 | {problem_cell} | fewer missed deadlines | S-001 |\n", encoding="utf-8")
    (k / "analysis" / "problems").mkdir(parents=True, exist_ok=True)
    (k / "analysis" / "problems" / "frame.md").write_text(
        "<!-- section: problems -->\n## Problems\n\n| ID | Problem |\n|----|----|\n"
        "| PROB-001 | deadlines missed |\n| PROB-002 | slow onboarding |\n", encoding="utf-8")


def test_goal_rows_problem_column(tmp_path):
    from zavisha_core.trace import format_goal_rows, goal_rows
    _problem_knowledge(tmp_path)
    rows = goal_rows(tmp_path, [])
    mine = [r for r in rows if r.goal == "GOAL-001"]
    assert mine and all(r.problem == "PROB-001" for r in mine)
    assert "| PROB-001 | GOAL-001 |" in format_goal_rows(rows)


def test_goal_rows_problem_without_goal(tmp_path):
    from zavisha_core.trace import format_goal_rows, goal_rows
    _problem_knowledge(tmp_path)
    rows = goal_rows(tmp_path, [])
    only = [r for r in rows if r.problem == "PROB-002"]
    assert len(only) == 1 and only[0].goal == "" and only[0].story == ""
    assert "| PROB-002 | (no goal) |" in format_goal_rows(rows)


def test_goal_rows_several_problems_in_one_goal(tmp_path):
    from zavisha_core.trace import goal_rows
    _problem_knowledge(tmp_path, "PROB-001, PROB-002")
    rows = goal_rows(tmp_path, [])
    assert {r.problem for r in rows if r.goal == "GOAL-001"} == {"PROB-001, PROB-002"}
    assert not [r for r in rows if not r.goal and not r.story]


def test_goal_rows_old_goals_table(tmp_path):
    from zavisha_core.trace import format_goal_rows, goal_rows
    _goal_knowledge(tmp_path)
    rows = goal_rows(tmp_path, [])
    assert all(r.problem == "" for r in rows)
    assert "| - | GOAL-001 |" in format_goal_rows(rows)


def test_goal_rows_empty_without_analysis(tmp_path):
    from zavisha_core.trace import goal_rows
    assert goal_rows(tmp_path, ["x"]) == []


def test_cli_prints_goal_table(project):
    _goal_knowledge(project)
    out = _run("--root", str(project), "--change", CHANGE)
    assert out.returncode == 0, out.stderr
    assert "Problems to goals, epics, stories, criteria, scenarios, tasks and tests:" in out.stdout
    assert "| - | GOAL-001 | - | US-001 | AC-002 | negative | - |" in out.stdout


def test_goal_rows_problem_with_themes(tmp_path):
    from zavisha_core.trace import format_goal_rows, goal_rows
    _problem_knowledge(tmp_path)
    (tmp_path / "knowledge" / "analysis" / "problems" / "frame.md").write_text(
        "<!-- section: problems -->\n## Problems\n\n| ID | Problem | Who | Cost | Stated as | Evidence |\n"
        "|----|----|----|----|----|----|\n"
        "| PROB-001 | deadlines missed | ROLE-001 | no data | | THM-001; S-001#page-1 |\n"
        "| PROB-002 | slow onboarding | ROLE-001 | no data | | S-001#page-1 |\n", encoding="utf-8")
    text = format_goal_rows(goal_rows(tmp_path, []))
    assert "| PROB-001 (THM-001) | GOAL-001 |" in text
    assert "| PROB-002 | (no goal) |" in text
