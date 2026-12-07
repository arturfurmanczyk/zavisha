import json
import shutil

import pytest

from zavisha_core.eval.cases import EvalCase
from zavisha_core.eval.graders import (GraderResult, grade_regex, grade_series_deterministic, grade_tool_used,
                                       record_verdict, run_verdict, scored_graders)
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
    assert [g["name"] for g in scored_graders(gs, "without")] == ["a"]
    assert len(scored_graders(gs, "with")) == 2
    assert len(scored_graders(gs[1:], "without")) == 1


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
