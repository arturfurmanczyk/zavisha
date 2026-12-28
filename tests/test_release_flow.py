"""The whole way of one release through the script, the checks and the approval, on a real git repository."""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from zavisha_core import (flags, release_checks, release_health, release_log, release_plan, release_profile,
                          release_scan)
from zavisha_core import release_spec as spec
from zavisha_core.approval import approve
from zavisha_core.artifact import parse_artifact
from zavisha_core.results import CheckResult, CheckStatus

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "release"
SOURCE = "docs/deployment.md"
PROFILE = f"""version: 1
source_ref: main
tests:
  - {{id: all, run: ["python", "check.py"], timeout_min: 1}}
migrations: ["migrations/*"]
backup: {{step: backup, last_restore_test: null}}
steps:
  - {{id: backup, title: Backup, how: command, text: 'ssh shop.example "backup"', done_when: OK, source: {SOURCE}}}
  - {{id: deploy, title: New version, how: manual, text: Click Redeploy, done_when: Finished, source: {SOURCE}}}
  - {{id: migrate, title: Migration, how: command, text: 'ssh shop.example "migrate"', done_when: OK, source: {SOURCE}, only: migrations, reversible: false}}
rollback:
  - {{id: previous, title: Previous version, how: manual, text: Redeploy the previous one, done_when: Finished, source: {SOURCE}}}
health:
  - {{id: api, url: "https://shop.example.com/health"}}
"""
REL = "REL-001"
OK_HEALTH = [CheckResult("release.health.api", CheckStatus.PASSED, "status 200 as expected")]
BAD_HEALTH = [CheckResult("release.health.api", CheckStatus.FAILED, "expected status 200, got 500")]


@pytest.fixture(scope="module")
def script():
    found = importlib.util.spec_from_file_location("release_script", PLUGIN / "scripts" / "release.py")
    module = importlib.util.module_from_spec(found)
    before = list(sys.path)
    found.loader.exec_module(module)
    sys.path[:] = before
    return module


def git(root, *args):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    for who in ("AUTHOR", "COMMITTER"):
        env |= {f"GIT_{who}_NAME": "Test", f"GIT_{who}_EMAIL": "test@example.com"}
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, encoding="utf-8", env=env)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def write(root, name, text):
    path = Path(root) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def commit(root, message="change", *names):
    git(root, "add", *(names or ["-A"]))
    git(root, "commit", "-q", "-m", message)
    return git(root, "rev-parse", "HEAD")


def clean_scan(scan_id):
    def run(root, scope, mode, now, *_):
        return spec.ScanResult(spec.RunResult(scan_id, spec.PASSED, scope.target, spec.now_text(now), "0 finding(s)"))
    return run


