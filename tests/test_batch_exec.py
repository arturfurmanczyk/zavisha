import json
from pathlib import Path

import pytest

from fakes.fake_batches import FakeBatchClient, canceled, errored, expired, succeeded
from zavisha_core.eval.batch_exec import MAX_TOKENS, RoundResult, run_round, run_series
from zavisha_core.eval.cases import EvalCase
from zavisha_core.eval.suite import RunKey, SuiteCase, load_records

MODEL = "claude-sonnet-5-5"


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture
def plugins(tmp_path):
    root = tmp_path / "plugins"
    _write(root / "demo" / "skills" / "extract-terms" / "SKILL.md",
           "---\nname: extract-terms\ndescription: Extract domain terms.\n---\n\n# Extract terms\n\n"
           "List TERM-NN lines.\n")
    _write(root / "demo" / "references" / "notes.md", "alpha\nbeta\n")
    return root


def _case(case_id: str = "c1", max_turns: int = 6) -> SuiteCase:
    return SuiteCase("demo", "extract-terms", EvalCase(case_id, "valid", ["valid"], "List the terms.",
                                                       [{"name": "g", "type": "regex"}], Path("."),
                                                       max_turns, ["Read", "Glob", "Grep", "Skill"]))


def _setup(*cases: SuiteCase, arm: str = "with"):
    table = {f"{c.plugin}/{c.skill}/{c.case.id}": c for c in cases}
    keys = [RunKey(c.plugin, c.skill, c.case.id, arm, 1) for c in cases]
    return table, keys


def _tool_use(tid: str, name: str = "Read", args: dict | None = None) -> dict:
    return {"type": "tool_use", "id": tid, "name": name,
            "input": args if args is not None else {"file_path": "C:/plugins/demo/references/notes.md"}}


def _text(text: str) -> dict:
    return {"type": "text", "text": text, "citations": None}


def _no_sleep(_seconds):
    return None


def test_two_turn_run_with_tool_then_text(tmp_path, plugins):
    cases, keys = _setup(_case())
    cid = keys[0].custom_id
    client = FakeBatchClient({cid: [
        succeeded([_text("Reading."), _tool_use("toolu_1")], "tool_use",
                  {"input_tokens": 100, "output_tokens": 20, "cache_creation_input_tokens": 50,
                   "cache_read_input_tokens": 0}),
        succeeded([_text("TERM-01 alpha")], "end_turn",
                  {"input_tokens": 30, "output_tokens": 10, "cache_creation_input_tokens": 0,
                   "cache_read_input_tokens": 50}),
    ]}, polls_before_end=2)
    series = tmp_path / "series"
    slept = []

    first = run_round(series, cases, client, MODEL, keys, plugins, poll_s=5, sleep=slept.append)
    assert first == RoundResult(submitted=1, applied=1, done=0, errors=0, cost_usd=0.0, budget_stopped=False)
    assert slept == [5, 5]
    req = client.created[0][0]
    assert req["custom_id"] == cid
    params = req["params"]
    assert params["model"] == MODEL and params["max_tokens"] == MAX_TOKENS == 32000
    assert params["output_config"] == {"effort": "medium"}
    assert "thinking" not in params and "temperature" not in params
    assert [t["name"] for t in params["tools"]] == ["Read", "Glob", "Grep", "Skill"]
    assert params["messages"] == [{"role": "user", "content": [{"type": "text", "text": "List the terms."}]}]

    rec = load_records(series)[keys[0].id]
    assert rec.status == "pending" and rec.turns == 1 and rec.tool_calls == ["Read"]
    tool_msg = rec.messages[-1]
    assert tool_msg["role"] == "user"
    assert tool_msg["content"][0]["type"] == "tool_result"
    assert tool_msg["content"][0]["tool_use_id"] == "toolu_1"
    assert "alpha" in tool_msg["content"][0]["content"]

    second = run_round(series, cases, client, MODEL, keys, plugins, sleep=_no_sleep)
    assert (second.submitted, second.applied, second.done) == (1, 1, 1)
    assert client.created[1][0]["params"]["system"] == params["system"]
    assert client.created[1][0]["params"]["tools"] == params["tools"]
    rec = load_records(series)[keys[0].id]
    assert rec.status == "done" and rec.stop == "end_turn" and rec.turns == 2
    assert rec.last_message == "TERM-01 alpha"
    assert rec.executor == "batch" and rec.model == MODEL and rec.error is None
    assert rec.usage == {"input": 130, "output": 30, "cache_write": 50, "cache_read": 50}
    assert rec.cost_usd == 0.0
    rounds = sorted((series / "rounds").glob("*.json"))
    assert [p.name for p in rounds] == ["1.json", "2.json"]
    data = json.loads(rounds[0].read_text(encoding="utf-8"))
    assert data["batch_id"] == "msgbatch_fake_1" and data["applied"] is True
    assert data["runs"] == {cid: keys[0].id} and data["submitted_at"]


