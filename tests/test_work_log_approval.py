"""Approval, digest and frozen check of a work log (AC-46)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from zavisha_core import work_log_checks
from zavisha_core.approval import approve
from zavisha_core.artifact import parse_artifact, parse_text
from zavisha_core.estimate_approval import is_digest_type, is_estimate_type
from zavisha_core.estimate_digest import content_digest
from zavisha_core.gates import run_b1
from zavisha_core.judge import write_gate_report
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.work_log_calc import write_totals
from zavisha_core.work_log_checks import check_work_log
from zavisha_core.work_log_edit import add_entries, create_log
from zavisha_core.work_log_spec import load_work_log, log_path

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "estimate"
TEMPLATES = PLUGIN / "templates" / "work-log"
NOW = datetime(2026, 12, 23, 12, 0)
RATES = ".zavisha/estimate/rates.yml"
PERIOD = "2026-11"
LABEL = "artifact: work-log\n"
REPORTS = ("none", "passed")


def _ok(results: list[CheckResult]) -> None:
    assert results and all(r.status is CheckStatus.PASSED for r in results), results


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _text(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _replace(path: Path, old: str, new: str) -> None:
    text = _text(path)
    assert old in text, old
    _write(path, text.replace(old, new, 1))


def _log(root: Path, period: str = PERIOD, hours: str = "1", billed: str = "yes", carry: str = "no") -> Path:
    """An open log with one entry on the third day of the period and totals that are up to date."""
    _write(root / ".zavisha" / "config.yml", "language: en\n")
    _ok(create_log(root, period, TEMPLATES, NOW.date(), currency="EUR", owner="ROLE-001", pool="10",
                   carry_over=carry))
    _ok(add_entries(root, period, [{"date": f"{period}-03", "spec": "SPEC-developer", "hours": hours,
                                    "work": "Meeting", "evidence": "", "billed": billed}]))
    return log_path(root, period)


def _report(root: Path, path: Path, kind: str) -> None:
    if kind == "passed":
        row = CheckResult("b1.version-bump", CheckStatus.PASSED, "new file")
        write_gate_report(root, path, [row], [], path_mode="short")


def _approve(root: Path, path: Path) -> list[CheckResult]:
    return approve(path, "ROLE-002", "", NOW, root / "knowledge" / "log.md")


def _approved(root: Path, path: Path) -> None:
    results = _approve(root, path)
    assert [r.status for r in results if r.check_id == "approval.approve"] == [CheckStatus.PASSED], results


def _files(folder: Path) -> dict[Path, bytes]:
    return {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def _refused(root: Path, path: Path, check_id: str, folder: Path | None = None) -> list[CheckResult]:
    """Approve; every result is a failed `check_id`, and no file (work log, knowledge log, signals) was written."""
    before = _files(folder or root)
    results = _approve(root, path)
    assert {(r.check_id, r.status) for r in results} == {(check_id, CheckStatus.FAILED)}, results
    assert _files(folder or root) == before
    return results


def _bad(root: Path, path: Path) -> list[tuple[str, CheckStatus]]:
    return [(r.check_id, r.status) for r in check_work_log(parse_artifact(path), root, "en")
            if r.status not in (CheckStatus.PASSED, CheckStatus.SKIPPED)]


def _link_folder(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi  # a junction needs no special right

        _winapi.CreateJunction(str(target), str(link))


# --- approvals -----------------------------------------------------------------------------------------

# AC-46
@pytest.mark.parametrize("report", REPORTS)
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_ac46_good_log_is_approved_without_rates(tmp_path, newline, report):
    path = _log(tmp_path)
    path.write_bytes(path.read_bytes().replace(b"\n", newline.encode("utf-8")))
    _report(tmp_path, path, report)
    digest = content_digest(parse_artifact(path))
    _approved(tmp_path, path)
    art = parse_artifact(path)
    assert (art.meta["status"], art.meta["verified_by"], art.meta["version"]) == (
        "approved", "ROLE-002/2026-12-23", "0.2")
    assert art.meta["digest"] == digest == content_digest(art)
    data = path.read_bytes()
    assert data.count(b"\r\n") == (data.count(b"\n") if newline == "\r\n" else 0)
    assert "| approve | knowledge/work-log/2026-11.md | ROLE-002 |" in _text(tmp_path / "knowledge" / "log.md")
    assert not (tmp_path / RATES).exists()
    frozen = [r.status for r in run_b1(tmp_path, [path], None) if r.check_id == "work-log.frozen"]
    assert frozen == [CheckStatus.PASSED]


# AC-46
def test_ac46_entry_that_is_not_billed_needs_no_hours(tmp_path):
    _approved(tmp_path, _log(tmp_path, hours="", billed="no"))


# AC-46
@pytest.mark.parametrize("label, digest, estimate", [
    ("estimate", True, True), ("cost-case", True, True), ("work-log", True, False),
    ("Work-Log", False, False), ("gaps", False, False), ("[work-log]", False, False), ("", False, False),
])
def test_ac46_types_with_a_digest(label, digest, estimate):
    art = parse_text(f"---\nartifact: {label}\n---\n", Path("file.md"))
    assert (is_digest_type(art), is_estimate_type(art)) == (digest, estimate)


# --- refusals ------------------------------------------------------------------------------------------

# AC-46
@pytest.mark.parametrize("report", REPORTS)
@pytest.mark.parametrize("old, new, check_id", [
    ("| SPEC-developer | 1 | yes |", "| SPEC-developer | 2 | yes |", "work-log.totals"),
    ("| Step | 0.25 |", "| Step | 0.3 |", "work-log.entries"),
    ("| Amounts in report | no |", "| Amounts in report | yes |", "work-log.settings"),
    ("| Period | 2026-11 |", "| Period | 2026-12 |", "work-log.format"),
    ("| Line | Specialisation | Hours |", "| Line | Specialisation | Time |", "work-log.format"),
    ("| Meeting |", "| Meeting at 100 EUR/h |", "estimate.no-rates"),
    ("status: draft\n", 'status: draft\ndigest: "abc"\n', "work-log.frozen"),
    (LABEL, "artifact: Work-Log\n", "estimate.approval"),
    (LABEL, "artifact: worklog\n", "estimate.approval"),
    (LABEL, "artifact: work log\n", "estimate.approval"),
    (LABEL, "artifact: gaps\n", "estimate.approval"),
    (LABEL, "artifact: estimate\n", "estimate.approval"),
    (LABEL, "artifact: [work-log]\n", "estimate.approval"),
    (LABEL, "artifact:\n", "estimate.approval"),
    (LABEL, "", "estimate.approval"),
])
def test_ac46_log_that_is_not_ready_is_refused(tmp_path, old, new, check_id, report):
    path = _log(tmp_path)
    _replace(path, old, new)
    _report(tmp_path, path, report)
    _refused(tmp_path, path, check_id)


# AC-46
@pytest.mark.parametrize("report", REPORTS)
def test_ac46_billed_entry_without_hours_is_refused(tmp_path, report):
    path = _log(tmp_path, hours="")
    _report(tmp_path, path, report)
    assert "WL-001" in _refused(tmp_path, path, "work-log.hours")[0].message


# AC-46
def test_ac46_overlapping_period_is_refused(tmp_path):
    path = _log(tmp_path)
    other = log_path(tmp_path, "2026-11-30--2026-12-10")
    _write(other, _text(path).replace("| Period | 2026-11 |", f"| Period | {other.stem} |"))
    _refused(tmp_path, path, "work-log.periods")


# AC-46
@pytest.mark.parametrize("report", REPORTS)
def test_ac46_unreadable_rates_stop_a_draft(tmp_path, report):
    path = _log(tmp_path)
    _write(tmp_path / RATES, "sets: [unclosed\n")
    _report(tmp_path, path, report)
    _refused(tmp_path, path, "estimate.no-rates")


# AC-46
def test_ac46_another_log_that_cannot_be_read_stops_the_approval(tmp_path):
    path = _log(tmp_path)
    other = _write(log_path(tmp_path, "2026-10"), f"---\n{LABEL}---\n")
    assert str(other) in _refused(tmp_path, path, "work-log.format")[0].location


# AC-46
@pytest.mark.parametrize("label", ["Work-Log", "WORKLOG", "work log", '" work-log "'])
def test_ac46_changed_label_in_another_folder_is_refused(tmp_path, label):
    text = _text(_log(tmp_path)).replace(LABEL, f"artifact: {label}\n")
    _refused(tmp_path, _write(tmp_path / "knowledge" / "plan.md", text), "estimate.approval")


# AC-46
def test_ac46_label_is_judged_with_the_case_of_the_name_ignored(tmp_path):
    text = _text(_log(tmp_path / "first")).replace(LABEL, "artifact: gaps\n")
    path = _write(tmp_path / "second" / "Knowledge" / "Work-Log" / "2026-11.MD", text)
    _refused(tmp_path / "second", path, "estimate.approval", folder=tmp_path)


# AC-46
def test_ac46_label_is_judged_through_a_link(tmp_path):
    path = _log(tmp_path)
    _replace(path, LABEL, "artifact: gaps\n")
    _link_folder(tmp_path / "knowledge" / "other", path.parent)
    _refused(tmp_path, tmp_path / "knowledge" / "other" / path.name, "estimate.approval")


# AC-46
def test_ac46_other_file_in_the_folder_is_an_ordinary_artifact(tmp_path):
    path = _log(tmp_path)
    notes = _write(path.parent / "notes.md", _text(path).replace(LABEL, "artifact: gaps\n"))
    _approved(tmp_path, notes)
    assert "digest" not in parse_artifact(notes).meta


# AC-46
@pytest.mark.parametrize("name", ["knowledge/notes/2026-11.md", "part/knowledge/work-log/2026-11.md",
                                  "knowledge/work-log/2026-11.MD"])  # the other logs do not see this one
def test_ac46_log_in_another_folder_is_refused(tmp_path, name):
    source = _log(tmp_path)
    text = _text(source)
    source.unlink()
    _refused(tmp_path, _write(tmp_path / name, text), "estimate.approval")


# AC-46
@pytest.mark.parametrize("name", ["knowledge/work-log/2026-11.md", "loose/2026-11.md"])
def test_ac46_log_outside_the_root_is_refused(tmp_path, name):
    text = _text(_log(tmp_path / "source"))
    path = _write(tmp_path / "elsewhere" / name, text)
    results = _refused(tmp_path / "project", path, "estimate.approval", folder=tmp_path)
    assert "outside the project root" in results[0].message


# AC-46
def test_ac46_exception_in_a_check_refuses_without_its_text(tmp_path, monkeypatch):
    def broken(*_args):
        raise RuntimeError("value 150.10")

    path = _log(tmp_path)
    monkeypatch.setattr(work_log_checks, "_check_totals", broken)
    results = _refused(tmp_path, path, "estimate.approval")
    assert len(results) == 1
    assert "RuntimeError" in results[0].message and "150.10" not in results[0].message


# AC-46
@pytest.mark.parametrize("report", REPORTS)
def test_ac46_file_changed_during_approval_is_refused(tmp_path, monkeypatch, report):
    path = _log(tmp_path)
    _report(tmp_path, path, report)
    changed = path.read_bytes() + b"\nsneaked in\n"
    real = work_log_checks._check_totals

    def sneaky(log, others):
        path.write_bytes(changed)
        return real(log, others)

    monkeypatch.setattr(work_log_checks, "_check_totals", sneaky)
    results = _approve(tmp_path, path)
    assert [(r.check_id, r.status) for r in results] == [("approval.changed", CheckStatus.ERROR)]
    assert path.read_bytes() == changed
    assert not (tmp_path / "knowledge" / "log.md").exists()
    assert not (tmp_path / ".zavisha" / "feedback").exists()


# --- a closed log --------------------------------------------------------------------------------------

def _frozen(root: Path, path: Path) -> list[tuple[CheckStatus, str]]:
    return [(r.status, r.message) for r in run_b1(root, [path], None) if r.check_id == "work-log.frozen"]


# AC-46
def test_ac46_changed_closed_log_fails_in_the_gate(tmp_path):
    path = _log(tmp_path)
    _approved(tmp_path, path)
    _replace(path, "| Meeting |", "| Workshop |")
    assert _frozen(tmp_path, path) == [
        (CheckStatus.FAILED,
         "the file differs from its recorded digest; a correction is an entry in the next period")]


# AC-46
def test_ac46_closed_log_without_a_digest_fails_in_the_gate(tmp_path):
    path = _log(tmp_path)
    _replace(path, "status: draft", "status: approved")
    assert _frozen(tmp_path, path) == [(CheckStatus.FAILED, "the period is closed but has no digest")]


# AC-46
def test_ac46_changed_closed_log_cannot_be_edited_by_the_script(tmp_path):
    root = tmp_path / "p"
    path = _log(root)
    _approved(root, path)
    _replace(path, "| Meeting |", "| Workshop |")
    before = path.read_bytes()

    plugin = tmp_path / "plugin"
    shutil.copytree(REPO / "core" / "zavisha_core", plugin / "lib" / "zavisha_core",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (plugin / "scripts").mkdir()
    script = shutil.copy(PLUGIN / "scripts" / "work_log.py", plugin / "scripts" / "work_log.py")
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "PYTHONPATH")}
    env["GIT_CEILING_DIRECTORIES"] = str(tmp_path)

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True,
                              encoding="utf-8", env=env, timeout=60).stdout.strip()

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "first")
    for args in (("add", "--entry", "2026-11-04|SPEC-developer|1|Meeting|"), ("settings", "--pool", "20"),
                 ("cover", "--last-commit", git("rev-parse", "HEAD")), ("totals",)):
        done = subprocess.run([sys.executable, str(script), *args, "--period", PERIOD, "--root", str(root)],
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
        assert done.returncode == 1, done.stdout + done.stderr
        assert "is closed" in done.stdout
        assert path.read_bytes() == before


# AC-46
def test_ac46_approval_of_the_previous_log_makes_carried_totals_stale(tmp_path):
    first = _log(tmp_path, "2026-10", hours="6")
    second = _log(tmp_path, carry="yes")
    assert _bad(tmp_path, second) == []
    _approved(tmp_path, first)
    assert _bad(tmp_path, second) == [("work-log.totals", CheckStatus.FAILED)]
    _refused(tmp_path, second, "work-log.totals")
    _ok(write_totals(second))
    _approved(tmp_path, second)
    assert {t.name: t.hours for t in load_work_log(second).totals}["carried over"] == "4"
    assert _bad(tmp_path, second) == []


# AC-46
def test_ac46_without_carry_over_the_next_log_stays_up_to_date(tmp_path):
    first = _log(tmp_path, "2026-10", hours="6")
    second = _log(tmp_path)
    _approved(tmp_path, first)
    assert _bad(tmp_path, second) == []
    _approved(tmp_path, second)