@pytest.fixture(autouse=True)
def no_scanner_no_network(monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.setattr(release_scan, "secrets", clean_scan("secrets"))
    monkeypatch.setattr(release_scan, "dependencies", clean_scan("dependencies"))
    monkeypatch.setattr(release_health, "probe", lambda profile: OK_HEALTH)


@pytest.fixture(scope="module")
def prepared(tmp_path_factory, script):
    """A project with a plan of one change with a migration: tests and scans done, one criterion, no result yet."""
    root = tmp_path_factory.mktemp("release") / "sklep ze spacją"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    write(root, ".gitignore", ".zavisha/state/\n__pycache__/\n")
    write(root, "check.py", "print('ok')\n")
    write(root, "app.py", "x = 1\n")
    write(root, ".zavisha/config.yml", "work_model: ai-native\n")
    write(root, ".zavisha/release.yml", PROFILE)
    first = commit(root, "first")
    write(root, "app.py", "x = 2\n")
    write(root, "migrations/001 add.sql", "select 1;\n")
    commit(root, "second")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(release_scan, "secrets", clean_scan("secrets"))
        patch.setattr(release_scan, "dependencies", clean_scan("dependencies"))
        for args in (["new", "--target", "main", "--base", first, "--release-version", "1.1"], ["test", REL],
                     ["scan", REL]):
            assert script.main(["--root", str(root), *args]) == 0, args
    plan = spec.plan_path(root, REL)
    text = plan.read_text(encoding="utf-8").replace("owner: TBD", "owner: Ann")
    header = "|----|-----------|-------------|--------------|--------|------|----|------|\n"
    assert header in text
    plan.write_text(text.replace(header, header + "| ACC-001 | The total is right |  | Open the basket |  |  |  |  |\n"),
                    encoding="utf-8", newline="\n")
    return root


@pytest.fixture
def project(prepared, tmp_path):
    root = tmp_path / "sklep ze spacją"
    shutil.copytree(prepared, root)
    return root


@pytest.fixture
def run(script, project, capsys):
    def call(*args):
        capsys.readouterr()
        code = script.main(["--root", str(project), *args])
        return code, capsys.readouterr().out
    return call


def plan_of(root):
    return spec.plan_path(root, REL)


def approve_plan(root):
    return approve(plan_of(root), "Ann", "", datetime.now(), root / "knowledge" / "log.md")


def bad_ids(root):
    return {r.check_id for r in release_checks.blockers(root, plan_of(root))}


@pytest.fixture
def accepted(project, run):
    assert run("accept", REL, "ACC-001", "--result", "pass", "--by", "Bea")[0] == 0
    return project


@pytest.fixture
def approved(accepted):
    results = approve_plan(accepted)
    assert any(r.check_id == "approval.approve" for r in results), results
    return accepted


@pytest.fixture
def started(approved, run):
    code, out = run("ship", REL, "start")
    assert code == 0, out
    return approved


def refused_unchanged(root, *expected):
    before = plan_of(root).read_bytes()
    results = approve_plan(root)
    assert (results[0].check_id, results[0].status) == ("approval.release-plan", CheckStatus.FAILED), results
    assert set(expected) <= {r.check_id for r in results}, results
    assert plan_of(root).read_bytes() == before and not (root / "knowledge" / "log.md").exists()


# --- the approval ---

def test_the_way_to_a_released_version(started, run):
    code, out = run("ship", REL, "next")
    assert code == 0 and 'ssh shop.example "backup"' in out and "A person runs this command" in out
    for step in ("backup", "deploy"):
        assert run("ship", REL, "step", step, "--result", "done")[0] == 0
    code, out = run("ship", REL, "next")
    assert "This step cannot be undone." in out
    assert run("ship", REL, "finish", "--outcome", "released")[0] == 1
    assert run("ship", REL, "step", "migrate", "--result", "done")[0] == 0
    code, out = run("ship", REL, "finish", "--outcome", "released")
    assert code == 1 and "health" in out
    assert run("ship", REL, "health")[0] == 0
    assert run("ship", REL, "finish", "--outcome", "released")[0] == 0
    target = release_plan.parse(plan_of(started)).target
    assert release_log.last_released(started) == target
    assert "has ended: released" in run("ship", REL, "status")[1]
    write(started, "app.py", "x = 3\n")
    commit(started, "third")
    assert run("new", "--target", "HEAD")[0] == 0
    assert release_plan.parse(spec.plan_path(started, "REL-002")).base == target


def test_the_approval_names_every_result_and_person_and_stores_the_digest(accepted):
    results = approve_plan(accepted)
    row = next(r for r in results if r.check_id == "approval.release-plan")
    assert row.status is CheckStatus.PASSED and "ACC-001 pass (Bea)" in row.message
    plan = release_plan.parse(plan_of(accepted))
    assert plan.status == "approved" and plan.approved_body == release_checks.digest(plan_of(accepted))
    assert "release.restore-test" in row.message  # a warning, not a refusal


def test_no_gate_report_does_not_open_a_way_around_the_checks(project):
    refused_unchanged(project, "release.acceptance")


@pytest.mark.parametrize("edit, expected", [
    ("code", "release.target"), ("untracked", "release.target"), ("profile", "release.profile"),
    ("table", "release.tests"), ("state", "release.tests"), ("no-scan", "release.secrets"),
])
def test_what_changed_since_the_checks_stops_the_approval(accepted, edit, expected):
    state = spec.state_dir(accepted, REL)
    if edit == "code":
        write(accepted, "app.py", "x = 9\n")
    elif edit == "untracked":
        write(accepted, "new.py", "y = 1\n")
    elif edit == "profile":
        write(accepted, ".zavisha/release.yml", PROFILE.replace("Click Redeploy", "Click Deploy"))
    elif edit == "table":
        text = plan_of(accepted).read_text(encoding="utf-8")
        text, count = re.subn(r"(\| tests\.all \| )passed", r"\1skipped", text)
        assert count == 1
        plan_of(accepted).write_text(text, encoding="utf-8", newline="\n")
    elif edit == "state":
        (state / "tests.json").unlink()
    else:
        (state / "secrets.json").unlink()
    refused_unchanged(accepted, expected)


def test_failed_tests_cannot_be_painted_over_in_the_plan(accepted):
    plan = release_plan.parse(plan_of(accepted))
    row = plan.checks[0]
    spec.save_tests(accepted, REL, [spec.RunResult("tests.all", spec.FAILED, row.commit, row.at, "exit code 1")],
                    release_profile.load(accepted).tests)
    refused_unchanged(accepted, "release.tests")


def scan_with(state, *findings):
    def run(root, scope, mode, now, *_):
        return spec.ScanResult(spec.RunResult("secrets", state, scope.target, spec.now_text(now), "a note"), findings)
    return run


def test_a_found_secret_cannot_be_accepted(accepted, run, monkeypatch):
    found = spec.ScanFinding("rule:my file.py:3:files", "secret matched by the rule", "my file.py:3", "critical")
    monkeypatch.setattr(release_scan, "secrets", scan_with(spec.FAILED, found))
    assert run("scan", REL)[0] == 1
    code, out = run("finding", REL, "SEC-001", "--decision", "accept", "--reason", "old", "--by", "Bea")
    assert code == 1 and ".gitleaksignore" in out
    assert run("finding", REL, "SEC-001", "--decision", "fix", "--reason", "old", "--by", "Bea")[0] == 0
    release_plan.set_finding(plan_of(accepted), "SEC-001", "accept", "old", "Bea")  # past the script
    refused_unchanged(accepted, "release.secrets")


def test_a_scan_that_did_not_run_needs_a_person(accepted, run, monkeypatch):
    note = spec.ScanFinding("scan:secrets", "the secret scan was not run: no Docker", "", "unknown")
    monkeypatch.setattr(release_scan, "secrets", scan_with(spec.SKIPPED, note))
    assert run("scan", REL)[0] == 2
    refused_unchanged(accepted, "release.secrets")
    assert run("finding", REL, "SEC-001", "--decision", "accept", "--reason", "no Docker here", "--by", "Bea")[0] == 0
    rows = {r.check_id: r for r in release_checks.check_plan(accepted, plan_of(accepted))}
    assert rows["release.secrets"].status is CheckStatus.UNVERIFIED and "not checked" in rows["release.secrets"].message
    assert any(r.check_id == "approval.approve" for r in approve_plan(accepted))


def test_a_scan_that_crashed_cannot_be_accepted(accepted, run, monkeypatch):
    monkeypatch.setattr(release_scan, "secrets", scan_with(spec.UNVERIFIED))
    assert run("scan", REL)[0] == 2
    refused_unchanged(accepted, "release.secrets")


# --- flags and threats ---

def add_flag(root, area, source="S-001", changes=()):
    templates = REPO / "plugins" / "zavisha" / "templates" / "analysis"
    flag_id, result = flags.add(root, area, "a fact", source, "idea", list(changes), date(2026, 1, 5), templates)
    assert flag_id, result
    return flag_id


def test_an_open_flag_of_no_change_stops_the_release(accepted):
    add_flag(accepted, "law")
    refused_unchanged(accepted, "release.flags")


def test_an_open_flag_of_another_change_does_not(accepted):
    add_flag(accepted, "law", changes=["other-change"])
    assert bad_ids(accepted) == set()


def test_a_flag_in_a_changed_file_belongs_to_the_release(accepted):
    flag_id = add_flag(accepted, "security", "app.py:1", ["other-change"])
    assert bad_ids(accepted) == {"release.flags", "release.threats"}
    done = flags.decide(accepted, flag_id, "accepted", "Ann", "known", "-", date(2026, 1, 6))
    assert done.status is CheckStatus.PASSED, done
    assert bad_ids(accepted) == {"release.threats"}
    text = plan_of(accepted).read_text(encoding="utf-8")
    header = "|----|-------------|---------------------|------------|---------------|------|------|\n"
    assert header in text
    for place, expected in (("app.py:1", set()), ("", {"release.threats"}), ("../x.py:1", {"release.threats"})):
        row = f"| THR-001 | login | guessing | limit | {place} | check.py:1 | {flag_id} |\n"
        plan_of(accepted).write_text(text.replace(header, header + row), encoding="utf-8", newline="\n")
        assert bad_ids(accepted) == expected, place


# --- rollback rules ---

@pytest.mark.parametrize("change, ok", [
    (("backup: {step: backup, last_restore_test: null}\n", ""), False),
    (("backup: {step: backup,", "backup: {step: migrate,"), False),
    (("reversible: false", "reversible: true"), True),
])
def test_a_migration_needs_a_backup_step_before_it(accepted, run, change, ok):
    write(accepted, ".zavisha/release.yml", PROFILE.replace(*change))
    assert run("refresh", REL)[0] == 0
    assert ("release.rollback" not in bad_ids(accepted)) is ok


def test_no_rollback_steps(accepted, run):
    head, tail = PROFILE.split("rollback:\n")
    write(accepted, ".zavisha/release.yml", head + "rollback: []\nhealth:\n" + tail.split("health:\n")[1])
    assert run("refresh", REL)[0] == 0
    assert bad_ids(accepted) == {"release.rollback"}


# --- after the approval ---

@pytest.mark.parametrize("old, new", [
    ("The total is right", "The total is wrong"), ('release_version: "1.1"', 'release_version: "1.2"'),
    ("owner: Ann", "owner: Eve"),
])
def test_a_plan_edited_by_hand_is_not_deployed(approved, run, old, new):
    text = plan_of(approved).read_text(encoding="utf-8")
    assert old in text
    plan_of(approved).write_text(text.replace(old, new), encoding="utf-8", newline="\n")
    code, out = run("ship", REL, "start")
    assert code == 1 and "changed after the approval" in out and not spec.log_path(approved, REL).exists()


def test_line_endings_do_not_break_the_approval(approved):
    path = plan_of(approved)
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert release_plan.parse(path).approved_body == release_checks.digest(path)


def test_an_approval_without_the_digest_is_not_enough(approved, run):
    text = re.sub(r"(?m)^approved_body:.*\n", "", plan_of(approved).read_text(encoding="utf-8"))
    plan_of(approved).write_text(text, encoding="utf-8", newline="\n")
    assert "older zavisha plugin" in run("ship", REL, "start")[1]


def test_a_draft_is_not_deployed(accepted, run):
    code, out = run("ship", REL, "start")
    assert code == 1 and "not approved" in out


def test_new_code_after_the_approval_is_not_deployed(approved, run):
    write(approved, "app.py", "x = 9\n")
    code, out = run("ship", REL, "start")
    assert code == 1 and "release.target" in out and release_log.in_progress(approved) == []


def test_a_changed_profile_stops_the_steps_but_not_the_way_back(started, run):
    write(started, ".zavisha/release.yml", PROFILE.replace("Click Redeploy", "Click Deploy"))
    code, out = run("ship", REL, "next")
    assert code == 1 and "Click" not in out
    code, out = run("ship", REL, "next", "--rollback")
    assert code == 2 and "Redeploy the previous one" in out


@pytest.mark.parametrize("command", [["refresh", REL], ["test", REL], ["scan", REL],
                                     ["accept", REL, "ACC-001", "--result", "fail", "--note", "x", "--by", "Bea"]])
def test_an_approved_plan_does_not_change(approved, run, command):
    before = plan_of(approved).read_bytes()
    assert run(*command)[0] == 1 and plan_of(approved).read_bytes() == before


def test_outside_the_window_only_with_a_reason(approved, script, run, monkeypatch):
    monkeypatch.setattr(release_profile, "in_window", lambda profile, now: False)
    window = spec.Window(("mon",), "07:00", "09:00", "Europe/Warsaw")
    real = script._steps
    monkeypatch.setattr(script, "_steps", lambda *a: (
        spec.Profile(**{**real(*a).__dict__, "window": window})))
    code, out = run("ship", REL, "start")
    assert code == 1 and "07:00-09:00 Europe/Warsaw" in out and release_log.in_progress(approved) == []
    assert run("ship", REL, "start", "--outside-window", "urgent fix")[0] == 0
    assert "urgent fix" in release_log.load(approved, REL)[0].note


def test_only_one_release_at_a_time(approved, run):
    now = datetime.now(timezone.utc)
    release_log.start(approved, "REL-007", "a" * 40, now)
    code, out = run("ship", REL, "start")
    assert code == 1 and "REL-007 is in progress" in out


def test_steps_are_recorded_only_in_order(started, run):
    code, out = run("ship", REL, "step", "migrate", "--result", "done")
    assert code == 1 and "the next one is 'backup'" in out
    assert run("ship", REL, "step", "nothing", "--result", "done")[0] == 1
    assert [e.event for e in release_log.load(started, REL)] == ["started"]


def test_a_failed_step_and_the_way_back(started, run, monkeypatch):
    assert run("ship", REL, "step", "backup", "--result", "done")[0] == 0
    code, out = run("ship", REL, "step", "deploy", "--result", "failed", "--note", "timeout")
    assert code == 1 and "a person decides" in out
    assert "deploy" in run("ship", REL, "next")[1]
    assert run("ship", REL, "finish", "--outcome", "rolled-back", "--note", "x")[0] == 1
    assert "Rollback step: previous" in run("ship", REL, "next", "--rollback")[1]
    assert run("ship", REL, "step", "previous", "--result", "done", "--rollback")[0] == 0
    assert run("ship", REL, "next")[0] == 1
    assert run("ship", REL, "finish", "--outcome", "released", "--note", "x")[0] == 1
    monkeypatch.setattr(release_health, "probe", lambda profile: BAD_HEALTH)
    assert run("ship", REL, "health")[0] == 1
    assert run("ship", REL, "finish", "--outcome", "rolled-back", "--note", "timeout")[0] == 1
    monkeypatch.setattr(release_health, "probe", lambda profile: OK_HEALTH)
    assert run("ship", REL, "health")[0] == 0
    assert run("ship", REL, "finish", "--outcome", "rolled-back", "--note", "timeout")[0] == 0
    assert release_log.last_released(started) is None and release_log.in_progress(started) == []


def test_a_health_check_before_the_last_step_does_not_count(started, run):
    assert run("ship", REL, "health")[0] == 0
    for step in ("backup", "deploy", "migrate"):
        assert run("ship", REL, "step", step, "--result", "done")[0] == 0
    assert run("ship", REL, "finish", "--outcome", "released")[0] == 1


# --- the script ---

def test_the_first_release_needs_a_base(project, run):
    code, out = run("new", "--target", "main")
    assert code == 1 and "--base" in out and not spec.plan_path(project, "REL-002").exists()


def test_tests_run_only_on_the_code_of_the_plan(project, run):
    write(project, "app.py", "x = 9\n")
    code, out = run("test", REL)
    assert code == 1 and "other code" in out


def test_tests_that_change_the_code_prove_nothing(project, run, monkeypatch):
    def changing(root, profile, target, now, *_):
        write(project, "app.py", "x = 9\n")
        return [spec.RunResult("tests.all", spec.PASSED, target, spec.now_text(now()), "exit code 0")]

    monkeypatch.setattr(release_scan, "tests", changing)
    code, out = run("test", REL)
    assert code == 2 and "the code changed" in out


def test_check_shows_what_the_approval_confirms(accepted, run):
    code, out = run("check", REL)
    assert code == 2 and "- ACC-001 pass (Bea)" in out  # 2: the backup was never restored as a test


def test_an_unknown_error_shows_no_text(project, script, run, monkeypatch):
    monkeypatch.setattr(release_scan, "secrets", lambda *a: (_ for _ in ()).throw(RuntimeError("hunter2")))
    code, out = run("scan", REL)
    assert code == 2 and "hunter2" not in out and "RuntimeError" in out


def test_gate_b1_reads_an_old_approved_plan(approved):
    write(approved, "app.py", "x = 9\n")
    assert [r.status for r in release_checks.check_file(plan_of(approved))] == [CheckStatus.PASSED]
    art = parse_artifact(plan_of(approved))
    from zavisha_core.analysis_checks import check_artifact
    assert not [r for r in check_artifact(art, approved, "en") if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]


def test_the_restore_test_warning_has_a_limit():
    profile = spec.Profile("main", (), (), (), (), backup=spec.Backup("b", "2026-01-01", 90))
    day = date(2026, 1, 1)
    assert release_checks._restore_test(profile, day + timedelta(days=90)).status is CheckStatus.PASSED
    assert release_checks._restore_test(profile, day + timedelta(days=91)).status is CheckStatus.UNVERIFIED


# --- found by the review and the trial of the module ---

def edit_plan(root, *pairs):
    text = plan_of(root).read_text(encoding="utf-8")
    for old, new in pairs:
        assert old in text, old
        text = text.replace(old, new)
    plan_of(root).write_text(text, encoding="utf-8", newline="\n")


def do(run, *steps, extra=()):
    for step in steps:
        code, out = run("ship", REL, "step", step, "--result", "done", *extra)
        assert code == 0, out


def test_results_of_another_test_command_do_not_count(accepted, run):
    write(accepted, ".zavisha/release.yml", PROFILE.replace('"check.py"', '"-c", "raise SystemExit(1)"'))
    assert run("refresh", REL)[0] == 0
    refused_unchanged(accepted, "release.tests")
    assert run("test", REL)[0] == 1


@pytest.mark.parametrize("refresh_first", [True, False])
def test_an_acceptance_does_not_move_to_another_commit(accepted, run, refresh_first):
    old = release_plan.parse(plan_of(accepted)).target
    write(accepted, "app.py", "x = 3\n")
    new = commit(accepted, "third")
    edit_plan(accepted, (f'target: "{old}"', f'target: "{new}"'))
    if refresh_first:
        assert run("refresh", REL)[0] == 0
    assert run("test", REL)[0] == 0 and run("scan", REL)[0] == 0
    refused_unchanged(accepted, "release.acceptance" if refresh_first else "release.target")
    assert run("refresh", REL)[0] == 0
    assert release_plan.parse(plan_of(accepted)).acceptance[0].result == ""


def test_another_base_needs_everything_again(accepted, run):
    first = git(accepted, "rev-parse", "HEAD~1")
    write(accepted, "app.py", "x = 3\n")
    commit(accepted, "third")
    assert run("new", "--target", "main", "--base", first)[0] == 0
    path = spec.plan_path(accepted, "REL-002")
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(f'base: "{first}"', f'base: "{git(accepted, "rev-parse", "HEAD~1")}"'),
                    encoding="utf-8", newline="\n")
    assert "release.target" in {r.check_id for r in release_checks.blockers(accepted, path)}


