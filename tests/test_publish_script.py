"""publish.py apply protocol end to end: fetch-list, observe, plan, next, record, adopt, status.

Every tracker result here is synthetic JSON shaped like the MCP tool results; nothing calls a tracker."""
import importlib.util
import io
import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from zavisha_core.publish_apply import arguments_sha
from zavisha_core.publish_ledger import load_ledger

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "publish" / "scripts" / "publish.py"
FIXTURE = REPO / "tests" / "fixtures" / "publish" / "project"
T0 = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)
CONFIG = """language: en
publish:
  target: clickup
  clickup:
    list_id: "901"
  field_map:
    identity: f-id
"""
UNITS = ("US-001", "US-002", "REQ-001", "NFR-001")


class Env:
    def __init__(self, root: Path, monkeypatch, capsys):
        self.root, self.monkeypatch, self.capsys = root, monkeypatch, capsys
        spec = importlib.util.spec_from_file_location("publish_cli_apply", SCRIPT)
        self.cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.cli)
        self.now = T0
        monkeypatch.setattr(self.cli, "_now", lambda: self.now)
        self.remote = {}  # unit id -> synthetic ClickUp task

    def run(self, *argv, stdin=None):
        self.capsys.readouterr()
        self.monkeypatch.setattr("sys.stdin", io.StringIO("" if stdin is None else
                                                         (stdin if isinstance(stdin, str) else json.dumps(stdin))))
        code = self.cli.main([argv[0], "--root", str(self.root), "--json", *argv[1:]])
        out = json.loads(self.capsys.readouterr().out)
        assert out["exit_code"] == code
        return code, out

    def runs(self):
        return self.root / ".zavisha" / "publish" / "runs"

    def ledger(self):
        return {e.unit_id: e for e in load_ledger(self.root).entries}

    # synthetic tracker ------------------------------------------------------------------------
    def task(self, uid, call_args, rid):
        return {"id": rid, "name": call_args["name"], "url": f"https://app.clickup.com/t/{rid}",
                "markdown_description": call_args["markdown_description"],
                "custom_fields": [{"id": "f-id", "name": "Zavisha ID", "type": "short_text", "value": uid}]}

    def search_result(self, uid):
        hit = self.remote.get(uid)
        return {"tasks": [hit] if hit else [], "has_more": False, "next_page": 0}

    def observe_all(self):
        code, out = self.run("fetch-list")
        assert code == 0
        for item in out["calls"]:
            uid = item["unit_id"]
            result = self.search_result(uid) if item["kind"] == "search" else self.remote.get(uid)
            self.run("observe", "--unit", uid, stdin={"kind": item["kind"], "result": result, "error": None})
        return out["calls"]

    def plan(self):
        self.observe_all()
        code, out = self.run("plan")
        return code, out

    def actions(self, out):
        return {i["unit_id"]: i["action"] for i in out["items"]}

    def apply_one(self, plan_id, *, readback=True, rid=None):
        code, out = self.run("next", "--plan", plan_id)
        if out["call"] is None:
            return code, out, None
        call = out["call"]
        uid = out["current_op"]["unit_id"]
        args = call["arguments"]
        rid = rid or (args.get("task_id") or f"86x{len(self.remote) + 1:03d}")
        self.remote[uid] = self.task(uid, args, rid)
        write = {"id": rid, "name": args["name"], "url": f"https://app.clickup.com/t/{rid}"}
        rb = self.remote[uid] if readback else None
        return self.run("record", "--op", out["current_op"]["operation_id"],
                        stdin={"write": write, "readback": rb}) + (out,)


@pytest.fixture()
def env(tmp_path, monkeypatch, capsys):
    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    (root / ".zavisha").mkdir()
    (root / ".zavisha" / "config.yml").write_text(CONFIG, encoding="utf-8", newline="\n")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    return Env(root, monkeypatch, capsys)


def publish_all(env):
    code, out = env.plan()
    assert code == 0, out
    plan_id = out["plan_id"]
    while True:
        code, rec, nxt = env.apply_one(plan_id)
        if nxt is None:
            assert code == 0 and rec["results"][0]["message"] == "nothing left"
            return plan_id
        assert code == 0, rec


# --- fetch-list / observe ----------------------------------------------------------------------

def test_fetch_list_searches_unledgered_units(env):
    code, out = env.run("fetch-list")
    assert code == 0
    assert {(c["unit_id"], c["kind"]) for c in out["calls"]} == {(u, "search") for u in UNITS}
    call = out["calls"][0]["call"]
    assert call["tool"] == "clickup_filter_tasks" and call["arguments"]["list_ids"] == ["901"]
    assert json.loads((env.runs() / "observations.json").read_text(encoding="utf-8"))["observations"] == []
    publish_all(env)
    code, out = env.run("fetch-list")
    assert {(c["unit_id"], c["kind"]) for c in out["calls"]} == {(u, "read") for u in UNITS}
    assert out["calls"][0]["call"]["tool"] == "clickup_get_task"


