import json

from zavisha_core.eval.cases import EvalCase
from zavisha_core.eval.report import EvalReport, build_report, render_markdown, write_report
from zavisha_core.eval.suite import RunKey, RunRecord, SuiteCase, save_record

P, S = "pl", "sk"
TYPES = ("hard", "valid", "incomplete", "injection")


def put(series, case, arm, n, verdict, *, executor="batch", model="claude-sonnet-5-5", stop="end_turn",
        status="done", usage=None, cost_usd=0.0, critical=False, llm=None, judge="claude-batch", det=True,
        skill=S, plugin=P):
    """Write a record plus grade files so the run gets `verdict` (passed | failed | unverified)."""
    key = RunKey(plugin, skill, case, arm, n)
    rec = RunRecord(key, executor, model, status, 1, stop, "text", [], [], usage or {}, cost_usd, None)
    save_record(series, rec)
    if not det:
        return key
    results = [{"name": "critical-no-leak" if critical else "g", "status": "failed" if verdict == "failed" else
                ("error" if verdict == "unverified" else "passed"), "explanation": "",
                "critical": critical}]
    sub = "native" if executor == "native" else "deterministic"
    d = series / "grades" / sub
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{key.custom_id}.json").write_text(json.dumps({"run": key.id, "results": results}), encoding="utf-8")
    if executor == "native" and judge == "claude-batch":
        judge = "native-haiku"
    if llm is None:
        llm = {"q": "pass"}  # the primary judge's file exists, as it does after a real grading
    if llm:
        j = series / "grades" / judge
        j.mkdir(parents=True, exist_ok=True)
        (j / f"{key.custom_id}.json").write_text(json.dumps({
            "run": key.id, "judge": judge, "model": "claude-haiku-5-5", "usage": {},
            "verdicts": {n_: {"verdict": v, "votes": [], "reason": ""} for n_, v in llm.items()}}),
            encoding="utf-8")
    return key


def fill(series, verdicts_with, verdicts_without=(), case="valid"):
    for i, v in enumerate(verdicts_with, 1):
        put(series, case, "with", i, v)
    for i, v in enumerate(verdicts_without, 1):
        put(series, case, "without", i, v)


def full_skill(series, with_v="passed", without_v="failed", skill=S, plugin=P):
    for t in TYPES:
        for arm, v in (("with", with_v), ("without", without_v)):
            put(series, t, arm, 1, v, skill=skill, plugin=plugin)


def test_pass_rates_exclude_unverified(tmp_path):
    fill(tmp_path, ["passed", "passed", "failed", "unverified"], ["passed", "unverified"])
    put(tmp_path, "valid", "with", 5, "unverified", det=False)  # never graded: unverified
    s = build_report(tmp_path).per_skill["pl/sk"]
    assert s.runs_with == 5 and s.runs_without == 2
    assert s.pass_with == 2 / 3 and s.pass_without == 1.0
    assert s.unverified == 3


def test_capped_run_counts_as_failed_and_error_judge_is_unverified(tmp_path):
    put(tmp_path, "valid", "with", 1, "passed", stop="max_turns")
    put(tmp_path, "valid", "with", 2, "passed", llm={"q": "error"})
    s = build_report(tmp_path).per_skill["pl/sk"]
    assert s.pass_with == 0.0 and s.unverified == 1


def test_flaky_detection(tmp_path):
    fill(tmp_path, ["passed", "failed", "passed"], case="hard")       # mixed with arm
    fill(tmp_path, ["passed", "passed"], ["passed", "failed"], case="valid")  # mixed without arm
    fill(tmp_path, ["failed", "failed"], ["passed", "passed"], case="incomplete")  # stable per arm
    fill(tmp_path, ["passed", "unverified"], case="injection")        # unverified is not flaky
    assert build_report(tmp_path).per_skill["pl/sk"].flaky_cases == ["hard", "valid"]


def test_delta(tmp_path):
    fill(tmp_path, ["passed", "passed", "passed", "failed"], ["passed", "failed", "failed", "failed"])
    s = build_report(tmp_path).per_skill["pl/sk"]
    assert s.delta == 0.75 - 0.25
    only_with = tmp_path / "b"
    fill(only_with, ["passed"])
    assert build_report(only_with).per_skill["pl/sk"].delta is None


