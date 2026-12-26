"""Adding, changing and removing entries and settings of a work log (AC-42, AC-43)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from zavisha_core import work_log_edit
from zavisha_core.artifact import parse_artifact, parse_text
from zavisha_core.estimate_digest import content_digest, set_meta
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.work_log_calc import write_totals
from zavisha_core.work_log_checks import check_work_log
from zavisha_core.work_log_edit import (add_entries, change_settings, create_log, edit_entry, parse_entry,
                                        remove_entry)
from zavisha_core.work_log_spec import load_work_log, log_path

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "estimate"
TEMPLATES = PLUGIN / "templates" / "work-log"
NOW = date(2026, 12, 24)


def _ok(results: list[CheckResult]) -> list[CheckResult]:
    assert all(r.status is CheckStatus.PASSED for r in results), results
    return results


def _create(root: Path, period: str, pool: str = "10") -> Path:
    _ok(create_log(root, period, TEMPLATES, NOW, currency="EUR", owner="ROLE-001", pool=pool))
    return log_path(root, period)


def _entry(hours: str = "1", work: str = "Meeting", day: str = "2026-11-03", **more: str) -> dict[str, str]:
    return {"date": day, "spec": "SPEC-developer", "hours": hours, "work": work, "evidence": "", **more}


def _close(path: Path) -> None:
    _ok(write_totals(path))
    text = path.read_bytes().decode("utf-8")
    digest = content_digest(parse_text(text, path))
    path.write_bytes(set_meta(set_meta(text, "status", "approved"), "digest", f'"{digest}"').encode("utf-8"))


def _two_periods(root: Path) -> Path:
    """A closed 2026-10 with WL-001 of two hours, and an open 2026-11."""
    first = _create(root, "2026-10")
    _ok(add_entries(root, "2026-10", [_entry("2", day="2026-10-02")]))
    _close(first)
    return _create(root, "2026-11")


def _refused(path: Path, results: list[CheckResult], before: bytes) -> None:
    assert results and all(r.status is CheckStatus.FAILED and r.check_id == "work-log.edit" for r in results), results
    assert path.read_bytes() == before


def _pool(results: list[CheckResult]) -> list[str]:
    return [r.message for r in results if r.check_id == "work-log.pool"]


# AC-42
@pytest.mark.parametrize("entries", [
    [],
    [_entry()] * 13,
    [_entry("0")],
    [_entry("0.1")],
    [_entry("some")],
    [_entry("-1")],
    [_entry(corrects="WL-099")],
    [_entry(corrects="not an id")],
    [_entry("-1.25", corrects="WL-001")] * 2,
    [_entry(work="")],
    [_entry(work="x" * 201)],
    [_entry(work="a | b")],
    [_entry(work="a\tb")],
    [_entry(work="a\nb")],
    [_entry(work="fix for REQ-001")],
    [_entry(work="SPEC-analyst helped")],
    [_entry(work="commit 1a2b3c4")],
    [_entry(spec="SPEC-unknown")],
    [_entry(day="2026-12-01")],
    [_entry(billed="maybe")],
    [_entry(), _entry("0")],
])
def test_ac42_add_refused(tmp_path, entries):
    path = _two_periods(tmp_path)
    before = path.read_bytes()
    results = add_entries(tmp_path, "2026-11", entries)
    _refused(path, results, before)
    assert not any(e["work"] and e["work"] in r.message for e in entries for r in results if len(e["work"]) > 8)


# AC-42
def test_ac42_corrects_an_open_period(tmp_path):
    _create(tmp_path, "2026-10")
    _ok(add_entries(tmp_path, "2026-10", [_entry("2", day="2026-10-02")]))
    path = _create(tmp_path, "2026-11")
    before = path.read_bytes()
    _refused(path, add_entries(tmp_path, "2026-11", [_entry("-1", corrects="WL-001")]), before)


# AC-42
def test_ac42_closed_period(tmp_path):
    _two_periods(tmp_path)
    path = log_path(tmp_path, "2026-10")
    before = path.read_bytes()
    for results in (add_entries(tmp_path, "2026-10", [_entry(day="2026-10-02")]),
                    edit_entry(tmp_path, "2026-10", "WL-001", {"hours": "1"}),
                    remove_entry(tmp_path, "2026-10", "WL-001"),
                    change_settings(tmp_path, "2026-10", {"pool": "5"})):
        _refused(path, results, before)
        assert results[0].message == "this period is closed; add a correction to the next period"


# AC-42
def test_ac42_no_hours_forgotten_work_ids_and_exact_values(tmp_path):
    path = _two_periods(tmp_path)
    _ok(add_entries(tmp_path, "2026-11", [_entry(""), _entry("1,50", day="2026-10-30", earlier="yes"),
                                          _entry("-2", corrects="WL-001")]))
    log = load_work_log(path)
    assert [(e.id, e.hours, e.earlier) for e in log.entries] == [("WL-002", "", ""), ("WL-003", "1.50", "yes"),
                                                                 ("WL-004", "-2", "")]
    assert "WL-NNN" not in path.read_text(encoding="utf-8")


# AC-42
def test_ac42_edit_and_remove_change_only_their_line(tmp_path):
    path = _two_periods(tmp_path)
    _ok(add_entries(tmp_path, "2026-11", [_entry(), _entry("2")]))
    before = path.read_bytes().decode("utf-8").splitlines()
    _ok(edit_entry(tmp_path, "2026-11", "WL-002", {"work": "Review"}))
    after = path.read_bytes().decode("utf-8").splitlines()
    assert [(a, b) for a, b in zip(before, after) if a != b] == [
        (next(x for x in before if "WL-002" in x), next(x for x in after if "WL-002" in x))]
    assert len(before) == len(after)
    _ok(remove_entry(tmp_path, "2026-11", "WL-003"))
    assert [e.id for e in load_work_log(path).entries] == ["WL-002"]
    bytes_before = path.read_bytes()
    for results in (edit_entry(tmp_path, "2026-11", "WL-002", {"hours": "0"}),
                    edit_entry(tmp_path, "2026-11", "WL-002", {"work": "see WL-001"}),
                    edit_entry(tmp_path, "2026-11", "WL-002", {}),
                    edit_entry(tmp_path, "2026-11", "WL-999", {"hours": "1"}),
                    remove_entry(tmp_path, "2026-11", "WL-999")):
        _refused(path, results, bytes_before)


# AC-42
def test_ac42_crlf_is_kept(tmp_path):
    path = _create(tmp_path, "2026-11")
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    _ok(add_entries(tmp_path, "2026-11", [_entry()]))
    first = path.read_bytes()
    _ok(add_entries(tmp_path, "2026-11", [_entry("2")]))
    _ok(edit_entry(tmp_path, "2026-11", "WL-002", {"hours": "3"}))
    _ok(change_settings(tmp_path, "2026-11", {"currency": "PLN"}))
    _ok(change_settings(tmp_path, "2026-11", {"currency": "EUR"}))
    _ok(remove_entry(tmp_path, "2026-11", "WL-002"))
    assert path.read_bytes() == first
    assert first.count(b"\n") == first.count(b"\r\n")


# AC-42
def test_ac42_rollback_when_totals_fail(tmp_path, monkeypatch):
    path = _create(tmp_path, "2026-11")
    _ok(add_entries(tmp_path, "2026-11", [_entry()]))
    before = path.read_bytes()
    failure = [CheckResult("work-log.totals", CheckStatus.FAILED, "no totals", str(path))]
    monkeypatch.setattr(work_log_edit, "write_totals", lambda _path: failure)
    _refused(path, add_entries(tmp_path, "2026-11", [_entry()]), before)
    _refused(path, remove_entry(tmp_path, "2026-11", "WL-001"), before)


# AC-42
@pytest.mark.parametrize("changes", [
    {}, {"pool": "0"}, {"warn": "90,70"}, {"step": "0"}, {"step": "1"}, {"carry_over": "maybe"},
    {"currency": "eur"}, {"amounts": "yes"},
])
def test_ac42_settings_refused(tmp_path, changes):
    path = _create(tmp_path, "2026-11")
    _ok(add_entries(tmp_path, "2026-11", [_entry("1.5")]))
    before = path.read_bytes()
    _refused(path, change_settings(tmp_path, "2026-11", changes), before)


# AC-42
def test_ac42_parse_entry():
    assert parse_entry("2026-11-03|SPEC-developer|1|Meeting||billed=no|earlier=yes") == {
        "date": "2026-11-03", "spec": "SPEC-developer", "hours": "1", "work": "Meeting", "evidence": "",
        "billed": "no", "corrects": "", "earlier": "yes"}
    for text in ("a|b|c|d", "a|b|c|d|e|f", "a|b|c|d|e|billed=no|billed=no", "a|b|c|d|e|other=1"):
        with pytest.raises(ValueError):
            parse_entry(text)


# AC-43
def test_ac43_every_change_returns_the_pool_lines(tmp_path):
    _create(tmp_path, "2026-11")
    added = _ok(add_entries(tmp_path, "2026-11", [_entry("7"), _entry("")]))
    assert {"used: 7", "left: 3", "thresholds passed: 70%", "entries without hours: WL-002"} <= set(_pool(added))
    assert added[-1].check_id == "work-log.pool"
    edited = _ok(edit_entry(tmp_path, "2026-11", "WL-001", {"hours": "11"}))
    assert "thresholds passed: 70%, 90%, above the pool" in _pool(edited)
    changed = _ok(change_settings(tmp_path, "2026-11", {"pool": "100"}))
    assert {"agreed: 100", "thresholds passed: none"} <= set(_pool(changed))
    removed = _ok(remove_entry(tmp_path, "2026-11", "WL-001"))
    assert "used: 0" in _pool(removed)


# AC-43
def test_ac43_command_line(tmp_path):
    plugin = tmp_path / "plugin"
    shutil.copytree(REPO / "core" / "zavisha_core", plugin / "lib" / "zavisha_core",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(PLUGIN / "templates", plugin / "templates")
    (plugin / "scripts").mkdir()
    script = shutil.copy(PLUGIN / "scripts" / "work_log.py", plugin / "scripts" / "work_log.py")
    root = tmp_path / "p"
    root.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "PYTHONPATH")}

    def run(*args: str) -> str:
        done = subprocess.run([sys.executable, str(script), *args, "--root", str(root)], capture_output=True,
                              text=True, encoding="utf-8", env=env, timeout=120)
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    run("new", "--period", "2026-11", "--currency", "EUR", "--owner", "ROLE-001", "--pool", "10")
    period = ("--period", "2026-11")
    output = run("add", *period, "--entry", "2026-11-03|SPEC-developer|7|Quiet description|",
                 "--entry", "2026-11-04|SPEC-developer||Other description|")
    assert "thresholds passed: 70%" in output and "description" not in output
    assert "used: 9.5" in run("edit", *period, "--id", "WL-001", "--hours", "9.5")
    assert "agreed: 20" in run("settings", *period, "--pool", "20")
    assert "used: 0" in run("remove", *period, "--id", "WL-001")
    output = run("status")
    assert "state: open" in output and "entries without hours: WL-002" in output and "description" not in output

    # AC-43: a changing command never guesses the period; without it the command says what is missing
    for args in (("add", "--entry", "2026-11-03|SPEC-developer|1|Meeting|"), ("edit", "--id", "WL-002", "--hours", "1"),
                 ("remove", "--id", "WL-002"), ("settings", "--pool", "30")):
        done = subprocess.run([sys.executable, str(script), *args, "--root", str(root)], capture_output=True,
                              text=True, encoding="utf-8", env=env, timeout=120)
        assert done.returncode == 2, done.stdout + done.stderr
        assert "the following arguments are required: --period" in done.stdout


# AC-42
@pytest.mark.parametrize("hours", ["9" * 40, "1000000000000.25"])
def test_ac42_a_number_too_long_to_count_exactly_is_refused(tmp_path, hours):
    path = _create(tmp_path, "2026-11")
    before = path.read_bytes()
    _refused(path, add_entries(tmp_path, "2026-11", [_entry(hours)]), before)


# AC-41
def test_ac41_a_hand_written_huge_number_fails_the_check_without_an_exception(tmp_path):
    path = _create(tmp_path, "2026-11")
    _ok(add_entries(tmp_path, "2026-11", [_entry("7")]))
    text = path.read_bytes().decode("utf-8").replace("| SPEC-developer | 7 |", f"| SPEC-developer | {'9' * 40} |")
    path.write_bytes(text.encode("utf-8"))
    results = check_work_log(parse_artifact(path), tmp_path, "en")
    assert any(r.check_id == "work-log.entries" and r.status is CheckStatus.FAILED for r in results)