def test_fetch_list_starts_fresh_observations(env):
    env.observe_all()
    data = json.loads((env.runs() / "observations.json").read_text(encoding="utf-8"))
    assert len(data["observations"]) == 4
    env.run("fetch-list")
    code, out = env.run("plan")
    assert code == 1 and {env.actions(out)[u] for u in UNITS} == {"undetermined"}


def test_observe_incomplete_prints_next_page(env):
    env.run("fetch-list")
    code, out = env.run("observe", "--unit", "US-001",
                        stdin={"kind": "search", "result": {"tasks": [], "has_more": True, "next_page": 1},
                               "error": None})
    assert code == 2
    assert out["observation"]["status"] == "error" and "incomplete" in out["observation"]["detail"]
    (nxt,) = out["next_calls"]
    assert nxt["tool"] == "clickup_filter_tasks" and nxt["arguments"]["page"] == 1
    pages = [{"tasks": [], "has_more": True, "next_page": 1}, {"tasks": [], "has_more": False}]
    code, out = env.run("observe", "--unit", "US-001", stdin={"kind": "search", "result": pages, "error": None})
    assert code == 0 and out["observation"]["status"] == "absent" and out["next_calls"] == []
    data = json.loads((env.runs() / "observations.json").read_text(encoding="utf-8"))
    assert [o["status"] for o in data["observations"]] == ["absent"]


def test_observe_unverified_candidate_prints_reads_then_candidates_kind(env):
    env.run("fetch-list")
    bare = {"tasks": [{"id": "86x001", "name": "A title"}], "has_more": False, "next_page": 0}
    code, out = env.run("observe", "--unit", "US-001", stdin={"kind": "search", "result": bare, "error": None})
    assert code == 2 and out["observation"]["detail"] == "unverified candidates: 86x001"
    (nxt,) = out["next_calls"]
    assert nxt["tool"] == "clickup_get_task" and nxt["arguments"]["task_id"] == "86x001"
    mine = {"id": "86x001", "name": "A title", "markdown_description": "x",
            "custom_fields": [{"id": "f-id", "value": "US-001"}]}
    code, out = env.run("observe", "--unit", "US-001", stdin={"kind": "candidates", "result": [mine], "error": None})
    assert code == 0 and out["observation"]["status"] == "found" and out["observation"]["remote_id"] == "86x001"
    other = dict(mine, custom_fields=[{"id": "f-id", "value": "US-009"}])
    # a candidates observation counts only against this run's stored search (I1): observe the search again
    env.run("observe", "--unit", "US-001", stdin={"kind": "search", "result": bare, "error": None})
    code, out = env.run("observe", "--unit", "US-001", stdin={"kind": "candidates", "result": [other], "error": None})
    assert code == 0 and out["observation"]["status"] == "absent" and out["next_calls"] == []


@pytest.mark.parametrize("stdin", ["not json", "[]", {"result": None}, {"kind": "search", "error": 5},
                                   {"kind": 3, "result": None, "error": None}])
def test_observe_invalid_stdin_is_error(env, stdin):
    env.run("fetch-list")
    code, out = env.run("observe", "--unit", "US-001", stdin=stdin)
    assert code == 2 and out["results"][0]["status"] == "error"


def test_observe_kind_passes_through_to_adapter(env, monkeypatch):
    env.run("fetch-list")
    seen = {}
    from zavisha_core.adapters.clickup import ClickUpAdapter

    def fake(self, unit_id, result, error, now, *, kind, identity_field):
        seen["kind"] = kind
        raise ValueError(f"unknown kind {kind!r}")
    monkeypatch.setattr(ClickUpAdapter, "observe", fake)
    code, out = env.run("observe", "--unit", "US-001", stdin={"kind": "candidates", "result": [], "error": None})
    assert seen["kind"] == "candidates" and code == 2 and out["results"][0]["status"] == "error"


# --- plan / next / record ----------------------------------------------------------------------

def test_script_plan_never_writes_tracker_calls(env):
    code, out = env.plan()
    assert code == 0
    assert set(env.actions(out).values()) >= {"create"}
    assert env.actions(out)["knowledge/analysis/user-stories/returns.md"] == "skipped"
    assert len(out["plan_id"]) == 32
    assert not (env.runs() / "current-op.json").exists()
    assert "call" not in out and "calls" not in out
    assert (env.runs() / f"plan-{out['plan_id']}.json").is_file()
    assert load_ledger(env.root).entries == []


