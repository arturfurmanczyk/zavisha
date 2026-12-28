"""Scans and test commands of a release. Git is real; gitleaks, osv-scanner and Docker are always fakes."""
import json
import os
import shutil
import subprocess
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from zavisha_core import release_scan as scan
from zavisha_core import release_spec as spec
from zavisha_core.spec_engine import run_bounded

NOW = datetime(2026, 1, 5, 7, 10, tzinfo=timezone(timedelta(hours=1)))
SECRET = "FAKE-planted-secret-value-0123456789"
GITLEAKS = "C:/tools/gitleaks.exe"
OSV = "C:/tools/osv-scanner.exe"
DOCKER = "C:/tools/docker.exe"


def git(root, *args):
    done = subprocess.run(["git", "-C", str(root), "-c", "user.name=Tester", "-c", "user.email=t@example.com",
                           "-c", "core.autocrlf=false", *args], check=True, capture_output=True, text=True,
                          encoding="utf-8")
    return done.stdout.strip()


def commit(root, files, remove=()):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for name in remove:
        (root / name).unlink()
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "change")
    return git(root, "rev-parse", "HEAD")


def make_repo(root):
    """base -> a commit that adds `config.env` -> a commit that deletes it (the target)."""
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")
    base = commit(root, {"app.py": "print('shop')\n"})
    middle = commit(root, {"config.env": f"KEY={SECRET}\n"})
    target = commit(root, {"app.py": "print('shop 2')\n"}, remove=["config.env"])
    return spec.Scope(base, target, 2, ("app.py",), (), ()), middle


@pytest.fixture(scope="module")
def template_repo(tmp_path_factory):
    """Git is slow on Windows: the history is made once and copied for each test."""
    root = tmp_path_factory.mktemp("template") / "project"
    scope, middle = make_repo(root)
    return root, scope, middle


@pytest.fixture
def repo(tmp_path, template_repo):
    source, scope, middle = template_repo
    root = tmp_path / "project"
    shutil.copytree(source, root)
    return root, scope, middle


def which_of(*found):
    table = {"gitleaks": GITLEAKS, "osv-scanner": OSV, "docker": DOCKER}
    return lambda name: table[name] if name in found else None


def leak(commit_id="", path="config.env", line=1, rule="generic-api-key"):
    return {"RuleID": rule, "File": path, "StartLine": line, "Commit": commit_id, "Secret": SECRET,
            "Match": f"KEY={SECRET}", "Line": f"KEY={SECRET}", "Message": SECRET, "Fingerprint": "x"}


class Fake:
    """Stands in for `run`: git runs for real, the scanners and Docker do not exist."""

    def __init__(self, reports=None, codes=None, image=True, raises=None):
        self.reports = reports or {}    # "git" | "dir" | "osv" -> list, dict or raw text; missing: no report file
        self.codes = codes or {}        # the same keys -> exit code
        self.image = image
        self.raises = raises or {}
        self.calls = []
        self.kwargs = []
        self.files = []                 # what the scanner saw: relative paths of the copy
        self.workdirs = []

    def __call__(self, cmd, **kwargs):
        cmd = [str(part) for part in cmd]
        if cmd[0] == "git":
            return run_bounded(cmd, **kwargs)
        self.calls.append(cmd)
        self.kwargs.append(kwargs)
        if cmd[0] == DOCKER and cmd[1] != "run":
            return subprocess.CompletedProcess(cmd, 0 if self.image else 1, f"out {SECRET}", f"err {SECRET}")
        copy, reports = kwargs.get("cwd"), None
        for part in cmd:
            if part.startswith("type=bind,"):
                source = part.split("source=")[1].split(",target=")[0]
                if part.endswith("target=/repo,readonly"):
                    copy = Path(source)
                else:
                    reports = Path(source)
        kind = "git" if "git" in cmd[1:] else "dir" if "dir" in cmd[1:] else "osv"
        self.workdirs.append(Path(copy).parent)
        self.files.append(sorted(p.relative_to(copy).as_posix() for p in Path(copy).rglob("*")
                                 if p.is_file() and ".git" not in p.relative_to(copy).parts))
        if kind in self.raises:
            raise self.raises[kind]
        out = next(p for p in cmd if p.startswith(("--report-path=", "--output-file="))).split("=", 1)[1]
        out = reports / Path(out).name if out.startswith("/report/") else Path(out)
        if kind in self.reports:
            data = self.reports[kind]
            if callable(data):
                data = data(Path(copy))
            out.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, self.codes.get(kind, 0), f"out {SECRET}", f"err {SECRET}")


