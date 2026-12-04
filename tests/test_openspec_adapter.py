"""OpenSpec-specific behaviour not covered by the engine-neutral contract tests."""
import inspect
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from zavisha_core.adapters import openspec as openspec_adapter
from zavisha_core.adapters.openspec import OpenSpecEngine
from zavisha_core.results import CheckStatus
from zavisha_core.spec_engine import _DRAIN_TIMEOUT_S, SpecEngine, run_bounded, slugify

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "openspec-project"
CHANGE = "add-task-reminders"

MAIN_SPEC = """# task-reminders Specification

## Purpose

Remind users about open tasks.

## Requirements

### Requirement: Due-soon reminder
The system SHALL send one reminder.

#### Scenario: Task due tomorrow
- **WHEN** an open task is due in 20 hours
- **THEN** the system sends one reminder

```markdown
### Requirement: Inside a fence
```
"""


def test_slugify():
    assert slugify("Due-soon reminder") == "due-soon-reminder"
    assert slugify("  Opt-out: per task!! (v2) ") == "opt-out-per-task-v2"
    assert slugify("Łódź --- 24h") == "lodz-24h"


def test_main_specs_parsed(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    spec = root / "openspec" / "specs" / "task-reminders" / "spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text(MAIN_SPEC, encoding="utf-8")

    [req] = OpenSpecEngine().requirements(root, None)
    assert (req.name, req.slug, req.line, req.normative) == ("Due-soon reminder", "due-soon-reminder", 9, True)
    assert [(s.slug, s.when, s.then) for s in req.scenarios] == [("task-due-tomorrow", True, True)]


def test_fixture_main_specs_empty():
    assert OpenSpecEngine().requirements(FIXTURE, None) == []


def test_status_file_is_proposal():
    assert OpenSpecEngine().status_file(FIXTURE, CHANGE) == FIXTURE / "openspec" / "changes" / CHANGE / "proposal.md"


def _capture(calls):
    def run(cmd, **kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
    return run


def test_local_openspec_preferred():
    calls = []
    OpenSpecEngine().validate(FIXTURE, CHANGE, which=lambda n: f"/bin/{n}", run=_capture(calls))
    assert calls == [["/bin/openspec", "validate", CHANGE, "--strict", "--no-interactive"]]


def test_npx_fallback_pins_version():
    calls = []
    which = {"npx": "/bin/npx"}.get
    results = OpenSpecEngine().validate(FIXTURE, CHANGE, which=which, run=_capture(calls))
    assert calls == [["/bin/npx", "--yes", "@fission-ai/openspec@2.3.0", "validate", CHANGE, "--strict",
                      "--no-interactive"]]
    assert [r.status for r in results if r.check_id == "spec.engine-validate"] == [CheckStatus.PASSED]


def _change_with_spec(tmp_path, files: dict[str, bytes | str]) -> Path:
    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    specs = root / "openspec" / "changes" / CHANGE / "specs"
    shutil.rmtree(specs)
    for rel, content in files.items():
        path = specs / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            content = content.encode("utf-8")
        path.write_bytes(content)
    return root


REQ_A = """### Requirement: Alpha
The system SHALL do alpha.

#### Scenario: Alpha works
- **GIVEN** a ready system
- **WHEN** alpha is asked
- **AND** the user is signed in
- **THEN** alpha happens
"""


def test_crlf_spec(tmp_path):
    text = "## ADDED Requirements\n\n" + REQ_A
    root = _change_with_spec(tmp_path, {"cap/spec.md": text.replace("\n", "\r\n").encode("utf-8")})
    [req] = OpenSpecEngine().requirements(root, CHANGE)
    assert (req.name, req.line, req.normative) == ("Alpha", 3, True)
    assert [(s.name, s.when, s.then) for s in req.scenarios] == [("Alpha works", True, True)]


def test_modified_and_removed_renamed_deltas(tmp_path):
    root = _change_with_spec(tmp_path, {
        "cap/spec.md": "## MODIFIED Requirements\n\n" + REQ_A,
        "other/spec.md": ("## REMOVED Requirements\n\n### Requirement: Old thing\n**Reason**: gone\n\n"
                          "## RENAMED Requirements\n\n- FROM: `### Requirement: Old`\n- TO: `### Requirement: New`\n"),
    })
    assert [r.name for r in OpenSpecEngine().requirements(root, CHANGE)] == ["Alpha"]


def test_removed_only_delta_has_no_requirements(tmp_path):
    root = _change_with_spec(tmp_path, {
        "cap/spec.md": "## REMOVED Requirements\n\n### Requirement: Old thing\n**Reason**: gone\n"})
    engine = OpenSpecEngine()
    assert engine.requirements(root, CHANGE) == []
    results = engine.validate(root, CHANGE, which=lambda n: None, run=None)
    assert {r.status for r in results if r.check_id != "spec.engine-validate"} == {CheckStatus.SKIPPED}


def test_change_without_specs_dir(tmp_path):
    root = _change_with_spec(tmp_path, {})
    assert not (root / "openspec" / "changes" / CHANGE / "specs").exists()
    assert OpenSpecEngine().requirements(root, CHANGE) == []


def test_nested_capability_path(tmp_path):
    root = _change_with_spec(tmp_path, {"identity/user-auth/spec.md": "## ADDED Requirements\n\n" + REQ_A})
    [req] = OpenSpecEngine().requirements(root, CHANGE)
    assert req.source.parent.name == "user-auth"


def test_multi_paragraph_requirement_text(tmp_path):
    text = ("## ADDED Requirements\n\n### Requirement: Beta\nThe system handles beta.\n\n"
            "When beta is late, the system MUST log it.\n\n#### Scenario: Late\n- **WHEN** late\n- **THEN** logged\n")
    root = _change_with_spec(tmp_path, {"cap/spec.md": text})
    [req] = OpenSpecEngine().requirements(root, CHANGE)
    assert req.normative


def test_other_headings_end_requirement_text_and_scenario(tmp_path):
    text = ("## ADDED Requirements\n\n### Requirement: Gamma\nThe system handles gamma.\n\n"
            "#### Notes\nIt SHALL not count here.\n\n#### Scenario: One\n- **WHEN** x\n\n"
            "#### Details\n- **THEN** not part of the scenario\n\n### Design\n#### Scenario: Orphan\n- **WHEN** y\n")
    root = _change_with_spec(tmp_path, {"cap/spec.md": text})
    [req] = OpenSpecEngine().requirements(root, CHANGE)
    assert not req.normative
    assert [(s.name, s.when, s.then) for s in req.scenarios] == [("One", True, False)]


def test_fence_needs_matching_marker(tmp_path):
    text = ("## ADDED Requirements\n\n````markdown\n```\n### Requirement: Fake\n~~~\n```\n````\n\n" + REQ_A)
    root = _change_with_spec(tmp_path, {"cap/spec.md": text})
    assert [r.name for r in OpenSpecEngine().requirements(root, CHANGE)] == ["Alpha"]


def test_non_utf8_spec_is_error(tmp_path):
    root = _change_with_spec(tmp_path, {"cap/spec.md": "## ADDED Requirements\n\n### Requirement: Zażółć\n"
                                        .encode("cp1250")})
    results = OpenSpecEngine().validate(root, CHANGE, which=lambda n: None, run=None)
    [result] = results
    assert (result.check_id, result.status) == ("spec.read", CheckStatus.ERROR)
    assert result.location.endswith("cap/spec.md")


# Child spawns a grandchild that inherits stdout/stderr (so it holds the pipes) and writes its pid
# to argv[1]; both sleep far beyond the test timeout.
SLEEPER_CODE = (
    "import subprocess, sys, time\n"
    "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], stdout=sys.stdout, stderr=sys.stderr)\n"
    "open(sys.argv[1], 'w', encoding='utf-8').write(str(g.pid))\n"
    "print('started', flush=True)\n"
    "time.sleep(30)\n"
)
TREE_TIMEOUT_S = 2


def _sleeper(pid_file: Path) -> list[str]:
    return [sys.executable, "-c", SLEEPER_CODE, str(pid_file)]


def _alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return bool(ok) and code.value == 259  # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _assert_grandchild_dead(pid_file: Path) -> None:
    pid = int(pid_file.read_text(encoding="utf-8"))
    deadline = time.monotonic() + 2
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    alive = _alive(pid)
    if alive:
        os.kill(pid, signal.SIGTERM)  # do not leak it into the rest of the run
    assert not alive, "grandchild survived: the process tree was not killed"


def test_run_bounded_kills_process_tree_on_timeout(tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    start = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_bounded(_sleeper(pid_file), timeout=TREE_TIMEOUT_S)
    elapsed = time.monotonic() - start
    _assert_grandchild_dead(pid_file)
    assert elapsed < TREE_TIMEOUT_S + _DRAIN_TIMEOUT_S


def test_engine_timeout_with_real_tree_is_unverified(monkeypatch, tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    monkeypatch.setattr(openspec_adapter, "TIMEOUT_S", TREE_TIMEOUT_S)
    start = time.monotonic()
    results = OpenSpecEngine().validate(FIXTURE, CHANGE, which=lambda n: f"/bin/{n}",
                                        run=lambda cmd, **kw: run_bounded(_sleeper(pid_file), **kw))
    elapsed = time.monotonic() - start
    _assert_grandchild_dead(pid_file)
    assert elapsed < TREE_TIMEOUT_S + _DRAIN_TIMEOUT_S
    [result] = [r for r in results if r.check_id == "spec.engine-validate"]
    assert result.status is CheckStatus.UNVERIFIED
    _assert_grandchild_dead(pid_file)


def test_run_bounded_kills_tree_on_keyboard_interrupt(monkeypatch, tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    real_communicate = subprocess.Popen.communicate
    calls = []

    def interrupted(self, *args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            deadline = time.monotonic() + 10
            while not pid_file.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            raise KeyboardInterrupt
        return real_communicate(self, *args, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "communicate", interrupted)
    with pytest.raises(KeyboardInterrupt):
        run_bounded(_sleeper(pid_file), timeout=30)
    monkeypatch.undo()
    _assert_grandchild_dead(pid_file)


def test_default_runner_is_run_bounded():
    for validate in (OpenSpecEngine.validate, SpecEngine.validate):
        assert inspect.signature(validate).parameters["run"].default is run_bounded


def test_run_bounded_returns_output():
    proc = run_bounded([sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"],
                       timeout=30)
    assert (proc.returncode, proc.stdout.strip(), proc.stderr.strip()) == (3, "out", "err")


def test_cli_launch_failure_is_unverified():
    def run(cmd, **kwargs):
        raise FileNotFoundError(cmd[0])

    results = OpenSpecEngine().validate(FIXTURE, CHANGE, which=lambda n: f"/bin/{n}", run=run)
    assert [r.status for r in results if r.check_id == "spec.engine-validate"] == [CheckStatus.UNVERIFIED]