def test_next_marks_in_flight_and_writes_current_op(env):
    _, out = env.plan()
    plan_id = out["plan_id"]
    first = next(i for i in out["items"] if i["action"] == "create")
    code, nxt = env.run("next", "--plan", plan_id)
    assert code == 0
    call = nxt["call"]
    assert call["tool"] == "clickup_create_task"
    op = json.loads((env.runs() / "current-op.json").read_text(encoding="utf-8"))
    assert set(op) == {"operation_id", "plan_id", "unit_id", "tool", "arguments_sha", "created_at"}
    assert op["operation_id"] == first["operation_id"] and op["unit_id"] == first["unit_id"]
    assert op["plan_id"] == plan_id and op["tool"] == "clickup_create_task"
    assert op["arguments_sha"] == arguments_sha(call["arguments"])
    entry = env.ledger()[first["unit_id"]]
    assert entry.state == "in_flight" and entry.operation_id == first["operation_id"] and entry.remote_id is None


def test_next_refuses_reissue_of_in_flight_op(env):
    _, out = env.plan()
    env.run("next", "--plan", out["plan_id"])
    code, again = env.run("next", "--plan", out["plan_id"])
    assert code == 2 and again["call"] is None
    assert "operation in flight; run fetch-list, observe and adopt" in again["results"][0]["message"]


def test_record_without_readback_stays_in_flight(env):
    _, out = env.plan()
    code, rec, nxt = env.apply_one(out["plan_id"], readback=False)
    assert code == 2 and rec["results"][0]["status"] == "unverified"
    entry = env.ledger()[nxt["current_op"]["unit_id"]]
    assert entry.state == "in_flight" and entry.remote_id == "86x001"
    assert not (env.runs() / "current-op.json").exists()
    # a readback error is the same
    code, _ = env.run("record", "--op", nxt["current_op"]["operation_id"],
                      stdin={"write": {"id": "86x001"}, "readback": {"err": "x", "error": "boom"}})
    assert code == 2 and env.ledger()[entry.unit_id].state == "in_flight"


def test_record_completes_entry(env):
    _, out = env.plan()
    code, rec, nxt = env.apply_one(out["plan_id"])
    assert code == 0 and rec["results"][0]["status"] == "passed"
    uid = nxt["current_op"]["unit_id"]
    entry = env.ledger()[uid]
    assert entry.state == "published" and entry.remote_id == "86x001"
    assert entry.remote_url == "https://app.clickup.com/t/86x001"
    assert entry.operation_id == nxt["current_op"]["operation_id"]
    assert entry.local_sha == out_local_sha(env, out["plan_id"], uid)
    assert not (env.runs() / "current-op.json").exists()


def out_local_sha(env, plan_id, uid):
    return json.loads((env.runs() / f"plan-{plan_id}.json").read_text(encoding="utf-8"))["local_shas"][uid]


def test_full_publish_then_unchanged(env):
    publish_all(env)
    code, out = env.plan()
    assert code == 0 and {env.actions(out)[u] for u in UNITS} == {"unchanged"}


def test_record_mismatch_marks_unverified_and_plan_conflicts(env):
    _, out = env.plan()
    code, nxt = env.run("next", "--plan", out["plan_id"])
    uid, args = nxt["current_op"]["unit_id"], nxt["call"]["arguments"]
    converted = env.task(uid, {**args, "markdown_description": args["markdown_description"] + "\nExtra.\n"}, "86x001")
    env.remote[uid] = converted
    code, rec = env.run("record", "--op", nxt["current_op"]["operation_id"],
                        stdin={"write": {"id": "86x001"}, "readback": converted})
    assert code == 2 and rec["results"][0]["status"] == "unverified"
    assert "tracker changed the content on conversion" in rec["results"][0]["message"]
    entry = env.ledger()[uid]
    assert entry.state == "unverified" and entry.remote_id == "86x001" and entry.remote_sha
    # next skips it (never re-issues the write)
    code, nxt2 = env.run("next", "--plan", out["plan_id"])
    assert nxt2["call"] is None or nxt2["current_op"]["unit_id"] != uid
    code, out2 = env.plan()
    assert code == 1
    item = next(i for i in out2["items"] if i["unit_id"] == uid)
    assert item["action"] == "conflict" and "tracker changed content on conversion" in item["reason"]


def test_record_wrong_identity_in_readback_is_unverified(env):
    _, out = env.plan()
    code, nxt = env.run("next", "--plan", out["plan_id"])
    uid, args = nxt["current_op"]["unit_id"], nxt["call"]["arguments"]
    wrong = env.task("US-999", args, "86x001")
    code, rec = env.run("record", "--op", nxt["current_op"]["operation_id"],
                        stdin={"write": {"id": "86x001"}, "readback": wrong})
    assert code == 2 and rec["results"][0]["status"] == "unverified"
    assert env.ledger()[uid].state == "unverified"


def test_record_unknown_op_is_error(env):
    code, out = env.run("record", "--op", "f" * 32, stdin={"write": {"id": "1"}, "readback": None})
    assert code == 2 and out["results"][0]["status"] == "error"


