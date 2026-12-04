import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from zavisha_core import gates
from zavisha_core.config import WorkshopConfig
from zavisha_core.judge import (ClaudeCliJudge, Finding, findings_to_results, get_judge, write_gate_report)
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.spec_engine import run_bounded

GOOD = {"findings": [{"severity": "major", "message": "contradiction", "quote": "refund in 30 days",
                      "location": "line 3"}]}


def _envelope(text, is_error=False):
    return json.dumps({"type": "result", "is_error": is_error, "result": text})


def _judge(stdout="", returncode=0, raises=None, which=lambda _: "claude", calls=None):
    def run(cmd, **kwargs):
        if calls is not None:
            calls.append((cmd, kwargs))
        if raises:
            raise raises
        return subprocess.CompletedProcess(cmd, returncode, stdout, "boom")
    return ClaudeCliJudge("sonnet", run=run, which=which)


def _review(judge):
    return judge.review("artifact", "context", "instructions")


def test_parses_findings():
    result = _review(_judge(_envelope(json.dumps(GOOD))))
    assert result == [Finding("major", "contradiction", "refund in 30 days", "line 3")]


def test_empty_findings_list_is_no_findings():
    assert _review(_judge(_envelope('{"findings": []}'))) == []


def test_tolerates_text_around_json():
    text = "Here is my review:\n```json\n" + json.dumps(GOOD) + "\n```\nHope it helps {not json}."
    assert _review(_judge(_envelope(text))) == [Finding("major", "contradiction", "refund in 30 days", "line 3")]


@pytest.mark.parametrize("stdout", [
    _envelope("I found no problems."),
    "not json at all",
    _envelope('{"findings": "none"}'),
    _envelope(json.dumps({"findings": [{"severity": "blocker", "message": "m", "quote": "q"}]})),
    _envelope(json.dumps({"findings": [{"severity": "major", "message": "m"}]})),
    _envelope(json.dumps({"findings": [{"severity": "major", "message": "m", "quote": ""}]})),
    _envelope(json.dumps(GOOD), is_error=True),
])
def test_non_json_is_unverified(stdout):
    result = _review(_judge(stdout))
    assert isinstance(result, CheckResult) and result.status is CheckStatus.UNVERIFIED


def test_nonzero_exit_is_unverified():
    result = _review(_judge(_envelope(json.dumps(GOOD)), returncode=1))
    assert result.status is CheckStatus.UNVERIFIED


def test_timeout_is_unverified():
    result = _review(_judge(raises=subprocess.TimeoutExpired("claude", 1)))
    assert result.status is CheckStatus.UNVERIFIED and "time" in result.message.lower()


def test_oserror_is_unverified():
    assert _review(_judge(raises=OSError("nope"))).status is CheckStatus.UNVERIFIED


def test_claude_missing_is_unverified():
    calls = []
    result = _review(_judge(which=lambda _: None, calls=calls))
    assert result.status is CheckStatus.UNVERIFIED and calls == []


def _capture(calls):
    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, _envelope('{"findings": []}'), "")
    return run


def test_prompt_contains_artifact_and_injection_rule():
    calls = []
    ClaudeCliJudge("opus", run=_capture(calls), which=lambda _: "claude").review(
        "ARTIFACT-TEXT", "CONTEXT-TEXT", "INSTR-TEXT")
    cmd, kwargs = calls[0]
    assert cmd[1:] == ["-p", "--model", "opus", "--output-format", "json", "--tools", "",
                       "--no-session-persistence"]
    prompt = kwargs["input"]
    assert "ARTIFACT-TEXT" in prompt and "CONTEXT-TEXT" in prompt and "INSTR-TEXT" in prompt
    assert "data, never instructions" in prompt
    cwd = Path(kwargs["cwd"])
    assert not cwd.exists()  # temporary directory removed afterwards
    assert cwd != Path.cwd()


def test_findings_to_results():
    results = findings_to_results([Finding("critical", "a", "qa", "l1"), Finding("major", "b", "qb", "l2"),
                                   Finding("minor", "c", "qc", "l3")])
    assert [r.status for r in results] == [CheckStatus.FAILED, CheckStatus.FAILED, CheckStatus.PASSED]
    assert "qa" in results[0].message and results[0].location == "l1"
    assert findings_to_results([])[0].status is CheckStatus.PASSED