def clean_leaks():
    return Fake(reports={"git": [], "dir": []})


def secrets(repo, fake, *found, mode="auto"):
    root, scope, _ = repo
    return scan.secrets(root, scope, mode, NOW, run=fake, which=which_of(*(found or ("gitleaks",))))


def deps(repo, fake, *found, mode="auto"):
    root, scope, _ = repo
    return scan.dependencies(root, scope, mode, NOW, run=fake, which=which_of(*(found or ("osv-scanner",))))


def one_placeholder(result, scan_id):
    assert result.run.state == spec.SKIPPED
    [finding] = result.findings
    assert (finding.key, finding.severity) == (f"scan:{scan_id}", "unknown")
    assert "not run" in finding.what
    return finding


# --- which program runs ---

@pytest.mark.parametrize("call,scan_id", [(secrets, "secrets"), (deps, "dependencies")])
def test_no_program_and_no_docker_is_skipped_and_needs_a_decision(repo, call, scan_id):
    fake = Fake()
    result = call(repo, fake, "nothing")
    finding = one_placeholder(result, scan_id)
    assert "Docker" in finding.what and result.run.commit == repo[1].target
    assert result.run.at == "2026-01-05T07:10:00+01:00" and result.run.id == scan_id
    assert fake.calls == []


@pytest.mark.parametrize("call,scan_id", [(secrets, "secrets"), (deps, "dependencies")])
def test_mode_off_is_skipped_and_nothing_runs(repo, call, scan_id):
    fake = Fake()
    result = call(repo, fake, "gitleaks", "osv-scanner", mode="off")
    assert "off" in one_placeholder(result, scan_id).what
    assert fake.calls == []


@pytest.mark.parametrize("call,scan_id,image", [(secrets, "secrets", scan.GITLEAKS_IMAGE),
                                                (deps, "dependencies", scan.OSV_IMAGE)])
def test_docker_without_the_image_gives_the_pull_command_and_never_pulls(repo, call, scan_id, image):
    fake = Fake(image=False)
    result = call(repo, fake, "docker")
    one_placeholder(result, scan_id)
    assert f"docker pull {image}" in result.run.note
    assert fake.calls == [[DOCKER, "image", "inspect", image]]


def test_images_are_pinned_by_digest():
    for image, name in ((scan.GITLEAKS_IMAGE, "gitleaks/gitleaks"), (scan.OSV_IMAGE, "google/osv-scanner")):
        repository, digest = image.split("@sha256:")
        assert repository == f"ghcr.io/{name}" and len(digest) == 64


def test_a_local_program_wins_over_docker(repo):
    fake = clean_leaks()
    secrets(repo, fake, "gitleaks", "docker")
    assert {call[0] for call in fake.calls} == {GITLEAKS}


# --- the exact commands ---

def test_the_local_gitleaks_arguments(repo):
    fake = clean_leaks()
    result = secrets(repo, fake)
    scope = repo[1]
    first, second = fake.calls
    reports = fake.workdirs[0] / "report"
    common = ["--no-banner", "--redact=100", "--ignore-gitleaks-allow", "--exit-code=42", "--report-format=json"]
    assert first == [GITLEAKS, "git", *common, f"--report-path={reports / 'git.json'}",
                     f"--log-opts=--full-history --diff-merges=first-parent --no-ext-diff --no-textconv {scope.base}..{scope.target}", "."]
    assert second == [GITLEAKS, "dir", *common, f"--report-path={reports / 'dir.json'}", "."]
    assert result.run.state == spec.PASSED and result.findings == ()


def test_the_exact_docker_arguments_of_gitleaks(repo):
    fake = clean_leaks()
    result = secrets(repo, fake, "docker")
    inspect, first, second = fake.calls
    scope = repo[1]
    work = fake.workdirs[0]
    assert inspect == [DOCKER, "image", "inspect", scan.GITLEAKS_IMAGE]
    name = first[5]
    assert name.startswith("zavisha-scan-") and second[5] != name
    assert first == [
        DOCKER, "run", "--rm", "--pull=never", "--name", name, "--network=none",
        "--mount", f"type=bind,source={work / 'repo'},target=/repo,readonly",
        "--mount", f"type=bind,source={work / 'report'},target=/report",
        "--workdir", "/repo", scan.GITLEAKS_IMAGE,
        "git", "--no-banner", "--redact=100", "--ignore-gitleaks-allow", "--exit-code=42", "--report-format=json",
        "--report-path=/report/git.json",
        f"--log-opts=--full-history --diff-merges=first-parent --no-ext-diff --no-textconv {scope.base}..{scope.target}", "."]
    assert "--network=none" in second and "dir" in second
    assert result.run.state == spec.PASSED


