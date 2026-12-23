from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from zavisha_core.approval import approve
from zavisha_core.artifact import parse_artifact
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 4, 10, 30)

DRAFT = """---
# keep this comment
layer: product
version: "0.3"
date: 2026-01-01
owner: Ann
review_by: 2026-07-01
status: draft
ai_generated: true
sources:
  - docs/interview.md
---

# Product

<!-- section: purpose -->
Body text.
"""


def make(tmp_path: Path, text: str = DRAFT, newline: str = "\n") -> tuple[Path, Path]:
    art = tmp_path / "knowledge" / "product.md"
    art.parent.mkdir(parents=True, exist_ok=True)
    with art.open("w", encoding="utf-8", newline="") as fh:
        fh.write(text.replace("\n", newline))
    return art, tmp_path / "knowledge" / "log.md"


def test_approve_sets_status_verified_and_logs(tmp_path):
    art, log = make(tmp_path)
    results = approve(art, "Ann", "looks right", NOW, log)
    assert any(r.check_id == "approval.approve" and r.status is CheckStatus.PASSED for r in results)
    parsed = parse_artifact(art)
    assert parsed.meta["status"] == "approved"
    assert parsed.meta["verified_by"] == "Ann/2026-12-04"
    text = art.read_text(encoding="utf-8")
    assert "# keep this comment" in text
    assert "Body text." in text
    log_text = log.read_text(encoding="utf-8")
    assert log_text.startswith("# Knowledge log")
    assert "| Date | Action | File | By | Commit | Note |" in log_text
    assert "| 2026-12-04 | approve | knowledge/product.md | Ann | - | looks right |" in log_text


def test_approve_appends_to_existing_log(tmp_path):
    art, log = make(tmp_path)
    log.write_text("# Knowledge log\n\n| Date | Action | File | By | Note |\n|---|---|---|---|---|\n| old | x | y | z | w |\n", encoding="utf-8")
    approve(art, "Ann", "", NOW, log)
    rows = log.read_text(encoding="utf-8").splitlines()
    assert rows[-2] == "| old | x | y | z | w |"
    assert rows[-1].startswith("| 2026-12-04 | approve |")


def test_approve_refuses_when_sources_empty(tmp_path):
    art, log = make(tmp_path, DRAFT.replace("sources:\n  - docs/interview.md\n", "sources: []\n"))
    before = art.read_bytes()
    results = approve(art, "Ann", "", NOW, log)
    assert any(r.status is CheckStatus.FAILED for r in results)
    assert art.read_bytes() == before
    assert not log.exists()


def test_approve_refuses_unparseable_file(tmp_path):
    art, log = make(tmp_path, "no frontmatter here\n")
    results = approve(art, "Ann", "", NOW, log)
    assert any(r.status is CheckStatus.ERROR for r in results)
    assert art.read_text(encoding="utf-8") == "no frontmatter here\n"


@pytest.mark.parametrize("old,new", [("0.3", "0.4"), ("1.9", "1.10"), ("0.1", "0.2")])
def test_version_bumped_minor(tmp_path, old, new):
    art, log = make(tmp_path, DRAFT.replace('"0.3"', f'"{old}"'))
    approve(art, "Ann", "", NOW, log)
    assert f'version: "{new}"' in art.read_text(encoding="utf-8")
    assert parse_artifact(art).meta["version"] == new


def test_version_accepts_float_input(tmp_path):
    art, log = make(tmp_path, DRAFT.replace('"0.3"', "0.3"))
    approve(art, "Ann", "", NOW, log)
    assert 'version: "0.4"' in art.read_text(encoding="utf-8")


def test_existing_verified_by_replaced_not_duplicated(tmp_path):
    art, log = make(tmp_path, DRAFT.replace("status: draft\n", "status: draft\nverified_by: old/2020-01-01\n"))
    approve(art, "Bob", "", NOW, log)
    text = art.read_text(encoding="utf-8")
    assert text.count("verified_by:") == 1
    assert parse_artifact(art).meta["verified_by"] == "Bob/2026-12-04"


def test_crlf_preserved(tmp_path):
    art, log = make(tmp_path, newline="\r\n")
    approve(art, "Ann", "", NOW, log)
    data = art.read_bytes()
    assert b"\r\n" in data
    assert data.count(b"\n") == data.count(b"\r\n")
    assert parse_artifact(art).meta["status"] == "approved"


def test_pipe_in_note_is_escaped(tmp_path):
    art, log = make(tmp_path)
    approve(art, "Ann", "a|b", NOW, log)
    assert "a\\|b" in log.read_text(encoding="utf-8")


