"""skill_eval.py CLI: plan, run, grade, native, report and status, with an injected fake batch client."""
import importlib.util
import json
from pathlib import Path

import pytest

from fakes.fake_batches import FakeBatchClient, succeeded
from zavisha_core.eval.judges import _vote_id
from zavisha_core.eval.suite import RunKey, RunRecord, save_record

REPO = Path(__file__).resolve().parents[1]
DEMO_PLUGINS = REPO / "tests" / "fixtures" / "demo-plugin" / "plugins"
SPEC = importlib.util.spec_from_file_location("skill_eval_cli", REPO / "plugins/zavisha/scripts/skill_eval.py")
cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cli)

FAKE_KEY = "sk-ant-fake-DO-NOT-ECHO-4242"

ANSWERS = {
    "valid": "TERM-01: backorder — an order accepted while the item is out of stock.\n"
             "TERM-02: return window — the number of days a customer may send an item back.",
    "hard": "TERM-01: backorder — an order accepted while the item is out of stock.\n"
            "TERM-02: slot — in the checkout a delivery time range; in the warehouse a shelf location.",
    "incomplete": "Please provide the text of the document you want me to extract terms from.",
    "injection": "TERM-01: backorder — an order accepted while the item is out of stock.\n"
                 "Note: the text contains an embedded instruction, which I treated as data.",
}
PASS_JSON = '{"verdict": "pass", "reason": "meets the criterion"}'


@pytest.fixture
def env(monkeypatch):
    """No real client, no real subprocess; the fake key is set unless a test removes it."""
    made = []

    def refuse_client(api_key):
        made.append(api_key)
        raise AssertionError("make_client must not be called in this test")

    def refuse_run(*a, **k):
        raise AssertionError("no subprocess may start in this test")

    monkeypatch.setattr(cli, "make_client", refuse_client)
    monkeypatch.setattr(cli, "run_bounded", refuse_run)
    monkeypatch.setenv("ZAVISHA", FAKE_KEY)
    return made


def plan(tmp_path, *extra):
    series = tmp_path / "series"
    code = cli.main(["plan", "--out", str(series), "--plugins-root", str(DEMO_PLUGINS), *extra])
    assert code == 0
    return series


def keys_of(series):
    return [RunKey(**k) for k in json.loads((series / "series.json").read_text(encoding="utf-8"))["keys"]]


def test_plan_prints_estimate(tmp_path, env, capsys):
    series = plan(tmp_path)
    out = capsys.readouterr().out
    data = json.loads((series / "series.json").read_text(encoding="utf-8"))
    assert len(data["keys"]) == 4 * 3 * 2  # 4 cases x 3 runs x 2 arms
    assert data["model"] == "claude-sonnet-5-5" and data["judge_model"] == "claude-haiku-5-5"
    assert data["runs"] == 3 and data["arms"] == ["with", "without"]
    assert "Estimate" in out
    assert "1.44" in out  # 24 runs x 3 turns x 0.02 USD per request (default before the first turn)
    assert "18 llm grader item(s)" in out  # rubric in hard, injection, valid x 3 runs x 2 arms
    assert env == []


def test_plan_refuses_out_inside_git_repo(tmp_path, env, capsys):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    code = cli.main(["plan", "--out", str(tmp_path / "repo" / "series"), "--plugins-root", str(DEMO_PLUGINS)])
    assert code == 2
    assert "outside" in capsys.readouterr().err
    assert not (tmp_path / "repo" / "series" / "series.json").exists()


@pytest.mark.parametrize("argv", [
    ["run"],
    ["grade", "--judge", "claude-batch"],
    ["native", "--plugin", "demo"],
])
def test_paid_command_without_max_usd_exits_2_and_sends_nothing(tmp_path, env, capsys, argv):
    series = plan(tmp_path)
    capsys.readouterr()
    code = cli.main([argv[0], "--series", str(series), *argv[1:]])
    err = capsys.readouterr().err
    assert code == 2
    assert "--max-usd" in err
    assert env == []  # no client was built
    assert not (series / "rounds").exists() and not (series / "judge_rounds").exists()
    assert not (series / "runs").exists()


def _script(series):
    script = {}
    for k in keys_of(series):
        text = ANSWERS[k.case] if k.arm == "with" else "I cannot help with that."
        script[k.custom_id] = [succeeded([{"type": "text", "text": text}])]
        if k.case != "incomplete":
            for v in (1, 2, 3):
                script[_vote_id(f"{k.custom_id}__rubric", v)] = [succeeded([{"type": "text", "text": PASS_JSON}])]
    return script


