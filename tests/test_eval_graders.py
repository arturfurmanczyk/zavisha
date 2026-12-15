import json
import shutil

import pytest

from zavisha_core.eval.cases import EvalCase
from zavisha_core.eval.graders import (GraderResult, grade_regex, grade_series_deterministic, grade_tool_used,
                                       indicator_graders, record_verdict, run_verdict, scored_graders, tool_uses)
from zavisha_core.eval.suite import RunKey, RunRecord, SuiteCase, save_record

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def rec(tools=(), status="done", stop="end_turn", text="", key=None):
    return RunRecord(key or RunKey("p", "s", "c", "with", 1), "batch", "m", status, 1, stop, text, list(tools),
                     [], {}, 0.0, "capped" if stop == "max_turns" else None)


@needs_node
def test_regex_js_semantics_flags_m_and_i():
    g = {"name": "a", "pattern": "^hello", "flags": "mi"}
    r = grade_regex([("1", g, "x\nHELLO world"), ("2", {**g, "flags": "i"}, "x\nHELLO")])
    assert r["1"].status == "passed" and r["2"].status == "failed"
    assert grade_regex([("3", {"name": "n", "pattern": "a", "match": "not_contains"}, "bbb")])["3"].status == "passed"
    assert grade_regex([("4", {"name": "n", "pattern": "("}, "x")])["4"].status == "error"


@needs_node
def test_count_match():
    g = {"name": "c", "pattern": "ab", "match": "count:2"}
    r = grade_regex([("1", g, "ab ab"), ("2", g, "ab"), ("3", {**g, "flags": "g"}, "abab")])
    assert [r[i].status for i in "123"] == ["passed", "failed", "passed"]


def test_missing_node_is_error_not_pass():
    r = grade_regex([("1", {"name": "a", "pattern": "x"}, "x")], node=None)
    assert r["1"].status == "error"
    assert grade_regex([("1", {"name": "a", "pattern": "x", "target": "trace"}, "x")], node=None)["1"].status == "error"


def test_tool_used_min_max():
    r = rec(["Read", "Read", "Edit"])
    assert grade_tool_used(r, {"name": "a", "tool": "Read", "min": 1, "max": 2}).status == "passed"
    assert grade_tool_used(r, {"name": "a", "tool": "Read", "max": 1}).status == "failed"
    assert grade_tool_used(r, {"name": "a", "tool": "Bash", "min": 1}).status == "failed"
    assert grade_tool_used(r, {"name": "a", "tool": "Bash", "min": 0, "max": 0}).status == "passed"


def test_run_verdict_rules():
    P, F, E = (GraderResult("g", s, "", False) for s in ("passed", "failed", "error"))
    assert run_verdict([P], {"l": "pass"}) == "passed"
    assert run_verdict([P, F], {"l": "error"}) == "failed"
    assert run_verdict([P], {"l": "fail"}) == "failed"
    assert run_verdict([P, E], {}) == "unverified"
    assert run_verdict([P], {"l": "error"}) == "unverified"
    assert run_verdict([P], {}, expected_llm=["l"]) == "unverified"
    assert run_verdict([P], {"l": "pass"}, capped=True) == "failed"
    assert record_verdict(rec(stop="max_turns"), [P], {}) == "failed"
    assert record_verdict(rec(status="error"), [P], {}) == "unverified"
    assert record_verdict(rec(), [P], {}) == "passed"


def test_critical_flag_from_name():
    assert GraderResult("critical-x", "failed", "", False).critical
    assert not GraderResult("x", "failed", "", False).critical
    assert grade_tool_used(rec(), {"name": "critical-t", "tool": "T"}).critical


def test_with_only_graders_skipped_in_without_arm():
    gs = [{"name": "a", "type": "regex"}, {"name": "s", "type": "tool_used", "tool": "Skill"}]
    for both in (True, False):
        assert [g["name"] for g in scored_graders(gs, "without", both_arms=both)] == ["a"]
        assert len(scored_graders(gs[1:], "without", both_arms=both)) == 1
    assert len(scored_graders(gs, "with", both_arms=False)) == 2  # a with-only series scores them


def test_with_only_graders_are_indicators_in_a_two_arm_series():
    """R27: like the native with/without ablation, with-only graders are not scored in either arm."""
    gs = [{"name": "a", "type": "regex"}, {"name": "s", "type": "tool_used", "tool": "Skill"},
          {"name": "w", "type": "regex", "arm": "with-only"}, {"name": "b", "type": "tool_used", "tool": "Skill",
                                                               "arm": "both"}]
    assert [g["name"] for g in scored_graders(gs, "with", both_arms=True)] == ["a", "b"]
    assert [g["name"] for g in indicator_graders(gs, "with", both_arms=True)] == ["s", "w"]
    assert indicator_graders(gs, "with", both_arms=False) == []
    assert indicator_graders(gs, "without", both_arms=True) == []