def test_the_exact_docker_arguments_of_osv_scanner(repo):
    fake = Fake(reports={"osv": {"results": []}})
    result = deps(repo, fake, "docker")
    _, run = fake.calls
    work = fake.workdirs[0]
    assert run == [
        DOCKER, "run", "--rm", "--pull=never", "--name", run[5],
        "--mount", f"type=bind,source={work / 'repo'},target=/repo,readonly",
        "--mount", f"type=bind,source={work / 'report'},target=/report",
        "--workdir", "/repo", scan.OSV_IMAGE,
        "scan", "source", "--recursive", "--no-ignore", "--no-resolve", "--no-call-analysis=all",
        "--format=json", "--output-file=/report/osv.json", "."]
    assert result.run.state == spec.PASSED


def test_the_scanner_gets_no_secret_variable_and_no_scanner_config_from_the_environment(repo, monkeypatch):
    for name in ("ZAVISHA", "ANTHROPIC_API_KEY", "GITLEAKS_CONFIG"):
        monkeypatch.setenv(name, "value")
    fake = clean_leaks()
    secrets(repo, fake)
    env = {name.upper() for name in fake.kwargs[0]["env"]}
    assert not env & {"ZAVISHA", "ANTHROPIC_API_KEY", "GITLEAKS_CONFIG"}
    assert fake.kwargs[0]["env"]["GIT_CONFIG_GLOBAL"] == os.devnull


def test_a_docker_run_that_times_out_removes_its_container(repo):
    fake = Fake(raises={"git": subprocess.TimeoutExpired(["docker"], 1)}, reports={"dir": []})
    result = secrets(repo, fake, "docker")
    name = fake.calls[1][5]
    assert [DOCKER, "rm", "--force", name] in fake.calls
    assert result.run.state == spec.UNVERIFIED


# --- gitleaks results ---

def test_a_secret_in_a_file_deleted_within_the_range_is_found(repo):
    middle = repo[2]
    fake = Fake(reports={"git": [leak(middle)], "dir": []}, codes={"git": 42})
    result = secrets(repo, fake)
    [finding] = result.findings
    assert finding == spec.ScanFinding(
        f"generic-api-key:config.env:1:{middle[:12]}",
        f"secret matched by the rule generic-api-key in commit {middle[:12]}; line for .gitleaksignore if it is a "
        "false alarm: config.env:generic-api-key:1", "config.env:1", "critical")
    assert result.run.state == spec.FAILED
    assert "config.env" not in fake.files[0]    # deleted before the target: only the commits show it


def test_both_runs_are_merged_without_duplicates(repo):
    middle = repo[2]
    fake = Fake(reports={"git": [leak(middle), leak(middle)],
                         "dir": [leak(), leak(path=".\\sub\\b.env", line=7)]},
                codes={"git": 42, "dir": 42})
    result = secrets(repo, fake)
    assert [f.key for f in result.findings] == [f"generic-api-key:config.env:1:{middle[:12]}",
                                                "generic-api-key:sub/b.env:7:files"]


def test_the_key_stays_one_word_for_a_path_with_spaces(repo):
    fake = Fake(reports={"git": [], "dir": [leak(path="/repo/a folder/x|y.env")]}, codes={"dir": 42})
    [finding] = secrets(repo, fake).findings
    assert finding.key == "generic-api-key:a%20folder/x%7Cy.env:1:files"
    assert finding.place == "a folder/x|y.env:1"