def test_newer_code_on_the_branch_is_said_before_the_first_step(approved, run):
    target = git(approved, "rev-parse", "HEAD")
    write(approved, "later.py", "z = 1\n")
    commit(approved, "later", "later.py")
    git(approved, "checkout", "-q", "--detach", target)
    code, out = run("ship", REL, "start")
    assert code == 2 and "release.branch" in out and release_log.in_progress(approved) == [REL]
    code, out = run("ship", REL, "next")
    assert code == 2 and "release.branch" in out


def test_a_commit_of_the_plan_alone_is_not_newer_code(approved, run):
    commit(approved, "plan")
    code, out = run("ship", REL, "start")
    assert code == 0 and "release.branch" not in out


def test_a_release_that_would_undo_the_last_one_does_not_start(approved, run):
    base = git(approved, "rev-parse", "HEAD~1")
    git(approved, "checkout", "-q", "-b", "hotfix", base)
    write(approved, "fix.py", "f = 1\n")
    hotfix = commit(approved, "hotfix", "fix.py")
    git(approved, "checkout", "-q", "main")
    now = datetime.now(timezone.utc)
    release_log.start(approved, "REL-002", hotfix, now)
    release_log.finish(approved, "REL-002", "released", "", now)
    code, out = run("ship", REL, "start")
    assert code == 1 and "would be undone" in out