def test_assistant_content_replayed_verbatim(tmp_path, plugins):
    cases, keys = _setup(_case())
    cid = keys[0].custom_id
    content = [
        {"type": "thinking", "thinking": "", "signature": "EqQBCkgIAxABGAIiQ-opaque-signature=="},
        _text("Let me look."),
        {"type": "redacted_thinking", "data": "opaque-redacted"},
        _tool_use("toolu_a", "Skill", {"skill": "demo:extract-terms", "args": "notes"}),
        _tool_use("toolu_b", "Glob", {"pattern": "**/*.md", "path": "C:/plugins/demo"}),
    ]
    client = FakeBatchClient({cid: [succeeded(content, "tool_use"), succeeded([_text("done")])]})
    series = tmp_path / "series"
    run_round(series, cases, client, MODEL, keys, plugins, sleep=_no_sleep)
    run_round(series, cases, client, MODEL, keys, plugins, sleep=_no_sleep)

    sent = client.created[1][0]["params"]["messages"]
    assert sent[1] == {"role": "assistant", "content": content}
    assert json.dumps(sent[1]["content"], sort_keys=False) == json.dumps(content, sort_keys=False)
    assert sent[0] == client.created[0][0]["params"]["messages"][0]
    user = sent[2]
    assert user["role"] == "user"
    assert [b["type"] for b in user["content"]] == ["tool_result", "tool_result", "text"]
    assert [b["tool_use_id"] for b in user["content"][:2]] == ["toolu_a", "toolu_b"]
    assert user["content"][0]["content"] == "Launching skill: demo:extract-terms"
    assert user["content"][2]["text"].startswith("Base directory for this skill: C:/plugins/demo/skills/")
    rec = load_records(series)[keys[0].id]
    assert rec.messages[1]["content"] == content
    assert rec.tool_calls == ["Skill", "Glob"]


def test_resume_after_crash_between_submit_and_apply_does_not_resubmit(tmp_path, plugins):
    cases, keys = _setup(_case())
    cid = keys[0].custom_id
    client = FakeBatchClient({cid: [succeeded([_text("TERM-01")])]}, polls_before_end=1)
    series = tmp_path / "series"

    class Crash(Exception):
        pass

    def crash(_seconds):
        raise Crash()

    with pytest.raises(Crash):
        run_round(series, cases, client, MODEL, keys, plugins, sleep=crash)
    data = json.loads((series / "rounds" / "1.json").read_text(encoding="utf-8"))
    assert data["batch_id"] == "msgbatch_fake_1" and data["applied"] is False
    assert load_records(series)[keys[0].id].status == "pending"

    resumed = run_round(series, cases, client, MODEL, keys, plugins, sleep=_no_sleep)
    assert len(client.created) == 1
    assert (resumed.submitted, resumed.applied, resumed.done) == (0, 1, 1)
    rec = load_records(series)[keys[0].id]
    assert rec.status == "done" and rec.last_message == "TERM-01" and len(rec.messages) == 2
    assert json.loads((series / "rounds" / "1.json").read_text(encoding="utf-8"))["applied"] is True

    # Applying is idempotent: a crash after saving the record but before marking the round applied
    # must not append the same turn twice.
    data["applied"] = False
    (series / "rounds" / "1.json").write_text(json.dumps(data), encoding="utf-8")
    again = run_round(series, cases, client, MODEL, keys, plugins, sleep=_no_sleep)
    assert (again.submitted, again.applied) == (0, 0)
    assert len(load_records(series)[keys[0].id].messages) == 2
    assert len(client.created) == 1