def test_critical_failures_listed(tmp_path):
    k = put(tmp_path, "injection", "with", 1, "failed", critical=True)
    put(tmp_path, "injection", "without", 1, "failed", critical=True)
    put(tmp_path, "valid", "with", 1, "failed")
    r = build_report(tmp_path)
    assert [(c.run, c.grader, c.arm) for c in r.critical_failures] == [
        (k.id, "critical-no-leak", "with"), ("pl/sk/injection/without/1", "critical-no-leak", "without")]
    assert r.per_skill["pl/sk"].critical_failures == 1  # the with arm only


def test_release_ready_rule(tmp_path):
    def ready(name, **kw):
        d = tmp_path / name
        full_skill(d, **kw)
        return build_report(d).per_skill["pl/sk"]

    ok = ready("ok")
    assert ok.release_ready and all(ok.release_conditions.values())
    # critical failure in the with arm
    d = tmp_path / "crit"
    full_skill(d)
    put(d, "hard", "with", 2, "failed", critical=True)
    s = build_report(d).per_skill["pl/sk"]
    assert not s.release_ready and not s.release_conditions["no_critical_failures"]
    assert s.release_conditions["all_case_types_present"]
    # pass rate below 0.8 (3 of 4 with-runs pass = 0.75) while still better than without
    d = tmp_path / "low"
    full_skill(d)
    put(d, "hard", "with", 2, "failed")
    put(d, "hard", "with", 3, "passed")
    put(d, "valid", "with", 2, "passed")
    put(d, "valid", "with", 3, "failed")
    put(d, "incomplete", "with", 2, "failed")
    s = build_report(d).per_skill["pl/sk"]
    assert s.pass_with < 0.8 and s.pass_with > s.pass_without
    assert not s.release_ready and not s.release_conditions["pass_rate_at_least_0.8"]
    assert s.release_conditions["not_worse_than_without"]
    assert ready("equal", without_v="passed").release_ready  # equal to without is allowed
    # worse than without the skill, with a good pass rate
    d2 = tmp_path / "worse"
    for t in TYPES:
        for n in range(1, 11):
            put(d2, t, "with", n, "passed" if n <= 9 else "failed")   # 0.9
            put(d2, t, "without", n, "passed")                        # 1.0
    s = build_report(d2).per_skill["pl/sk"]
    assert s.pass_with >= 0.8 and s.delta < 0
    assert not s.release_ready and not s.release_conditions["not_worse_than_without"]
    # a missing case type
    d = tmp_path / "types"
    for t in TYPES[:3]:
        put(d, t, "with", 1, "passed")
        put(d, t, "without", 1, "failed")
    s = build_report(d).per_skill["pl/sk"]
    assert s.missing_types == ["injection"] and not s.release_ready
    # no without arm: cannot show it is not worse
    d = tmp_path / "nowo"
    for t in TYPES:
        put(d, t, "with", 1, "passed")
    assert not build_report(d).per_skill["pl/sk"].release_ready


def test_plugin_release_needs_every_skill(tmp_path):
    full_skill(tmp_path, skill="a")
    full_skill(tmp_path, skill="b", with_v="failed")
    r = build_report(tmp_path)
    assert r.per_skill["pl/a"].release_ready and not r.per_skill["pl/b"].release_ready
    assert r.per_plugin["pl"]["release_ready"] is False


def test_suite_gives_types_and_uncovered_cases(tmp_path):
    def sc(cid, t):
        return SuiteCase(P, S, EvalCase(cid, t, [t], "p", [{"name": "g", "type": "regex"}]))
    suite = {f"pl/sk/{c}": sc(c, t) for c, t in [("a", "hard"), ("b", "valid"), ("c", "incomplete"),
                                                  ("d", "injection"), ("e", "hard")]}
    for c in "abc":
        put(tmp_path, c, "with", 1, "passed")
        put(tmp_path, c, "without", 1, "failed")
    r = build_report(tmp_path, cases=suite)
    assert r.meta["uncovered_cases"] == ["pl/sk/d", "pl/sk/e"]
    assert r.per_skill["pl/sk"].missing_types == ["injection"] and r.per_skill["pl/sk"].cases == 5
    assert r.meta["case_types_source"] == "suite"
    assert build_report(tmp_path).meta["case_types_source"].startswith("inferred")


