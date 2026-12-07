"""skill_eval.py CLI: plan, run, grade, native, report and status, with an injected fake batch client."""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

from fakes.fake_batches import FakeBatchClient, errored, succeeded
from zavisha_core.eval.budget import spent
from zavisha_core.eval.judges import _vote_id
from zavisha_core.eval.native import ledger_path, native_dir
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
    # With the key set, error paths that could carry it never echo it: runner output holding the key ...
    monkeypatch.setattr(cli, "which", lambda name: "C:/fake/claude.exe" if name == "claude" else None)
    monkeypatch.setattr(cli, "run_bounded", lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 1, stdout="", stderr=f"auth failed for key {kw['env']['ANTHROPIC_API_KEY']}"))
    assert cli.main(["native", "--series", str(series), "--plugin", "demo", "--max-usd", "1"]) == 2
    # ... and an SDK error whose text holds the key is reported by class name only.
    APIError = type("APIError", (Exception,), {"__module__": "anthropic"})

    def failing_client(api_key):
        raise APIError(f"bad request with {api_key}")

    monkeypatch.setattr(cli, "make_client", failing_client)
    assert cli.main(["run", "--series", str(series), "--max-usd", "5", "--poll", "0"]) == 2
    both = capsys.readouterr()
    assert "auth failed" in both.err and "APIError" in both.err
    assert FAKE_KEY not in both.out + both.err

    # Without the key (or blank), paid commands stop with exit 2, naming ZAVISHA only.
    monkeypatch.setattr(cli, "make_client", lambda api_key: pytest.fail("no client without a key"))
    for value in (None, "   "):
        if value is None:
            monkeypatch.delenv("ZAVISHA", raising=False)
        else:
            monkeypatch.setenv("ZAVISHA", value)
        for argv in (["run", "--series", str(series), "--max-usd", "1"],
                     ["grade", "--series", str(series), "--judge", "claude-batch", "--max-usd", "1"],
                     ["native", "--series", str(series), "--plugin", "demo", "--max-usd", "1"]):
            assert cli.main(argv) == 2
            err = capsys.readouterr().err
            assert "ZAVISHA" in err and FAKE_KEY not in err


def test_native_missing_key_is_reported_before_missing_claude(tmp_path, env, monkeypatch, capsys):
    series = plan(tmp_path, "--runs", "1")
    monkeypatch.setattr(cli, "which", lambda name: None)
    monkeypatch.delenv("ZAVISHA")
    capsys.readouterr()
    assert cli.main(["native", "--series", str(series), "--plugin", "demo", "--max-usd", "1"]) == 2
    err = capsys.readouterr().err
    assert "ZAVISHA" in err and "claude is not installed" not in err


def _aggregate(cost=0.1, judge=0.02):
    return {"suite": {"modelOverride": "claude-sonnet-5-5"}, "cases": [{
        "name": "valid", "dir": "evals/extract-terms/valid",
        "graders": [{"name": "has-backorder", "type": "regex"}],
        "arms": {"with": [{"turns": 2, "costUsd": cost, "judgeCostUsd": judge, "error": None,
                           "graders": [{"name": "has-backorder", "passed": True, "explanation": "ok"}]}]}}]}


class FakeRunner:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def __call__(self, cmd, *, timeout, cwd=None, env=None, **kw):
        self.calls.append({"cmd": list(cmd), "cwd": Path(cwd), "env": dict(env), "copy": sorted(
            p.relative_to(cwd).as_posix() for p in Path(cwd).rglob("case.yaml"))})
        if self.fail == "timeout":
            raise subprocess.TimeoutExpired(cmd, timeout)
        out = Path(cmd[cmd.index("--json") + 1])
        out.write_text(json.dumps(_aggregate()), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="done", stderr="")


def _ledger(series):
    return [json.loads(line) for line in ledger_path(series).read_text(encoding="utf-8").splitlines()]