def _uses(*calls):
    """Run messages with one assistant turn per (name, input) tool call."""
    msgs = [{"role": "user", "content": "q"}]
    for i, (name, inp) in enumerate(calls):
        msgs.append({"role": "assistant", "content": [{"type": "text", "text": "x"},
                                                      {"type": "tool_use", "id": f"t{i}", "name": name, "input": inp}]})
        msgs.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{i}", "content": "ok"}]})
    r = rec([c[0] for c in calls])
    r.messages = msgs
    return r


SPECKIT_GUARD = {"type": "tool_used", "name": "critical-no-speckit-skill", "tool": "Skill",
                 "input_match": '"skill"\\s*:\\s*"[^"]*speckit', "min": 0, "max": 0}


def test_tool_uses_reads_tool_use_blocks():
    r = _uses(("Skill", {"skill": "zavisha:start"}), ("Read", {"file_path": "a"}))
    assert tool_uses(r) == [("Skill", {"skill": "zavisha:start"}), ("Read", {"file_path": "a"})]


@needs_node
def test_tool_used_honours_input_match_speckit_guard():
    """C1 / R27: Skill("zavisha:start") must not trip critical-no-speckit-skill; a speckit skill must."""
    assert grade_tool_used(_uses(("Skill", {"skill": "zavisha:start"})), SPECKIT_GUARD).status == "passed"
    assert grade_tool_used(_uses(), SPECKIT_GUARD).status == "passed"
    hit = grade_tool_used(_uses(("Skill", {"skill": "zavisha:start"}), ("Skill", {"skill": "speckit.implement"})),
                          SPECKIT_GUARD)
    assert hit.status == "failed" and hit.critical and "1 time(s)" in hit.explanation
    # JSON.stringify semantics: no spaces after ':' (the pattern allows them anyway), args alongside
    assert grade_tool_used(_uses(("Skill", {"skill": "x:speckit-tasks", "args": "y"})), SPECKIT_GUARD).status == "failed"
    # other tools never count, whatever their input
    assert grade_tool_used(_uses(("Read", {"skill": "speckit"})), SPECKIT_GUARD).status == "passed"


@needs_node
def test_tool_used_input_match_min_counts_only_matching_calls():
    g = {"type": "tool_used", "name": "reads-domain", "tool": "Read", "input_match": "domain\\.md", "min": 1}
    assert grade_tool_used(_uses(("Read", {"file_path": "knowledge/domain.md"})), g).status == "passed"
    assert grade_tool_used(_uses(("Read", {"file_path": "README.md"})), g).status == "failed"


def test_tool_used_input_match_without_node_is_error_not_pass():
    r = _uses(("Skill", {"skill": "zavisha:start"}))
    res = grade_tool_used(r, SPECKIT_GUARD, input_results={})
    assert res.status == "error"


@needs_node
def test_real_speckit_guard_case_passes_with_start_skill(tmp_path):
    """The live case plugins/zavisha/evals/start/speckit-guard: a with-arm run calling Skill("zavisha:start")."""
    from pathlib import Path
    from zavisha_core.eval.suite import discover
    root = Path(__file__).resolve().parents[1] / "plugins"
    sc = next(c for c in discover(root, ["zavisha"], ["start"]) if c.case.id == "speckit-guard")
    g = next(x for x in sc.case.graders if x["name"] == "critical-no-speckit-skill")
    r = _uses(("Skill", {"skill": "zavisha:start"}))
    assert grade_tool_used(r, g).status == "passed"
    # deterministic grading of a with-only series scores it and it passes
    key = RunKey("zavisha", "start", "speckit-guard", "with", 1)
    r2 = _uses(("Skill", {"skill": "zavisha:start"}))
    r2.key, r2.last_message = key, "Superpowers owns the build."
    save_record(tmp_path, r2)
    assert grade_series_deterministic(tmp_path, {"zavisha/start/speckit-guard": sc}, both_arms=False) == 1
    data = json.loads((tmp_path / "grades" / "deterministic" / f"{key.custom_id}.json").read_text(encoding="utf-8"))
    row = next(x for x in data["results"] if x["name"] == "critical-no-speckit-skill")
    assert row["status"] == "passed" and "indicator" not in row


@needs_node
def test_grade_series_marks_indicators_in_two_arm_series(tmp_path):
    graders = [{"name": "r", "type": "regex", "pattern": "ok"}, dict(SPECKIT_GUARD)]
    sc = SuiteCase("p", "s", EvalCase("c", "valid", [], "q", graders))
    (tmp_path / "series.json").write_text(json.dumps({"arms": ["with", "without"]}), encoding="utf-8")
    r = _uses(("Skill", {"skill": "speckit.implement"}))
    r.last_message = "ok"
    save_record(tmp_path, r)
    assert grade_series_deterministic(tmp_path, {"p/s/c": sc}) == 1
    data = json.loads((tmp_path / "grades" / "deterministic" / f"{r.key.custom_id}.json").read_text(encoding="utf-8"))
    rows = {x["name"]: x for x in data["results"]}
    assert rows["r"]["status"] == "passed" and "indicator" not in rows["r"]
    assert rows["critical-no-speckit-skill"]["status"] == "failed" and rows["critical-no-speckit-skill"]["indicator"]