@pytest.mark.parametrize("kwargs", [
    {"codes": {"git": 1}, "reports": {"git": [], "dir": []}},             # a crash or a partial scan
    {"codes": {"git": 126}, "reports": {"dir": []}},                      # an unknown option
    {"reports": {"git": [], "dir": "[{\"RuleID\": \"" + SECRET}},         # a damaged report
    {"reports": {"git": [], "dir": {"not": "a list"}}},
    {"reports": {"git": [], "dir": [{"RuleID": "r"}]}, "codes": {"dir": 42}},
    {"reports": {"git": []}},                                             # no report at all
    {"reports": {"git": [], "dir": []}, "codes": {"dir": 42}},            # says found, shows nothing
    {"reports": {"git": [], "dir": [leak()]}},                            # says clean, shows a finding
    {"reports": {"dir": []}, "raises": {"git": subprocess.TimeoutExpired(["gitleaks"], 1)}},
    {"reports": {"dir": []}, "raises": {"git": OSError(SECRET)}},
])
def test_a_broken_run_is_unverified_never_passed_and_never_a_made_up_finding(repo, kwargs):
    result = secrets(repo, Fake(**kwargs))
    assert result.run.state == spec.UNVERIFIED
    assert all(f.key.startswith("generic-api-key:") for f in result.findings)
    assert SECRET not in json.dumps(asdict(result))


def test_what_was_found_stays_when_the_other_run_crashes(repo):
    fake = Fake(reports={"git": [leak(repo[2])]}, codes={"git": 42, "dir": 1})
    result = secrets(repo, fake)
    assert result.run.state == spec.UNVERIFIED and len(result.findings) == 1


def test_the_secret_appears_in_no_result_note_or_saved_file(repo, tmp_path):
    fake = Fake(reports={"git": [leak(repo[2])], "dir": [leak()]}, codes={"git": 42, "dir": 42})
    result = secrets(repo, fake)
    saved = spec.save_scan(tmp_path, "REL-001", result)
    assert SECRET not in repr(result)
    assert SECRET not in saved.read_text(encoding="utf-8")


def test_fields_that_could_hold_the_secret_are_dropped_while_the_report_is_read():
    kept = scan._read_leaks_json(json.dumps([leak("c" * 40)]))
    assert set(kept[0]) == {"RuleID", "File", "StartLine", "Commit"}


# --- the clean copy ---

def test_the_copy_holds_the_target_and_no_untracked_file(repo):
    root = repo[0]
    (root / ".env").write_text(f"KEY={SECRET}\n", encoding="utf-8")
    (root / "app.py").write_text("changed, not committed\n", encoding="utf-8")
    seen = []
    fake = Fake(reports={"git": [], "dir": lambda copy: seen.append(
        ((copy / "app.py").read_text(encoding="utf-8"), git(copy, "rev-parse", "HEAD"))) or []})
    assert secrets(repo, fake).run.state == spec.PASSED
    assert fake.files == [["app.py"], ["app.py"]]
    assert seen == [("print('shop 2')\n", repo[1].target)]


def test_the_copy_holds_the_history_of_the_range(repo):
    seen = []
    fake = Fake(reports={"git": lambda copy: seen.append(
        git(copy, "log", "--format=%H", f"{repo[1].base}..{repo[1].target}").split()) or [], "dir": []})
    secrets(repo, fake)
    assert seen == [[repo[1].target, repo[2]]]


def test_a_worktree_in_a_path_with_a_space_and_polish_letters(tmp_path):
    main = tmp_path / "Mój sklep żółć"
    scope, _ = make_repo(main)
    worktree = tmp_path / "drzewo robocze ąę"
    git(main, "worktree", "add", "-q", "--detach", str(worktree), scope.target)
    fake = clean_leaks()
    result = scan.secrets(worktree, scope, "auto", NOW, run=fake, which=which_of("gitleaks"))
    assert result.run.state == spec.PASSED and fake.files[0] == ["app.py"]


def test_hooks_of_the_project_do_not_run(repo):
    root = repo[0]
    marker = root.parent / "hook-ran"
    for name in ("post-checkout", "reference-transaction"):
        hook = root / ".git" / "hooks" / name
        hook.write_text(f"#!/bin/sh\necho x > '{marker.as_posix()}'\n", encoding="utf-8", newline="\n")
        hook.chmod(0o755)
    git(root, "config", "core.hooksPath", str(root / ".git" / "hooks"))
    secrets(repo, clean_leaks())
    assert not marker.exists()


@pytest.mark.parametrize("raises", [{}, {"git": OSError("boom")}, {"git": KeyboardInterrupt()}])
def test_the_copy_and_the_reports_are_removed(repo, raises):
    fake = Fake(reports={"git": [], "dir": []}, raises=raises)
    if isinstance(raises.get("git"), KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):
            secrets(repo, fake)
    else:
        secrets(repo, fake)
    assert fake.workdirs and not fake.workdirs[0].exists()