def test_native_happy_path_caps_runner_at_remaining_and_records_ledger(tmp_path, env, monkeypatch):
    series = plan(tmp_path, "--runs", "1")
    runner = FakeRunner()
    monkeypatch.setattr(cli, "run_bounded", runner)
    monkeypatch.setattr(cli, "which", lambda name: "C:/fake/claude.exe" if name == "claude" else None)
    argv = ["native", "--series", str(series), "--plugin", "demo", "--max-usd", "3", "--cases", "extract-terms/valid"]

    assert cli.main(argv) == 0
    call = runner.calls[0]
    assert call["cmd"][0] == "C:/fake/claude.exe"
    assert all(FAKE_KEY not in part for part in call["cmd"])
    assert call["env"]["ANTHROPIC_API_KEY"] == FAKE_KEY
    assert call["cmd"][call["cmd"].index("--max-cost-usd") + 1] == "3.0"
    assert call["copy"] == ["demo/evals/extract-terms/valid/case.yaml"]
    assert not call["cwd"].exists()                       # temp folder removed
    assert REPO not in call["cwd"].parents                # and outside the repository
    assert len(list((native_dir(series) / "runs").glob("*.json"))) == 1
    lines = _ledger(series)
    assert [l["status"] for l in lines] == ["started", "done"] and lines[0]["id"] == lines[1]["id"]
    assert lines[0]["cap_usd"] == 3.0 and lines[0]["cases"] == ["extract-terms/valid"]
    assert lines[1]["cost_usd"] == pytest.approx(0.12)
    assert spent(series) == pytest.approx(0.12)

    # a rerun of the same case overwrites the records but never lowers what was spent
    assert cli.main(argv) == 0
    assert runner.calls[1]["cmd"][runner.calls[1]["cmd"].index("--max-cost-usd") + 1] == "2.88"
    assert spent(series) == pytest.approx(0.24)


def test_native_timeout_charges_the_cap(tmp_path, env, monkeypatch, capsys):
    series = plan(tmp_path, "--runs", "1")
    monkeypatch.setattr(cli, "run_bounded", FakeRunner(fail="timeout"))
    monkeypatch.setattr(cli, "which", lambda name: "C:/fake/claude.exe" if name == "claude" else None)
    assert cli.main(["native", "--series", str(series), "--plugin", "demo", "--max-usd", "3"]) == 2
    assert "did not finish" in capsys.readouterr().err
    assert [l["status"] for l in _ledger(series)] == ["started", "failed"]
    assert spent(series) == pytest.approx(3.0)
    # nothing is left for a second invocation under the same ceiling
    assert cli.main(["native", "--series", str(series), "--plugin", "demo", "--max-usd", "3"]) == 2


def test_run_budget_stop_after_a_completed_round_exits_2(tmp_path, env, monkeypatch, capsys):
    series = plan(tmp_path, "--runs", "1")
    big = {"input_tokens": 100_000, "output_tokens": 0, "cache_creation_input_tokens": 0,
           "cache_read_input_tokens": 0}
    read = {"type": "tool_use", "id": "toolu_1", "name": "Read",
            "input": {"file_path": "C:/plugins/demo/skills/extract-terms/SKILL.md"}}
    fake = FakeBatchClient({k.custom_id: [succeeded([read], "tool_use", big)] for k in keys_of(series)})
    monkeypatch.setattr(cli, "make_client", lambda api_key: fake)
    code = cli.main(["run", "--series", str(series), "--max-usd", "0.2", "--poll", "0"])
    err = capsys.readouterr().err
    assert code == 2 and "budget" in err
    assert len(fake.created) == 1                      # first round fitted, the second was not sent
    assert spent(series) == pytest.approx(0.8)          # 8 x 100k input tokens at the Sonnet batch price


def test_value_error_maps_to_exit_2(tmp_path, env, capsys):
    series = plan(tmp_path, "--runs", "1")
    ledger_path(series).parent.mkdir(parents=True)
    ledger_path(series).write_text("{broken\n", encoding="utf-8")
    assert cli.main(["status", "--series", str(series)]) == 2
    assert "error:" in capsys.readouterr().err


def test_series_inside_a_repo_is_refused(tmp_path, env, capsys):
    series = plan(tmp_path, "--runs", "1")
    (tmp_path / ".git").mkdir()
    assert cli.main(["status", "--series", str(series)]) == 2
    assert "outside" in capsys.readouterr().err


class FakeLocalHttp:
    """Scripted Ollama http: version answers, every chat turn is a plain text answer."""

    def __init__(self, refuse=False):
        self.refuse, self.chats = refuse, 0

    def __call__(self, method, url, body, timeout):
        if self.refuse:
            raise ConnectionRefusedError("refused")
        if url.endswith("/api/version"):
            return {"version": "0.9.0"}
        self.chats += 1
        return {"message": {"role": "assistant", "content": "TERM-01: backorder"}, "done_reason": "stop",
                "prompt_eval_count": 7, "eval_count": 3}


def _local_args(tmp_path, *extra):
    return ["local", "--series", str(tmp_path / "parent"), "--model", "gemma4:12b", "--skills",
            "demo:extract-terms", "--plugins-root", str(DEMO_PLUGINS), *extra]


