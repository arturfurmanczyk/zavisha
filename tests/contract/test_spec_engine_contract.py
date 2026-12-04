"""Stage contract every spec engine adapter must satisfy.

Each engine registers a fixture project with one change that holds exactly two requirements,
each with one WHEN/THEN scenario. No test touches the network: `which` and `run` are injected.
"""
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

from zavisha_core.results import CheckStatus
from zavisha_core.spec_engine import Requirement, get_engine

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


@dataclass(frozen=True)
class EngineCase:
    fixture: Path
    change: str
    spec_file: str  # relative to the fixture root; holds both requirements of `change`


CASES = {
    "openspec": EngineCase(
        fixture=FIXTURES / "openspec-project",
        change="add-task-reminders",
        spec_file="openspec/changes/add-task-reminders/specs/task-reminders/spec.md",
    ),
}
ENGINES = ["openspec"]


@pytest.fixture(params=ENGINES)
def engine_case(request):
    return get_engine(request.param), CASES[request.param]


def _copy(case: EngineCase, tmp_path: Path) -> Path:
    root = tmp_path / "project"
    shutil.copytree(case.fixture, root)
    return root


def _by_id(results, check_id):
    return [r for r in results if r.check_id == check_id]


def _no_cli(_name):
    return None


def _fail_run(*_args, **_kwargs):
    raise AssertionError("the engine CLI must not run in this test")


def test_detect(engine_case, tmp_path):
    engine, case = engine_case
    assert engine.detect(case.fixture)
    assert not engine.detect(tmp_path)


def test_changes_listed(engine_case):
    engine, case = engine_case
    assert engine.changes(case.fixture) == [case.change]


def test_requirements_parsed(engine_case):
    engine, case = engine_case
    reqs = engine.requirements(case.fixture, case.change)
    assert len(reqs) == 2
    assert all(isinstance(r, Requirement) for r in reqs)
    assert all(r.normative for r in reqs)
    for r in reqs:
        assert r.source.is_file()
        assert r.line >= 1
        assert r.slug and r.slug == r.slug.lower() and "--" not in r.slug
        assert len(r.scenarios) == 1
        assert all(s.when and s.then for s in r.scenarios)
    results = engine.validate(case.fixture, case.change, which=_no_cli, run=_fail_run)
    for check_id in ("spec.requirement-has-scenario", "spec.normative", "spec.scenario-when-then"):
        assert [r.status for r in _by_id(results, check_id)] == [CheckStatus.PASSED], check_id


def test_missing_scenario_fails(engine_case, tmp_path):
    engine, case = engine_case
    root = _copy(case, tmp_path)
    spec = root / case.spec_file
    text = spec.read_text(encoding="utf-8")
    second_scenario = text.rindex("#### Scenario:")
    spec.write_text(text[:second_scenario], encoding="utf-8")

    results = engine.validate(root, case.change, which=_no_cli, run=_fail_run)
    failed = [r for r in _by_id(results, "spec.requirement-has-scenario") if r.status is CheckStatus.FAILED]
    assert len(failed) == 1
    assert failed[0].location.startswith(spec.as_posix())


def test_non_normative_fails(engine_case, tmp_path):
    engine, case = engine_case
    root = _copy(case, tmp_path)
    spec = root / case.spec_file
    text = spec.read_text(encoding="utf-8")
    spec.write_text(text.replace("SHALL", "will", 1), encoding="utf-8")

    results = engine.validate(root, case.change, which=_no_cli, run=_fail_run)
    failed = [r for r in _by_id(results, "spec.normative") if r.status is CheckStatus.FAILED]
    assert len(failed) == 1
    assert sum(not r.normative for r in engine.requirements(root, case.change)) == 1