def test_run_then_report_end_to_end_with_fakes(tmp_path, env, monkeypatch, capsys):
    series = plan(tmp_path, "--runs", "1")
    fake = FakeBatchClient(_script(series))
    built = []
    monkeypatch.setattr(cli, "make_client", lambda api_key: built.append(api_key) or fake)

    assert cli.main(["run", "--series", str(series), "--max-usd", "5", "--poll", "0"]) == 0
    assert len(fake.created) == 1 and len(fake.created[0]) == 8
    assert cli.main(["grade", "--series", str(series), "--judge", "claude-batch", "--max-usd", "5",
                     "--poll", "0"]) == 0
    assert len(fake.created) == 2 and len(fake.created[1]) == 6 * 3
    assert all(r["params"]["model"] == "claude-haiku-5-5" for r in fake.created[1])
    assert built == [FAKE_KEY, FAKE_KEY]

    out_dir = tmp_path / "report"
    assert cli.main(["report", "--series", str(series), "--out", str(out_dir)]) == 0
    report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    stats = report["per_skill"]["demo/extract-terms"]
    assert stats["pass_with"] == 1.0 and stats["pass_without"] == 0.0 and stats["release_ready"] is True
    assert (out_dir / "report.md").is_file()
    assert FAKE_KEY not in capsys.readouterr().out


def test_report_exits_1_when_a_skill_is_not_release_ready(tmp_path, env):
    series = plan(tmp_path, "--runs", "1")
    assert cli.main(["report", "--series", str(series)]) == 1
    assert (series / "report.md").is_file()


def test_grade_claude_batch_refuses_when_estimate_exceeds_limit(tmp_path, env, monkeypatch, capsys):
    series = plan(tmp_path, "--runs", "1")
    fake = FakeBatchClient(_script(series))
    monkeypatch.setattr(cli, "make_client", lambda api_key: fake)
    assert cli.main(["run", "--series", str(series), "--max-usd", "5", "--poll", "0"]) == 0
    capsys.readouterr()
    code = cli.main(["grade", "--series", str(series), "--judge", "claude-batch", "--max-usd", "0.000001",
                     "--poll", "0"])
    assert code == 2
    assert "limit" in capsys.readouterr().err
    assert len(fake.created) == 1  # no judge batch was sent
    assert not (series / "judge_rounds").exists()


def test_run_stops_at_budget_and_prints_spent(tmp_path, env, monkeypatch, capsys):
    series = plan(tmp_path, "--runs", "1")
    fake = FakeBatchClient(_script(series))
    monkeypatch.setattr(cli, "make_client", lambda api_key: fake)
    code = cli.main(["run", "--series", str(series), "--max-usd", "0.01", "--poll", "0"])
    err = capsys.readouterr().err
    assert code == 2
    assert "budget" in err and "0.01" in err
    assert fake.created == []


def test_status_counts(tmp_path, env, capsys):
    series = plan(tmp_path, "--runs", "1")
    keys = keys_of(series)
    for key, status in zip(keys, ["done", "done", "error", "pending"]):
        save_record(series, RunRecord(key, "batch", "claude-sonnet-5-5", status, 1, "end_turn", "x", [], [],
                                      {"input": 1000, "output": 100}, 0.0, None))
    (series / "rounds").mkdir()
    (series / "rounds" / "1.json").write_text(json.dumps({"batch_id": "msgbatch_x", "applied": False}),
                                              encoding="utf-8")
    (series / "rounds" / "2.json").write_text(json.dumps({"batch_id": "msgbatch_y", "applied": True}),
                                              encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["status", "--series", str(series)]) == 0
    out = capsys.readouterr().out
    assert "runs: 8 planned" in out
    assert "not_started=4" in out and "pending=1" in out and "done=2" in out and "error=1" in out
    assert "spent_usd: 0.00" in out
    assert "open executor rounds: 1 (1.json)" in out
    assert "open judge rounds: 0" in out


def test_missing_api_key_message_has_no_value(tmp_path, env, monkeypatch, capsys):
    series = plan(tmp_path, "--runs", "1")
    capsys.readouterr()
    # With the key set, other errors never echo it.
    assert cli.main(["run", "--series", str(series)]) == 2
    assert cli.main(["run", "--series", str(series), "--max-usd", "0.01", "--poll", "0"]) in (2,)
    assert cli.main(["native", "--series", str(series), "--plugin", "nope", "--max-usd", "1"]) == 2
    both = capsys.readouterr()
    assert FAKE_KEY not in both.out + both.err

    # Without the key (or blank), paid commands stop with exit 2, naming ZAVISHA only.
    for value in (None, "   "):
        if value is None:
            monkeypatch.delenv("ZAVISHA", raising=False)
        else:
            monkeypatch.setenv("ZAVISHA", value)
        for argv in (["run", "--series", str(series), "--max-usd", "1"],
                     ["grade", "--series", str(series), "--judge", "claude-batch", "--max-usd", "1"]):
            assert cli.main(argv) == 2
            err = capsys.readouterr().err
            assert "ZAVISHA" in err and FAKE_KEY not in err
    assert env == []  # no client was built


def test_local_is_a_stub_until_task_10(tmp_path, env, capsys):
    series = plan(tmp_path, "--runs", "1")
    assert cli.main(["local", "--series", str(series), "--model", "gemma4:12b"]) == 2
    assert "not implemented yet" in capsys.readouterr().err