def test_cli_default_short_path_flow_exits_zero(tmp_path):
    from zavisha_core.judge import write_gate_report as write_report
    art, _ = make(tmp_path)
    env = {"PYTHONPATH": str(REPO / "core"), "PATH": "", "SYSTEMROOT": "C:\\Windows"}
    from zavisha_core.results import CheckResult as Row
    write_report(tmp_path, art, [Row("b1.version-bump", CheckStatus.PASSED, "new file")], [], path_mode="short")
    script = REPO / "plugins" / "zavisha" / "scripts" / "approve.py"
    proc = subprocess.run([sys.executable, str(script), "knowledge/product.md", "--by", "Ann"],
                          cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "approval.gate | passed" in proc.stdout and "gate unverified" not in proc.stdout


def test_cli_approves_and_exit_code(tmp_path):
    art, _ = make(tmp_path)
    script = REPO / "plugins" / "zavisha" / "scripts" / "approve.py"
    env = {"PYTHONPATH": str(REPO / "core"), "PATH": "", "SYSTEMROOT": "C:\\Windows"}
    proc = subprocess.run(
        [sys.executable, str(script), "knowledge/product.md", "--by", "Ann", "--note", "ok"],
        cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 2, proc.stderr  # approved, but no current gate report (unverified)
    assert "approval.approve | passed" in proc.stdout
    assert "approval.gate-missing | unverified" in proc.stdout
    assert proc.stdout.rstrip().splitlines()[-1] == "approved; gate unverified: approval.gate-missing"
    assert parse_artifact(art).meta["status"] == "approved"
    assert "| approve | knowledge/product.md | Ann | - | ok |" in (tmp_path / "knowledge" / "log.md").read_text(encoding="utf-8")


def test_already_approved_refused_nothing_written(tmp_path):
    art, log = make(tmp_path, DRAFT.replace("status: draft", "status: approved\nverified_by: X/2026-01-01"))
    before = art.read_bytes()
    results = approve(art, "Ann", "", NOW, log)
    assert [r.check_id for r in results] == ["approval.status"]
    assert results[0].status is CheckStatus.FAILED
    assert art.read_bytes() == before and not log.exists()


def test_multiline_value_edit_rejected_untouched(tmp_path):
    art, log = make(tmp_path, DRAFT.replace('version: "0.3"', "version: >-\n  0.3"))
    before = art.read_bytes()
    results = approve(art, "Ann", "", NOW, log)
    assert any(r.check_id == "approval.edit" and r.status is CheckStatus.ERROR for r in results)
    assert art.read_bytes() == before and not log.exists()


def test_artifact_write_failure_reports_log_row(tmp_path, monkeypatch):
    art, log = make(tmp_path)
    real = Path.write_bytes

    def boom(self, data):
        if self == art:
            raise OSError("disk full")
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", boom)
    results = approve(art, "Ann", "", NOW, log)
    assert results[0].check_id == "approval.write" and results[0].status is CheckStatus.ERROR
    assert "log row" in results[0].message


def test_log_row_has_short_git_sha(tmp_path):
    import shutil
    if shutil.which("git") is None:
        pytest.skip("git not available")
    art, log = make(tmp_path)
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "commit", "--allow-empty", "-q", "-m", "x"], check=True)
    sha = subprocess.run([*git, "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    approve(art, "Ann", "n", NOW, log)
    assert f"| Ann | {sha} | n |" in log.read_text(encoding="utf-8")


def test_old_five_column_log_gets_five_column_row(tmp_path):
    art, log = make(tmp_path)
    old = "# Knowledge log\n\n| Date | Action | File | By | Note |\n|---|---|---|---|---|\n| old | x | y | z | w |\n"
    log.write_text(old, encoding="utf-8")
    approve(art, "Ann", "n", NOW, log)
    text = log.read_text(encoding="utf-8")
    assert text.startswith(old)
    assert text.splitlines()[-1] == "| 2026-12-04 | approve | knowledge/product.md | Ann | n |"


def test_cli_from_subfolder_logs_at_project_root(tmp_path):
    art, _ = make(tmp_path)
    (tmp_path / "src").mkdir()
    script = REPO / "plugins" / "zavisha" / "scripts" / "approve.py"
    env = {"PYTHONPATH": str(REPO / "core"), "PATH": "", "SYSTEMROOT": "C:\\Windows"}
    proc = subprocess.run(
        [sys.executable, str(script), "../knowledge/product.md", "--by", "Ann"],
        cwd=tmp_path / "src", env=env, capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 2, proc.stderr + proc.stdout
    assert "approval.gate-missing | unverified" in proc.stdout
    assert proc.stdout.rstrip().splitlines()[-1] == "approved; gate unverified: approval.gate-missing"
    row = next(l for l in proc.stdout.splitlines() if "approval.approve" in l)
    assert "\\" not in row
    log = (tmp_path / "knowledge" / "log.md").read_text(encoding="utf-8")
    assert "| approve | knowledge/product.md | Ann |" in log
    assert not (tmp_path / "src" / "knowledge").exists()


# --- human gate B4 and feedback signals -------------------------------------------------------

import json  # noqa: E402
import os  # noqa: E402
import shutil  # noqa: E402

from zavisha_core import signals as signals_module  # noqa: E402
from zavisha_core.judge import Finding  # noqa: E402
from zavisha_core.results import CheckResult  # noqa: E402
from zavisha_core.judge import write_gate_report  # noqa: E402

OLD = NOW.timestamp() - 3600


def kinds(root: Path) -> list[str]:
    path = root / ".zavisha" / "feedback" / "signals.jsonl"
    if not path.exists():
        return []
    return [json.loads(x)["kind"] for x in path.read_text(encoding="utf-8").splitlines()]


def by_id(results, check_id):
    return next((r for r in results if r.check_id == check_id), None)


B1_ROW = CheckResult("b1.version-bump", CheckStatus.PASSED, "new file")


def gate_report(root: Path, art: Path, findings=(), b2="passed", path_mode="full", extra=(), b1=(B1_ROW,)):
    results = list(b1) + ([] if b2 == "not_run" else [CheckResult("b2.review", CheckStatus(b2), "judge verdict")]) \
        + list(extra)
    return write_gate_report(root, art, results, list(findings), path_mode=path_mode)


@pytest.mark.parametrize("status", [CheckStatus.ERROR, CheckStatus.UNVERIFIED])
@pytest.mark.parametrize("path_mode,b2", [("short", "not_run"), ("full", "passed")])
def test_approve_b1_row_without_verdict_is_gate_missing(tmp_path, status, path_mode, b2):
    art, log = make(tmp_path)
    gate_report(tmp_path, art, b2=b2, path_mode=path_mode,
                b1=(B1_ROW, CheckResult("b1.engine", status, "engine not available")))
    results = approve(art, "Ann", "", NOW, log)
    missing = by_id(results, "approval.gate-missing")
    assert missing is not None and missing.status is CheckStatus.UNVERIFIED
    assert "b1.engine" in missing.message
    assert by_id(results, "approval.gate") is None
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED


@pytest.mark.parametrize("status, state", [(CheckStatus.UNVERIFIED, "approval.gate"),
                                           (CheckStatus.FAILED, "approval.gate-findings")])
def test_section_current_warning_is_advice_not_missing_verdict(tmp_path, status, state):
    """`diagram.section-current` unverified (`diagrams.sections: suggested`) leaves the gate passed; failed
    (`required`) counts as any failed row; any other unverified B1 row still means no verdict."""
    art, log = make(tmp_path)
    gate_report(tmp_path, art, b2="not_run", path_mode="short",
                b1=(B1_ROW, CheckResult("diagram.section-current", status, "the diagram section differs")))
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, state) is not None, results
    assert by_id(results, "approval.gate-missing") is None
    art, log = make(tmp_path / "other")
    gate_report(tmp_path / "other", art, b2="not_run", path_mode="short",
                b1=(B1_ROW, CheckResult("diagram.section-current", CheckStatus.UNVERIFIED, "differs"),
                    CheckResult("b1.engine", CheckStatus.UNVERIFIED, "engine not available")))
    missing = by_id(approve(art, "Ann", "", NOW, log), "approval.gate-missing")
    assert missing is not None and "b1.engine" in missing.message and "diagram.section-current" not in missing.message


def test_approve_report_without_b1_rows_is_gate_missing(tmp_path):
    art, log = make(tmp_path)
    gate_report(tmp_path, art, b2="passed", path_mode="full", b1=())
    results = approve(art, "Ann", "", NOW, log)
    missing = by_id(results, "approval.gate-missing")
    assert missing is not None and "no B1 checks" in missing.message
    assert by_id(results, "approval.gate") is None


def test_approve_lone_b2_report_without_path_is_gate_missing(tmp_path):
    art, log = make(tmp_path)
    write_gate_report(tmp_path, art, [CheckResult("b2.judge", CheckStatus.PASSED, "no findings")], [])
    results = approve(art, "Ann", "", NOW, log)
    missing = by_id(results, "approval.gate-missing")
    assert missing is not None and "gate path" in missing.message
    assert by_id(results, "approval.gate") is None


def test_approve_report_without_path_field_but_clean_is_gate_missing(tmp_path):
    art, log = make(tmp_path)
    out = gate_report(tmp_path, art)
    report = json.loads(out.read_text(encoding="utf-8"))
    del report["path"]
    out.write_text(json.dumps(report), encoding="utf-8")
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, "approval.gate-missing") is not None
    assert by_id(results, "approval.gate") is None


def test_approve_after_unknown_engine_gate_run_is_gate_missing(tmp_path, monkeypatch):
    import zavisha_core.gates as gates
    from zavisha_core.gates import run_gate

    def unknown(name):
        raise ValueError(f"unknown spec engine: {name!r}")

    monkeypatch.setattr(gates, "get_engine", unknown)
    art, log = make(tmp_path)
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text("spec_engine: speckit\n", encoding="utf-8")
    gate_results = run_gate(tmp_path, art, "short")
    assert [r.check_id for r in gate_results] == ["b1.engine"]
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, "approval.gate") is None
    assert by_id(results, "approval.gate-missing").status is CheckStatus.UNVERIFIED


