"""Adding, replacing and removing a specialisation on named work items (AC-29)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from zavisha_core.estimate_effort_edit import remove_role, replace_role, set_hours
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]

DEV_1 = "| SPEC-developer | WI-001 | 8 / 16 / 24 | depends on form size | 10 / 20 / 30 | confirmed | ROLE-001 |"
TEST_1 = "| SPEC-tester | WI-001 | 1 / 2 / 3 | depends on test data | 1 / 2 / 3 | confirmed | ROLE-001 |"
DEV_2 = "| SPEC-developer | WI-002 | 2 / 4 / 6 | depends on the API | 2 / 4 / 6 | confirmed | ROLE-001 |"
TEMPLATE = "| <ROLE-NNN> | WI-NNN | <low / likely / high> | <reason> |  | <proposed or confirmed> | <id> |"

FILE = f"""---
artifact: estimate
status: draft
---

<!-- section: context -->

| Field | Value |
|---|---|
| Currency | PLN |

<!-- section: work-items -->

| ID | Work item | Kind | Release | Covers | Source |
|---|---|---|---|---|---|
| WI-001 | Order form | build | first | REQ-001 | S-001 |
| WI-002 | Order export | build | later | REQ-002 | S-001 |

<!-- section: effort -->

| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |
|---|---|---|---|---|---|---|
{DEV_1}
{TEST_1}
{DEV_2}

<!-- section: totals -->