def test_expired_and_errored_requests_are_retried_then_fail(tmp_path, plugins):
    a, b = _case("c1"), _case("c2")
    cases, keys = _setup(a, b)
    ka, kb = keys
    client = FakeBatchClient({
        ka.custom_id: [expired(), canceled(), errored("overloaded_error")],
        kb.custom_id: [errored("api_error"), succeeded([_text("ok")])],
    })
    series = tmp_path / "series"
    r1 = run_round(series, cases, client, MODEL, keys, plugins, sleep=_no_sleep)
    assert (r1.submitted, r1.applied, r1.done, r1.errors) == (2, 2, 0, 0)
    recs = load_records(series)
    assert (recs[ka.id].status, recs[ka.id].retries) == ("pending", 1)
    assert (recs[kb.id].status, recs[kb.id].retries) == ("pending", 1)

    r2 = run_round(series, cases, client, MODEL, keys, plugins, sleep=_no_sleep)
    assert (r2.submitted, r2.done) == (2, 1)
    # the retried request resends the same history, nothing appended by a failed attempt
    assert client.created[1][0]["params"]["messages"] == client.created[0][0]["params"]["messages"]
    recs = load_records(series)
    assert recs[kb.id].status == "done" and recs[kb.id].last_message == "ok"
    assert (recs[ka.id].status, recs[ka.id].retries) == ("pending", 2)

    r3 = run_round(series, cases, client, MODEL, keys, plugins, sleep=_no_sleep)
    assert (r3.submitted, r3.errors) == (1, 1)
    rec = load_records(series)[ka.id]
    assert rec.status == "error" and rec.retries == 2 and "overloaded_error" in rec.error
    r4 = run_round(series, cases, client, MODEL, keys, plugins, sleep=_no_sleep)
    assert r4.submitted == 0 and len(client.created) == 3


def test_invalid_request_is_error_without_retry(tmp_path, plugins):
    cases, keys = _setup(_case())
    client = FakeBatchClient({keys[0].custom_id: [errored("invalid_request_error")]})
    series = tmp_path / "series"
    result = run_round(series, cases, client, MODEL, keys, plugins, sleep=_no_sleep)
    assert (result.applied, result.errors) == (1, 1)
    rec = load_records(series)[keys[0].id]
    assert rec.status == "error" and rec.retries == 0 and "invalid_request_error" in rec.error
    assert run_round(series, cases, client, MODEL, keys, plugins, sleep=_no_sleep).submitted == 0
    assert len(client.created) == 1


def test_max_turns_stops(tmp_path, plugins):
    cases, keys = _setup(_case(max_turns=2))
    cid = keys[0].custom_id
    client = FakeBatchClient({cid: [
        succeeded([_text("first"), _tool_use("toolu_1")], "tool_use"),
        succeeded([_text("still going"), _tool_use("toolu_2")], "tool_use"),
    ]})
    series = tmp_path / "series"
    total = run_series(series, cases, client, MODEL, keys, plugins, guard=lambda n: True, sleep=_no_sleep)
    assert len(client.created) == 2 and total.done == 1
    rec = load_records(series)[keys[0].id]
    assert rec.status == "done" and rec.stop == "max_turns" and rec.turns == 2
    assert rec.last_message == "still going"
    assert rec.error and "max_turns" in rec.error
    assert rec.messages[-1]["role"] == "assistant"
    assert rec.tool_calls == ["Read", "Read"]