def test_approve_blocked_by_open_critical(tmp_path):
    art, log = make(tmp_path)
    gate_report(tmp_path, art, [Finding("critical", "contradicts the glossary", "q", "L1")], b2="failed")
    before = art.read_bytes()
    results = approve(art, "Ann", "", NOW, log)
    blocked = by_id(results, "approval.gate-critical")
    assert blocked is not None and blocked.status is CheckStatus.FAILED
    assert by_id(results, "approval.approve") is None
    assert art.read_bytes() == before and not log.exists()
    assert kinds(tmp_path) == ["approval-blocked-critical"]


def test_approve_stale_report_does_not_block(tmp_path):
    art, log = make(tmp_path)
    gate_report(tmp_path, art, [Finding("critical", "m", "q", "L1")], b2="failed")
    art.write_bytes(art.read_bytes() + b"\nOne more line.\n")  # different sha256 than the report
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED
    missing = by_id(results, "approval.gate-missing")
    assert missing.status is CheckStatus.UNVERIFIED and "no current gate report" in missing.message
    assert "approval-no-gate" in kinds(tmp_path)


def test_approve_without_report_is_unverified_and_signals(tmp_path):
    art, log = make(tmp_path)
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED
    missing = by_id(results, "approval.gate-missing")
    assert missing.status is CheckStatus.UNVERIFIED and "no current gate report" in missing.message
    assert kinds(tmp_path) == ["approval-no-gate", "approval"]
    assert by_id(results, "approval.gate") is None