@pytest.mark.parametrize("later", [spec.SKIPPED, spec.UNVERIFIED])
def test_a_known_secret_still_blocks_when_the_next_scan_does_not_run(accepted, run, monkeypatch, later):
    found = spec.ScanFinding("rule:app.py:3:files", "secret matched by the rule", "app.py:3", "critical")
    monkeypatch.setattr(release_scan, "secrets", scan_with(spec.FAILED, found))
    run("scan", REL)
    note = spec.ScanFinding("scan:secrets", "the secret scan was not run", "", "unknown")
    monkeypatch.setattr(release_scan, "secrets", scan_with(later, note))
    run("scan", REL)
    assert run("finding", REL, "SEC-001", "--decision", "accept", "--reason", "x", "--by", "Bea")[0] == 1
    assert run("finding", REL, "SEC-002", "--decision", "accept", "--reason", "x", "--by", "Bea")[0] == 0
    refused_unchanged(accepted, "release.secrets")
    monkeypatch.setattr(release_scan, "secrets", clean_scan("secrets"))
    run("scan", REL)
    assert bad_ids(accepted) == set()


def test_an_undecided_library_still_blocks_when_the_next_scan_does_not_run(accepted, run, monkeypatch):
    def deps(state, *findings):
        return lambda root, scope, mode, now, *_: spec.ScanResult(
            spec.RunResult("dependencies", state, scope.target, spec.now_text(now), "a note"), findings)

    monkeypatch.setattr(release_scan, "dependencies", deps(spec.FAILED, spec.ScanFinding(
        "GHSA-1:PyPI/lib", "lib 1 has a known vulnerability", "uv.lock", "high")))
    run("scan", REL)
    monkeypatch.setattr(release_scan, "dependencies", deps(spec.SKIPPED, spec.ScanFinding(
        "scan:dependencies", "not run", "", "unknown")))
    run("scan", REL)
    assert run("finding", REL, "SEC-002", "--decision", "accept", "--reason", "x", "--by", "Bea")[0] == 0
    assert bad_ids(accepted) == {"release.dependencies"}
    assert run("finding", REL, "SEC-001", "--decision", "accept", "--reason", "x", "--by", "Bea")[0] == 0
    assert bad_ids(accepted) == set()