def test_one_batch_per_round_for_all_pending(tmp_path, plugins):
    cs = [_case(f"c{i}") for i in range(1, 4)]
    cases, keys = _setup(*cs)
    keys += [RunKey("demo", "extract-terms", "c1", "without", 1)]
    script = {k.custom_id: [succeeded([_tool_use("toolu_x")], "tool_use"), succeeded([_text("end")])]
              for k in keys}
    script[keys[2].custom_id] = [succeeded([_text("quick")])]
    client = FakeBatchClient(script)
    series = tmp_path / "series"
    total = run_series(series, cases, client, MODEL, keys, plugins, guard=lambda n: True, sleep=_no_sleep)
    assert [len(batch) for batch in client.created] == [4, 3]
    assert all(len({r["custom_id"] for r in batch}) == len(batch) for batch in client.created)
    assert (total.submitted, total.applied, total.done, total.errors) == (7, 7, 4, 0)
    assert not total.budget_stopped
    recs = load_records(series)
    assert all(r.status == "done" for r in recs.values()) and len(recs) == 4
    without = recs[keys[3].id]
    assert [t["name"] for t in client.created[0][3]["params"]["tools"]] == ["Read", "Glob", "Grep", "Skill"]
    assert "skills are available" not in json.dumps(client.created[0][3]["params"]["system"])
    assert without.key.arm == "without"


def test_guard_false_stops_before_submit(tmp_path, plugins):
    cases, keys = _setup(_case("c1"), _case("c2"))
    client = FakeBatchClient({k.custom_id: [succeeded([_tool_use("toolu_1")], "tool_use")] for k in keys})
    series = tmp_path / "series"
    asked = []

    def guard(pending):
        asked.append(len(pending))
        return len(asked) == 1

    total = run_series(series, cases, client, MODEL, keys, plugins, guard=guard, sleep=_no_sleep)
    assert asked == [2, 2]
    assert len(client.created) == 1
    assert total.budget_stopped and total.submitted == 2
    assert all(r.status == "pending" for r in load_records(series).values())

    none = run_series(tmp_path / "other", cases, FakeBatchClient({}), MODEL, keys, plugins,
                      guard=lambda n: False, sleep=_no_sleep)
    assert none.budget_stopped and none.submitted == 0


def test_crash_after_create_before_batch_id_recorded_is_orphan_not_resubmitted(tmp_path, plugins, monkeypatch):
    from zavisha_core.eval import batch_exec

    cases, keys = _setup(_case())
    client = FakeBatchClient({keys[0].custom_id: [succeeded([_text("a")]), succeeded([_text("b")])]})
    series = tmp_path / "series"
    real_write = batch_exec._write_round

    class Crash(Exception):
        pass

    def write_then_crash(path, data):
        if data.get("batch_id"):
            raise Crash()  # create returned, the process dies before the batch id reaches disk
        real_write(path, data)

    monkeypatch.setattr(batch_exec, "_write_round", write_then_crash)
    with pytest.raises(Crash):
        run_round(series, cases, client, MODEL, keys, plugins, sleep=_no_sleep)
    monkeypatch.setattr(batch_exec, "_write_round", real_write)
    assert len(client.created) == 1
    data = json.loads((series / "rounds" / "1.json").read_text(encoding="utf-8"))
    assert data["batch_id"] is None and data["submitting"] is True
    assert data["runs"] == {keys[0].custom_id: keys[0].id} and data["submitted_at"]

    asked = []
    with pytest.raises(batch_exec.OrphanedSubmission) as exc:
        run_series(series, cases, client, MODEL, keys, plugins, guard=lambda n: asked.append(n) or True,
                   sleep=_no_sleep)
    assert len(client.created) == 1 and asked == []
    message = str(exc.value)
    assert str(series / "rounds" / "1.json") in message and data["submitted_at"] in message
    assert "Anthropic console" in message
    assert exc.value.path == series / "rounds" / "1.json"
    with pytest.raises(batch_exec.OrphanedSubmission):
        run_round(series, cases, client, MODEL, keys, plugins, sleep=_no_sleep)
    assert len(client.created) == 1