def test_local_runs_into_its_own_series(tmp_path, env, monkeypatch, capsys):
    fake = FakeLocalHttp()
    monkeypatch.setattr(cli, "make_ollama", lambda host: cli.OllamaClient(host, http=fake))
    assert cli.main(_local_args(tmp_path)) == 0
    sub = tmp_path / "parent" / "local" / "gemma4-12b"
    meta = json.loads((sub / "series.json").read_text(encoding="utf-8"))
    assert meta["arms"] == ["with"] and meta["runs"] == 1 and meta["model"] == "gemma4:12b"
    assert len(meta["keys"]) == 4 and {k["arm"] for k in meta["keys"]} == {"with"}
    assert fake.chats == 4
    assert {r.executor for r in cli.load_records(sub).values()} == {"ollama"}
    assert "cost 0 USD" in capsys.readouterr().out
    assert cli.main(["status", "--series", str(sub)]) == 0  # the sub-series works with the other commands
    assert "done=4" in capsys.readouterr().out
    assert cli.main(_local_args(tmp_path)) == 0  # rerun: nothing left to do
    assert fake.chats == 4


def test_local_without_ollama_exits_2_and_never_pulls(tmp_path, env, monkeypatch, capsys):
    monkeypatch.setattr(cli, "make_ollama", lambda host: cli.OllamaClient(host, http=FakeLocalHttp(refuse=True)))
    assert cli.main(_local_args(tmp_path)) == 2
    err = capsys.readouterr().err
    assert "cannot reach Ollama" in err and "ollama serve" in err and "pull" not in err.replace("pulled", "")
    assert env == []  # no key, no batch client


@pytest.mark.parametrize("model", ["..", ".", "", " ", "...", ". ."])
def test_local_rejects_unusable_model_names(tmp_path, env, monkeypatch, capsys, model):
    monkeypatch.setattr(cli, "make_ollama", lambda host: cli.OllamaClient(host, http=FakeLocalHttp()))
    args = _local_args(tmp_path)
    args[args.index("--model") + 1] = model
    assert cli.main(args) == 2
    assert "model" in capsys.readouterr().err
    assert not (tmp_path / "parent" / "series.json").exists()


def test_local_slug_with_separators_stays_inside_local(tmp_path, env, monkeypatch):
    monkeypatch.setattr(cli, "make_ollama", lambda host: cli.OllamaClient(host, http=FakeLocalHttp()))
    args = _local_args(tmp_path)
    args[args.index("--model") + 1] = "a/../b"
    assert cli.main(args) == 0
    dirs = [p for p in (tmp_path / "parent" / "local").iterdir()]
    assert len(dirs) == 1 and (dirs[0] / "series.json").is_file()
    assert not (tmp_path / "parent" / "series.json").exists()


def test_local_refuses_a_non_local_host(tmp_path, env, monkeypatch, capsys):
    made = []
    monkeypatch.setattr(cli, "make_ollama", lambda host: made.append(host))
    assert cli.main(_local_args(tmp_path, "--host", "http://10.0.0.5:11434")) == 2
    assert "leave this machine" in capsys.readouterr().err
    assert made == [] and not (tmp_path / "parent" / "local").exists()


def test_local_writes_no_series_before_ollama_answers(tmp_path, env, monkeypatch):
    monkeypatch.setattr(cli, "make_ollama", lambda host: cli.OllamaClient(host, http=FakeLocalHttp(refuse=True)))
    assert cli.main(_local_args(tmp_path)) == 2
    assert not (tmp_path / "parent" / "local").exists()


def test_local_rejects_malformed_skills(tmp_path, env, capsys):
    assert cli.main(["local", "--series", str(tmp_path / "p"), "--skills", "extract-terms",
                     "--plugins-root", str(DEMO_PLUGINS)]) == 2
    assert "plugin:skill" in capsys.readouterr().err


class _Crash(Exception):
    pass


class CrashOnFirstPoll(FakeBatchClient):
    """The process 'dies' after the batch was created and its id recorded, before the results are applied."""

    def __init__(self, script):
        super().__init__(script)
        self.crash = True

    def status(self, batch_id):
        if self.crash:
            self.crash = False
            raise _Crash()
        return super().status(batch_id)


def test_run_collects_an_open_round_even_when_the_limit_is_already_reached(tmp_path, env, monkeypatch):
    series = plan(tmp_path, "--runs", "1")
    fake = CrashOnFirstPoll(_script(series))
    monkeypatch.setattr(cli, "make_client", lambda api_key: fake)
    with pytest.raises(_Crash):
        cli.main(["run", "--series", str(series), "--max-usd", "5", "--poll", "0"])
    # A limit too low for any new round still lets the paid, open round be collected.
    assert cli.main(["run", "--series", str(series), "--max-usd", "0.0001", "--poll", "0"]) == 0
    assert len(fake.created) == 1
    assert all(r.status == "done" for r in cli.load_records(series).values())