@pytest.mark.parametrize("broken", ["plan", "plan gone", "profile", "profile gone"])
def test_nothing_closes_the_way_back(started, run, broken):
    do(run, "backup", "deploy")
    path = plan_of(started) if broken.startswith("plan") else started / ".zavisha" / "release.yml"
    if broken.endswith("gone"):
        path.unlink()
    else:
        path.write_text(path.read_text(encoding="utf-8") + "\nunknown: 1\n", encoding="utf-8", newline="\n")
    assert run("ship", REL, "next")[0] == 1
    code, out = run("ship", REL, "next", "--rollback")
    assert code == 2 and "Redeploy the previous one" in out and "approved ones" in out
    assert run("ship", REL, "step", "previous", "--result", "done", "--rollback")[0] == 2
    assert run("ship", REL, "health")[0] == 2
    code, out = run("ship", REL, "finish", "--outcome", "rolled-back", "--note", "x")
    assert code == 0, out


def released(run):
    do(run, "backup", "deploy", "migrate")
    assert run("ship", REL, "health")[0] == 0
    assert run("ship", REL, "finish", "--outcome", "released")[0] == 0


def test_a_released_version_can_still_be_rolled_back(started, run):
    released(run)
    assert "has ended: released" in run("ship", REL, "next")[1]
    assert "Rollback step: previous" in run("ship", REL, "next", "--rollback")[1]
    assert release_log.in_progress(started) == []  # looking changes nothing
    do(run, "previous", extra=("--rollback",))
    assert release_log.in_progress(started) == [REL] and release_log.last_released(started) is None
    assert run("ship", REL, "finish", "--outcome", "released", "--note", "x")[0] == 1
    assert run("ship", REL, "health")[0] == 0
    assert run("ship", REL, "finish", "--outcome", "rolled-back", "--note", "found later")[0] == 0
    assert run("ship", REL, "next", "--rollback")[0] == 1
    assert "it cannot start again" in run("ship", REL, "start")[1]