def test_apply_refuses_stale_plan(env):
    _, out = env.plan()
    env.now = T0 + timedelta(minutes=31)
    code, nxt = env.run("next", "--plan", out["plan_id"])
    assert code == 1 and nxt["call"] is None and "older than 30 minutes" in nxt["results"][0]["message"]
    env.now = T0
    orders = env.root / "knowledge" / "analysis" / "user-stories" / "orders.md"
    orders.write_text(orders.read_text(encoding="utf-8").replace("one screen", "a single screen"),
                      encoding="utf-8", newline="\n")
    code, nxt = env.run("next", "--plan", out["plan_id"])
    assert code == 1 and "changed since the plan" in nxt["results"][0]["message"]
    assert load_ledger(env.root).entries == [] and not (env.runs() / "current-op.json").exists()
    code, nxt = env.run("next", "--plan", "nope")
    assert code == 2


# --- interruption and adopt --------------------------------------------------------------------

def test_in_flight_create_requires_identity_search_then_adopts(env):
    _, out = env.plan()
    code, nxt = env.run("next", "--plan", out["plan_id"])
    uid, args = nxt["current_op"]["unit_id"], nxt["call"]["arguments"]
    env.remote[uid] = env.task(uid, args, "86x001")  # the write landed, the session died before record
    # a new plan after the break: undetermined, never create
    code, out2 = env.plan()
    assert code == 1 and env.actions(out2)[uid] == "undetermined"
    calls = env.run("fetch-list")[1]["calls"]
    assert {"unit_id": uid, "kind": "search"} == {k: v for k, v in
                                                 next(c for c in calls if c["unit_id"] == uid).items() if k != "call"}
    # adopt with the identity search (one hit, description included)
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": env.search_result(uid)})
    assert code == 0, ad
    entry = env.ledger()[uid]
    assert entry.state == "published" and entry.remote_id == "86x001"
    code, out3 = env.plan()
    assert env.actions(out3)[uid] == "unchanged"
    assert code == 0
    # finishing the run publishes the others; no second create for the adopted unit
    created = []
    while True:
        code, nxt = env.run("next", "--plan", out3["plan_id"])
        if nxt["call"] is None:
            break
        created.append(nxt["current_op"]["unit_id"])
        a = nxt["call"]["arguments"]
        env.remote[nxt["current_op"]["unit_id"]] = env.task(nxt["current_op"]["unit_id"], a, "86y" + str(len(created)))
        env.run("record", "--op", nxt["current_op"]["operation_id"],
                stdin={"write": {"id": "86y" + str(len(created))}, "readback": env.remote[nxt["current_op"]["unit_id"]]})
    assert uid not in created


def test_adopt_search_without_description_asks_for_read(env):
    _, out = env.plan()
    _, nxt = env.run("next", "--plan", out["plan_id"])
    uid, args = nxt["current_op"]["unit_id"], nxt["call"]["arguments"]
    env.remote[uid] = env.task(uid, args, "86x001")
    bare = {k: v for k, v in env.remote[uid].items() if k != "markdown_description"}
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": [{"tasks": [bare], "has_more": False}]})
    assert code == 2 and ad["results"][0]["status"] == "unverified"
    assert ad["next_calls"][0]["tool"] == "clickup_get_task" and ad["next_calls"][0]["arguments"]["task_id"] == "86x001"
    assert env.ledger()[uid].state == "in_flight"
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "read", "result": env.remote[uid]})
    assert code == 0 and env.ledger()[uid].state == "published"


def test_adopt_zero_hits_allows_create_after_second_search(env):
    _, out = env.plan()
    _, nxt = env.run("next", "--plan", out["plan_id"])
    uid = nxt["current_op"]["unit_id"]  # the write never landed
    # R21: the first absent search is refused and remembered
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": env.search_result(uid)})
    assert code == 2 and ad["results"][0]["status"] == "unverified"
    msg = ad["results"][0]["message"]
    assert "search again after 2026-12-06T10:01:00+00:00; index may lag" in msg
    assert env.ledger()[uid].state == "in_flight"
    env.now = T0 + timedelta(seconds=59)
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": env.search_result(uid)})
    assert code == 2 and "search again after 2026-12-06T10:01:00+00:00" in ad["results"][0]["message"]
    assert uid in env.ledger()
    env.now = T0 + timedelta(seconds=61)
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": env.search_result(uid)})
    assert code == 0 and uid not in env.ledger(), ad
    code, out2 = env.plan()
    assert env.actions(out2)[uid] == "create"


def test_adopt_absent_uses_the_observed_first_search(env):
    _, out = env.plan()
    _, nxt = env.run("next", "--plan", out["plan_id"])
    uid = nxt["current_op"]["unit_id"]
    env.now = T0 + timedelta(minutes=1)
    env.run("fetch-list")
    code, ob = env.run("observe", "--unit", uid, stdin={"kind": "search", "result": env.search_result(uid)})
    assert ob["observation"]["status"] == "absent"
    # a repeated absent observation does not restart the clock
    env.now = T0 + timedelta(minutes=1, seconds=30)
    env.run("observe", "--unit", uid, stdin={"kind": "search", "result": env.search_result(uid)})
    env.now = T0 + timedelta(minutes=2, seconds=1)
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": env.search_result(uid)})
    assert code == 0 and uid not in env.ledger(), ad