def test_scenario_without_then_fails(engine_case, tmp_path):
    engine, case = engine_case
    root = _copy(case, tmp_path)
    spec = root / case.spec_file
    lines = spec.read_text(encoding="utf-8").splitlines(keepends=True)
    first_then = next(i for i, line in enumerate(lines) if "THEN" in line)
    spec.write_text("".join(lines[:first_then] + lines[first_then + 1:]), encoding="utf-8")

    results = engine.validate(root, case.change, which=_no_cli, run=_fail_run)
    failed = [r for r in _by_id(results, "spec.scenario-when-then") if r.status is CheckStatus.FAILED]
    assert len(failed) == 1


def test_engine_validate_unverified_without_cli(engine_case):
    engine, case = engine_case
    results = engine.validate(case.fixture, case.change, which=_no_cli, run=_fail_run)
    [result] = _by_id(results, "spec.engine-validate")
    assert result.status is CheckStatus.UNVERIFIED
    assert engine.pinned_version in result.message
    assert "install" in result.message


def test_engine_validate_runs_cli(engine_case):
    engine, case = engine_case
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, stdout="valid\n", stderr="")

    results = engine.validate(case.fixture, case.change, which=lambda name: f"/bin/{name}", run=run)
    [result] = _by_id(results, "spec.engine-validate")
    assert result.status is CheckStatus.PASSED
    [(cmd, kwargs)] = calls
    assert case.change in cmd and "--strict" in cmd
    assert kwargs["timeout"] == 120
    assert Path(kwargs["cwd"]) == case.fixture


def test_engine_validate_nonzero_fails_with_excerpt(engine_case):
    engine, case = engine_case

    def run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="ERROR: requirement lacks a scenario\n")

    results = engine.validate(case.fixture, case.change, which=lambda name: f"/bin/{name}", run=run)
    [result] = _by_id(results, "spec.engine-validate")
    assert result.status is CheckStatus.FAILED
    assert "requirement lacks a scenario" in result.message


def test_engine_validate_timeout_is_unverified(engine_case):
    engine, case = engine_case

    def run(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    results = engine.validate(case.fixture, case.change, which=lambda name: f"/bin/{name}", run=run)
    [result] = _by_id(results, "spec.engine-validate")
    assert result.status is CheckStatus.UNVERIFIED
    assert "120" in result.message


def test_unknown_change_is_error(engine_case):
    engine, case = engine_case
    results = engine.validate(case.fixture, "no-such-change", which=_no_cli, run=_fail_run)
    assert [r.status for r in results] == [CheckStatus.ERROR]


BAD_IDS = ["../../x", "a/b", "..", "-x", "a&b", "a\\b", "", "Upper", "a..b", "x\n"]


@pytest.mark.parametrize("bad", BAD_IDS)
def test_invalid_change_id_rejected(engine_case, bad):
    engine, case = engine_case
    with pytest.raises(ValueError):
        engine.status_file(case.fixture, bad)
    with pytest.raises(ValueError):
        engine.requirements(case.fixture, bad)
    results = engine.validate(case.fixture, bad, which=_no_cli, run=_fail_run)
    assert [r.status for r in results] == [CheckStatus.ERROR]


def test_changes_lists_only_valid_ids(engine_case, tmp_path):
    engine, case = engine_case
    root = _copy(case, tmp_path)
    changes_dir = engine.status_file(root, case.change).parent.parent
    for name in ("Bad Name", ".hidden", "-dash", "a&b"):
        (changes_dir / name).mkdir()
    assert engine.changes(root) == [case.change]


def test_status_file_for_new_valid_id(engine_case):
    engine, case = engine_case
    path = engine.status_file(case.fixture, "not-created-yet")
    assert not path.exists()
    assert path.parent.parent == engine.status_file(case.fixture, case.change).parent.parent


def test_status_file_exists_or_is_creatable(engine_case):
    engine, case = engine_case
    path = engine.status_file(case.fixture, case.change)
    assert path.is_file() or path.parent.is_dir()
    assert path.resolve().is_relative_to(case.fixture.resolve())


def test_speckit_not_yet():
    with pytest.raises(NotImplementedError, match="planned in plan 04"):
        get_engine("speckit")


def test_unknown_engine_rejected():
    with pytest.raises(ValueError):
        get_engine("nope")