@pytest.mark.parametrize("b2", ["unverified", "not_run", "skipped"])
def test_approve_report_without_b2_verdict_is_unverified(tmp_path, b2):
    art, log = make(tmp_path)
    gate_report(tmp_path, art, b2=b2)
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED
    missing = by_id(results, "approval.gate-missing")
    assert missing.status is CheckStatus.UNVERIFIED and b2 in missing.message
    assert "no current gate verdict: judge gave no verdict" in missing.message
    assert "approval-no-gate" in kinds(tmp_path)


def test_approve_report_without_path_field_and_no_verdict_is_unverified(tmp_path):
    art, log = make(tmp_path)
    out = gate_report(tmp_path, art, b2="not_run")
    report = json.loads(out.read_text(encoding="utf-8"))
    del report["path"]
    out.write_text(json.dumps(report), encoding="utf-8")
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, "approval.gate-missing").status is CheckStatus.UNVERIFIED


def test_approve_short_path_report_is_passed(tmp_path):
    art, log = make(tmp_path)
    gate_report(tmp_path, art, b2="not_run", path_mode="short")
    results = approve(art, "Ann", "", NOW, log)
    gate = by_id(results, "approval.gate")
    assert gate.status is CheckStatus.PASSED and "short path: B1 only" in gate.message
    assert by_id(results, "approval.gate-missing") is None
    assert kinds(tmp_path) == ["approval"]


def test_approve_majors_proceed_with_gate_findings(tmp_path):
    art, log = make(tmp_path)
    gate_report(tmp_path, art, [Finding("major", "m", "q", "L1")], b2="failed",
                extra=[CheckResult("b2.major", CheckStatus.FAILED, "m")])
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED
    found = by_id(results, "approval.gate-findings")
    assert found.status is CheckStatus.UNVERIFIED
    assert "approved with open gate findings: 2 failed checks, 1 major" in found.message


def test_approve_failed_b1_row_proceeds_with_gate_findings(tmp_path):
    art, log = make(tmp_path)
    gate_report(tmp_path, art, b2="not_run", path_mode="short",
                extra=[CheckResult("knowledge.sources", CheckStatus.FAILED, "x")])
    results = approve(art, "Ann", "", NOW, log)
    found = by_id(results, "approval.gate-findings")
    assert found.status is CheckStatus.UNVERIFIED and "1 failed checks, 0 major" in found.message
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED


def test_crlf_file_sha_matches_report(tmp_path):
    art, log = make(tmp_path, newline="\r\n")
    gate_report(tmp_path, art)
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, "approval.gate").status is CheckStatus.PASSED


def test_final_note_names_unverified_gate(tmp_path):
    from zavisha_core.approval import unverified_gate_note
    art, log = make(tmp_path)
    results = approve(art, "Ann", "", NOW, log)
    assert unverified_gate_note(results) == "approved; gate unverified: approval.gate-missing"
    art2, log2 = make(tmp_path / "b")
    gate_report(tmp_path / "b", art2)
    assert unverified_gate_note(approve(art2, "Ann", "", NOW, log2)) is None


def test_file_changed_during_approval_writes_nothing(tmp_path, monkeypatch):
    art, log = make(tmp_path)
    import zavisha_core.approval as mod
    real = mod._changed_lines

    def sneaky(root, rel):
        art.write_bytes(art.read_bytes() + b"\nsneaked in\n")
        return real(root, rel)

    monkeypatch.setattr(mod, "_changed_lines", sneaky)
    results = approve(art, "Ann", "", NOW, log)
    changed = by_id(results, "approval.changed")
    assert changed.status is CheckStatus.ERROR and "file changed during approval" in changed.message
    assert by_id(results, "approval.approve") is None
    assert b"status: draft" in art.read_bytes() and not log.exists()
    assert "approval" not in kinds(tmp_path)


def test_outside_root_signals_hold_no_absolute_path(tmp_path):
    root = tmp_path / "proj"
    log = root / "knowledge" / "log.md"
    art, _ = make(tmp_path / "elsewhere")
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, "approval.gate-missing") is not None
    text = (root / ".zavisha" / "feedback" / "signals.jsonl").read_text(encoding="utf-8")
    rows = [json.loads(x) for x in text.splitlines()]
    assert all(r["path"] == "product.md" and r["outside_root"] is True for r in rows)
    assert tmp_path.name not in text


def test_signal_strings_are_truncated(tmp_path):
    signals_module.record(tmp_path, "approval-no-gate", {"path": "p" * 500, "reason": "r" * 500, "n": 3}, NOW)
    row = json.loads((tmp_path / ".zavisha" / "feedback" / "signals.jsonl").read_text(encoding="utf-8"))
    assert len(row["path"]) == 200 and len(row["reason"]) == 200 and row["n"] == 3


def test_approve_corrupt_report_is_unverified(tmp_path):
    art, log = make(tmp_path)
    out = gate_report(tmp_path, art)
    out.write_text("{not json", encoding="utf-8")
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED
    assert "no current gate report" in by_id(results, "approval.gate-missing").message
    assert "approval-no-gate" in kinds(tmp_path)


def test_approve_with_clean_current_report_passes(tmp_path):
    art, log = make(tmp_path)
    gate_report(tmp_path, art)
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, "approval.gate").status is CheckStatus.PASSED
    assert by_id(results, "approval.gate-missing") is None
    assert kinds(tmp_path) == ["approval"]