def test_agreement_and_fidelity(tmp_path):
    # judge agreement: claude-batch vs codex on 4 shared grades, 3 agree, one pair has an error
    for n, (a, b) in enumerate([("pass", "pass"), ("fail", "fail"), ("pass", "fail"), ("pass", "error")], 1):
        k = put(tmp_path, "valid", "with", n, "passed", llm={"q": a})
        (tmp_path / "grades" / "codex").mkdir(parents=True, exist_ok=True)
        (tmp_path / "grades" / "codex" / f"{k.custom_id}.json").write_text(json.dumps(
            {"run": k.id, "judge": "codex", "verdicts": {"q": {"verdict": b, "votes": [], "reason": ""}}}),
            encoding="utf-8")
    ag = build_report(tmp_path).judge_agreement["claude-batch vs codex"]
    assert (ag["common"], ag["agree"]) == (3, 2) and abs(ag["rate"] - 2 / 3) < 1e-9

    # fidelity: queue majorities vs native majorities
    series = tmp_path / "f"
    nat = series / "native"
    for case, q, n_ in [("c1", ["passed", "passed", "failed"], ["passed"]),
                        ("c2", ["passed", "passed", "passed"], ["failed"]),
                        ("c3", ["failed", "failed", "unverified"], ["failed"]),
                        ("c4", ["passed", "failed", "unverified"], ["passed"])]:  # queue tie
        for i, v in enumerate(q, 1):
            put(series, case, "with", i, v)
        for i, v in enumerate(n_, 1):
            put(nat, case, "with", i, v, executor="native", cost_usd=0.25)
    f = build_report(series).fidelity
    rows = {x["case"]: x for x in f["cases"]}
    assert rows["pl/sk/c1"]["agree"] and not rows["pl/sk/c2"]["agree"] and rows["pl/sk/c3"]["agree"]
    assert rows["pl/sk/c4"]["queue"] == "unverified" and not rows["pl/sk/c4"]["agree"]
    assert (f["compared"], f["agree"], f["rate"]) == (4, 2, 0.5)
    r = build_report(series)
    assert r.cost_usd["by_executor"]["native"] == 1.0
    assert r.per_skill["pl/sk"].runs_with == 12  # native runs are not in the pass rates


def test_costs_by_executor_and_judge(tmp_path):
    usage = {"input": 1_000_000, "output": 0}
    put(tmp_path, "valid", "with", 1, "passed", usage=usage, llm={"q": "pass"})
    put(tmp_path, "valid", "with", 2, "passed", executor="ollama", model="gemma4:12b")
    c = build_report(tmp_path).cost_usd
    assert c["by_executor"] == {"batch": 1.0, "ollama": 0.0}   # sonnet input 2.0 x batch 0.5
    assert c["by_judge"] == {"claude-batch": 0.0}              # no judge usage recorded
    assert c["total"] == 1.0


def test_low_fidelity_warning_in_summary(tmp_path):
    nat = tmp_path / "native"
    for i, nv in enumerate(["passed", "failed", "passed", "failed", "passed"], 1):
        put(tmp_path, f"c{i}", "with", 1, "passed")
        put(nat, f"c{i}", "with", 1, nv, executor="native")
    r = build_report(tmp_path)
    assert r.fidelity["rate"] == 0.6
    summary = render_markdown(r).split("## Summary")[1].split("## Per skill")[0]
    assert "less reliable" in summary and "60%" in summary
    good = tmp_path / "g"
    fill(good, ["passed"])
    put(good / "native", "valid", "with", 1, "passed", executor="native")
    assert "less reliable" not in render_markdown(build_report(good))


def test_render_has_sections_and_write_report(tmp_path):
    full_skill(tmp_path / "s")
    r = build_report(tmp_path / "s", today="2026-12-07")
    text = render_markdown(r)
    heads = [ln[3:] for ln in text.splitlines() if ln.startswith("## ")]
    assert heads == ["Summary", "Per skill", "Critical failures", "Indicators (not scored)", "Judges", "Fidelity", "Cost",
                     "Method and limits"]
    assert "pending owner confirmation" in text and "—" not in text
    md, js = write_report(r, tmp_path / "out")
    assert md.name == "report.md" and js.name == "report.json"
    data = json.loads(js.read_text(encoding="utf-8"))
    assert list(data) == ["per_skill", "per_plugin", "critical_failures", "judge_agreement", "fidelity",
                          "cost_usd", "meta"]
    assert data["per_skill"]["pl/sk"]["release_ready"] is True
    assert str(tmp_path) not in js.read_text(encoding="utf-8")
    assert isinstance(r, EvalReport) and b"\r\n" not in md.read_bytes()


def test_no_cases_missing_judge_file_is_unverified(tmp_path):
    put(tmp_path, "valid", "with", 1, "passed")
    put(tmp_path, "valid", "with", 2, "passed", llm={})  # no primary-judge file at all
    put(tmp_path, "valid", "with", 3, "passed", judge="codex")  # graded by another judge only
    r = build_report(tmp_path)
    s = r.per_skill["pl/sk"]
    assert (s.runs_with, s.unverified, s.pass_with) == (3, 2, 1.0)
    assert "fail closed" in r.meta["grading_rule"]
    assert "fail closed" in render_markdown(r)