def test_a_target_that_is_not_in_the_project_is_unverified(repo):
    root, scope, _ = repo
    missing = spec.Scope(scope.base, "f" * 40, 1, (), (), ())
    fake = Fake()
    result = scan.secrets(root, missing, "auto", NOW, run=fake, which=which_of("gitleaks"))
    assert result.run.state == spec.UNVERIFIED and "copy" in result.run.note
    assert fake.calls == []


@pytest.mark.parametrize("base,target", [("--all", "a" * 40), ("a" * 40, "HEAD")])
def test_only_full_commit_ids_reach_a_command(repo, base, target):
    with pytest.raises(spec.ReleaseError) as refused:
        scan.secrets(repo[0], spec.Scope(base, target, 1, (), (), ()), "auto", NOW, run=Fake(),
                     which=which_of("gitleaks"))
    assert refused.value.check_id == "release.target"


# --- osv-scanner ---

def osv_report(*groups, path="package-lock.json", name="left-pad", version="1.0.0"):
    """`groups` are (ids, max_severity) pairs, all of one package."""
    def build(copy):
        return {"results": [{
            "source": {"path": str(copy / path), "type": "lockfile"},
            "packages": [{"package": {"name": name, "version": version, "ecosystem": "npm"},
                          "vulnerabilities": [{"id": i, "details": "text"} for ids, _ in groups for i in ids],
                          "groups": [{"ids": list(ids), "max_severity": score} for ids, score in groups]}]}]}
    return build


@pytest.mark.parametrize("score,severity", [
    ("10", "critical"), ("9.0", "critical"), ("8.9", "high"), ("7.0", "high"), ("6.9", "medium"), ("4.0", "medium"),
    ("3.9", "low"), ("0.1", "low"), ("0", "unknown"), ("", "unknown"), ("n/a", "unknown"),
])
def test_every_severity_border(repo, score, severity):
    fake = Fake(reports={"osv": osv_report((["GHSA-1"], score))}, codes={"osv": 1})
    result = deps(repo, fake)
    if severity in spec.NEEDS_DECISION:
        [finding] = result.findings
        assert (finding.severity, result.run.state, result.minor) == (severity, spec.FAILED, 0)
    else:
        assert (result.findings, result.run.state, result.minor) == ((), spec.PASSED, 1)


def test_a_dependency_finding(repo):
    fake = Fake(reports={"osv": osv_report((["GHSA-b", "CVE-2026-1"], "9.8"), (["GHSA-low"], "2.0"),
                                           path="web/package-lock.json")}, codes={"osv": 1})
    result = deps(repo, fake)
    assert result.findings == (spec.ScanFinding(
        "CVE-2026-1:npm/left-pad", "left-pad 1.0.0 has a known vulnerability", "web/package-lock.json",
        "critical"),)
    assert result.minor == 1 and result.run.state == spec.FAILED


def test_one_vulnerability_in_two_lockfiles_is_one_finding(repo):
    def build(copy):
        first = osv_report((["GHSA-1"], "5.0"), path="a/package-lock.json")(copy)["results"]
        second = osv_report((["GHSA-1"], "7.5"), path="b/package-lock.json", version="2.0.0")(copy)["results"]
        return {"results": first + second}
    [finding] = deps(repo, Fake(reports={"osv": build}, codes={"osv": 1})).findings
    assert finding.place == "a/package-lock.json, b/package-lock.json"
    assert finding.what == "left-pad 1.0.0, 2.0.0 has a known vulnerability" and finding.severity == "high"


def test_no_lockfile_is_skipped(repo):
    result = deps(repo, Fake(codes={"osv": 128}))
    assert "lockfile" in one_placeholder(result, "dependencies").what


@pytest.mark.parametrize("kwargs", [
    {"codes": {"osv": 127}}, {"codes": {"osv": 129}, "reports": {"osv": {"results": []}}},
    {"reports": {"osv": "{" + SECRET}}, {"reports": {"osv": []}}, {"reports": {"osv": {}}}, {},
    {"reports": {"osv": {"results": [{"source": {"path": "x"}, "packages": [{}]}]}}},
    {"reports": {"osv": {"results": []}}, "codes": {"osv": 1}},
    {"raises": {"osv": subprocess.TimeoutExpired(["osv"], 1)}},
])
def test_a_broken_dependency_scan_is_unverified(repo, kwargs):
    result = deps(repo, Fake(**kwargs))
    assert result.run.state == spec.UNVERIFIED and result.findings == ()
    assert SECRET not in repr(result)