def test_only_the_version_in_production_can_be_rolled_back(started, run):
    released(run)
    now = datetime.now(timezone.utc) + timedelta(minutes=1)
    release_log.start(started, "REL-002", "b" * 40, now)
    assert run("ship", REL, "next", "--rollback")[0] == 1
    release_log.finish(started, "REL-002", "released", "", now)
    assert run("ship", REL, "step", "previous", "--result", "done", "--rollback")[0] == 1


def test_a_skipped_backup_comes_back_before_the_step_that_needs_it(started, run):
    assert run("ship", REL, "step", "backup", "--result", "skipped", "--note", "no time")[0] == 0
    do(run, "deploy")
    code, out = run("ship", REL, "next")
    assert code == 2 and "Step: backup" in out and "the backup was skipped" in out and "migrate" not in out
    assert run("ship", REL, "step", "migrate", "--result", "done")[0] == 1
    do(run, "backup")
    assert "Step: migrate" in run("ship", REL, "next")[1]


def test_a_project_in_a_subfolder_is_refused(script, tmp_path, capsys):
    git(tmp_path, "init", "-q", "-b", "main")
    write(tmp_path, "shop/.zavisha/release.yml", PROFILE)
    first = commit(tmp_path)
    write(tmp_path, "shop/migrations/1.sql", "select 1;\n")
    commit(tmp_path)
    for args in (["profile", "check"], ["new", "--target", "main", "--base", first]):
        assert script.main(["--root", str(tmp_path / "shop"), *args]) == 1
        assert "subfolder" in capsys.readouterr().out