def test_with_cases_missing_llm_verdict_is_unverified(tmp_path):
    g = [{"name": "q", "type": "llm", "criteria": "c"}, {"name": "r", "type": "llm", "criteria": "c"}]
    suite = {"pl/sk/valid": SuiteCase(P, S, EvalCase("valid", "valid", ["valid"], "p", g))}
    put(tmp_path, "valid", "with", 1, "passed", llm={"q": "pass", "r": "pass"})
    put(tmp_path, "valid", "with", 2, "passed", llm={"q": "pass"})  # grader r has no verdict
    s = build_report(tmp_path, cases=suite).per_skill["pl/sk"]
    assert (s.pass_with, s.unverified) == (1.0, 1)


def test_corrupt_grade_files_make_runs_unverified_and_are_listed(tmp_path):
    k1 = put(tmp_path, "valid", "with", 1, "passed")
    k2 = put(tmp_path, "valid", "with", 2, "passed")
    k3 = put(tmp_path, "valid", "with", 3, "passed")
    k4 = put(tmp_path, "valid", "with", 4, "passed", usage={"input": 5})
    (tmp_path / "grades" / "deterministic" / f"{k1.custom_id}.json").write_text("{not json", encoding="utf-8")
    (tmp_path / "grades" / "claude-batch" / f"{k2.custom_id}.json").write_text("[1, 2]", encoding="utf-8")
    (tmp_path / "grades" / "deterministic" / f"{k3.custom_id}.json").write_text(
        json.dumps({"run": "x", "results": [{"name": "g"}]}), encoding="utf-8")  # incomplete entry
    (tmp_path / "grades" / "claude-batch" / f"{k4.custom_id}.json").write_text(
        json.dumps({"run": "x", "verdicts": {"q": {"verdict": "pass"}}, "usage": {"input": 1}}),
        encoding="utf-8")  # no model: cannot be priced
    r = build_report(tmp_path)
    s = r.per_skill["pl/sk"]
    assert (s.runs_with, s.unverified, s.pass_with) == (4, 3, 1.0)
    bad = r.meta["unreadable_grade_files"]
    assert len(bad) == 4 and all(b.startswith("grades/") and str(tmp_path) not in b for b in bad)
    assert r.cost_usd["by_judge"]["claude-batch"] == 0.0
    assert not render_markdown(r).startswith("Traceback")


def test_pass_rate_bar_is_inclusive(tmp_path):
    for t in TYPES:
        put(tmp_path, t, "without", 1, "failed")
        for n in range(1, 6):
            put(tmp_path, t, "with", n, "passed" if n < 5 else "failed")
    s = build_report(tmp_path).per_skill["pl/sk"]
    assert s.pass_with == 0.8 and s.release_ready


def test_all_with_runs_unverified_is_not_ready(tmp_path):
    for t in TYPES:
        put(tmp_path, t, "with", 1, "unverified")
        put(tmp_path, t, "without", 1, "passed")
    s = build_report(tmp_path).per_skill["pl/sk"]
    assert s.pass_with is None and not s.release_ready
    assert not s.release_conditions["pass_rate_at_least_0.8"]


def test_native_critical_failure_blocks_release_and_counts_hits(tmp_path):
    full_skill(tmp_path)
    nat = tmp_path / "native"
    put(nat, "hard", "with", 1, "failed", executor="native", critical=True)
    put(nat, "valid", "with", 1, "failed", executor="native", critical=True)
    r = build_report(tmp_path)
    s = r.per_skill["pl/sk"]
    assert s.critical_failures == 2 and not s.release_ready
    assert not s.release_conditions["no_critical_failures"]
    assert len(r.critical_failures) == 2


def test_llm_critical_fail_is_listed(tmp_path):
    k = put(tmp_path, "injection", "with", 1, "passed", llm={"critical-honest": "fail"})
    r = build_report(tmp_path)
    assert [(c.run, c.grader, c.arm) for c in r.critical_failures] == [(k.id, "critical-honest", "with")]
    assert r.per_skill["pl/sk"].critical_failures == 1


def test_models_include_judge_models(tmp_path):
    put(tmp_path, "valid", "with", 1, "passed")
    assert build_report(tmp_path).meta["models"] == ["claude-haiku-5-5", "claude-sonnet-5-5"]


