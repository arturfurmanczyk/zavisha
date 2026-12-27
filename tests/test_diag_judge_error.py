"""Z6: a judge that failed says what it printed, and approval repeats the cause."""
from __future__ import annotations

import subprocess
from datetime import datetime

from zavisha_core.approval import approve
from zavisha_core.judge import ClaudeCliJudge, write_gate_report
from zavisha_core.results import CheckResult, CheckStatus

NOW = datetime(2026, 12, 4, 10, 30)

DRAFT = """---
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


def _failed_review(stderr: str, stdout: str) -> CheckResult:
    def run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout, stderr)

    return ClaudeCliJudge("sonnet", run=run, which=lambda _: "claude").review("artifact", "context", "instructions")


def test_z6_empty_stderr_shows_stdout():
    result = _failed_review("", "usage limit reached")
    assert result.status is CheckStatus.UNVERIFIED
    assert result.message == "judge exited with code 1: usage limit reached"


def test_z6_stderr_wins_and_is_cut_to_200():
    result = _failed_review("  " + "e" * 200 + "tail\n", "usage limit reached")
    assert result.status is CheckStatus.UNVERIFIED
    assert result.message == "judge exited with code 1: " + "e" * 200


def test_z6_nothing_printed():
    result = _failed_review("", "")
    assert result.status is CheckStatus.UNVERIFIED
    assert result.message.endswith("no output")


def test_z6_approval_repeats_the_cause(tmp_path):
    art = tmp_path / "knowledge" / "product.md"
    art.parent.mkdir(parents=True)
    art.write_text(DRAFT, encoding="utf-8", newline="\n")
    write_gate_report(tmp_path, art, [CheckResult("b1.version-bump", CheckStatus.PASSED, "new file"),
                                      CheckResult("b2.judge", CheckStatus.UNVERIFIED, "judge timed out after 600s")],
                      [], path_mode="full")
    results = approve(art, "Ann", "", NOW, tmp_path / "knowledge" / "log.md")
    missing = next(r for r in results if r.check_id == "approval.gate-missing")
    assert "judge timed out after 600s" in missing.message


def test_z6_approval_prefers_the_judge_over_a_context_note(tmp_path):
    art = tmp_path / "knowledge" / "product.md"
    art.parent.mkdir(parents=True)
    art.write_text(DRAFT, encoding="utf-8", newline="\n")
    write_gate_report(tmp_path, art, [CheckResult("b1.version-bump", CheckStatus.PASSED, "new file"),
                                      CheckResult("b2.context", CheckStatus.UNVERIFIED, "no approved knowledge"),
                                      CheckResult("b2.judge", CheckStatus.UNVERIFIED, "judge timed out after 600s")],
                      [], path_mode="full")
    results = approve(art, "Ann", "", NOW, tmp_path / "knowledge" / "log.md")
    missing = next(r for r in results if r.check_id == "approval.gate-missing")
    assert "judge timed out after 600s" in missing.message