def test_a_plan_without_an_owner_says_so_before_the_approval(accepted, run):
    edit_plan(accepted, ("owner: Ann", "owner: TBD"))
    code, out = run("check", REL)
    assert code == 1 and "has no owner" in out


def test_a_reversible_migration_also_needs_the_backup_first(accepted, run):
    lines = PROFILE.replace("reversible: false", "reversible: true").splitlines(keepends=True)
    backup = next(n for n, line in enumerate(lines) if "{id: backup" in line)
    lines.insert(backup + 2, lines.pop(backup))
    write(accepted, ".zavisha/release.yml", "".join(lines))
    assert run("refresh", REL)[0] == 0
    assert bad_ids(accepted) == {"release.rollback"}


def test_no_deployment_step_for_this_release(accepted, run):
    text = PROFILE.replace('migrations: ["migrations/*"]', 'migrations: ["db/*"]')
    text = re.sub(r"(\{id: (?:backup|deploy), .*)\}", r"\1, only: migrations}", text)
    write(accepted, ".zavisha/release.yml", text)
    assert run("refresh", REL)[0] == 0
    assert "no deployment step" in run("check", REL)[1]


def test_no_flag_register_is_not_a_clean_one(accepted):
    row = next(r for r in release_checks.check_plan(accepted, plan_of(accepted)) if r.check_id == "release.flags")
    assert row.status is CheckStatus.UNVERIFIED


def test_health_reads_only_the_approved_addresses(started, run, monkeypatch):
    seen = []
    monkeypatch.setattr(release_health, "probe", lambda profile: seen.append(profile.health[0].url) or OK_HEALTH)
    write(started, ".zavisha/release.yml", PROFILE.replace("shop.example.com", "other.example.com"))
    assert run("ship", REL, "health")[0] == 2
    assert seen == ["https://shop.example.com/health"]


def test_other_code_in_the_folder_is_said_during_the_deployment(started, run):
    write(started, "stray file.py", "x = 1\n")
    code, out = run("ship", REL, "next")
    assert code == 2 and "stray file.py" in out and "Step: backup" in out


def test_check_tells_that_an_approved_plan_was_edited(approved, run):
    edit_plan(approved, ("The total is right", "The total is wrong"))
    code, out = run("check", REL)
    assert code == 1 and "changed after the approval" in out


def test_messages_name_the_way_out(started, run, monkeypatch):
    assert "still in progress" in run("new", "--target", "main")[1]
    assert "next: backup" in run("ship", REL, "status")[1]
    do(run, "backup", "deploy", "migrate")
    monkeypatch.setattr(release_health, "probe", lambda profile: BAD_HEALTH)
    assert "next --rollback" in run("ship", REL, "health")[1]
    assert "next --rollback" in run("ship", REL, "next")[1]


