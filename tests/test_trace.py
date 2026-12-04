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
    (plans / "plan.md").write_text(f"### Task 1 [scenario: {OFF}]\n", encoding="utf-8")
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
