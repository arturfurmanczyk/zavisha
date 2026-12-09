"""Local Ollama executor: the same turn loop as the batch executor, one synchronous /api/chat call per turn."""
from pathlib import Path

import pytest

from zavisha_core.eval.cases import EvalCase
from zavisha_core.eval.ollama_exec import OllamaUnavailable, run_local
from zavisha_core.eval.suite import RunKey, SuiteCase, load_records
from zavisha_core.ollama import OllamaClient, _HttpStatusError

MODEL = "gemma4:12b"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def plugins(tmp_path):
    root = tmp_path / "plugins"
    _write(root / "demo" / "skills" / "extract-terms" / "SKILL.md",
           "---\nname: extract-terms\ndescription: Extract domain terms.\n---\n\n# Extract terms\n\nList TERM-NN lines.\n")
    _write(root / "demo" / "references" / "notes.md", "alpha\nbeta\n")
    return root


def _case(case_id="c1", max_turns=6) -> SuiteCase:
    return SuiteCase("demo", "extract-terms", EvalCase(case_id, "valid", ["valid"], "List the terms.",
                                                       [{"name": "g", "type": "regex"}], Path("."),
                                                       max_turns, ["Read", "Glob", "Grep", "Skill"]))


def _setup(*cases):
    table = {f"{c.plugin}/{c.skill}/{c.case.id}": c for c in cases}
    return table, [RunKey(c.plugin, c.skill, c.case.id, "with", 1) for c in cases]


def _tool_call(name="Read", args=None):
    return {"function": {"name": name, "arguments": args or {"file_path": "C:/plugins/demo/references/notes.md"}}}


def _answer(content="", tool_calls=None, prompt=10, out=5):
    msg = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    return {"message": msg, "done": True, "done_reason": "stop", "prompt_eval_count": prompt, "eval_count": out}


class FakeHttp:
    def __init__(self, script):
        self.script, self.calls = list(script), []

    def __call__(self, method, url, body, timeout):
        self.calls.append((method, url, body))
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_local_loop_tool_then_text(tmp_path, plugins):
    cases, keys = _setup(_case())
    http = FakeHttp([_answer("Reading.", [_tool_call()], 100, 20), _answer("TERM-01 alpha", None, 30, 10)])
    series = tmp_path / "series"

    n = run_local(series, cases, OllamaClient("http://localhost:11434", http=http), MODEL, keys=keys,
                  plugins_root=plugins)

    assert n == 1
    rec = load_records(series)[keys[0].id]
    assert (rec.status, rec.executor, rec.model, rec.turns, rec.stop) == ("done", "ollama", MODEL, 2, "end_turn")
    assert rec.cost_usd == 0 and rec.tool_calls == ["Read"] and rec.last_message == "TERM-01 alpha"
    assert rec.usage["input"] == 130 and rec.usage["output"] == 30
    # first request: /api/chat, stream false, system message first, tools in Ollama's function format
    method, url, body = http.calls[0]
    assert (method, url) == ("POST", "http://localhost:11434/api/chat")
    assert body["stream"] is False and body["model"] == MODEL
    assert body["messages"][0]["role"] == "system" and body["messages"][1]["role"] == "user"
    assert {t["function"]["name"] for t in body["tools"]} == {"Read", "Glob", "Grep", "Skill"}
    assert all(t["type"] == "function" and "parameters" in t["function"] for t in body["tools"])
    # second request replays the assistant tool call and the tool result in Ollama's format
    msgs = http.calls[1][2]["messages"]
    assert msgs[-2]["role"] == "assistant" and msgs[-2]["tool_calls"][0]["function"]["name"] == "Read"
    assert msgs[-1]["role"] == "tool" and "alpha" in msgs[-1]["content"]
    # the record keeps Anthropic-style messages like the batch executor
    assert [m["role"] for m in rec.messages] == ["user", "assistant", "user", "assistant"]
    assert rec.messages[2]["content"][0]["type"] == "tool_result"


def test_max_turns_caps_the_loop(tmp_path, plugins):
    cases, keys = _setup(_case(max_turns=2))
    http = FakeHttp([_answer("", [_tool_call()]), _answer("", [_tool_call()])])
    series = tmp_path / "series"
    run_local(series, cases, OllamaClient("http://localhost:11434", http=http), MODEL, keys=keys, plugins_root=plugins)
    rec = load_records(series)[keys[0].id]
    assert (rec.status, rec.stop, rec.turns) == ("done", "max_turns", 2) and "max_turns" in rec.error


def test_model_without_tools_is_error(tmp_path, plugins):
    cases, keys = _setup(_case())
    http = FakeHttp([_HttpStatusError(400, '{"error":"registry.ollama.ai/library/x does not support tools"}')])
    series = tmp_path / "series"
    run_local(series, cases, OllamaClient("http://localhost:11434", http=http), MODEL, keys=keys, plugins_root=plugins)
    rec = load_records(series)[keys[0].id]
    assert rec.status == "error" and "does not support tools" in rec.error and rec.turns == 0
    assert len(http.calls) == 1  # no retry