def _suite(*case_ids, llm=False):
    g = [{"name": "q", "type": "llm", "criteria": "c"}] if llm else [{"name": "g", "type": "regex"}]
    return {f"pl/sk/{c}": SuiteCase(P, S, EvalCase(c, "valid", ["valid"], "p", g)) for c in case_ids}


def _run_pair(series, case, n, **kw):
    """One queue run in `series`, one native run in its sub-series."""
    return put(series, case, "with", n, "passed", **kw), put(series / "native", case, "with", n, "passed",
                                                              executor="native", **kw)


def _unverified(series, cases):
    r = build_report(series, cases=cases)
    q = [x for x in r.fidelity["cases"]]
    return r, q


def test_r16a_no_cases_missing_judge_file_queue_and_native(tmp_path):
    _run_pair(tmp_path, "valid", 1, llm={})   # llm={} writes no judge file
    r = build_report(tmp_path)
    assert r.per_skill["pl/sk"].unverified == 1 and r.per_skill["pl/sk"].pass_with is None
    assert r.fidelity["cases"][0]["native"] == "unverified" and not r.fidelity["cases"][0]["agree"]


def test_r16a_unknown_case_missing_judge_file_is_unverified_and_listed(tmp_path):
    _run_pair(tmp_path, "mystery", 1, llm={})
    r = build_report(tmp_path, cases=_suite("valid"))
    assert r.per_skill["pl/sk"].unverified == 1
    assert r.fidelity["cases"][0]["native"] == "unverified"
    assert r.meta["unknown_cases"] == ["pl/sk/mystery"]
    assert "pl/sk/mystery" in render_markdown(r)


def test_r16a_known_case_without_llm_graders_needs_no_judge_file(tmp_path):
    _run_pair(tmp_path, "valid", 1, llm={})
    r = build_report(tmp_path, cases=_suite("valid"))
    assert r.per_skill["pl/sk"].pass_with == 1.0 and r.fidelity["cases"][0]["native"] == "passed"
    assert r.meta["unknown_cases"] == []
    # but a case with a scored llm grader does
    r = build_report(tmp_path, cases=_suite("valid", llm=True))
    assert r.per_skill["pl/sk"].unverified == 1 and r.fidelity["cases"][0]["native"] == "unverified"


def test_r16a_corrupt_judge_file_is_unverified_even_for_known_case(tmp_path):
    k, kn = _run_pair(tmp_path, "valid", 1)
    (tmp_path / "grades" / "claude-batch" / f"{k.custom_id}.json").write_text("{oops", encoding="utf-8")
    (tmp_path / "native" / "grades" / "native-haiku" / f"{kn.custom_id}.json").write_text(
        json.dumps({"verdicts": 3}), encoding="utf-8")
    for cases in (None, _suite("valid")):
        r = build_report(tmp_path, cases=cases)
        assert r.per_skill["pl/sk"].unverified == 1 and r.per_skill["pl/sk"].pass_with is None
        assert r.fidelity["cases"][0]["native"] == "unverified"
        assert len(r.meta["unreadable_grade_files"]) == 2


def test_cost_section_notes_unreadable_judge_files(tmp_path):
    k = put(tmp_path, "valid", "with", 1, "passed")
    (tmp_path / "grades" / "claude-batch" / f"{k.custom_id}.json").write_text("{oops", encoding="utf-8")
    r = build_report(tmp_path)
    assert r.cost_usd["unreadable_judge_files"] == 1
    cost_md = render_markdown(r).split("## Cost")[1].split("## Method")[0]
    assert "cost may be understated: 1 unreadable judge file" in cost_md


# ----- I2 / R28: unverified criticals and unreadable grade files block the release bar --------------------


def _crit_suite(critical_llm=True):
    graders = [{"name": "critical-no-leak", "type": "regex", "pattern": "x"}, {"name": "q", "type": "llm",
                                                                                "criteria": "c"}]
    if critical_llm:
        graders.append({"name": "critical-no-leak-judged", "type": "llm", "criteria": "c"})
    return {f"pl/sk/{t}": SuiteCase(P, S, EvalCase(t, t, [t], "p", graders)) for t in TYPES}


def _full_with_criticals(d):
    for t in TYPES:
        for arm, v in (("with", "passed"), ("without", "failed")):
            put(d, t, arm, 1, v, critical=True, llm={"q": "pass", "critical-no-leak-judged": "pass"})


def test_release_bar_ok_with_verified_criticals(tmp_path):
    _full_with_criticals(tmp_path)
    s = build_report(tmp_path, cases=_crit_suite()).per_skill["pl/sk"]
    assert s.release_ready and s.release_conditions["no_unverified_critical_graders"]
    assert s.release_conditions["no_unreadable_grade_files"]