def test_fast_approval_signal(tmp_path):
    art, log = make(tmp_path, DRAFT + "line\n" * 200)
    os.utime(art, (NOW.timestamp() - 30, NOW.timestamp() - 30))
    results = approve(art, "Ann", "", NOW, log)
    fast = by_id(results, "approval.fast")
    assert fast.status is CheckStatus.UNVERIFIED
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED
    assert "approval-fast" in kinds(tmp_path)


@pytest.mark.parametrize("long_file,age", [(False, 30), (True, 3600)])
def test_not_fast_when_short_or_old(tmp_path, long_file, age):
    art, log = make(tmp_path, DRAFT + "line\n" * 200 if long_file else DRAFT)
    os.utime(art, (NOW.timestamp() - age, NOW.timestamp() - age))
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, "approval.fast") is None
    assert "approval-fast" not in kinds(tmp_path)


def test_signal_failure_never_blocks_approval(tmp_path, monkeypatch):
    art, log = make(tmp_path)

    def boom(*args, **kwargs):
        raise OSError("read-only disk")

    monkeypatch.setattr(signals_module, "record", boom)
    results = approve(art, "Ann", "", NOW, log)
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED
    warning = by_id(results, "approval.signals")
    assert warning.status is CheckStatus.UNVERIFIED and "read-only disk" in warning.message
    assert parse_artifact(art).meta["status"] == "approved"


def approval_signal(root: Path) -> dict:
    rows = [json.loads(x) for x in (root / ".zavisha" / "feedback" / "signals.jsonl").read_text(encoding="utf-8").splitlines()]
    return next(r for r in rows if r["kind"] == "approval")


def test_approval_signal_has_null_changed_lines_without_git(tmp_path):
    art, log = make(tmp_path)
    approve(art, "Ann", "", NOW, log)
    row = approval_signal(tmp_path)
    assert row["changed_lines"] is None and row["path"] == "knowledge/product.md"
    assert "Body text." not in json.dumps(row)


def test_approval_signal_counts_lines_changed_since_head(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("git not available")
    art, log = make(tmp_path)
    git = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "draft"], check=True)
    art.write_text(DRAFT.replace("Body text.", "Body text changed.\nAnd one more."), encoding="utf-8")
    approve(art, "Ann", "", NOW, log)
    assert approval_signal(tmp_path)["changed_lines"] == 3  # 1 removed + 2 added (frontmatter edit comes after)


# --- spec-change approval flow (R38) ------------------------------------------------------------

from zavisha_core.approval import find_project_root  # noqa: E402
from zavisha_core.changes import new_change  # noqa: E402

PROPOSAL_FRONTMATTER = REPO / "plugins" / "zavisha" / "templates" / "change" / "proposal-frontmatter.md"
APPROVE_SCRIPT = REPO / "plugins" / "zavisha" / "scripts" / "approve.py"
CLI_ENV = {"PYTHONPATH": str(REPO / "core"), "PATH": "", "SYSTEMROOT": "C:\\Windows"}


def _fill_owner_and_sources(path):
    text = path.read_text(encoding="utf-8")
    assert "owner: TBD" in text and "sources: []" in text
    text = text.replace("owner: TBD", "owner: Ann").replace("sources: []", 'sources:\n  - "synthetic request"')
    path.write_text(text, encoding="utf-8")


def test_unfilled_change_md_template_is_refused(tmp_path):
    change_dir = new_change(tmp_path, "Due-soon reminder", "team", NOW)
    results = approve(change_dir / "change.md", "Ann", "", NOW, tmp_path / "knowledge" / "log.md")
    assert by_id(results, "meta.owner").status is CheckStatus.FAILED, results
    assert by_id(results, "meta.sources").status is CheckStatus.FAILED, results
    assert parse_artifact(change_dir / "change.md").meta["status"] == "draft"


def test_fresh_change_md_from_template_passes_approval_prechecks(tmp_path):
    change_dir = new_change(tmp_path, "Due-soon reminder", "team", NOW)
    _fill_owner_and_sources(change_dir / "change.md")
    results = approve(change_dir / "change.md", "Ann", "", NOW, tmp_path / "knowledge" / "log.md")
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED, results
    assert parse_artifact(change_dir / "change.md").meta["status"] == "approved"


def test_specified_openspec_proposal_passes_approval_prechecks(tmp_path):
    block = PROPOSAL_FRONTMATTER.read_text(encoding="utf-8")
    filled = block.replace("{{date}}", "2026-12-04").replace("{{review_by}}", "2027-06-04")
    filled = filled.replace("owner: TBD", "owner: Ann").replace("sources: []", 'sources:\n  - "synthetic"')
    assert "{{" not in filled and filled.startswith("---\n") and "status: draft" in filled
    proposal = tmp_path / "openspec" / "changes" / "due-soon-reminder" / "proposal.md"
    proposal.parent.mkdir(parents=True)
    proposal.write_text(filled + "\n## Why\n\nSynthetic reason.\n\n## What Changes\n\n- One thing.\n",
                        encoding="utf-8")
    results = approve(proposal, "Ann", "", NOW, tmp_path / "knowledge" / "log.md")
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED, results


