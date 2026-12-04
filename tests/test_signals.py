from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from zavisha_core import signals
from zavisha_core.judge import Finding

NOW = datetime(2026, 12, 4, 10, 30, tzinfo=timezone.utc)


def lines(root):
    return (root / ".zavisha" / "feedback" / "signals.jsonl").read_bytes().decode("utf-8").split("\n")


def test_signals_append_jsonl(tmp_path):
    signals.record(tmp_path, "approval-no-gate", {"path": "knowledge/zażółć.md", "reason": "brak raportu"}, NOW)
    signals.record(tmp_path, "approval-fast", {"path": "knowledge/product.md", "lines": 200}, NOW)
    raw = lines(tmp_path)
    assert raw[-1] == "" and len(raw) == 3
    first, second = (json.loads(x) for x in raw[:2])
    assert first == {"ts": "2026-12-04T10:30:00Z", "kind": "approval-no-gate",
                     "path": "knowledge/zażółć.md", "reason": "brak raportu"}
    assert second["kind"] == "approval-fast" and second["lines"] == 200
    assert "zażółć" in raw[0] and "\\u" not in raw[0]  # UTF-8, not escaped
    assert "\r" not in "".join(raw)


def test_signals_naive_now_is_taken_as_utc(tmp_path):
    signals.record(tmp_path, "approval", {"path": "a.md", "changed_lines": None}, datetime(2026, 1, 2, 3, 4, 5))
    assert json.loads(lines(tmp_path)[0])["ts"] == "2026-01-02T03:04:05Z"


def test_signals_reject_unknown_kind_and_reserved_keys(tmp_path):
    with pytest.raises(ValueError):
        signals.record(tmp_path, "nope", {}, NOW)
    with pytest.raises(ValueError):
        signals.record(tmp_path, "approval", {"kind": "x"}, NOW)
    assert not (tmp_path / ".zavisha").exists()


def test_gate_findings_only_critical_and_major_with_truncated_message(tmp_path):
    findings = [Finding("critical", "x" * 500, "SECRET QUOTE", "L1"), Finding("major", "short", "q", "L2"),
                Finding("minor", "ignored", "q", "L3")]
    assert signals.record_gate_findings(tmp_path, "knowledge/product.md", findings, NOW) == 2
    rows = [json.loads(x) for x in lines(tmp_path) if x]
    assert [r["severity"] for r in rows] == ["critical", "major"]
    assert rows[0]["target"] == "knowledge/product.md" and len(rows[0]["message"]) == 200
    assert set(rows[0]) == {"ts", "kind", "target", "severity", "message"}
    assert "SECRET QUOTE" not in "".join(lines(tmp_path))


def _gate_project(tmp_path):
    root = tmp_path / "p"
    (root / "knowledge").mkdir(parents=True)
    (root / "spec.md").write_text("Refunds in 30 days.\n", encoding="utf-8")
    return root


class _Judge:
    name = "fake"

    def __init__(self, findings):
        self.findings = findings

    def review(self, artifact_text, context_text, instructions):
        return self.findings


def test_run_gate_records_critical_and_major_findings(tmp_path):
    from zavisha_core.gates import run_gate
    root = _gate_project(tmp_path)
    findings = [Finding("critical", "contradiction", "Refunds in 30 days.", "spec.md:1"),
                Finding("minor", "style", "q", "spec.md:1")]
    run_gate(root, root / "spec.md", "full", judge=_Judge(findings), instructions="I", now=NOW)
    rows = [json.loads(x) for x in lines(root) if x]
    assert [(r["kind"], r["target"], r["severity"], r["message"]) for r in rows] == [
        ("gate-finding", "spec.md", "critical", "contradiction")]
    assert rows[0]["ts"] == "2026-12-04T10:30:00Z"


def test_run_gate_signal_failure_is_a_warning_not_an_error(tmp_path):
    from zavisha_core.gates import run_gate
    from zavisha_core.results import CheckStatus
    root = _gate_project(tmp_path)
    (root / ".zavisha" / "feedback").mkdir(parents=True)
    (root / ".zavisha" / "feedback" / "signals.jsonl").mkdir()  # a directory: appending must fail
    results = run_gate(root, root / "spec.md", "full", judge=_Judge([Finding("major", "m", "q", "l")]),
                       instructions="I", now=NOW)
    warning = next(r for r in results if r.check_id == "gate.signals")
    assert warning.status is CheckStatus.UNVERIFIED
    assert (root / ".zavisha" / "gates" / "spec.md.json").is_file()


def test_gate_finding_signals_carry_sha256_and_outside_flag(tmp_path):
    import hashlib
    from zavisha_core.gates import run_gate
    root = _gate_project(tmp_path)
    run_gate(root, root / "spec.md", "full", judge=_Judge([Finding("major", "m", "q", "l")]),
             instructions="I", now=NOW)
    row = json.loads(lines(root)[0])
    assert row["sha256"] == hashlib.sha256(b"Refunds in 30 days.\n").hexdigest() or row["sha256"] == \
        hashlib.sha256((root / "spec.md").read_bytes()).hexdigest()
    assert "outside_root" not in row


def test_gate_report_records_path_mode(tmp_path):
    from zavisha_core.gates import run_gate
    root = _gate_project(tmp_path)
    run_gate(root, root / "spec.md", "short", judge=_Judge([]), instructions="I", now=NOW)
    report = json.loads((root / ".zavisha" / "gates" / "spec.md.json").read_text(encoding="utf-8"))
    assert report["path"] == "short"
    run_gate(root, root / "spec.md", "full", judge=_Judge([]), instructions="I", now=NOW)
    report = json.loads((root / ".zavisha" / "gates" / "spec.md.json").read_text(encoding="utf-8"))
    assert report["path"] == "full"