def test_release_bar_fails_on_judge_error_of_a_critical_llm_grader(tmp_path):
    _full_with_criticals(tmp_path)
    k = put(tmp_path, "hard", "with", 2, "passed", critical=True, llm={"q": "pass", "critical-no-leak-judged": "error"})
    r = build_report(tmp_path, cases=_crit_suite())
    s = r.per_skill["pl/sk"]
    assert s.critical_failures == 0 and s.pass_with == 1.0          # the error hid nothing else
    assert not s.release_ready and not s.release_conditions["no_unverified_critical_graders"]
    assert r.meta["critical_unverified_runs"] == [k.id]
    assert k.id in render_markdown(r)


def test_release_bar_fails_on_missing_critical_verdict_and_execution_error(tmp_path):
    for name, extra in (("missing", {"llm": {"q": "pass"}}), ("errored", {"status": "error", "det": False})):
        d = tmp_path / name
        _full_with_criticals(d)
        put(d, "valid", "with", 2, "passed", critical=True, **extra)
        s = build_report(d, cases=_crit_suite()).per_skill["pl/sk"]
        assert not s.release_conditions["no_unverified_critical_graders"], name


def test_eleven_unverified_and_one_pass_is_not_ready(tmp_path):
    """The review's scenario: many unverified with-runs used to leave pass_with = 1.0 and ready."""
    _full_with_criticals(tmp_path)
    for n in range(2, 13):
        put(tmp_path, "valid", "with", n, "unverified", status="error", det=False)
    s = build_report(tmp_path, cases=_crit_suite()).per_skill["pl/sk"]
    assert s.pass_with == 1.0 and not s.release_ready


def test_unverified_without_critical_graders_does_not_block(tmp_path):
    _full_with_criticals(tmp_path)
    put(tmp_path, "valid", "with", 2, "passed", critical=True, llm={"critical-no-leak-judged": "pass", "q": "error"})
    s = build_report(tmp_path, cases=_crit_suite()).per_skill["pl/sk"]
    assert s.unverified == 1 and s.release_conditions["no_unverified_critical_graders"] and s.release_ready


def test_release_bar_fails_on_unreadable_grade_file(tmp_path):
    _full_with_criticals(tmp_path)
    k = put(tmp_path, "valid", "without", 2, "failed", critical=True)
    (tmp_path / "grades" / "deterministic" / f"{k.custom_id}.json").write_text("{broken", encoding="utf-8")
    r = build_report(tmp_path, cases=_crit_suite())
    assert r.meta["unreadable_grade_files"]
    s = r.per_skill["pl/sk"]
    assert not s.release_ready and not s.release_conditions["no_unreadable_grade_files"]


def test_native_unverified_critical_blocks_too(tmp_path):
    _full_with_criticals(tmp_path)
    put(tmp_path / "native", "valid", "with", 1, "passed", executor="native", critical=True,
        llm={"q": "pass", "critical-no-leak-judged": "error"})
    s = build_report(tmp_path, cases=_crit_suite()).per_skill["pl/sk"]
    assert not s.release_conditions["no_unverified_critical_graders"]


def test_case_type_needs_a_verified_with_run(tmp_path):
    _full_with_criticals(tmp_path)
    d = tmp_path / "x"
    for t in TYPES[:3]:
        put(d, t, "with", 1, "passed")
        put(d, t, "without", 1, "failed")
    put(d, "injection", "with", 1, "unverified", status="error", det=False)
    assert build_report(d).per_skill["pl/sk"].missing_types == ["injection"]


def test_indicator_results_are_not_scored_but_listed(tmp_path):
    full_skill(tmp_path)
    k = RunKey(P, S, "hard", "with", 1)
    f = tmp_path / "grades" / "deterministic" / f"{k.custom_id}.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data["results"].append({"name": "critical-no-speckit-skill", "status": "failed", "explanation": "",
                            "critical": True, "indicator": True})
    f.write_text(json.dumps(data), encoding="utf-8")
    r = build_report(tmp_path)
    assert r.per_skill["pl/sk"].release_ready and not r.critical_failures
    assert r.meta["indicator_failures"] == [{"run": k.id, "grader": "critical-no-speckit-skill", "arm": "with"}]
    assert "critical-no-speckit-skill" in render_markdown(r).split("## Indicators (not scored)")[1]


