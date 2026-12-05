"""Gate B3: findings of the semantic review join the gate report that approval reads."""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from zavisha_core import approval, review_b3
from zavisha_core.judge import Finding, write_gate_report
from zavisha_core.results import CheckResult, CheckStatus

REPO = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 4, 10, 30, tzinfo=timezone.utc)
ART = """---
layer: product
version: "0.1"
date: 2026-01-01
owner: Ann
review_by: 2026-07-01
status: draft
ai_generated: true
sources:
  - sources/S-001.md
---

# Requirements

<!-- section: scope -->
Body.
"""
B1_ROW = CheckResult("b1.version-bump", CheckStatus.PASSED, "new file")


def project(tmp_path: Path) -> Path:
    art = tmp_path / "knowledge" / "analysis" / "requirements.md"
    art.parent.mkdir(parents=True)
    art.write_text(ART, encoding="utf-8", newline="\n")
    return art


def report_of(root: Path, art: Path) -> dict:
    rel = art.relative_to(root).as_posix().replace("/", "__")
    return json.loads((root / ".zavisha" / "gates" / (rel + ".json")).read_text(encoding="utf-8"))


def b2_report(root: Path, art: Path, findings=()) -> None:
    write_gate_report(root, art, [B1_ROW, CheckResult("b2.review", CheckStatus.PASSED, "ok")],
                      list(findings), path_mode="full")


CRIT = Finding("critical", "limit not in any source", "REQ-001 within 2 hours", "requirements.md:20")
MAJOR = Finding("major", "term differs from the glossary", "buyer", "requirements.md:21")


def test_record_merges_with_current_gate_report(tmp_path):
    art = project(tmp_path)
    b2_report(tmp_path, art, [Finding("minor", "b2 note", "q", "L1")])
    before = report_of(tmp_path, art)
    path, results = review_b3.record(tmp_path, art, [CRIT], NOW)
    report = report_of(tmp_path, art)
    for key in ("target", "date", "sha256", "path", "results", "b2_status"):
        assert report[key] == before[key], key
    assert report["open_critical"] == 1
    assert [r["check_id"] for r in report["results"]] == ["b1.version-bump", "b2.review"]
    assert report["path"] == "full" and report["b2_status"] == "passed"
    assert report["findings"][0] == {"severity": "minor", "message": "b2 note", "quote": "q", "location": "L1"}
    assert report["findings"][1]["gate"] == "b3" and report["findings"][1]["severity"] == "critical"
    assert all(r.status is CheckStatus.PASSED for r in results)
    assert path.name == "knowledge__analysis__requirements.md.json"


def test_record_replaces_previous_b3_findings(tmp_path):
    art = project(tmp_path)
    b2_report(tmp_path, art, [Finding("critical", "b2 critical", "q", "L1")])
    review_b3.record(tmp_path, art, [CRIT, MAJOR], NOW)
    review_b3.record(tmp_path, art, [MAJOR], NOW)
    report = report_of(tmp_path, art)
    assert [f.get("gate") for f in report["findings"]] == [None, "b3"]
    assert report["open_critical"] == 1  # only the B2 one remains
    review_b3.record(tmp_path, art, [], NOW)
    assert [f.get("gate") for f in report_of(tmp_path, art)["findings"]] == [None]


def test_stale_report_unverified(tmp_path):
    art = project(tmp_path)
    b2_report(tmp_path, art)
    art.write_text(ART + "\nMore.\n", encoding="utf-8", newline="\n")
    _, results = review_b3.record(tmp_path, art, [CRIT], NOW)
    assert any(r.check_id == "b3.no-current-gate" and r.status is CheckStatus.UNVERIFIED
               and "/zavisha:gate" in r.message for r in results)
    report = report_of(tmp_path, art)
    assert report["results"] == [] and report["open_critical"] == 1
    assert report["findings"][0]["gate"] == "b3"


def test_b3_critical_blocks_approval(tmp_path):
    art = project(tmp_path)
    b2_report(tmp_path, art)
    review_b3.record(tmp_path, art, [CRIT], NOW)
    log = tmp_path / "knowledge" / "log.md"
    results = approval.approve(art, "Ann", "ok", datetime(2026, 12, 4, 11, 0), log)
    blocked = next(r for r in results if r.check_id == "approval.gate-critical")
    assert blocked.status is CheckStatus.FAILED
    assert "status: draft" in art.read_text(encoding="utf-8")
    assert not any(r.check_id == "approval.approve" and r.status is CheckStatus.PASSED for r in results)