def test_start_and_prototype_skills_point_at_proposal_frontmatter_template():
    for skill in ("start", "prototype"):
        text = (REPO / "plugins" / "zavisha" / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
        assert "templates/change/proposal-frontmatter.md" in text, skill


def test_find_project_root_prefers_nearest_config(tmp_path):
    outer = tmp_path / "outer"
    inner = outer / "inner"
    for root in (outer, inner):
        (root / ".zavisha").mkdir(parents=True)
        (root / ".zavisha" / "config.yml").write_text("language: en\n", encoding="utf-8")
    art = inner / ".zavisha" / "changes" / "20261204-x" / "change.md"
    art.parent.mkdir(parents=True)
    art.write_text("x", encoding="utf-8")
    assert find_project_root(art) == inner.resolve()


def test_find_project_root_falls_back_to_knowledge_ancestor(tmp_path):
    art, _ = make(tmp_path)
    assert find_project_root(art) == tmp_path.resolve()


def test_find_project_root_none_without_config_or_knowledge(tmp_path):
    art = tmp_path / "loose" / "note.md"
    art.parent.mkdir()
    art.write_text(DRAFT, encoding="utf-8")
    assert find_project_root(art) is None


def test_cli_without_project_root_errors_and_writes_nothing(tmp_path):
    art = tmp_path / "loose" / "note.md"
    art.parent.mkdir()
    art.write_text(DRAFT, encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    proc = subprocess.run([sys.executable, str(APPROVE_SCRIPT), str(art), "--by", "Ann"],
                          cwd=home, env=CLI_ENV, capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 2, proc.stdout + proc.stderr  # error
    assert "approval.root | error" in proc.stdout and "approval.approve" not in proc.stdout
    assert not (home / "knowledge").exists() and not (tmp_path / "loose" / "knowledge").exists()
    assert b"status: draft" in art.read_bytes()


def test_cli_change_md_logs_at_config_root(tmp_path):
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text("language: en\n", encoding="utf-8")
    change_dir = new_change(tmp_path, "Due-soon reminder", "team", NOW)
    _fill_owner_and_sources(change_dir / "change.md")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    proc = subprocess.run([sys.executable, str(APPROVE_SCRIPT), str(change_dir / "change.md"), "--by", "Ann"],
                          cwd=elsewhere, env=CLI_ENV, capture_output=True, text=True, encoding="utf-8")
    assert "approval.approve | passed" in proc.stdout, proc.stdout + proc.stderr
    assert (tmp_path / "knowledge" / "log.md").is_file()
    assert not (elsewhere / "knowledge").exists()


def test_sketch_cannot_be_approved(tmp_path):
    sketch = DRAFT.replace("layer: product", "layer: domain\nartifact: diagram-sketch\nkind: sketch")
    art, log = make(tmp_path, sketch)
    before = art.read_bytes()
    results = approve(art, "Ann", "", NOW, log)
    assert [(r.check_id, r.status) for r in results] == [("approval.sketch", CheckStatus.FAILED)]
    assert "a sketch cannot be approved" in results[0].message
    assert art.read_bytes() == before and not log.exists()


def test_legal_case_cannot_be_approved(tmp_path):
    case = DRAFT.replace("layer: product", "layer: product\nartifact: legal-case")
    art, log = make(tmp_path, case)
    before = art.read_bytes()
    results = approve(art, "Ann", "", NOW, log)
    assert [(r.check_id, r.status) for r in results] == [("approval.legal-case", CheckStatus.FAILED)]
    assert results[0].message == "the legal case is a working file; approve the brief instead"
    assert art.read_bytes() == before and not log.exists()


def test_approve_refuses_sketch_source(tmp_path):
    diagram = DRAFT.replace("layer: product", "layer: domain\nartifact: diagram\ndiagram_type: data-flow") + (
        "\n<!-- section: nodes -->\n## Nodes\n\n| Id | Kind | Name | Group | Audience | Source |\n|---|---|---|---|---|---|\n"
        "| a | actor | A |  |  | SKETCH:diagrams/s.md |\n| b | process | B |  |  | ASSUMPTION |\n"
        "| c | store | C |  |  | SKETCH:diagrams/s.md |\n")
    art, log = make(tmp_path, diagram)
    before = art.read_bytes()
    results = approve(art, "Ann", "", NOW, log)
    assert [(r.check_id, r.status) for r in results] == [("approval.sketch-source", CheckStatus.FAILED)]
    msg = results[0].message
    assert "a, c" in msg and "ASSUMPTION" in msg and "EDIT-NNN" in msg
    assert art.read_bytes() == before and not log.exists()


# --- consequence flags at approval ----------------------------------------------------------------------------

def _flag(root, changes=(), found_by="start: change.md"):
    from zavisha_core import flags
    fid, _ = flags.add(root, "law", "Form collects PESEL", "S-001#page-1", found_by, list(changes), NOW.date())
    return fid


def _flag_change(root, gate="warn", looked=True):
    from zavisha_core import flags
    (root / ".zavisha").mkdir(parents=True, exist_ok=True)
    (root / ".zavisha" / "config.yml").write_text(f"flags: {{gate: {gate}}}\n", encoding="utf-8")
    change = new_change(root, "PESEL form", "full", NOW)
    _fill_owner_and_sources(change / "change.md")
    if looked:
        flags.looked(root, change.name, "specify", ["change.md"], {a: "nothing seen" for a in flags.AREAS}, NOW.date())
    return change


def _approve(root, art):
    return approve(art, "Ann", "", NOW, root / "knowledge" / "log.md")


def _short_report(root, art, extra=()):
    gate_report(root, art, b2="not_run", path_mode="short", extra=list(extra))


def test_open_flag_warns_and_approves(tmp_path):  # AC-10
    change = _flag_change(tmp_path)
    fid = _flag(tmp_path, [change.name])
    art = change / "change.md"
    _short_report(tmp_path, art, [CheckResult("flags.open", CheckStatus.UNVERIFIED, "unresolved flags")])
    results = _approve(tmp_path, art)
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED
    row = by_id(results, "approval.flags")
    assert row.status is CheckStatus.UNVERIFIED and fid in row.message
    assert by_id(results, "approval.gate-missing") is None
    assert "approval-no-gate" not in kinds(tmp_path)


def test_flag_added_after_gate_is_seen(tmp_path):  # AC-6
    change = _flag_change(tmp_path)
    art = change / "change.md"
    _short_report(tmp_path, art)
    fid = _flag(tmp_path, [change.name])
    results = _approve(tmp_path, art)
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED
    assert fid in by_id(results, "approval.flags").message


def test_block_refuses_open_flag(tmp_path):  # AC-6
    change = _flag_change(tmp_path, "block")
    fid = _flag(tmp_path, [change.name])
    art = change / "change.md"
    before = art.read_bytes()
    results = _approve(tmp_path, art)
    assert [r.check_id for r in results] == ["approval.flags"]
    assert results[0].status is CheckStatus.FAILED and "flags.gate: block" in results[0].message
    assert fid in results[0].message
    assert art.read_bytes() == before and not (tmp_path / "knowledge" / "log.md").exists()
    assert kinds(tmp_path) == []


def test_block_refuses_missing_coverage(tmp_path):  # AC-6
    change = _flag_change(tmp_path, "block", looked=False)
    art = change / "change.md"
    before = art.read_bytes()
    results = _approve(tmp_path, art)
    assert results[0].check_id == "approval.flags" and results[0].status is CheckStatus.FAILED
    assert "flags.coverage" in results[0].message
    assert art.read_bytes() == before


def test_block_ignores_way_and_unassigned(tmp_path):
    from zavisha_core import flags
    change = _flag_change(tmp_path, "block")
    fid = _flag(tmp_path, [change.name])
    assert flags.decide(tmp_path, fid, "accepted", "Ann", "risk accepted", "", NOW.date()).status is CheckStatus.PASSED
    flags.add(tmp_path, "money", "Fee is charged", "S-002#page-2", "start: change.md", [], NOW.date())
    art = change / "change.md"
    art.write_text(art.read_text(encoding="utf-8").replace("way: full", "way: team"), encoding="utf-8")
    results = _approve(tmp_path, art)
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED, results
    assert by_id(results, "approval.flags").status is CheckStatus.UNVERIFIED


def test_block_does_not_stop_knowledge_artifact(tmp_path):
    art, _ = make(tmp_path)
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text("flags: {gate: block}\n", encoding="utf-8")
    _flag(tmp_path, found_by="x: knowledge/product.md")
    results = _approve(tmp_path, art)
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED
    assert by_id(results, "approval.flags").status is CheckStatus.UNVERIFIED


def test_broken_register(tmp_path):  # RF-5
    for gate, refused in (("warn", False), ("block", True)):
        root = tmp_path / gate
        change = _flag_change(root, gate)
        (root / "knowledge" / "analysis" / "flags.md").write_text("not a register\n", encoding="utf-8")
        art = change / "change.md"
        before = art.read_bytes()
        results = _approve(root, art)
        row = by_id(results, "approval.flags")
        if refused:
            assert row.status is CheckStatus.FAILED and by_id(results, "approval.approve") is None
            assert art.read_bytes() == before
        else:
            assert by_id(results, "approval.approve").status is CheckStatus.PASSED
            assert "cannot read the register" in row.message


def test_hand_edited_status_blocks(tmp_path):  # RF-5
    for gate, refused in (("warn", False), ("block", True)):
        root = tmp_path / gate
        change = _flag_change(root, gate)
        _flag(root, [change.name])
        reg = root / "knowledge" / "analysis" / "flags.md"
        lines = reg.read_text(encoding="utf-8").split("\n")
        lines = [ln[:-len("| open |")] + "| accepted |" if ln.startswith("| FLAG-001") and ln.rstrip().endswith("| open |")
                 else ln for ln in lines]
        reg.write_text("\n".join(lines), encoding="utf-8")
        art = change / "change.md"
        before = art.read_bytes()
        results = _approve(root, art)
        row = by_id(results, "approval.flags")
        assert "flags.register" in row.message
        if refused:
            assert row.status is CheckStatus.FAILED and by_id(results, "approval.approve") is None
            assert art.read_bytes() == before
        else:
            assert by_id(results, "approval.approve").status is CheckStatus.PASSED


def test_unreadable_config_counts_as_block(tmp_path):
    change = _flag_change(tmp_path)
    _flag(tmp_path, [change.name])
    (tmp_path / ".zavisha" / "config.yml").write_text("flags: [unclosed\n", encoding="utf-8")
    art = change / "change.md"
    before = art.read_bytes()
    results = _approve(tmp_path, art)
    assert results[0].check_id == "approval.flags" and results[0].status is CheckStatus.FAILED
    assert "config.yml" in results[0].message
    assert art.read_bytes() == before


def test_register_cannot_be_approved(tmp_path):
    _flag(tmp_path)
    reg = tmp_path / "knowledge" / "analysis" / "flags.md"
    before = reg.read_bytes()
    results = _approve(tmp_path, reg)
    assert [(r.check_id, r.status) for r in results] == [("approval.flags-register", CheckStatus.FAILED)]
    assert reg.read_bytes() == before and not (tmp_path / "knowledge" / "log.md").exists()


def test_no_flags_no_row(tmp_path):
    change = _flag_change(tmp_path)
    results = _approve(tmp_path, change / "change.md")
    assert by_id(results, "approval.approve").status is CheckStatus.PASSED
    assert by_id(results, "approval.flags") is None


def test_unexpected_error_blocks_a_change(tmp_path, monkeypatch):  # RF-5
    from zavisha_core import flag_checks
    change = _flag_change(tmp_path, "block")
    art = change / "change.md"
    before = art.read_bytes()

    def broken(*_):
        raise OSError("disk gone")

    monkeypatch.setattr(flag_checks, "change_dir_of", broken)
    results = _approve(tmp_path, art)
    assert [(r.check_id, r.status) for r in results] == [("approval.flags", CheckStatus.FAILED)]
    assert "cannot read the register" in results[0].message and "disk gone" in results[0].message
    assert art.read_bytes() == before


# --- the brief for a lawyer -------------------------------------------------------------------------------------

import test_legal_brief as brief_helpers  # noqa: E402
from zavisha_core import legal_brief  # noqa: E402


def _brief(root, audience="internal", summary=""):
    path = brief_helpers.make(brief_helpers.project(root), audience)
    path.write_bytes(path.read_bytes().replace(b"owner: TBD", b"owner: analyst"))
    if summary:
        brief_helpers.write(path, "summary", summary)
        assert legal_brief.refresh_terms(root, path).status is CheckStatus.PASSED
    return path


def _assert_brief_refused(root, path, before, results):
    assert (results[0].check_id, results[0].status) == ("approval.legal-brief", CheckStatus.FAILED), results
    assert by_id(results, "approval.approve") is None
    assert path.read_bytes() == before and not (root / "knowledge" / "log.md").exists()
    assert kinds(root) == []


def test_blockers_run_even_with_green_gate_report(tmp_path):
    path = _brief(tmp_path, summary="the number is 44051401359")
    _short_report(tmp_path, path)
    before = path.read_bytes()
    results = _approve(tmp_path, path)
    _assert_brief_refused(tmp_path, path, before, results)
    assert by_id(results, "legal.brief").status is CheckStatus.FAILED
    assert not any("44051401359" in r.message for r in results)


def test_brief_with_open_term_is_refused_and_unchanged(tmp_path):
    path = _brief(tmp_path, "external", "We sell through Allegro for 100 zł.")
    _short_report(tmp_path, path)
    before = path.read_bytes()
    results = _approve(tmp_path, path)
    _assert_brief_refused(tmp_path, path, before, results)
    assert by_id(results, "legal.brief-confidential").status is CheckStatus.FAILED


def test_approved_brief_reports_kept_and_replaced_terms(tmp_path):
    path = _brief(tmp_path, "external", "We sell through Allegro for 100 zł.")
    decided = legal_brief.decide_terms(tmp_path, path, [
        {"term": "Allegro", "decision": "replace", "replace_with": "a marketplace"},
        {"term": "100 zł", "decision": "keep"}])
    assert decided.status is CheckStatus.PASSED, decided.message
    results = _approve(tmp_path, path)
    assert by_id(results, "approval.approve") is not None, results
    row = by_id(results, "approval.legal-brief")
    assert row.status is CheckStatus.PASSED and "1 kept, 1 replaced" in row.message
    assert parse_artifact(path).meta["status"] == "approved"


def test_approved_brief_does_not_swap_kept_and_replaced_counts(tmp_path):
    path = _brief(tmp_path, "external", "We sell through Allegro for 100 zł and return 250 zł.")
    decided = legal_brief.decide_terms(tmp_path, path, [
        {"term": "Allegro", "decision": "replace", "replace_with": "a marketplace"},
        {"term": "100 zł", "decision": "keep"},
        {"term": "250 zł", "decision": "keep"}])
    assert decided.status is CheckStatus.PASSED, decided.message
    results = _approve(tmp_path, path)
    assert by_id(results, "approval.approve") is not None, results
    row = by_id(results, "approval.legal-brief")
    assert row.status is CheckStatus.PASSED and row.message == "confidential terms: 2 kept, 1 replaced"


def test_brief_is_refused_when_a_blocker_is_error(tmp_path, monkeypatch):
    path = _brief(tmp_path)
    before = path.read_bytes()
    monkeypatch.setattr(legal_brief, "blockers",
                        lambda *_: [CheckResult("legal.provision", CheckStatus.ERROR, "cannot read the case")])
    results = _approve(tmp_path, path)
    _assert_brief_refused(tmp_path, path, before, results)
    assert by_id(results, "legal.provision").status is CheckStatus.ERROR


def test_brief_is_refused_when_the_check_raises(tmp_path, monkeypatch):
    path = _brief(tmp_path)
    before = path.read_bytes()

    def broken(*_):
        raise RuntimeError("text of the brief")

    monkeypatch.setattr(legal_brief, "blockers", broken)
    results = _approve(tmp_path, path)
    _assert_brief_refused(tmp_path, path, before, results)
    assert "RuntimeError" in results[0].message and "text of the brief" not in results[0].message


def test_approving_other_artifacts_is_unchanged(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(legal_brief, "blockers", lambda *args: calls.append(args) or [])
    art, _ = make(tmp_path)
    _short_report(tmp_path, art)
    results = _approve(tmp_path, art)
    assert [(r.check_id, r.status) for r in results] == [("approval.approve", CheckStatus.PASSED),
                                                         ("approval.gate", CheckStatus.PASSED)]
    assert calls == []
