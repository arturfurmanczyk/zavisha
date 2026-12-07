import json
from pathlib import Path

import pytest

from fakes.fake_batches import FakeBatchClient, succeeded
from zavisha_core.eval.batch_exec import run_series
from zavisha_core.eval.budget import (BudgetRequired, cost, estimate_series, judge_request_estimate, load_prices,
                                      make_guard, per_request_estimate, spent)
from zavisha_core.eval.cases import EvalCase
from zavisha_core.eval.suite import RunKey, SuiteCase, load_records

PRICES = load_prices()
SONNET, HAIKU = "claude-sonnet-5-5", "claude-haiku-5-5"
ONE_M = {"input_tokens": 1_000_000, "output_tokens": 1_000_000,
         "cache_creation_input_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def test_prices_file_has_source_and_unknown_model_raises():
    assert PRICES["batch_factor"] == 0.5 and PRICES["source"].startswith("https://") and PRICES["checked"]
    with pytest.raises(ValueError, match="no-such-model"):
        cost(ONE_M, "no-such-model", PRICES, batch=False)
    assert issubclass(BudgetRequired, Exception)


def test_batch_is_half_price():
    usage = {"input_tokens": 1_000_000, "output_tokens": 1_000_000}
    assert cost(usage, SONNET, PRICES, batch=False) == pytest.approx(12.0)
    assert cost(usage, SONNET, PRICES, batch=True) == pytest.approx(6.0)
    assert cost(usage, HAIKU, PRICES, batch=True) == pytest.approx(0.3)


def test_cache_tokens_priced_separately():
    assert cost({"cache_creation_input_tokens": 1_000_000}, SONNET, PRICES, batch=False) == pytest.approx(2.5)
    assert cost({"cache_read_input_tokens": 1_000_000}, SONNET, PRICES, batch=False) == pytest.approx(0.1)
    assert cost(ONE_M, SONNET, PRICES, batch=False) == pytest.approx(2 + 10 + 2.5 + 0.1)
    assert cost({}, SONNET, PRICES, batch=True) == 0.0


def _case() -> SuiteCase:
    return SuiteCase("demo", "extract-terms", EvalCase("c1", "valid", ["valid"], "List the terms.",
                                                       [{"name": "g", "type": "regex"}], Path("."),
                                                       6, ["Read", "Glob", "Grep", "Skill"]))


@pytest.fixture
def plugins(tmp_path):
    root = tmp_path / "plugins"
    _write(root / "demo" / "skills" / "extract-terms" / "SKILL.md",
           "---\nname: extract-terms\ndescription: Extract domain terms.\n---\n\n# Extract terms\n")
    _write(root / "demo" / "references" / "notes.md", "alpha\n")
    return root


def _run_series_setup(plugins, usage1, usage2):
    case = _case()
    cases = {"demo/extract-terms/c1": case}
    keys = [RunKey("demo", "extract-terms", "c1", "with", 1)]
    tool = {"type": "tool_use", "id": "toolu_1", "name": "Read",
            "input": {"file_path": "C:/plugins/demo/references/notes.md"}}
    client = FakeBatchClient({keys[0].custom_id: [
        succeeded([tool], "tool_use", usage1),
        succeeded([{"type": "text", "text": "done", "citations": None}], "end_turn", usage2)]})
    return cases, keys, client


def test_estimate_from_series_usage(tmp_path, plugins):
    series = tmp_path / "series"
    assert per_request_estimate(series, SONNET, PRICES) == 0.02
    assert per_request_estimate(series, SONNET, PRICES, default_usd=0.5) == 0.5
    cases, keys, client = _run_series_setup(
        plugins, {"input_tokens": 1_000_000, "output_tokens": 0}, {"input_tokens": 0, "output_tokens": 1_000_000})
    run_series(series, cases, client, SONNET, keys, plugins, guard=lambda n: True, poll_s=0, sleep=lambda s: None)
    # batch: 1M input = 1.0, 1M output = 5.0; the most expensive request seen, not the mean (I3)
    assert per_request_estimate(series, SONNET, PRICES) == pytest.approx(5.0)
    rec = load_records(series)[keys[0].id]
    assert rec.turn_usage == [{"input": 1_000_000, "output": 0, "cache_write": 0, "cache_read": 0},
                              {"input": 0, "output": 1_000_000, "cache_write": 0, "cache_read": 0}]
    assert estimate_series(10, 3, 3.0) == pytest.approx(90.0)
    assert estimate_series(2, 2.5, 0.02) == pytest.approx(0.1)


def test_budget_stops_before_round_and_resumes(tmp_path, plugins):
    series = tmp_path / "series"
    cases, keys, client = _run_series_setup(
        plugins, {"input_tokens": 1_000_000, "output_tokens": 0}, {"input_tokens": 10, "output_tokens": 10})
    guard = make_guard(series, max_usd=1.2, estimate=lambda pending: 0.5 * len(pending))
    first = run_series(series, cases, client, SONNET, keys, plugins, guard=guard, poll_s=0, sleep=lambda s: None)
    assert first.budget_stopped is True
    assert len(client.created) == 1                       # round 2 was never sent
    assert spent(series) == pytest.approx(1.0)            # the amount already spent is on disk
    assert load_records(series)[keys[0].id].status == "pending"

    guard = make_guard(series, max_usd=5.0, estimate=lambda pending: 0.5 * len(pending))
    second = run_series(series, cases, client, SONNET, keys, plugins, guard=guard, poll_s=0, sleep=lambda s: None)
    assert second.budget_stopped is False
    assert len(client.created) == 2                       # one new batch only, no repeats
    assert load_records(series)[keys[0].id].status == "done"


def test_spent_survives_restart(tmp_path, plugins):
    series = tmp_path / "series"
    cases, keys, client = _run_series_setup(
        plugins, {"input_tokens": 1_000_000, "output_tokens": 0}, {"input_tokens": 0, "output_tokens": 1_000_000})
    run_series(series, cases, client, SONNET, keys, plugins, guard=lambda n: True, poll_s=0, sleep=lambda s: None)
    before = spent(series)
    assert before == pytest.approx(6.0)
    # paid judge money comes from applied judge round files (results[*].usage), never from grade files
    grade = {"run": keys[0].id, "verdicts": {}, "judge": "claude-batch", "model": HAIKU,
             "usage": {"input_tokens": 1_000_000, "output_tokens": 1_000_000}}
    for name in ("claude-batch", "codex", "ollama"):
        _write(series / "grades" / name / "rx.json", json.dumps({**grade, "judge": name}))
    assert spent(series) == pytest.approx(before)
    applied = {"batch_id": "b1", "judge": "claude-batch", "model": HAIKU, "applied": True, "votes": {"j1": "x"},
               "results": {"j1": {"text": "{}", "usage": {"input": 1_000_000, "output": 1_000_000}}}}
    _write(series / "judge_rounds" / "1.json", json.dumps(applied))
    assert spent(series) == pytest.approx(before + 0.3)   # a fresh call, nothing kept in memory
    # submitted but not applied: charged at its estimate until applied (C2), one vote of at least 6000 in
    _write(series / "judge_rounds" / "2.json", json.dumps({**applied, "batch_id": "b2", "applied": False}))
    assert spent(series) == pytest.approx(before + 0.3 + judge_request_estimate(HAIKU, PRICES))


def test_judge_cost_is_spent_once_applied_even_before_grade_files(tmp_path):
    from zavisha_core.eval.judges import ClaudeBatchJudge, JudgeItem

    class Crash(Exception):
        pass

    item = JudgeItem("r1__q", "criterion", "answer")
    from zavisha_core.eval.judges import _vote_id
    usage = {"input_tokens": 1_000_000, "output_tokens": 0}
    client = FakeBatchClient({_vote_id(item.id, v): [succeeded([{"type": "text", "text": "{}"}], usage=usage)]
                              for v in (1, 2, 3)})
    judge = ClaudeBatchJudge(client, model=HAIKU, votes=3, rounds_dir=tmp_path / "judge_rounds",
                             poll_s=0, sleep=lambda s: None)
    judge.grade([item])  # applied; grade_series would now write grade files (the crash window)
    assert spent(tmp_path, PRICES) == pytest.approx(3 * 0.05)


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-1.0"])
def test_bad_money_in_ledger_or_aggregate_is_rejected(tmp_path, bad):
    from zavisha_core.eval.native import aggregate_cost, ledger_path
    ledger_path(tmp_path).parent.mkdir(parents=True)
    ledger_path(tmp_path).write_text(
        '{"id": "a", "status": "started", "cap_usd": 1.0, "cases": null}\n'
        '{"id": "a", "status": "done", "cost_usd": ' + bad + '}\n', encoding="utf-8")
    with pytest.raises(ValueError):
        spent(tmp_path, PRICES)
    agg = tmp_path / "agg.json"
    agg.write_text('{"cases": [{"arms": {"with": [{"costUsd": ' + bad + ', "judgeCostUsd": 0}]}}]}',
                   encoding="utf-8")
    with pytest.raises(ValueError):
        aggregate_cost(agg)


def test_spent_counts_native_ledger_not_native_records(tmp_path):
    from zavisha_core.eval.native import ledger_finish, ledger_start, native_dir
    from zavisha_core.eval.suite import RunRecord, save_record
    key = RunKey("demo", "extract-terms", "c1", "with", 1)
    # a native record keeps its cost for the report, but spent() takes native money from the ledger only
    save_record(native_dir(tmp_path), RunRecord(key, "native", SONNET, "done", 2, None, "x", [], [], {}, 0.75, None))
    assert spent(tmp_path, PRICES) == 0.0
    ledger_start(tmp_path, "a", ["extract-terms/c1"], 2.0)
    assert spent(tmp_path, PRICES) == pytest.approx(2.0)   # started without done: the full cap (crash)
    ledger_finish(tmp_path, "a", "done", 0.75)
    assert spent(tmp_path, PRICES) == pytest.approx(0.75)
    ledger_start(tmp_path, "b", ["extract-terms/c1"], 1.25)
    ledger_finish(tmp_path, "b", "failed")
    assert spent(tmp_path, PRICES) == pytest.approx(0.75 + 1.25)   # failed (timeout, no aggregate): the cap
    # a rerun that overwrites the same native records never lowers what was spent
    save_record(native_dir(tmp_path), RunRecord(key, "native", SONNET, "done", 2, None, "x", [], [], {}, 0.01, None))
    assert spent(tmp_path, PRICES) == pytest.approx(2.0)


def test_corrupt_native_ledger_fails_loudly(tmp_path):
    from zavisha_core.eval.native import ledger_path
    ledger_path(tmp_path).parent.mkdir(parents=True)
    ledger_path(tmp_path).write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        spent(tmp_path, PRICES)


def test_judge_request_estimate_prices_6000_in_and_2000_out_at_batch_rate():
    prices = load_prices()
    # Haiku 5.5: (6000 x 0.1 + 2000 x 0.5) / 1e6 x 0.5
    assert judge_request_estimate("claude-haiku-5-5", prices) == pytest.approx(0.0008)


# ----- I3: conservative estimates; C2: open rounds are charged ------------------------------------------

from zavisha_core.eval.budget import (GROWTH, first_turn_estimate, next_request_estimate,  # noqa: E402
                                      open_rounds_charge, round_estimate)
from zavisha_core.eval.suite import RunRecord, save_record  # noqa: E402


def _rec(n, turn_usage, status="pending", turns=None, model=SONNET):
    usage = {}
    for u in turn_usage:
        for k, v in u.items():
            usage[k] = usage.get(k, 0) + v
    return RunRecord(RunKey("demo", "s", "c", "with", n), "batch", model, status,
                     len(turn_usage) if turns is None else turns, None, "", [], [], usage, 0.0, None,
                     turn_usage=list(turn_usage))


def test_next_request_uses_the_runs_own_last_turn_with_growth():
    growing = _rec(1, [{"input": 100_000}, {"input": 400_000}, {"input": 1_000_000}])  # 0.1, 0.4, 1.0 USD
    assert next_request_estimate(growing, PRICES, first_turn_usd=0.02) == pytest.approx(GROWTH * 1.0)
    # the mean of the turns (0.5) would underestimate the next one
    assert next_request_estimate(growing, PRICES, 0.02) > 2 * (0.1 + 0.4 + 1.0) / 3
    assert next_request_estimate(_rec(2, []), PRICES, first_turn_usd=0.3) == 0.3
    legacy = _rec(3, [], turns=2)
    legacy.usage = {"input": 1_000_000}
    assert next_request_estimate(legacy, PRICES, 0.02) == pytest.approx(1.0)  # whole cost so far bounds the last


def test_first_turn_is_the_highest_seen_and_round_estimate_sums(tmp_path):
    a = _rec(1, [{"input": 100_000}, {"input": 10}])
    b = _rec(2, [{"input": 600_000}])
    assert first_turn_estimate([a, b], PRICES) == pytest.approx(0.6)
    assert first_turn_estimate([], PRICES) == 0.02
    save_record(tmp_path, a)
    save_record(tmp_path, b)
    fresh = _rec(3, [])
    assert round_estimate(tmp_path, [b, fresh], PRICES) == pytest.approx(GROWTH * 0.6 + 0.6)


def test_judge_estimate_scales_with_prompt_length():
    base = judge_request_estimate(HAIKU, PRICES)
    assert judge_request_estimate(HAIKU, PRICES, 3_000) == base            # floor of 6000 tokens
    long = judge_request_estimate(HAIKU, PRICES, 90_000)                   # 30,000 tokens
    assert long == pytest.approx(cost({"input": 30_000, "output": 2_000}, HAIKU, PRICES, batch=True))
    assert long > base


def test_per_request_estimate_is_the_max_not_the_mean(tmp_path):
    save_record(tmp_path, _rec(1, [{"input": 100_000}, {"input": 1_000_000}]))
    assert per_request_estimate(tmp_path, SONNET, PRICES) == pytest.approx(1.0)


def test_open_executor_round_is_charged_until_applied(tmp_path):
    r = _rec(1, [{"input": 1_000_000}])
    save_record(tmp_path, r)
    applied_cost = spent(tmp_path)
    rnd = {"batch_id": "b1", "runs": {r.key.custom_id: r.key.id}, "state": {r.key.custom_id: [1, 0]},
           "applied": False}
    _write(tmp_path / "rounds" / "1.json", json.dumps(rnd))
    assert open_rounds_charge(tmp_path) == pytest.approx(GROWTH * 1.0)
    assert spent(tmp_path) == pytest.approx(applied_cost + GROWTH * 1.0)
    # an interrupted submission (maybe billed) is charged too
    _write(tmp_path / "rounds" / "1.json", json.dumps({**rnd, "batch_id": None, "submitting": True}))
    assert open_rounds_charge(tmp_path) == pytest.approx(GROWTH * 1.0)
    # a run already applied before a crash (state moved on) is in its usage, not charged twice
    r2 = _rec(1, [{"input": 1_000_000}, {"input": 10}])
    save_record(tmp_path, r2)
    assert open_rounds_charge(tmp_path) == 0.0
    _write(tmp_path / "rounds" / "1.json", json.dumps({**rnd, "applied": True}))
    assert open_rounds_charge(tmp_path) == 0.0


def test_open_judge_round_is_charged_by_prompt_length(tmp_path):
    rnd = {"batch_id": "j1", "judge": "claude-batch", "model": HAIKU, "votes": {"a": "x", "b": "y"},
           "prompt_chars": [3_000, 90_000], "applied": False}
    _write(tmp_path / "judge_rounds" / "1.json", json.dumps(rnd))
    want = judge_request_estimate(HAIKU, PRICES, 3_000) + judge_request_estimate(HAIKU, PRICES, 90_000)
    assert open_rounds_charge(tmp_path) == pytest.approx(want) and spent(tmp_path) == pytest.approx(want)
    del rnd["prompt_chars"]  # an older round: the fixed per-vote estimate
    _write(tmp_path / "judge_rounds" / "1.json", json.dumps(rnd))
    assert open_rounds_charge(tmp_path) == pytest.approx(2 * judge_request_estimate(HAIKU, PRICES))


def test_open_rounds_of_the_native_sub_series_count(tmp_path):
    _write(tmp_path / "native" / "judge_rounds" / "1.json", json.dumps(
        {"batch_id": "j1", "model": HAIKU, "votes": {"a": "x"}, "applied": False}))
    assert spent(tmp_path) == pytest.approx(judge_request_estimate(HAIKU, PRICES))


def test_judge_round_file_records_prompt_lengths(tmp_path):
    from zavisha_core.eval.judges import ClaudeBatchJudge, JudgeItem, prompt_chars
    from zavisha_core.eval.judges import _vote_id
    item = JudgeItem("r1__q", "criterion", "answer " * 100)
    ok = '{"verdict": "pass", "reason": "r"}'
    client = FakeBatchClient({_vote_id(item.id, v): [succeeded([{"type": "text", "text": ok}])] for v in (1, 2, 3)})
    judge = ClaudeBatchJudge(client, model=HAIKU, votes=3, poll_s=0, sleep=lambda s: None)
    judge.bind(tmp_path)
    assert judge.votes_to_send_by_item([item]) == [item, item, item]
    judge.grade([item])
    data = json.loads((tmp_path / "judge_rounds" / "1.json").read_text(encoding="utf-8"))
    assert data["prompt_chars"] == [prompt_chars(item)] * 3