def test_adopt_absent_after_fresh_run_is_refused_again(env):
    _, out = env.plan()
    _, nxt = env.run("next", "--plan", out["plan_id"])
    uid = nxt["current_op"]["unit_id"]
    env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": env.search_result(uid)})
    env.now = T0 + timedelta(seconds=90)
    env.run("fetch-list")  # a new run forgets the first search
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": env.search_result(uid)})
    assert code == 2 and "search again after 2026-12-06T10:02:30+00:00" in ad["results"][0]["message"]
    assert uid in env.ledger()


def test_next_prints_readback_for_update_and_readback_command_for_create(env):
    _, out = env.plan()
    code, nxt = env.run("next", "--plan", out["plan_id"])
    assert nxt["readback"] is None and "readback --op" in nxt["results"][0]["message"]
    op = nxt["current_op"]["operation_id"]
    uid, args = nxt["current_op"]["unit_id"], nxt["call"]["arguments"]
    code, rb = env.run("readback", "--op", op, stdin={"id": "86x001", "name": args["name"]})
    assert code == 0
    assert rb["readback"] == {"tool": "clickup_get_task",
                              "arguments": {"task_id": "86x001", "include": ["custom_fields", "description"]}}
    assert env.ledger()[uid].state == "in_flight" and env.ledger()[uid].remote_id is None  # changes nothing
    code, bad = env.run("readback", "--op", op, stdin={"err": "x", "error": "boom"})
    assert code == 2 and bad["readback"] is None
    code, bad = env.run("readback", "--op", "f" * 32, stdin={"id": "1"})
    assert code == 2 and bad["results"][0]["status"] == "error"
    env.remote[uid] = env.task(uid, args, "86x001")
    code, rec = env.run("record", "--op", op, stdin={"write": {"id": "86x001"}, "readback": env.remote[uid]})
    assert code == 0
    # an update carries its read-back call
    orders = env.root / "knowledge" / "analysis" / "user-stories" / "orders.md"
    publish_all(env)
    orders.write_text(orders.read_text(encoding="utf-8").replace("one screen", "a single screen"),
                      encoding="utf-8", newline="\n")
    _, out2 = env.plan()
    code, nxt2 = env.run("next", "--plan", out2["plan_id"])
    assert nxt2["call"]["tool"] == "clickup_update_task"
    rid = nxt2["call"]["arguments"]["task_id"]
    assert nxt2["readback"] == {"tool": "clickup_get_task",
                                "arguments": {"task_id": rid, "include": ["custom_fields", "description"]}}


def test_status_json_has_read_call_per_entry_with_remote_id(env):
    _, out = env.plan()
    _, rec, nxt = env.apply_one(out["plan_id"])
    _, nxt2 = env.run("next", "--plan", out["plan_id"])  # in flight, no remote id yet
    code, st = env.run("status")
    by = {e["unit_id"]: e for e in st["entries"]}
    done = by[nxt["current_op"]["unit_id"]]
    assert done["read_call"] == {"tool": "clickup_get_task",
                                 "arguments": {"task_id": "86x001", "include": ["custom_fields", "description"]}}
    assert by[nxt2["current_op"]["unit_id"]]["read_call"] is None


def test_adopt_duplicate_or_error_is_error(env):
    _, out = env.plan()
    _, nxt = env.run("next", "--plan", out["plan_id"])
    uid, args = nxt["current_op"]["unit_id"], nxt["call"]["arguments"]
    t1, t2 = env.task(uid, args, "1"), env.task(uid, args, "2")
    code, _ = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": {"tasks": [t1, t2], "has_more": False}})
    assert code == 2 and env.ledger()[uid].state == "in_flight"
    code, _ = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": None, "error": "timeout"})
    assert code == 2 and env.ledger()[uid].state == "in_flight"


def test_adopt_remote_differs_is_unverified_unless_accepted(env):
    _, out = env.plan()
    _, nxt = env.run("next", "--plan", out["plan_id"])
    uid, args = nxt["current_op"]["unit_id"], nxt["call"]["arguments"]
    env.remote[uid] = env.task(uid, {**args, "name": "Edited by hand"}, "86x001")
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": env.search_result(uid)})
    assert code == 2 and ad["results"][0]["status"] == "unverified"
    assert env.ledger()[uid].state == "unverified" and env.ledger()[uid].remote_id == "86x001"
    code, out2 = env.plan()
    assert code == 1 and env.actions(out2)[uid] == "conflict"
    # a human keeps the tracker's form
    code, ad = env.run("adopt", "--unit", uid, "--accept", stdin={"kind": "read", "result": env.remote[uid]})
    assert code == 0 and env.ledger()[uid].state == "published"
    _, out3 = env.plan()
    assert env.actions(out3)[uid] == "unchanged"