def test_connection_refused_stops_and_leaves_runs_pending(tmp_path, plugins):
    cases, keys = _setup(_case("c1"), _case("c2"))
    http = FakeHttp([ConnectionRefusedError("refused")])
    series = tmp_path / "series"
    with pytest.raises(OllamaUnavailable):
        run_local(series, cases, OllamaClient("http://localhost:11434", http=http), MODEL, keys=keys,
                  plugins_root=plugins)
    assert {r.status for r in load_records(series).values()} == {"pending"}


def test_resume_local(tmp_path, plugins):
    cases, keys = _setup(_case("c1"), _case("c2"))
    series = tmp_path / "series"
    http1 = FakeHttp([_answer("TERM-01 first"), ConnectionRefusedError("gone")])
    with pytest.raises(OllamaUnavailable):
        run_local(series, cases, OllamaClient("http://localhost:11434", http=http1), MODEL, keys=keys,
                  plugins_root=plugins)
    recs = load_records(series)
    assert recs[keys[0].id].status == "done" and recs[keys[1].id].status == "pending"
    http2 = FakeHttp([_answer("TERM-01 second")])
    n = run_local(series, cases, OllamaClient("http://localhost:11434", http=http2), MODEL, keys=keys,
                  plugins_root=plugins)
    assert n == 1 and len(http2.calls) == 1  # the finished run is not repeated
    recs = load_records(series)
    assert recs[keys[0].id].last_message == "TERM-01 first" and recs[keys[1].id].last_message == "TERM-01 second"


def _run(tmp_path, plugins, script, case=None):
    cases, keys = _setup(case or _case())
    http = FakeHttp(script)
    series = tmp_path / "series"
    run_local(series, cases, OllamaClient("http://localhost:11434", http=http), MODEL, keys=keys, plugins_root=plugins)
    return http, load_records(series)[keys[0].id]


def test_pending_skill_context_follows_the_tool_results(tmp_path, plugins):
    http, rec = _run(tmp_path, plugins, [
        _answer("", [_tool_call("Skill", {"skill": "demo:extract-terms"})]), _answer("TERM-01 x")])
    tail = http.calls[1][2]["messages"][-3:]
    assert [m["role"] for m in tail] == ["assistant", "tool", "user"]
    assert tail[1]["content"].startswith("Launching skill") and "List TERM-NN lines" in tail[2]["content"]
    assert rec.status == "done"


def test_two_tool_calls_in_one_turn(tmp_path, plugins):
    http, rec = _run(tmp_path, plugins, [
        _answer("", [_tool_call(), _tool_call("Glob", {"pattern": "**/*.md", "path": "C:/plugins/demo"})]),
        _answer("done")])
    msgs = http.calls[1][2]["messages"]
    assert [m["role"] for m in msgs[-3:]] == ["assistant", "tool", "tool"]
    assert len(msgs[-3]["tool_calls"]) == 2
    assert [m["tool_name"] for m in msgs[-2:]] == ["Read", "Glob"]
    assert rec.tool_calls == ["Read", "Glob"]


def test_string_arguments_are_parsed(tmp_path, plugins):
    call = {"function": {"name": "Read", "arguments": '{"file_path": "C:/plugins/demo/references/notes.md"}'}}
    http, rec = _run(tmp_path, plugins, [_answer("", [call]), _answer("ok")])
    assert "alpha" in http.calls[1][2]["messages"][-1]["content"] and rec.status == "done"


def test_malformed_arguments_make_the_run_an_error(tmp_path, plugins):
    call = {"function": {"name": "Read", "arguments": "{not json"}}
    http, rec = _run(tmp_path, plugins, [_answer("", [call])])
    assert rec.status == "error" and "unusable Ollama answer" in rec.error


def test_resume_from_a_mid_run_pending_record(tmp_path, plugins):
    cases, keys = _setup(_case())
    series = tmp_path / "series"
    http1 = FakeHttp([_answer("", [_tool_call()]), ConnectionRefusedError("gone")])
    with pytest.raises(OllamaUnavailable):
        run_local(series, cases, OllamaClient("http://localhost:11434", http=http1), MODEL, keys=keys,
                  plugins_root=plugins)
    rec = load_records(series)[keys[0].id]
    assert rec.status == "pending" and rec.turns == 1
    http2 = FakeHttp([_answer("TERM-01 end")])
    run_local(series, cases, OllamaClient("http://localhost:11434", http=http2), MODEL, keys=keys,
              plugins_root=plugins)
    assert len(http2.calls) == 1  # the first turn is not repeated
    assert http2.calls[0][2]["messages"][-1]["role"] == "tool"
    rec = load_records(series)[keys[0].id]
    assert (rec.status, rec.turns) == ("done", 2)