def test_a_package_with_vulnerabilities_but_no_group_is_not_passed(repo):
    report = {"results": [{"source": {"path": "x"}, "packages": [
        {"package": {"name": "a", "version": "1", "ecosystem": "npm"}, "vulnerabilities": [{"id": "G"}]}]}]}
    assert deps(repo, Fake(reports={"osv": report})).run.state == spec.UNVERIFIED


def test_notes_never_promise_that_the_code_is_clean(repo):
    for result in (secrets(repo, clean_leaks()), deps(repo, Fake(reports={"osv": {"results": []}}))):
        assert not any(word in result.run.note.lower() for word in ("clean", "safe", "secure", "no risk"))


# --- the test commands ---

def profile(*commands):
    return spec.Profile(source_ref="origin/main", tests=commands, steps=(), rollback=(), health=())


class Clock:
    def __init__(self):
        self.moment = NOW

    def __call__(self):
        self.moment += timedelta(seconds=5)
        return self.moment


class Commands:
    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def __call__(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return subprocess.CompletedProcess(cmd, outcome, SECRET, SECRET)


def test_every_command_runs_in_order_and_has_its_own_result(tmp_path):
    commands = [spec.TestCommand(name, (name, "--flag", "a b"), 2) for name in ("one", "two", "three", "four")]
    run = Commands(1, subprocess.TimeoutExpired(["two"], 120), OSError(SECRET), 0)
    results = scan.tests(tmp_path, profile(*commands), "a" * 40, Clock(), run=run, which=lambda n: f"/bin/{n}")
    assert [(r.id, r.state, r.commit) for r in results] == [
        ("tests.one", spec.FAILED, "a" * 40), ("tests.two", spec.FAILED, "a" * 40),
        ("tests.three", spec.UNVERIFIED, "a" * 40), ("tests.four", spec.PASSED, "a" * 40)]
    assert [r.note for r in results] == [
        "exit code 1 after 5 s", "stopped at the time limit of 2 min after 5 s", "the program could not be started",
        "exit code 0 after 5 s"]
    assert results[0].at == "2026-01-05T07:10:10+01:00"
    command, kwargs = run.calls[0]
    assert command == ["/bin/one", "--flag", "a b"]
    assert kwargs == {"cwd": tmp_path, "timeout": 120}
    assert SECRET not in repr(results)


def test_a_missing_program_is_unverified_and_the_rest_still_runs(tmp_path):
    commands = (spec.TestCommand("a", ("nope",)), spec.TestCommand("b", ("npm", "test")))
    run = Commands(0)
    found = {"npm": "C:/node/npm.cmd"}
    results = scan.tests(tmp_path, profile(*commands), "a" * 40, Clock(), run=run, which=found.get)
    assert [r.state for r in results] == [spec.UNVERIFIED, spec.PASSED]
    assert "nope" in results[0].note
    assert run.calls[0][0] == ["C:/node/npm.cmd", "test"]


def test_a_program_given_as_a_path_is_looked_up_in_the_project(tmp_path):
    asked = []
    scan.tests(tmp_path, profile(spec.TestCommand("a", ("scripts/check.cmd",))), "a" * 40, Clock(),
               run=Commands(), which=lambda name: asked.append(name))
    assert asked == [str(tmp_path / "scripts/check.cmd")]


@pytest.mark.skipif(os.name != "nt", reason="Windows program names")
def test_a_cmd_file_is_really_started_on_windows(tmp_path):
    folder = tmp_path / "zażółć gęślą"
    folder.mkdir()
    (folder / "npm.cmd").write_text("@exit /b 3\n", encoding="ascii")
    [result] = scan.tests(folder, profile(spec.TestCommand("a", ("./npm", "test"))), "a" * 40, Clock())
    assert (result.state, result.note) == (spec.FAILED, "exit code 3 after 5 s")


def test_own_rules_of_the_project_are_named_in_the_result(repo):
    root, scope, _ = repo
    assert "own rules" not in secrets(repo, clean_leaks()).run.note
    (root / ".gitleaks.toml").write_text("title = 'x'\n", encoding="utf-8")
    git(root, "add", ".gitleaks.toml")
    git(root, "commit", "-q", "-m", "rules")
    target = git(root, "rev-parse", "HEAD").strip()
    newer = (root, spec.Scope(scope.base, target, 3, (), (), ()), target)
    assert "own rules from .gitleaks.toml" in secrets(newer, clean_leaks()).run.note