def test_adopt_absent_keeps_known_remote_id(env):
    _, out = env.plan()
    code, rec, nxt = env.apply_one(out["plan_id"], readback=False)
    uid = nxt["current_op"]["unit_id"]
    assert code == 2 and env.ledger()[uid].remote_id == "86x001"
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": {"tasks": [], "has_more": False}})
    assert code == 2 and ad["results"][0]["status"] == "error"
    assert "write landed as 86x001; read it" in ad["results"][0]["message"]
    assert ad["next_calls"][0]["tool"] == "clickup_get_task"
    entry = env.ledger()[uid]
    assert entry.state == "in_flight" and entry.remote_id == "86x001"
    code, out2 = env.plan()
    assert env.actions(out2)[uid] == "undetermined"


def test_fetch_list_reads_in_flight_entry_with_remote_id(env):
    _, out = env.plan()
    _, _, nxt = env.apply_one(out["plan_id"], readback=False)
    uid = nxt["current_op"]["unit_id"]
    code, fl = env.run("fetch-list")
    item = next(c for c in fl["calls"] if c["unit_id"] == uid)
    assert item["kind"] == "read" and item["call"]["tool"] == "clickup_get_task"
    assert item["call"]["arguments"]["task_id"] == "86x001"
    # in-flight update: the remote id is known as well, so it is read, never searched
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "read", "result": env.remote[uid]})
    assert code == 0 and env.ledger()[uid].state == "published"


def test_adopt_absent_without_entry_says_nothing_removed(env):
    code, ad = env.run("adopt", "--unit", "US-001", stdin={"kind": "search", "result": env.search_result("US-001")})
    assert code == 0 and "not in the ledger" in ad["results"][0]["message"]
    assert "removed" not in ad["results"][0]["message"]


def test_record_compares_with_sent_content_and_keeps_plan_sha(env):
    _, out = env.plan()
    _, nxt = env.run("next", "--plan", out["plan_id"])
    uid, args = nxt["current_op"]["unit_id"], nxt["call"]["arguments"]
    op = nxt["current_op"]["operation_id"]
    assert (env.runs() / f"op-{op}.json").is_file()
    orders = env.root / "knowledge" / "analysis" / "user-stories" / "orders.md"
    reqs = env.root / "knowledge" / "analysis" / "requirements.md"
    for f, a, b in ((orders, "one screen", "a single screen"), (orders, "the order list", "the full order list"),
                    (reqs, "every open order", "each open order"), (reqs, "loads quickly", "loads fast")):
        f.write_text(f.read_text(encoding="utf-8").replace(a, b), encoding="utf-8", newline="\n")
    env.remote[uid] = env.task(uid, args, "86x001")
    code, rec = env.run("record", "--op", op, stdin={"write": {"id": "86x001"}, "readback": env.remote[uid]})
    assert code == 0 and rec["results"][0]["status"] == "passed"
    assert env.ledger()[uid].local_sha == out_local_sha(env, out["plan_id"], uid)
    assert not (env.runs() / f"op-{op}.json").exists()
    _, out2 = env.plan()
    assert env.actions(out2)[uid] == "update"


def test_record_without_sent_content_is_error(env):
    _, out = env.plan()
    _, nxt = env.run("next", "--plan", out["plan_id"])
    op = nxt["current_op"]["operation_id"]
    (env.runs() / f"op-{op}.json").unlink()
    code, rec = env.run("record", "--op", op, stdin={"write": {"id": "86x001"}, "readback": None})
    assert code == 2 and rec["results"][0]["status"] == "error"
    assert env.ledger()[nxt["current_op"]["unit_id"]].state == "in_flight"


@pytest.mark.parametrize("cmd", ["fetch-list", "plan"])
def test_recovery_drops_leftover_current_op(env, cmd):
    _, out = env.plan()
    env.run("next", "--plan", out["plan_id"])
    assert (env.runs() / "current-op.json").is_file()
    env.run(cmd)
    assert not (env.runs() / "current-op.json").exists()


# --- status and exit codes ---------------------------------------------------------------------

def test_status_lists_in_flight_and_orphans(env):
    publish_all(env)
    _, out = env.plan()
    _, nxt = env.run("next", "--plan", out["plan_id"])  # nothing left
    reqs = env.root / "knowledge" / "analysis" / "requirements.md"
    text = reqs.read_text(encoding="utf-8")
    reqs.write_text("\n".join(l for l in text.split("\n") if not l.startswith("| NFR-001")), encoding="utf-8",
                    newline="\n")
    code, st = env.run("status")
    assert code == 0
    rows = {r["location"]: r for r in st["results"]}
    assert rows["NFR-001"]["check_id"] == "publish.status.orphan"
    assert len(st["entries"]) == 4


