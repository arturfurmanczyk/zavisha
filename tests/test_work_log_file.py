"""The work-log file type: periods, settings, ids and creation (AC-40)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from zavisha_core.i18n import lint_i18n
from zavisha_core.knowledge_checks import check_dead_refs, check_unique_ids, lint_knowledge
from zavisha_core.paths import DEFAULT_I18N_DIR
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.work_log_edit import create_log
from zavisha_core.work_log_spec import (is_work_log_path, load_all, load_work_log, log_files, log_path,
                                        parse_period)

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "estimate"
TEMPLATES = PLUGIN / "templates" / "work-log"
NOW = date(2026, 12, 24)


def _create(root: Path, period: str, **given: object) -> list[CheckResult]:
    values = {"currency": "EUR", "owner": "ROLE-001", **given}
    return create_log(root, period, TEMPLATES, NOW, **values)


def _ok(results: list[CheckResult]) -> None:
    assert all(r.status is CheckStatus.PASSED for r in results), results


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_bytes().decode("utf-8")
    assert old in text, old
    _write(path, text.replace(old, new, 1))


def _entries(path: Path, *rows: str) -> None:
    text = path.read_bytes().decode("utf-8")
    template = next(line for line in text.splitlines() if line.startswith("| WL-NNN"))
    _write(path, text.replace(template, "\n".join(rows)))


def _row(ident: str, hours: str = "1.5", corrects: str = "") -> str:
    return f"| {ident} | 2026-11-03 | Meeting | SPEC-analyst | {hours} | yes | {corrects} |  |  |"


# AC-40
@pytest.mark.parametrize("name, start, end", [
    ("2026-02", date(2026, 2, 1), date(2026, 2, 28)),
    ("2026-12", date(2026, 12, 1), date(2026, 12, 31)),
    ("2026-11-15--2026-12-14", date(2026, 11, 15), date(2026, 12, 14)),
    ("2026-11-15--2026-11-15", date(2026, 11, 15), date(2026, 11, 15)),
])
def test_ac40_period_forms(name, start, end):
    period = parse_period(name)
    assert (period.name, period.start, period.end) == (name, start, end)


# AC-40
@pytest.mark.parametrize("name", [
    "", "2026", "2026-13", "2026-00", "2026-1", "2026-02-30--2026-03-05", "2026-03-05--2026-03-04",
    "2026-11-01--2026-11-30", "2026-11-01", "2026-11-01-2026-11-20", "../2026-11",
])
def test_ac40_period_refused(tmp_path, name):
    with pytest.raises(ValueError):
        parse_period(name)
    assert _create(tmp_path, name, pool="10")[0].status is CheckStatus.FAILED
    assert not (tmp_path / "knowledge").exists()


# AC-40
@pytest.mark.parametrize("given", [
    {"currency": "eur"}, {"currency": "EURO"}, {"owner": "somebody"}, {"owner": "ROLE-"}, {"pool": "0"},
    {"pool": "-1"}, {"pool": "many"}, {"pool": Decimal("NaN")}, {"warn": "0,90"}, {"warn": "90,70"},
    {"warn": "70,70"}, {"warn": "70,101"}, {"warn": ""}, {"step": "0"}, {"step": "-0.25"}, {"carry_over": "maybe"},
    {"pool": None},
])
def test_ac40_settings_refused(tmp_path, given):
    results = _create(tmp_path, "2026-11", **{"pool": "40", **given})
    assert [(r.check_id, r.status) for r in results] == [("work-log.create", CheckStatus.FAILED)]
    assert not log_path(tmp_path, "2026-11").exists()


# AC-40
def test_ac40_existing_file_and_overlap_by_one_day(tmp_path):
    _ok(_create(tmp_path, "2026-11", pool="40"))
    before = log_path(tmp_path, "2026-11").read_bytes()
    assert "already exists" in _create(tmp_path, "2026-11", pool="10")[0].message
    for name in ("2026-11-30--2026-12-10", "2026-10-20--2026-11-01"):
        results = _create(tmp_path, name, pool="10")
        assert results[0].status is CheckStatus.FAILED and "overlaps" in results[0].message
    assert log_path(tmp_path, "2026-11").read_bytes() == before
    _ok(_create(tmp_path, "2026-12-01--2026-12-10"))


# AC-40
@pytest.mark.parametrize("language, heading", [("en", "## Entries"), ("pl", "## Wpisy")])
def test_ac40_new_file_parses(tmp_path, language, heading):
    _write(tmp_path / ".zavisha" / "config.yml", f"language: {language}\n")
    _ok(_create(tmp_path, "2026-11", pool="40"))
    path = log_path(tmp_path, "2026-11")
    assert heading in path.read_text(encoding="utf-8")
    log = load_work_log(path)
    assert not isinstance(log, CheckResult), log
    s = log.settings
    assert (s.pool, s.warn, s.step, s.carry_over) == (Decimal("40"), (Decimal("70"), Decimal("90")),
                                                      Decimal("0.25"), False)
    assert (s.currency, s.amounts, s.rate_set, s.client_confirmed, s.last_commit) == ("EUR", False, "", False, "none")
    assert log.entries == [] and log.totals == [] and not log.closed
    assert log.art.meta["owner"] == "ROLE-001" and log.art.meta["inputs"] == []
    assert log.art.meta["sources"] == ["hours stated by the user"]
    assert "work-log/2026-11.md" in (tmp_path / "knowledge" / "index.md").read_text(encoding="utf-8")


# AC-40
def test_ac40_settings_carried_from_the_newest_earlier_log(tmp_path):
    _ok(_create(tmp_path, "2026-09", pool="10"))
    _ok(_create(tmp_path, "2026-10", pool="none", warn="50,80,100", step="0.5", carry_over="yes"))
    _replace(log_path(tmp_path, "2026-10"), "| Amounts in report | no |", "| Amounts in report | yes |")
    _replace(log_path(tmp_path, "2026-10"), "| Rate set |  |", "| Rate set | client |")
    _replace(log_path(tmp_path, "2026-10"), "| Client rates confirmed |  |", "| Client rates confirmed | yes |")
    _ok(_create(tmp_path, "2026-11", currency="PLN"))
    logs = load_all(tmp_path)
    assert [log.period.name for log in logs] == ["2026-09", "2026-10", "2026-11"]
    s = logs[-1].settings
    assert (s.pool, s.warn, s.step, s.carry_over) == (None, (Decimal(50), Decimal(80), Decimal(100)),
                                                      Decimal("0.5"), True)
    assert (s.currency, s.amounts, s.rate_set, s.client_confirmed) == ("PLN", False, "", False)


# AC-40
@pytest.mark.parametrize("old, new", [
    ("| Period | 2026-11 |", "| Period | 2026-10 |"),
    ("| Step | 0.25 |", "| Step | often |"),
    ("| Step | 0.25 |\n", ""),
    ("| Field | Value |", "| Field | Content |"),
    ("| Line | Specialisation | Hours |\n|------|----------------|-------|\n", ""),
    ("| Hours | Billed |", "| Time | Billed |"),
])
def test_ac40_unreadable_file_is_a_result(tmp_path, old, new):
    _ok(_create(tmp_path, "2026-11", pool="40"))
    path = log_path(tmp_path, "2026-11")
    _replace(path, old, new)
    result = load_work_log(path)
    assert isinstance(result, CheckResult)
    assert (result.check_id, result.status) == ("work-log.format", CheckStatus.ERROR)
    assert load_all(tmp_path) == result


# AC-40
def test_ac40_entries_and_paths(tmp_path):
    _ok(_create(tmp_path, "2026-11", pool="40"))
    path = log_path(tmp_path, "2026-11")
    _entries(path, _row("WL-001"), _row("WL-002", ""), _row("WL-003", "some"))
    log = load_work_log(path)
    assert [(e.id, e.value()) for e in log.entries] == [("WL-001", Decimal("1.5")), ("WL-002", None),
                                                        ("WL-003", None)]
    _write(path.parent / "notes.md", "text\n")
    assert is_work_log_path(path) and not is_work_log_path(path.parent / "notes.md")
    assert [p for _, p in log_files(tmp_path)] == [path]


# AC-40
def test_ac40_lint_knowledge_passes(tmp_path):
    _ok(_create(tmp_path, "2026-11", pool="40"))
    results = lint_knowledge(tmp_path, NOW)
    assert not [r for r in results if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)], results


# AC-40
def test_ac40_ids_unique_across_files_and_ignored_outside(tmp_path):
    _ok(_create(tmp_path, "2026-10", pool="40"))
    _ok(_create(tmp_path, "2026-11"))
    first, second = log_path(tmp_path, "2026-10"), log_path(tmp_path, "2026-11")
    _entries(first, _row("WL-001"))
    _entries(second, _row("WL-002", corrects="WL-001"))
    knowledge = tmp_path / "knowledge"
    _write(knowledge / "notes.md", "Ticket WL-7 is waiting.\n")
    assert [r.status for r in check_unique_ids(knowledge)] == [CheckStatus.PASSED]
    assert [r.status for r in check_dead_refs(knowledge)] == [CheckStatus.PASSED]
    _replace(second, "| WL-002 |", "| WL-001 |")
    assert [r.status for r in check_unique_ids(knowledge)] == [CheckStatus.FAILED]
    _replace(second, "| yes | WL-001 |", "| yes | WL-099 |")
    assert [r.status for r in check_dead_refs(knowledge)] == [CheckStatus.FAILED]


# AC-40
def test_ac40_template_is_translated():
    results = lint_i18n([TEMPLATES], DEFAULT_I18N_DIR)
    ids = {r.check_id for r in results if r.status is CheckStatus.PASSED}
    assert {"i18n.pl.settings", "i18n.pl.entries", "i18n.pl.totals", "i18n.pl.title.Work log",
            "i18n.pl.paragraph"} <= ids
    assert not [r for r in results if r.check_id.startswith(("i18n.pl.settings", "i18n.pl.entries"))
                and r.status is not CheckStatus.PASSED]


# AC-40
def test_ac40_command_line(tmp_path):
    plugin = tmp_path / "plugin"
    shutil.copytree(REPO / "core" / "zavisha_core", plugin / "lib" / "zavisha_core",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(PLUGIN / "templates", plugin / "templates")
    (plugin / "scripts").mkdir()
    script = shutil.copy(PLUGIN / "scripts" / "work_log.py", plugin / "scripts" / "work_log.py")
    root = tmp_path / "p"
    root.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "PYTHONPATH")}

    def run(*args: str) -> tuple[int, str]:
        done = subprocess.run([sys.executable, str(script), *args, "--root", str(root)], capture_output=True,
                              text=True, encoding="utf-8", env=env, timeout=120)
        assert "Traceback" not in done.stdout + done.stderr
        return done.returncode, done.stdout + done.stderr

    new = ("new", "--period", "2026-11", "--currency", "EUR", "--owner", "ROLE-001")
    code, output = run(*new, "--pool", "40", "--warn", "70,90", "--step", "0.25", "--carry-over", "no")
    assert code == 0, output
    assert log_path(root, "2026-11").is_file()
    assert run(*new)[0] == 1
    code, output = run(*new, "--carry-over", "987.65")
    assert code == 2 and "987.65" not in output
