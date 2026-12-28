"""TP-1..TP-3: B2 can ask the judge twice and join the findings."""
import json

from zavisha_core.gates import merge_passes, run_b2, run_gate
from zavisha_core.judge import Finding, b2_status
from zavisha_core.results import CheckResult, CheckStatus


class FakeJudge:
    name = "fake"

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def review(self, artifact_text, context_text, instructions):
        self.calls += 1
        return self.outcomes.pop(0)


def _project(tmp_path):
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text("language: en\n", encoding="utf-8")
    target = tmp_path / "artifact.md"
    target.write_text("text\n", encoding="utf-8")
    context = tmp_path / "context.md"
    context.write_text("approved knowledge\n", encoding="utf-8")
    return target, [context]


def _two_outcomes():
    return ([Finding("minor", "a", "The  Rule", "x.md:1")],
            [Finding("major", "b", "the rule", "x.md:2"), Finding("minor", "c", "other", "x.md:3")])


def test_tp1_same_quote_is_one_finding_with_the_higher_severity():
    first, second = _two_outcomes()
    joined, added = merge_passes(first, second)
    assert joined == [Finding("major", "a", "The  Rule", "x.md:1"), second[1]]
    assert added == 1
    assert first[0].severity == "minor"


def test_tp1_empty_quotes_are_never_joined():
    joined, added = merge_passes([Finding("minor", "a", "", "")], [Finding("major", "b", "", "")])
    assert [f.message for f in joined] == ["a", "b"]
    assert added == 1


def test_tp2_default_is_one_pass(tmp_path):
    target, context = _project(tmp_path)
    judge = FakeJudge([])
    results = run_b2(tmp_path, target, context, judge)
    assert judge.calls == 1
    assert not [r for r in results if r.check_id == "gate.passes"]


def test_tp2_two_passes_call_the_judge_twice(tmp_path):
    target, context = _project(tmp_path)
    judge = FakeJudge(*_two_outcomes())
    findings = []
    results = run_b2(tmp_path, target, context, judge, findings_out=findings, passes=2)
    assert judge.calls == 2
    assert [(f.severity, f.message) for f in findings] == [("major", "a"), ("minor", "c")]
    assert [r.message for r in results if r.check_id == "gate.passes"] == [
        "two judge passes: 2 findings, 1 only from the second"]


def test_tp3_failed_second_pass_is_never_clean(tmp_path):
    target, context = _project(tmp_path)
    timeout = CheckResult("b2.judge", CheckStatus.UNVERIFIED, "timeout")
    results = run_b2(tmp_path, target, context, FakeJudge([], timeout), passes=2)
    assert b2_status(results) == "unverified"

    findings = []
    judge = FakeJudge([Finding("major", "a", "q", "")], timeout)
    results = run_b2(tmp_path, target, context, judge, findings_out=findings, passes=2)
    assert b2_status(results) == "failed"
    assert "second pass gave no verdict: timeout" in [r.message for r in results]
    assert [f.message for f in findings] == ["a"]


def test_tp3_failed_first_pass_is_not_repeated(tmp_path):
    target, context = _project(tmp_path)
    judge = FakeJudge(CheckResult("b2.judge", CheckStatus.UNVERIFIED, "timeout"))
    results = run_b2(tmp_path, target, context, judge, passes=2)
    assert judge.calls == 1
    assert b2_status(results) == "unverified"


def test_tp2_run_gate_records_the_joined_findings(tmp_path):
    target, context = _project(tmp_path)
    judge = FakeJudge(*_two_outcomes())
    run_gate(tmp_path, target, "full", context=context, judge=judge, passes=2)
    report = json.loads((tmp_path / ".zavisha" / "gates" / "artifact.md.json").read_text(encoding="utf-8"))
    assert judge.calls == 2
    assert [f["message"] for f in report["findings"]] == ["a", "c"]