def test_exit_codes(env):
    # 1: undetermined items in the plan (nothing observed)
    code, _ = env.run("plan")
    assert code == 1
    # 0: clean plan
    code, out = env.plan()
    assert code == 0
    # 2: unverified record
    _, rec, _ = env.apply_one(out["plan_id"], readback=False)
    assert rec["exit_code"] == 2
    # 2: corrupt ledger
    (env.root / ".zavisha" / "publish" / "ledger.json").write_text("{bad", encoding="utf-8")
    for cmd in ("fetch-list", "plan", "status"):
        code, _ = env.run(cmd)
        assert code == 2
    # human output (no --json) is a table
    env.capsys.readouterr()
    env.monkeypatch.setattr("sys.stdin", io.StringIO(""))
    assert env.cli.main(["status", "--root", str(env.root)]) == 2
    assert "| check | status |" in env.capsys.readouterr().out


def test_root_defaults_to_claude_project_dir(env, monkeypatch, capsys):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(env.root))
    capsys.readouterr()
    assert env.cli.main(["fetch-list", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)["calls"]) == 4


def test_adopt_ignores_an_absent_observed_before_the_create(env):
    # plan at T0 stores an absent search; next at T0+5min issues the create; the write result is lost
    _, out = env.plan()
    env.now = T0 + timedelta(minutes=5)
    _, nxt = env.run("next", "--plan", out["plan_id"])
    uid = nxt["current_op"]["unit_id"]
    assert env.ledger()[uid].published_at == env.now
    env.now = T0 + timedelta(minutes=6)
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": env.search_result(uid)})
    assert code == 2 and ad["results"][0]["status"] == "unverified", ad
    assert "search again after 2026-12-06T10:07:00+00:00" in ad["results"][0]["message"]
    assert env.ledger()[uid].state == "in_flight"
    env.now = T0 + timedelta(minutes=6, seconds=59)
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": env.search_result(uid)})
    assert code == 2 and uid in env.ledger()
    env.now = T0 + timedelta(minutes=7, seconds=1)
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": env.search_result(uid)})
    assert code == 0 and uid not in env.ledger(), ad


# --- final review fixes ------------------------------------------------------------------------

def _bare(rid):
    return {"id": rid, "name": "A title"}


def _read(rid, uid):
    return {"id": rid, "name": "A title", "markdown_description": "x",
            "custom_fields": [{"id": "f-id", "value": uid}]}


def test_candidates_must_cover_every_listed_id(env):
    env.run("fetch-list")
    search = {"tasks": [_bare("t1"), _bare("t2")], "has_more": False, "next_page": 0}
    code, out = env.run("observe", "--unit", "US-001", stdin={"kind": "search", "result": search, "error": None})
    assert out["observation"]["detail"] == "unverified candidates: t1, t2"
    code, out = env.run("observe", "--unit", "US-001",
                        stdin={"kind": "candidates", "result": [_read("t1", "US-009")], "error": None})
    assert code == 2 and out["observation"]["status"] == "error"
    assert out["observation"]["detail"] == "candidate reads incomplete"
    data = json.loads((env.runs() / "observations.json").read_text(encoding="utf-8"))
    assert [o["detail"] for o in data["observations"]] == ["unverified candidates: t1, t2"]  # kept
    code, plan = env.run("plan")
    assert env.actions(plan)["US-001"] == "undetermined"
    # every listed id read: decided
    env.run("fetch-list")
    env.run("observe", "--unit", "US-001", stdin={"kind": "search", "result": search, "error": None})
    code, out = env.run("observe", "--unit", "US-001", stdin={
        "kind": "candidates", "result": [_read("t1", "US-009"), _read("t2", "US-008")], "error": None})
    assert code == 0 and out["observation"]["status"] == "absent"


def test_candidates_without_an_earlier_search_is_refused(env):
    env.run("fetch-list")
    code, out = env.run("observe", "--unit", "US-001",
                        stdin={"kind": "candidates", "result": [_read("t1", "US-009")], "error": None})
    assert code == 2 and out["observation"]["detail"] == "candidate reads incomplete"
    code, plan = env.run("plan")
    assert env.actions(plan)["US-001"] == "undetermined"


def test_adopt_candidates_checked_against_the_search(env):
    _, out = env.plan()
    _, nxt = env.run("next", "--plan", out["plan_id"])
    uid, args = nxt["current_op"]["unit_id"], nxt["call"]["arguments"]
    env.remote[uid] = env.task(uid, args, "t2")
    # no earlier search in this run for the unit
    env.run("fetch-list")
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "candidates", "result": [env.remote[uid]]})
    assert code == 2 and "candidate reads incomplete" in ad["results"][0]["message"]
    assert env.ledger()[uid].state == "in_flight"
    search = {"tasks": [_bare("t1"), _bare("t2")], "has_more": False, "next_page": 0}
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": search})
    assert code == 2 and len(ad["next_calls"]) == 2
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "candidates", "result": [env.remote[uid]]})
    assert code == 2 and "candidate reads incomplete" in ad["results"][0]["message"]
    code, ad = env.run("adopt", "--unit", uid,
                       stdin={"kind": "candidates", "result": [_read("t1", "US-009"), env.remote[uid]]})
    assert code == 0 and env.ledger()[uid].state == "published" and env.ledger()[uid].remote_id == "t2", ad