def test_a_real_scan_joins_the_plan(accepted, run, monkeypatch):
    """The real scan function, with no scanner on the computer."""
    monkeypatch.undo()
    monkeypatch.setattr(shutil, "which", lambda *a, **k: None)
    from functools import partial
    for name in ("secrets", "dependencies"):
        monkeypatch.setattr(release_scan, name, partial(getattr(release_scan, name), which=lambda *a: None))
    assert run("scan", REL)[0] == 2
    assert bad_ids(accepted) == {"release.secrets", "release.dependencies"}
    for row in release_plan.parse(plan_of(accepted)).findings:
        assert run("finding", REL, row.id, "--decision", "accept", "--reason", "none here", "--by", "Bea")[0] == 0
    assert bad_ids(accepted) == set()


# --- found by the second look: a legitimate release must not get stuck ---

MAINTENANCE = f"  - {{id: maintenance, title: Maintenance mode, how: manual, text: Switch it on, done_when: The page says so, source: {SOURCE}, only: migrations}}\n"


@pytest.mark.parametrize("old, new", [
    ("  - {id: backup,", MAINTENANCE + "  - {id: backup,"),
    ('"backup"\', done_when: OK, source: docs/deployment.md}', '"backup"\', done_when: OK, source: docs/deployment.md, only: migrations}'),
])
def test_usual_orders_of_a_migration_are_accepted(accepted, run, old, new):
    assert old in PROFILE
    write(accepted, ".zavisha/release.yml", PROFILE.replace(old, new))
    assert run("refresh", REL)[0] == 0
    assert bad_ids(accepted) == set()
    approve_plan(accepted)
    assert run("ship", REL, "start")[0] == 0
    if new.startswith(MAINTENANCE):
        assert "Step: maintenance" in run("ship", REL, "next")[1]


def closed(root, release_id, commit_id, outcome="released", steps=("deploy",)):
    now = datetime.now(timezone.utc)
    release_log.start(root, release_id, commit_id, now)
    for step in steps:
        release_log.record_step(root, release_id, step, "done", "", now)
    release_log.finish(root, release_id, outcome, "why", now)


@pytest.mark.parametrize("known", [True, False])
def test_a_hotfix_that_came_in_as_another_commit(accepted, run, known):
    base = git(accepted, "rev-parse", "HEAD~1")
    hotfix = "a" * 40
    if known:
        git(accepted, "checkout", "-q", "-b", "hotfix", base)
        write(accepted, "fix.py", "f = 1\n")
        hotfix = commit(accepted, "hotfix", "fix.py")
        git(accepted, "checkout", "-q", "main")
    closed(accepted, "REL-007", hotfix)
    assert bad_ids(accepted) == {"release.target"}  # the plan made before says nothing about it
    code, out = run("new", "--target", "main")
    assert code == 1 and "a person names the base" in out
    code, out = run("new", "--target", "main", "--base", base)
    assert code == 2 and "is not in this one" in out
    path = spec.plan_path(accepted, "REL-002")
    rows = {r.check_id: r.status for r in release_checks.check_plan(accepted, path)}
    assert rows["release.target"] is CheckStatus.PASSED and rows["release.replaces"] is CheckStatus.UNVERIFIED


def test_a_stopped_release_can_be_rolled_back(started, run):
    do(run, "backup", "deploy")
    assert run("ship", REL, "finish", "--outcome", "stopped", "--note", "later")[0] == 0
    do(run, "previous", extra=("--rollback",))
    assert run("ship", REL, "health")[0] == 0
    assert run("ship", REL, "finish", "--outcome", "rolled-back", "--note", "x")[0] == 0


def test_the_release_before_a_stopped_one_is_not_rolled_back(started, run):
    released(run)
    closed(started, "REL-002", "b" * 40, "stopped", steps=())
    assert run("ship", REL, "next", "--rollback")[0] == 0  # the stopped one touched nothing
    closed(started, "REL-003", "c" * 40, "stopped")
    assert run("ship", REL, "next", "--rollback")[0] == 1
    assert release_log.can_reopen(started, "REL-003")


def test_a_branch_removed_during_the_deployment_does_not_stop_it(started, run):
    git(started, "checkout", "-q", "--detach")
    git(started, "branch", "-q", "-D", "main")
    code, out = run("ship", REL, "next")
    assert code == 2 and "Step: backup" in out and "not compared" in out
    assert run("ship", REL, "step", "backup", "--result", "done")[0] == 2
    assert [e.id for e in release_log.load(started, REL)][-1] == "backup"


def test_a_skipped_rollback_step_does_not_open_or_turn_a_release(started, run):
    skip = ("ship", REL, "step", "previous", "--result", "skipped", "--note", "false alarm", "--rollback")
    assert run(*skip)[0] == 0
    released(run)
    assert run(*skip)[0] == 1
    assert "has ended: released" in run("ship", REL, "status")[1]


def test_a_project_without_git_is_told_so(script, tmp_path, capsys):
    write(tmp_path, ".zavisha/release.yml", PROFILE)
    assert script.main(["--root", str(tmp_path), "profile", "check"]) == 1
    assert "not a git repository" in capsys.readouterr().out