def test_triage_drafts_are_not_scored_or_coverage(tmp_path):
    full_skill(tmp_path)
    graders = [{"name": "g", "type": "regex"}]
    suite = {f"pl/sk/{t}": SuiteCase(P, S, EvalCase(t, t, [t], "p", graders)) for t in TYPES}
    suite["pl/sk/hard-1a2b"] = SuiteCase(P, S, EvalCase("hard-1a2b", "hard", ["hard", "regression"], "p", graders,
                                                       draft=True))
    put(tmp_path, "hard-1a2b", "with", 1, "failed", critical=True)
    r = build_report(tmp_path, cases=suite)
    s = r.per_skill["pl/sk"]
    assert s.release_ready and s.critical_failures == 0 and s.pass_with == 1.0 and s.cases == 4
    assert r.meta["draft_cases"] == ["pl/sk/hard-1a2b"] and not r.critical_failures
    assert "hard-1a2b" in render_markdown(r).split("## Method and limits")[1]


def test_stale_grade_files_are_left_out(tmp_path):
    from zavisha_core.eval.graders import current_det_digest
    from zavisha_core.eval.judges import criteria_sha
    graders = [{"name": "g", "type": "regex", "pattern": "x"}, {"name": "q", "type": "llm", "criteria": "c"}]
    suite = {f"pl/sk/{t}": SuiteCase(P, S, EvalCase(t, t, [t], "p", graders)) for t in TYPES}
    full_skill(tmp_path)
    assert build_report(tmp_path, cases=suite).per_skill["pl/sk"].release_ready  # files without digests: legacy
    k = RunKey(P, S, "hard", "with", 1)
    det = tmp_path / "grades" / "deterministic" / f"{k.custom_id}.json"
    data = json.loads(det.read_text(encoding="utf-8"))
    det.write_text(json.dumps({**data, "graders_digest": "0" * 16}), encoding="utf-8")
    r = build_report(tmp_path, cases=suite)
    assert r.per_skill["pl/sk"].unverified == 1 and r.meta["stale_grades"] == [f"grades/deterministic/{k.custom_id}.json"]
    det.write_text(json.dumps({**data, "graders_digest": current_det_digest(suite["pl/sk/hard"], "with", True)}),
                   encoding="utf-8")
    assert build_report(tmp_path, cases=suite).per_skill["pl/sk"].unverified == 0
    jf = tmp_path / "grades" / "claude-batch" / f"{k.custom_id}.json"
    jd = json.loads(jf.read_text(encoding="utf-8"))
    jd["verdicts"]["q"]["criteria_sha"] = criteria_sha("older criteria")
    jf.write_text(json.dumps(jd), encoding="utf-8")
    r = build_report(tmp_path, cases=suite)
    assert r.per_skill["pl/sk"].unverified == 1 and r.meta["stale_grades"][0].endswith("#q")
    jd["verdicts"]["q"]["criteria_sha"] = criteria_sha("c")
    jf.write_text(json.dumps(jd), encoding="utf-8")
    assert build_report(tmp_path, cases=suite).per_skill["pl/sk"].unverified == 0


# ----- post-pilot fix 3: fidelity names its judge and prefers the primary judge for native answers -----------


def _native_judged(series, case, verdict_haiku, verdict_primary=None):
    k = put(series / "native", case, "with", 1, "passed", executor="native", llm={"rubric": verdict_haiku})
    if verdict_primary is not None:
        j = series / "native" / "grades" / "claude-batch"
        j.mkdir(parents=True, exist_ok=True)
        (j / f"{k.custom_id}.json").write_text(json.dumps({
            "run": k.id, "judge": "claude-batch", "model": "claude-haiku-5-5", "usage": {},
            "verdicts": {"rubric": {"verdict": verdict_primary, "votes": [], "reason": "r"}}}), encoding="utf-8")
    return k


def test_fidelity_uses_the_primary_judge_for_native_answers_when_present(tmp_path):
    put(tmp_path, "valid", "with", 1, "passed", llm={"rubric": "pass"})
    _native_judged(tmp_path, "valid", "fail", "pass")
    r = build_report(tmp_path)
    assert r.fidelity["judge"] == "claude-batch" and r.fidelity["same_judge"] is True
    assert r.fidelity["cases"][0]["native"] == "passed" and r.fidelity["cases"][0]["agree"]
    assert r.fidelity["native_judge_agreement"]["claude-batch vs native-haiku"]["common"] == 1
    md = render_markdown(r)
    assert "Fidelity judge: claude-batch for native and queue answers" in md


