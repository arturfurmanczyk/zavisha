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
    # batch: 1M input = 1.0, 1M output = 5.0; two turns -> 3.0 per request
    assert per_request_estimate(series, SONNET, PRICES) == pytest.approx(3.0)
    assert estimate_series(10, 3, 3.0) == pytest.approx(90.0)
    assert estimate_series(2, 2.5, 0.02) == pytest.approx(0.1)


def test_budget_stops_before_round_and_resumes(tmp_path, plugins):
    series = tmp_path / "series"
    cases, keys, client = _run_series_setup(
        plugins, {"input_tokens": 1_000_000, "output_tokens": 0}, {"input_tokens": 10, "output_tokens": 10})
    guard = make_guard(series, max_usd=1.2, per_request=lambda: 0.5)
    first = run_series(series, cases, client, SONNET, keys, plugins, guard=guard, poll_s=0, sleep=lambda s: None)
    assert first.budget_stopped is True
    assert len(client.created) == 1                       # round 2 was never sent
    assert spent(series) == pytest.approx(1.0)            # the amount already spent is on disk
    assert load_records(series)[keys[0].id].status == "pending"

    guard = make_guard(series, max_usd=5.0, per_request=lambda: 0.5)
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
    # paid judge grade file is priced (batch), codex and ollama grade files are not
    grade = {"run": keys[0].id, "verdicts": {}, "judge": "claude-batch", "model": HAIKU,
             "usage": {"input_tokens": 1_000_000, "output_tokens": 1_000_000}}
    _write(series / "grades" / "claude-batch" / "rx.json", json.dumps(grade))
    for name in ("codex", "ollama"):
        _write(series / "grades" / name / "rx.json",
               json.dumps({**grade, "judge": name, "model": "gpt-6.2-sol"}))
    assert spent(series) == pytest.approx(before + 0.3)   # a fresh call, nothing kept in memory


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