def test_invalid_findings_file_error(tmp_path):
    bad = [
        "not json",
        json.dumps([]),
        json.dumps({"findings": "x"}),
        json.dumps({"findings": [{"severity": "blocker", "message": "m", "quote": "q", "location": ""}]}),
        json.dumps({"findings": [{"severity": "major", "message": "m", "quote": "", "location": ""}]}),
        json.dumps({"findings": [{"severity": "major", "message": "m", "quote": "q"}]}),
    ]
    for n, text in enumerate(bad):
        f = tmp_path / f"f{n}.json"
        f.write_text(text, encoding="utf-8")
        got = review_b3.load_findings(f)
        assert isinstance(got, CheckResult) and got.status is CheckStatus.ERROR, text
    assert review_b3.load_findings(tmp_path / "missing.json").status is CheckStatus.ERROR
    ok = tmp_path / "ok.json"
    ok.write_text(json.dumps({"findings": [{"severity": "minor", "message": "m", "quote": "q", "location": ""}]}),
                  encoding="utf-8")
    assert review_b3.load_findings(ok) == [Finding("minor", "m", "q", "")]


def test_works_without_zavisha_config(tmp_path):
    art = project(tmp_path)
    assert not (tmp_path / ".zavisha").exists()
    findings = tmp_path / "findings.json"
    findings.write_text(json.dumps({"findings": [
        {"severity": "major", "message": "m", "quote": "Body.", "location": "scope"}]}), encoding="utf-8")
    script = REPO / "plugins" / "analyst" / "scripts" / "review_record.py"
    proc = subprocess.run([sys.executable, str(script), str(art), "--findings", str(findings),
                           "--root", str(tmp_path)], capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 2, proc.stderr  # unverified: there is no gate report yet
    assert "b3.no-current-gate" in proc.stdout
    assert report_of(tmp_path, art)["findings"][0]["gate"] == "b3"
    signals = (tmp_path / ".zavisha" / "feedback" / "signals.jsonl").read_text(encoding="utf-8")
    assert '"gate-finding"' in signals


# --- the gate keeps B3 findings for the same bytes ---------------------------------------------------

def _gate(root: Path, art: Path) -> None:
    from zavisha_core import gates
    gates.run_gate(root, art, "short")


def _assert_blocked_with_b3(root: Path, art: Path) -> None:
    report = report_of(root, art)
    assert report["open_critical"] == 1
    b3 = [f for f in report["findings"] if f.get("gate") == "b3"]
    assert b3 == [{"severity": "critical", "message": CRIT.message, "quote": CRIT.quote,
                   "location": CRIT.location, "gate": "b3"}]
    assert any(r["check_id"].startswith("b1.") for r in report["results"])  # the gate rows are fresh
    log = root / "knowledge" / "log.md"
    results = approval.approve(art, "Ann", "ok", datetime(2026, 12, 4, 11, 0), log)
    blocked = next(r for r in results if r.check_id == "approval.gate-critical")
    assert blocked.status is CheckStatus.FAILED
    assert "status: draft" in art.read_text(encoding="utf-8")
    assert not any(r.check_id == "approval.approve" and r.status is CheckStatus.PASSED for r in results)


def test_gate_after_b3_keeps_b3_findings(tmp_path):
    art = project(tmp_path)
    review_b3.record(tmp_path, art, [CRIT], NOW)
    _gate(tmp_path, art)
    _assert_blocked_with_b3(tmp_path, art)


def test_gate_b3_gate_keeps_b3_findings(tmp_path):
    art = project(tmp_path)
    _gate(tmp_path, art)
    review_b3.record(tmp_path, art, [CRIT], NOW)
    _gate(tmp_path, art)
    _assert_blocked_with_b3(tmp_path, art)


def test_gate_drops_b3_findings_of_older_bytes(tmp_path):
    art = project(tmp_path)
    review_b3.record(tmp_path, art, [CRIT], NOW)
    art.write_text(ART + "\nMore.\n", encoding="utf-8", newline="\n")
    _gate(tmp_path, art)
    report = report_of(tmp_path, art)
    assert not any(f.get("gate") == "b3" for f in report["findings"])
    assert report["open_critical"] == 0


def test_gate_script_b2_keeps_b3_findings(tmp_path):
    """`gate.py b2` writes the report through the same writer, so B3 findings survive it too."""
    art = project(tmp_path)
    review_b3.record(tmp_path, art, [CRIT], NOW)
    write_gate_report(tmp_path, art, [CheckResult("b2.judge", CheckStatus.UNVERIFIED, "no judge")], [])
    report = report_of(tmp_path, art)
    assert report["open_critical"] == 1 and report["findings"][0]["gate"] == "b3"