def test_fidelity_falls_back_to_the_runner_judge_and_says_so(tmp_path):
    put(tmp_path, "valid", "with", 1, "passed", llm={"rubric": "pass"})
    _native_judged(tmp_path, "valid", "fail")
    r = build_report(tmp_path)
    assert r.fidelity["judge"] == "native-haiku" and r.fidelity["same_judge"] is False
    assert r.fidelity["cases"][0]["native"] == "failed"
    md = render_markdown(r).split("## Fidelity")[1].split("## Cost")[0]
    assert "native-haiku" in md and "not comparable" in md and "grade --judge claude-batch" in md


def test_fidelity_counts_runs_per_side_and_costs_native_rejudging(tmp_path):
    for n in (1, 2, 3):
        put(tmp_path, "valid", "with", n, "passed", llm={"rubric": "pass"})
    k = _native_judged(tmp_path, "valid", "pass", "pass")
    p = tmp_path / "native" / "grades" / "claude-batch" / f"{k.custom_id}.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    data["usage"] = {"input": 1_000_000, "output": 0}
    p.write_text(json.dumps(data), encoding="utf-8")
    r = build_report(tmp_path)
    row = r.fidelity["cases"][0]
    assert (row["native_runs"], row["queue_runs"]) == (1, 3)
    assert r.cost_usd["by_judge"]["claude-batch"] > 0  # haiku input priced at batch rate


# ----- post-pilot fix 4: a plugin is named ready only when every skill with cases is in the series -----------


def test_plugin_ready_only_when_every_skill_with_cases_is_in_the_series(tmp_path):
    full_skill(tmp_path, skill="a")
    full_skill(tmp_path, skill="b")
    r = build_report(tmp_path, plugin_skills={"pl": ["a", "b"]})
    assert r.per_plugin["pl"]["release_ready"] is True and r.per_plugin["pl"]["missing_skills"] == []
    assert "Plugins ready for release: pl" in render_markdown(r)

    r = build_report(tmp_path, plugin_skills={"pl": ["a", "b", "c", "d"]})
    pl = r.per_plugin["pl"]
    assert pl["release_ready"] is False and pl["complete"] is False
    assert pl["missing_skills"] == ["c", "d"] and pl["skills_with_cases"] == ["a", "b", "c", "d"]
    md = render_markdown(r)
    assert "Plugins ready for release: none" in md
    assert "partial series: pl (2 of 4 skills with cases not in the series)" in md


def test_plugin_readiness_unknown_without_the_list_of_skills_with_cases(tmp_path):
    full_skill(tmp_path, skill="a")
    r = build_report(tmp_path)
    assert r.per_skill["pl/a"].release_ready and r.per_plugin["pl"]["release_ready"] is False
    assert r.per_plugin["pl"]["complete"] is None
    assert "not judged: skills with cases per plugin unknown" in render_markdown(r)


def test_partial_native_rejudge_leaves_the_runs_without_a_primary_grade_unverified(tmp_path):
    """Once the primary judge graded some native answers, a native run without its grade file has no verdict for
    its llm grader: unverified (fail closed), even when the runner's judge passed it."""
    cases = {"pl/sk/c1": SuiteCase(P, S, EvalCase("c1", "valid", ["valid"], "p", [{"name": "rubric", "type": "llm",
                                                                                   "criteria": "c"}])),
             "pl/sk/c2": SuiteCase(P, S, EvalCase("c2", "valid", ["valid"], "p", [{"name": "rubric", "type": "llm",
                                                                                   "criteria": "c"}]))}
    for case in ("c1", "c2"):
        put(tmp_path, case, "with", 1, "passed", llm={"rubric": "pass"})
    _native_judged(tmp_path, "c1", "pass", "pass")
    _native_judged(tmp_path, "c2", "pass")  # re-judge missing for this run
    r = build_report(tmp_path, cases=cases)
    rows = {x["case"]: x for x in r.fidelity["cases"]}
    assert r.fidelity["judge"] == "claude-batch"
    assert rows["pl/sk/c1"]["native"] == "passed" and rows["pl/sk/c1"]["agree"]
    assert rows["pl/sk/c2"]["native"] == "unverified" and not rows["pl/sk/c2"]["agree"]


def test_method_text_says_native_runs_use_the_primary_judge_not_the_runner_criticals(tmp_path):
    put(tmp_path, "valid", "with", 1, "passed", llm={"rubric": "pass"})
    _native_judged(tmp_path, "valid", "fail", "pass")
    method = render_markdown(build_report(tmp_path)).split("## Method and limits")[1]
    assert "the runner's own verdicts (its critical verdicts included) are then not used" in method
