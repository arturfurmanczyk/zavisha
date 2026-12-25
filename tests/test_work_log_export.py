"""Export of the report of one period of a work log (AC-51): all files or none."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import docx
import openpyxl
import pytest

from zavisha_core import work_log_export
from zavisha_core.approval import approve
from zavisha_core.artifact import parse_text
from zavisha_core.estimate_digest import content_digest, set_meta
from zavisha_core.estimate_new import create_estimate
from zavisha_core.estimate_rates import RATES_REL
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.work_log_calc import write_totals
from zavisha_core.work_log_edit import change_settings, create_log
from zavisha_core.work_log_export import export_report
from zavisha_core.work_log_spec import log_path

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "estimate"
PERIOD = "2026-11"
OUT = f"exports/estimates/work-log/{PERIOD}"
DOCX, XLSX = f"work-report-{PERIOD}.docx", f"work-report-{PERIOD}.xlsx"
NOW = datetime(2026, 12, 23, 12, 0)
RATES = 'sets:\n  client: {date: 2026-12-01, currency: EUR, amounts: net, rates: {SPEC-developer: "1013.50"}}\n'
ROW = "| WL-001 | 2026-11-03 | Meeting | SPEC-developer | 2 | yes |  |  |  |"


@pytest.fixture(autouse=True)
def no_outer_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_bytes().decode("utf-8")
    assert old in text, old
    _write(path, text.replace(old, new, 1))


def _ok(results: list[CheckResult]) -> None:
    assert results and all(r.status is CheckStatus.PASSED for r in results), results


def _project(tmp_path: Path, row: str = ROW, lang: str = "en", amounts: bool = False,
             ignore: str = ".zavisha/estimate/\nexports/estimates/\n") -> Path:
    root = tmp_path.resolve() / "p"
    root.mkdir()
    subprocess.run(["git", "-C", str(root), "init"], check=True, capture_output=True)
    _write(root / ".gitignore", ignore)
    _write(root / ".zavisha" / "config.yml", f"language: {lang}\n")
    _ok(create_log(root, PERIOD, PLUGIN / "templates" / "work-log", date(2026, 12, 23), currency="EUR",
                   owner="ROLE-001", pool="10"))
    path = log_path(root, PERIOD)
    template = next(line for line in path.read_bytes().decode("utf-8").splitlines() if line.startswith("| WL-NNN"))
    _replace(path, template, row)
    _ok(write_totals(path))
    if amounts:
        _write(root / RATES_REL, RATES)
        _ok(change_settings(root, PERIOD, {"amounts": "yes", "rate_set": "client"}))
        _ok(write_totals(path))
    return root


def _seal(path: Path) -> None:
    text = path.read_bytes().decode("utf-8")
    digest = content_digest(parse_text(text, path))
    _write(path, set_meta(set_meta(text, "status", "approved"), "digest", f'"{digest}"'))


def _tree(root: Path) -> dict[Path, bytes | None]:
    return {p: p.read_bytes() if p.is_file() else None for p in root.rglob("*")
            if ".git" not in p.relative_to(root).parts}


def _names(root: Path) -> list[str]:
    return sorted(p.name for p in (root / OUT).iterdir())


def _refused(root: Path, **options) -> list[CheckResult]:
    """Export; something stops it, no rate or amount is shown and no file or folder differs."""
    before = _tree(root)
    results = export_report(root, options.pop("period", PERIOD), **options)
    assert any(r.status is not CheckStatus.PASSED for r in results), results
    assert not any(secret in r.message for r in results for secret in ("1013", "2027"))
    assert _tree(root) == before
    return results


# AC-51
@pytest.mark.parametrize("lang, prefix", [("en", "DRAFT-"), ("pl", "ROBOCZE-")])
def test_ac51_draft_and_closed_names(tmp_path, lang, prefix):
    root = _project(tmp_path, lang=lang)
    _ok(export_report(root, PERIOD))
    assert _names(root) == [prefix + DOCX, prefix + XLSX]
    _seal(log_path(root, PERIOD))
    _ok(export_report(root, PERIOD))
    assert _names(root) == sorted([prefix + DOCX, prefix + XLSX, DOCX, XLSX])


# AC-51
def test_ac51_both_files_read_back_after_approval(tmp_path):
    root = _project(tmp_path, amounts=True)
    done = approve(log_path(root, PERIOD), "ROLE-002", "", NOW, root / "knowledge" / "log.md")
    assert any(r.check_id == "approval.approve" and r.status is CheckStatus.PASSED for r in done), done

    results = export_report(root, PERIOD)
    _ok(results)
    assert _names(root) == [DOCX, XLSX]
    assert not any("1013" in r.message or "2027" in r.message for r in results)
    assert [("client's rates" in r.message) for r in results] == [False, True]

    document = docx.Document(str(root / OUT / DOCX))
    cells = [c.text for table in document.tables for row in table.rows for c in row.cells]
    assert "Meeting" in cells and "1\u00a0013.50" in cells and "2\u00a0027.00" in cells
    book = openpyxl.load_workbook(root / OUT / XLSX)
    work, rates = book[book.sheetnames[1]], book[book.sheetnames[2]]
    assert (work["C2"].value, work["E2"].value, rates["B2"].value) == ("Meeting", 2, 1013.5)


# AC-51
def test_ac51_no_silent_overwrite(tmp_path):
    root = _project(tmp_path)
    _ok(export_report(root, PERIOD, ("docx",)))
    assert _names(root) == ["DRAFT-" + DOCX]
    results = _refused(root)
    assert any("already exists" in r.message for r in results)
    _ok(export_report(root, PERIOD, overwrite=True))
    assert _names(root) == ["DRAFT-" + DOCX, "DRAFT-" + XLSX]


# AC-51
def test_ac51_folder_not_ignored(tmp_path):
    _refused(_project(tmp_path, ignore=".zavisha/estimate/\n"))


# AC-51
def test_ac51_open_file_leaves_both_as_they_were(tmp_path, monkeypatch):
    root = _project(tmp_path)
    _ok(export_report(root, PERIOD))
    real = os.replace

    def locked(source, target):
        if str(target).endswith(".xlsx"):
            raise PermissionError("locked")
        real(source, target)

    monkeypatch.setattr(os, "replace", locked)
    results = _refused(root, overwrite=True)
    assert any("open in another program" in r.message for r in results)


# AC-51
def test_ac51_source_changed_during_the_export(tmp_path, monkeypatch):
    root = _project(tmp_path)
    real = work_log_export.check_report_workbook

    def change(path, report):
        _replace(log_path(root, PERIOD), "Meeting", "Workshop")
        return real(path, report)

    monkeypatch.setattr(work_log_export, "check_report_workbook", change)
    results = export_report(root, PERIOD)
    assert any("changed during the export" in r.message for r in results), results
    assert not (root / "exports").exists()


# AC-51
def test_ac51_workbook_is_checked_before_it_replaces_anything(tmp_path, monkeypatch):
    root = _project(tmp_path)
    _ok(export_report(root, PERIOD))
    monkeypatch.setattr(work_log_export, "check_report_workbook",
                        lambda path, report: [CheckResult("work-log.workbook", CheckStatus.FAILED, "differs")])
    _refused(root, overwrite=True)


# AC-51
@pytest.mark.parametrize("options", [{"period": "2026-10"}, {"period": "../x"}, {"kinds": ()}, {"kinds": ("pdf",)}])
def test_ac51_wrong_request(tmp_path, options):
    _refused(_project(tmp_path), **options)


def _bad_entries(root: Path) -> None:
    _replace(log_path(root, PERIOD), "SPEC-developer | 2 |", "SPEC-unknown | 2 |")


def _bad_settings(root: Path) -> None:
    _replace(log_path(root, PERIOD), "| Amounts in report | no |", "| Amounts in report | yes |")


def _overlap(root: Path) -> None:
    other = "2026-11-01--2026-11-10"
    text = log_path(root, PERIOD).read_bytes().decode("utf-8")
    _write(log_path(root, other), text.replace(f"| {PERIOD} |", f"| {other} |", 1))


def _stale_totals(root: Path) -> None:
    _replace(log_path(root, PERIOD), "SPEC-developer | 2 |", "SPEC-developer | 3 |")


def _price(root: Path) -> None:
    _replace(log_path(root, PERIOD), "Meeting", "Meeting at 100 EUR/h")


def _changed_after_approval(root: Path) -> None:
    _seal(log_path(root, PERIOD))
    _replace(log_path(root, PERIOD), "Meeting", "Workshop")


# AC-51
@pytest.mark.parametrize("damage, check_id", [
    (_bad_entries, "work-log.entries"), (_bad_settings, "work-log.settings"), (_overlap, "work-log.periods"),
    (_stale_totals, "work-log.totals"), (_price, "estimate.no-rates"), (_changed_after_approval, "work-log.frozen")])
def test_ac51_failed_check_leaves_nothing(tmp_path, damage, check_id):
    root = _project(tmp_path)
    damage(root)
    assert check_id in {r.check_id for r in _refused(root) if r.status is CheckStatus.FAILED}


# AC-51
def test_ac51_missing_hours_only_in_a_draft(tmp_path):
    root = _project(tmp_path, row=ROW.replace("| 2 |", "|  |"))
    results = export_report(root, PERIOD)
    assert {r.status for r in results} == {CheckStatus.PASSED, CheckStatus.UNVERIFIED}, results
    assert _names(root) == ["DRAFT-" + DOCX, "DRAFT-" + XLSX]
    _seal(log_path(root, PERIOD))
    _refused(root)


# AC-51
@pytest.mark.parametrize("rates", [None, "sets: [", RATES.replace("client:", "other:"), RATES.replace("EUR", "USD")])
def test_ac51_amounts_need_a_usable_rate_set(tmp_path, rates):
    root = _project(tmp_path, amounts=True)
    if rates is None:
        (root / RATES_REL).unlink()
    else:
        _write(root / RATES_REL, rates)
    _refused(root)


# AC-51
def test_ac51_slug_of_the_work_reports_is_taken(tmp_path):
    _path, results = create_estimate(tmp_path, "Work Log", PLUGIN / "templates" / "estimate", date(2026, 12, 23),
                                     estimated="Portal", currency="EUR")
    assert [r.status for r in results] == [CheckStatus.FAILED]
    assert "taken by the work reports" in results[0].message
    assert not (tmp_path / "knowledge").exists()


# AC-51
def test_ac51_command_line(tmp_path):
    root = _project(tmp_path)
    plugin = tmp_path.resolve() / "plugin"
    shutil.copytree(REPO / "core" / "zavisha_core", plugin / "lib" / "zavisha_core",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(PLUGIN / "templates", plugin / "templates")
    (plugin / "scripts").mkdir()
    script = shutil.copy(PLUGIN / "scripts" / "work_log.py", plugin / "scripts" / "work_log.py")
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "PYTHONPATH")}

    def run(*args: str) -> tuple[int, str]:
        done = subprocess.run([sys.executable, str(script), "export", "--period", PERIOD, "--root", str(root), *args],
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
        assert "Traceback" not in done.stdout + done.stderr
        return done.returncode, done.stdout

    code, output = run("--only", "xlsx", "--include-not-billed")
    assert code == 0, output
    assert _names(root) == ["DRAFT-" + XLSX]
    assert run("--only", "xlsx")[0] != 0
    assert run("--only", "xlsx", "--overwrite")[0] == 0