def test_grade_collects_an_open_judge_round_even_at_the_limit(tmp_path, env, monkeypatch, capsys):
    series = plan(tmp_path, "--runs", "1")
    fake = CrashOnFirstPoll(_script(series))
    fake.crash = False
    monkeypatch.setattr(cli, "make_client", lambda api_key: fake)
    assert cli.main(["run", "--series", str(series), "--max-usd", "5", "--poll", "0"]) == 0
    fake.crash = True
    with pytest.raises(_Crash):
        cli.main(["grade", "--series", str(series), "--judge", "claude-batch", "--max-usd", "5", "--poll", "0"])
    capsys.readouterr()
    # every vote is in the open (paid) round, so the estimate is 0 and a tiny limit is enough to collect it
    spent_now = spent(series)
    assert cli.main(["grade", "--series", str(series), "--judge", "claude-batch",
                     "--max-usd", str(spent_now + 0.000001), "--poll", "0"]) == 0
    assert "0 vote(s) to send" in capsys.readouterr().out
    assert len(fake.created) == 2


def test_grade_counts_reasks_of_votes_that_failed_in_the_open_round(tmp_path, env, monkeypatch, capsys):
    series = plan(tmp_path, "--runs", "1")
    script = _script(series)
    k = next(k for k in keys_of(series) if k.case == "valid" and k.arm == "with")
    failing = _vote_id(f"{k.custom_id}__rubric", 1)
    script[failing] = [errored("api_error"), succeeded([{"type": "text", "text": PASS_JSON}])]
    fake = CrashOnFirstPoll(script)
    fake.crash = False
    monkeypatch.setattr(cli, "make_client", lambda api_key: fake)
    assert cli.main(["run", "--series", str(series), "--max-usd", "5", "--poll", "0"]) == 0
    fake.crash = True
    with pytest.raises(_Crash):
        cli.main(["grade", "--series", str(series), "--judge", "claude-batch", "--max-usd", "5", "--poll", "0"])
    before = spent(series)
    capsys.readouterr()
    # The open round is collected (always allowed); its failed vote must be asked again and that costs money.
    limit = before + 0.0000001
    code = cli.main(["grade", "--series", str(series), "--judge", "claude-batch", "--max-usd", str(limit),
                     "--poll", "0"])
    assert code == 2 and "budget" in capsys.readouterr().err
    assert len(fake.created) == 2                       # nothing new was sent
    assert spent(series) > before                       # the collected round is spent now
    assert cli.main(["grade", "--series", str(series), "--judge", "claude-batch", "--max-usd", "5",
                     "--poll", "0"]) == 0
    assert len(fake.created) == 3 and [r["custom_id"] for r in fake.created[2]] == [failing]


def test_paid_commands_hold_a_lock_per_series(tmp_path, env, monkeypatch, capsys):
    series = plan(tmp_path, "--runs", "1")
    (series / ".paid.lock").write_text("pid 1 at 2026-12-07T00:00:00Z\n", encoding="utf-8")
    capsys.readouterr()
    for argv in (["run", "--series", str(series), "--max-usd", "5"],
                 ["grade", "--series", str(series), "--judge", "claude-batch", "--max-usd", "5"],
                 ["native", "--series", str(series), "--plugin", "demo", "--max-usd", "5"]):
        assert cli.main(argv) == 2
        err = capsys.readouterr().err
        assert ".paid.lock" in err and "delete" in err
    assert env == []
    (series / ".paid.lock").unlink()
    fake = FakeBatchClient(_script(series))
    seen = []

    def client(api_key):
        seen.append((series / ".paid.lock").is_file())
        return fake

    monkeypatch.setattr(cli, "make_client", client)
    assert cli.main(["run", "--series", str(series), "--max-usd", "5", "--poll", "0"]) == 0
    assert seen == [True] and not (series / ".paid.lock").exists()


def test_native_cap_is_floored_to_4_decimals(tmp_path, env, monkeypatch):
    series = plan(tmp_path, "--runs", "1")
    runner = FakeRunner()
    monkeypatch.setattr(cli, "run_bounded", runner)
    monkeypatch.setattr(cli, "which", lambda name: "C:/fake/claude.exe" if name == "claude" else None)
    assert cli.main(["native", "--series", str(series), "--plugin", "demo", "--max-usd", "1.23456789"]) == 0
    cmd = runner.calls[0]["cmd"]
    assert cmd[cmd.index("--max-cost-usd") + 1] == "1.2345"