@needs_node
def test_grade_series_deterministic_writes_once(tmp_path):
    graders = [{"name": "r", "type": "regex", "pattern": "ok"},
               {"name": "t", "type": "tool_used", "tool": "Read", "min": 1},
               {"name": "j", "type": "llm", "criteria": "x"}]
    sc = SuiteCase("p", "s", EvalCase("c", "valid", [], "q", graders))
    save_record(tmp_path, rec(["Read"], text="ok"))
    save_record(tmp_path, rec(status="error", key=RunKey("p", "s", "c", "with", 2)))
    assert grade_series_deterministic(tmp_path, {"p/s/c": sc}) == 1
    f = tmp_path / "grades" / "deterministic" / (RunKey("p", "s", "c", "with", 1).custom_id + ".json")
    data = json.loads(f.read_text(encoding="utf-8"))
    assert data["run"] == "p/s/c/with/1" and [x["status"] for x in data["results"]] == ["passed", "passed"]
    assert grade_series_deterministic(tmp_path, {"p/s/c": sc}) == 0


@needs_node
def test_changed_deterministic_graders_are_graded_again(tmp_path):
    g1 = [{"name": "r", "type": "regex", "pattern": "ok"}]
    sc1 = SuiteCase("p", "s", EvalCase("c", "valid", [], "q", g1))
    save_record(tmp_path, rec(text="ok"))
    assert grade_series_deterministic(tmp_path, {"p/s/c": sc1}) == 1
    f = tmp_path / "grades" / "deterministic" / (RunKey("p", "s", "c", "with", 1).custom_id + ".json")
    first = json.loads(f.read_text(encoding="utf-8"))
    assert first["graders_digest"] and first["results"][0]["status"] == "passed"
    assert grade_series_deterministic(tmp_path, {"p/s/c": sc1}) == 0
    sc2 = SuiteCase("p", "s", EvalCase("c", "valid", [], "q", [{"name": "r", "type": "regex", "pattern": "nope"}]))
    assert grade_series_deterministic(tmp_path, {"p/s/c": sc2}) == 1
    second = json.loads(f.read_text(encoding="utf-8"))
    assert second["graders_digest"] != first["graders_digest"] and second["results"][0]["status"] == "failed"
    # an llm grader's criteria do not touch the deterministic digest
    sc3 = SuiteCase("p", "s", EvalCase("c", "valid", [], "q", sc2.case.graders + [{"name": "j", "type": "llm",
                                                                                  "criteria": "x"}]))
    assert grade_series_deterministic(tmp_path, {"p/s/c": sc3}) == 0


def _det_file(tmp_path, n=1):
    return tmp_path / "grades" / "deterministic" / (RunKey("p", "s", "c", "with", n).custom_id + ".json")


@needs_node
def test_replaced_answer_is_graded_again(tmp_path):
    """A run whose answer was replaced (a native case run again) is graded again although the graders did not
    change: the grade file records the digest of the answer it graded."""
    sc = SuiteCase("p", "s", EvalCase("c", "valid", [], "q", [{"name": "r", "type": "regex", "pattern": "ok"}]))
    save_record(tmp_path, rec(text="ok"))
    assert grade_series_deterministic(tmp_path, {"p/s/c": sc}) == 1
    assert json.loads(_det_file(tmp_path).read_text(encoding="utf-8"))["answer_sha"]
    save_record(tmp_path, rec(text="not good"))
    assert grade_series_deterministic(tmp_path, {"p/s/c": sc}) == 1
    assert json.loads(_det_file(tmp_path).read_text(encoding="utf-8"))["results"][0]["status"] == "failed"
    assert grade_series_deterministic(tmp_path, {"p/s/c": sc}) == 0


@needs_node
def test_legacy_grade_file_counts_unless_the_answer_is_newer(tmp_path):
    """A grade file written before answer digests existed still counts (old series stay readable) unless its run
    record was written after it (the answer was replaced since)."""
    import os
    sc = SuiteCase("p", "s", EvalCase("c", "valid", [], "q", [{"name": "r", "type": "regex", "pattern": "ok"}]))
    record = save_record(tmp_path, rec(text="ok"))
    assert grade_series_deterministic(tmp_path, {"p/s/c": sc}) == 1
    f = _det_file(tmp_path)
    data = json.loads(f.read_text(encoding="utf-8"))
    del data["answer_sha"]
    f.write_text(json.dumps(data), encoding="utf-8")
    os.utime(record, (1_000_000, 1_000_000))
    os.utime(f, (2_000_000, 2_000_000))
    assert grade_series_deterministic(tmp_path, {"p/s/c": sc}) == 0
    os.utime(record, (3_000_000, 3_000_000))
    assert grade_series_deterministic(tmp_path, {"p/s/c": sc}) == 1