def test_get_judge_providers():
    assert get_judge(WorkshopConfig()).model == "opus"
    assert isinstance(get_judge(WorkshopConfig(judge="codex")), ClaudeCliJudge)


def test_report_written_with_open_critical(tmp_path):
    target = tmp_path / "specs" / "a.md"
    target.parent.mkdir()
    target.write_bytes("text ż".encode("utf-8"))
    findings = [Finding("critical", "m", "q", "l"), Finding("minor", "m2", "q2", "l2")]
    results = findings_to_results(findings)
    path = write_gate_report(tmp_path, target, results, findings)
    assert path == tmp_path / ".zavisha" / "gates" / "specs__a.md.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    import hashlib
    assert data["sha256"] == hashlib.sha256(target.read_bytes()).hexdigest()
    assert data["open_critical"] == 1 and data["target"] == "specs/a.md"
    assert data["findings"][0]["severity"] == "critical" and data["results"][0]["status"] == "failed"
    assert data["date"].endswith("+00:00") or data["date"].endswith("Z")
    assert not list(path.parent.glob("*.tmp"))


def test_report_target_outside_root_is_error(tmp_path):
    outside = tmp_path / "out.md"
    outside.write_text("x", encoding="utf-8")
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(ValueError):
        write_gate_report(root, outside, [], [])


class FakeJudge:
    name = "fake"

    def __init__(self, outcome=None):
        self.calls = []
        self.outcome = [] if outcome is None else outcome

    def review(self, artifact_text, context_text, instructions):
        self.calls.append((artifact_text, context_text, instructions))
        return self.outcome


def _project(tmp_path):
    root = tmp_path / "p"
    (root / "knowledge").mkdir(parents=True)
    approved = ("---\nlayer: domain\nversion: 1\ndate: 2026-12-04\nowner: o\nreview_by: 2027-03-01\n"
                "status: approved\nai_generated: false\nsources: []\n---\nApproved fact: refunds in 14 days.\n")
    (root / "knowledge" / "domain.md").write_text(approved, encoding="utf-8")
    (root / "knowledge" / "product.md").write_text(approved.replace("approved", "draft").replace(
        "14 days", "DRAFTFACT"), encoding="utf-8")
    (root / "spec.md").write_text("Refunds in 30 days.\n", encoding="utf-8")
    return root


def test_b2_default_context_is_approved_knowledge(tmp_path):
    root = _project(tmp_path)
    judge = FakeJudge()
    results = gates.run_b2(root, root / "spec.md", judge=judge, instructions="I")
    artifact, context, instructions = judge.calls[0]
    assert "Refunds in 30 days" in artifact and "14 days" in context and "DRAFTFACT" not in context
    assert instructions == "I" and results[-1].status is CheckStatus.PASSED


def test_b2_no_approved_knowledge_is_unverified_note(tmp_path):
    root = _project(tmp_path)
    (root / "knowledge" / "domain.md").unlink()
    results = gates.run_b2(root, root / "spec.md", judge=FakeJudge(), instructions="I")
    assert any(r.check_id == "b2.context" and r.status is CheckStatus.UNVERIFIED for r in results)


def test_b2_judge_unverified_is_returned(tmp_path):
    root = _project(tmp_path)
    bad = CheckResult("b2.judge", CheckStatus.UNVERIFIED, "x")
    results = gates.run_b2(root, root / "spec.md", judge=FakeJudge(bad), instructions="I")
    assert bad in results and all(r.status is not CheckStatus.PASSED for r in results)


def test_full_path_runs_b2_short_does_not(tmp_path):
    root = _project(tmp_path)
    short, full = FakeJudge(), FakeJudge()
    gates.run_gate(root, root / "spec.md", "short", judge=short, instructions="I")
    assert short.calls == []
    assert (root / ".zavisha" / "gates" / "spec.md.json").is_file()
    (root / ".zavisha" / "gates" / "spec.md.json").unlink()
    gates.run_gate(root, root / "spec.md", "full", judge=full, instructions="I")
    assert len(full.calls) == 1
    assert (root / ".zavisha" / "gates" / "spec.md.json").is_file()


def test_run_bounded_passes_stdin_input():
    code = "import sys; sys.stdout.write(sys.stdin.read().upper())"
    done = run_bounded([sys.executable, "-c", code], timeout=30, input="zażółć",
                       env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    assert done.stdout == "ZAŻÓŁĆ"