| Scope | Hours | Low | Likely | High |
|---|---|---|---|---|
"""


def _estimate(root: Path, content: str = FILE) -> Path:
    path = root / "knowledge" / "estimates" / "demo" / "estimate-r1.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))
    return path


def _lines(path: Path) -> list[str]:
    """The lines above the totals table, with their endings."""
    text = path.read_bytes().decode("utf-8")
    return text.partition("<!-- section: totals -->")[0].splitlines(keepends=True)


def _expected(changes: dict[str, list[str]], content: str = FILE) -> list[str]:
    """The lines of `content` above the totals, each key row replaced by its rows."""
    out: list[str] = []
    for line in content.partition("<!-- section: totals -->")[0].splitlines(keepends=True):
        body = line.rstrip("\r\n")
        out += [row + line[len(body):] for row in changes[body]] if body in changes else [line]
    return out


def _passed(results: list, message: str) -> None:
    assert [(r.check_id, r.status, r.message) for r in results] == [("estimate.effort", CheckStatus.PASSED, message)]


# AC-29
def test_ac_29_set_hours_proposes_again_on_a_confirmed_row(tmp_path):
    path = _estimate(tmp_path)
    _passed(set_hours(path, "WI-001", "SPEC-developer", "4 / 8 / 12", "smaller form now"),
            "1 rows are now proposed, 0 removed")
    assert _lines(path) == _expected({DEV_1: [
        "| SPEC-developer | WI-001 | 4 / 8 / 12 | smaller form now |  | proposed |  |"]})
    assert "| all | own | 7 | 14 | 21 |" in path.read_text(encoding="utf-8")


# AC-29
def test_ac_29_set_hours_appends_a_row_and_removes_template_rows(tmp_path):
    content = FILE.replace(DEV_2, f"{DEV_2}\n{TEMPLATE}")
    path = _estimate(tmp_path, content)
    _passed(set_hours(path, "WI-002", "SPEC-tester", "1 / 2 / 4", "new test cases"),
            "1 rows are now proposed, 0 removed")
    assert _lines(path) == _expected({
        TEMPLATE: ["| SPEC-tester | WI-002 | 1 / 2 / 4 | new test cases |  | proposed |  |"]}, content)


# AC-29
def test_ac_29_replace_without_a_target_row_changes_the_role_only(tmp_path):
    path = _estimate(tmp_path)
    _passed(replace_role(path, ["WI-001", "WI-002"], "SPEC-developer", "SPEC-developer-ai"),
            "2 rows are now proposed, 0 removed")
    assert _lines(path) == _expected({
        DEV_1: ["| SPEC-developer-ai | WI-001 | 8 / 16 / 24 | depends on form size |  | proposed |  |"],
        DEV_2: ["| SPEC-developer-ai | WI-002 | 2 / 4 / 6 | depends on the API |  | proposed |  |"]})


# AC-29
def test_ac_29_replace_merges_the_current_hours_into_the_target_row(tmp_path):
    path = _estimate(tmp_path)
    _passed(replace_role(path, ["WI-001"], "SPEC-developer", "SPEC-tester"), "1 rows are now proposed, 1 removed")
    # confirmed 10/20/30 (not proposed 8/16/24) plus 1/2/3
    assert _lines(path) == _expected({DEV_1: [], TEST_1: [
        "| SPEC-tester | WI-001 | 11 / 22 / 33 | depends on test data; depends on form size |  | proposed |  |"]})
    assert "| all | own | 13 | 26 | 39 |" in path.read_text(encoding="utf-8")


# AC-29
def test_ac_29_remove_deletes_the_row(tmp_path):
    path = _estimate(tmp_path)
    _passed(remove_role(path, ["WI-001"], "SPEC-tester"), "0 rows are now proposed, 1 removed")
    assert _lines(path) == _expected({TEST_1: []})


# AC-29
@pytest.mark.parametrize("call", [
    lambda p: set_hours(p, "WI-009", "SPEC-developer", "1 / 2 / 3", "three word reason"),
    lambda p: set_hours(p, "WI-001", "SPEC-nobody", "1 / 2 / 3", "three word reason"),
    lambda p: set_hours(p, "WI-001", "SPEC-developer", "3 / 2 / 1", "three word reason"),
    lambda p: set_hours(p, "WI-001", "SPEC-developer", "much", "three word reason"),
    lambda p: set_hours(p, "WI-001", "SPEC-developer", "1 / 2 / 3", "too short"),
    lambda p: replace_role(p, [], "SPEC-developer", "SPEC-tester"),
    lambda p: replace_role(p, ["WI-001", "WI-001"], "SPEC-developer", "SPEC-analyst"),
    lambda p: replace_role(p, ["WI-001"], "SPEC-developer", "SPEC-developer"),
    lambda p: replace_role(p, ["WI-001"], "SPEC-developer", "SPEC-nobody"),
    lambda p: replace_role(p, ["WI-001", "WI-002"], "SPEC-tester", "SPEC-analyst"),
    lambda p: remove_role(p, ["WI-001", "WI-002"], "SPEC-tester"),
    lambda p: remove_role(p, ["WI-002"], "SPEC-developer"),
    lambda p: remove_role(p, [], "SPEC-developer"),
])
def test_ac_29_refusals_write_nothing(tmp_path, call):
    path = _estimate(tmp_path)
    before = path.read_bytes()
    results = call(path)
    assert results and all(r.status is CheckStatus.FAILED and r.check_id == "estimate.effort" for r in results)
    assert path.read_bytes() == before


# AC-29
@pytest.mark.parametrize("content", [
    FILE.replace("status: draft", "status: approved"),
    FILE.replace("status: draft", 'status: draft\ndigest: "abc"'),
    "no frontmatter\n",
    FILE.partition("<!-- section: totals -->")[0],  # the totals cannot be written: the edit is taken back
])
def test_ac_29_a_file_that_cannot_be_changed_stays(tmp_path, content):
    path = _estimate(tmp_path, content)
    before = path.read_bytes()
    results = remove_role(path, ["WI-001"], "SPEC-tester")
    assert results and all(r.status is CheckStatus.FAILED for r in results)
    assert path.read_bytes() == before


# AC-29
def test_ac_29_a_path_outside_the_estimates_is_refused(tmp_path):
    path = tmp_path / "estimate-r1.md"
    path.write_bytes(FILE.encode("utf-8"))
    [result] = remove_role(path, ["WI-001"], "SPEC-tester")
    assert result.status is CheckStatus.FAILED
    assert path.read_bytes() == FILE.encode("utf-8")


# AC-29
def test_ac_29_a_crlf_file_keeps_its_line_endings(tmp_path):
    content = FILE.replace("\n", "\r\n")
    path = _estimate(tmp_path, content)
    _passed(set_hours(path, "WI-002", "SPEC-tester", "1 / 2 / 4", "new test cases"),
            "1 rows are now proposed, 0 removed")
    assert _lines(path) == _expected({
        DEV_2: [DEV_2, "| SPEC-tester | WI-002 | 1 / 2 / 4 | new test cases |  | proposed |  |"]}, content)
    written = path.read_bytes()
    assert written.count(b"\n") == written.count(b"\r\n")


# AC-29
def test_ac_29_command_line(tmp_path):
    base = tmp_path.resolve()
    plugin = base / "plugin"
    shutil.copytree(REPO / "core" / "zavisha_core", plugin / "lib" / "zavisha_core",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (plugin / "scripts").mkdir()
    script = shutil.copy(REPO / "plugins" / "estimate" / "scripts" / "estimate.py", plugin / "scripts")
    root = base / "p"
    path = _estimate(root)
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "PYTHONPATH")}

    def run(*args: str, code: int = 0) -> str:
        done = subprocess.run([sys.executable, str(script), "effort", *args, "--slug", "demo", "--root", str(root)],
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
        output = done.stdout + done.stderr
        assert "Traceback" not in output and done.returncode == code, output
        return output

    run("set", "--item", "WI-002", "--role", "SPEC-tester", "--proposed", "8 / 16 / 30", "--reason",
        "new test cases")
    run("replace", "--items", "WI-001,WI-002", "--from", "SPEC-developer", "--to", "SPEC-developer-ai")
    run("remove", "--items", "WI-001", "--role", "SPEC-tester")
    text = path.read_text(encoding="utf-8")
    assert "| SPEC-tester | WI-002 | 8 / 16 / 30 |" in text
    assert "| SPEC-developer-ai | WI-001 |" in text and "| SPEC-developer-ai | WI-002 |" in text
    assert "| SPEC-tester | WI-001 |" not in text

    before = path.read_bytes()
    run("remove", "--items", "WI-001", "--role", "SPEC-developer-ai", code=1)
    assert "987.65" not in run("remove", "--items", "987.65", "--role", "SPEC-tester", code=2)
    assert "987.65" not in run("replace", "--items", "WI-001", "--from", "987.65", "--to", "SPEC-tester", code=2)
    assert path.read_bytes() == before


# AC-29
def test_ac_29_replace_reports_the_problems_of_every_item(tmp_path):
    broken = "| SPEC-tester | WI-002 | some hours | depends on test data |  | proposed |  |"
    path = _estimate(tmp_path, FILE.replace(TEST_1 + "\n", "").replace(DEV_1 + "\n", "").replace(
        DEV_2, f"{TEST_1}\n{DEV_2}\n{broken}"))
    before = path.read_bytes()
    results = replace_role(path, ["WI-001", "WI-002"], "SPEC-developer", "SPEC-tester")
    assert [r.message for r in results] == [
        "WI-001: there is no effort row of SPEC-developer",
        "WI-002: the hours of the two rows cannot be read"]
    assert path.read_bytes() == before