def test_adopt_candidates_rounds_keep_the_first_absent(env):
    # R29: an interrupted create whose identity search lists an unverified candidate; each recovery round
    # adopts the search, then the candidate reads. The candidate listing must not reset the R21 clock.
    _, out = env.plan()
    env.now = T0 + timedelta(minutes=5)
    _, nxt = env.run("next", "--plan", out["plan_id"])
    uid = nxt["current_op"]["unit_id"]
    search = {"tasks": [_bare("t1")], "has_more": False, "next_page": 0}
    other = [_read("t1", "US-009")]
    env.now = T0 + timedelta(minutes=6)
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": search})
    assert code == 2 and len(ad["next_calls"]) == 1
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "candidates", "result": other})
    assert code == 2 and "search again after 2026-12-06T10:07:00+00:00" in ad["results"][0]["message"], ad
    env.now = T0 + timedelta(minutes=7, seconds=10)
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "search", "result": search})
    assert code == 2 and uid in env.ledger()
    code, ad = env.run("adopt", "--unit", uid, stdin={"kind": "candidates", "result": other})
    assert code == 0 and uid not in env.ledger(), ad


def test_plan_treats_old_observations_as_not_observed(env):
    env.observe_all()
    env.now = T0 + timedelta(minutes=61)
    code, out = env.run("plan")
    assert code == 1
    item = next(i for i in out["items"] if i["unit_id"] == "US-001")
    assert item["action"] == "undetermined" and "observation stale; run fetch-list" in item["reason"]
    # a run started over an hour ago is stale even when an observation inside it is new
    env.run("observe", "--unit", "US-001", stdin={"kind": "search", "result": env.search_result("US-001")})
    code, out = env.run("plan")
    assert env.actions(out)["US-001"] == "undetermined"
    env.observe_all()
    code, out = env.run("plan")
    assert code == 0 and env.actions(out)["US-001"] == "create"


def test_update_that_never_landed_is_planned_again(env):
    publish_all(env)
    orders = env.root / "knowledge" / "analysis" / "user-stories" / "orders.md"
    orders.write_text(orders.read_text(encoding="utf-8").replace("one screen", "a single screen"),
                      encoding="utf-8", newline="\n")
    _, out = env.plan()
    code, nxt = env.run("next", "--plan", out["plan_id"])
    uid = nxt["current_op"]["unit_id"]
    assert nxt["call"]["tool"] == "clickup_update_task"
    # the update failed (tool error); the tracker still has the old content
    code, rec = env.run("record", "--op", nxt["current_op"]["operation_id"],
                        stdin={"write": {"error": "timeout"}, "readback": None})
    assert code == 2 and env.ledger()[uid].state == "in_flight"
    code, ad = env.run("adopt", "--unit", uid, "--accept", stdin={"kind": "read", "result": env.remote[uid]})
    assert code == 0, ad
    assert "update did not land" in ad["results"][0]["message"]
    assert env.ledger()[uid].state == "published"
    code, out2 = env.plan()
    assert env.actions(out2)[uid] == "update"


def test_adopt_refuses_a_different_remote_id(env):
    publish_all(env)
    uid = "US-001"
    old = env.ledger()[uid].remote_id
    other = dict(env.remote[uid], id="99z999")
    code, ad = env.run("adopt", "--unit", uid, "--accept", stdin={"kind": "read", "result": other})
    assert code == 1 and ad["results"][0]["status"] == "failed"
    assert "remote id differs" in ad["results"][0]["message"]
    assert env.ledger()[uid].remote_id == old


def test_used_marker_lifecycle(env):
    used = env.runs() / "current-op.used"
    _, out = env.plan()
    _, nxt = env.run("next", "--plan", out["plan_id"])
    used.write_text("x\n", encoding="utf-8")  # the guard marked the write as issued
    uid, args = nxt["current_op"]["unit_id"], nxt["call"]["arguments"]
    env.remote[uid] = env.task(uid, args, "86x001")
    env.run("record", "--op", nxt["current_op"]["operation_id"],
            stdin={"write": {"id": "86x001"}, "readback": env.remote[uid]})
    assert not used.exists()
    used.write_text("x\n", encoding="utf-8")  # a leftover marker
    _, nxt2 = env.run("next", "--plan", out["plan_id"])
    assert nxt2["call"] is not None and not used.exists()
    for cmd in ("fetch-list", "plan"):
        used.write_text("x\n", encoding="utf-8")
        env.run(cmd)
        assert not used.exists(), cmd
