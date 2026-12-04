"""OpenSpec-specific behaviour not covered by the engine-neutral contract tests."""
import shutil
import subprocess
from pathlib import Path

from zavisha_core.adapters.openspec import OpenSpecEngine
from zavisha_core.results import CheckStatus
from zavisha_core.spec_engine import slugify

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
    assert slugify("Łódź --- 24h") == "d-24h"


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


def test_cli_launch_failure_is_unverified():
    def run(cmd, **kwargs):
        raise FileNotFoundError(cmd[0])

    results = OpenSpecEngine().validate(FIXTURE, CHANGE, which=lambda n: f"/bin/{n}", run=run)
    assert [r.status for r in results if r.check_id == "spec.engine-validate"] == [CheckStatus.UNVERIFIED]
