"""Apply protocol (core level): canonical argument hash, ledger states, observation run file, follow-up calls."""
import json
from datetime import datetime, timezone

import pytest

from zavisha_core import publish_apply as pa
from zavisha_core.adapters.tracker import adapter_for
from zavisha_core.publish_config import Destination
from zavisha_core.publish_ledger import Ledger, LedgerEntry, ledger_path, load_ledger, save_ledger
from zavisha_core.publish_plan import Observation, build_plan
from zavisha_core.publish_units import Unit, canonical_sha
from zavisha_core.results import CheckResult, CheckStatus

NOW = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)
DEST = Destination("clickup", {"list_id": "901"}, "f-id")


def unit(uid="US-001"):
    return Unit(uid, "story", "A title", "Plain text.\n", "knowledge/analysis/user-stories/a.md")


def test_arguments_sha_canonical():
    a = {"name": "Zamówienia – łódź", "list_id": "901", "custom_fields": [{"id": "f", "value": "US-001"}]}
    b = {"custom_fields": [{"value": "US-001", "id": "f"}], "list_id": "901", "name": "Zamówienia – łódź"}
    assert pa.arguments_sha(a) == pa.arguments_sha(b)
    assert len(pa.arguments_sha(a)) == 64
    import hashlib
    canonical = '{"custom_fields":[{"id":"f","value":"US-001"}],"list_id":"901","name":"Zamówienia – łódź"}'
    assert pa.arguments_sha(a) == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    assert pa.arguments_sha({**a, "name": "Zamowienia - lodz"}) != pa.arguments_sha(a)


def _entry(**kw):
    base = dict(target="clickup", unit_id="US-001", remote_id="r1", remote_url="", local_sha="a" * 64,
                remote_sha="b" * 64, published_at=NOW, operation_id="c" * 32, state="published")
    return LedgerEntry(**{**base, **kw})


def test_ledger_accepts_unverified_and_null_remote_only_in_flight(tmp_path):
    save_ledger(tmp_path, Ledger([_entry(state="unverified"),
                                  _entry(unit_id="US-002", state="in_flight", remote_id=None, remote_url=None,
                                         remote_sha=None)]))
    loaded = load_ledger(tmp_path)
    assert isinstance(loaded, Ledger)
    assert {e.state for e in loaded.entries} == {"unverified", "in_flight"}
    for state in ("published", "unverified"):
        data = json.loads(ledger_path(tmp_path).read_text(encoding="utf-8"))
        data["entries"][0].update(state=state, remote_id=None)
        ledger_path(tmp_path).write_text(json.dumps(data), encoding="utf-8")
        bad = load_ledger(tmp_path)
        assert isinstance(bad, CheckResult) and bad.status is CheckStatus.ERROR


def test_plan_unverified_entry_is_conflict():
    u = unit()
    e = _entry(local_sha=canonical_sha(u), state="unverified")
    obs = Observation(u.id, "found", "r1", "b" * 64, NOW)
    plan = build_plan([u], Ledger([e]), [obs], DEST, NOW)
    assert plan.items[0].action == "conflict"
    assert plan.items[0].reason == "tracker changed content on conversion; check it, then adopt"


def test_start_run_resets_observations(tmp_path):
    pa.start_run(tmp_path, NOW)
    pa.store_observation(tmp_path, Observation("US-001", "absent", None, None, NOW))
    pa.store_observation(tmp_path, Observation("US-001", "found", "r1", "s", NOW))
    loaded = pa.load_run_observations(tmp_path)
    assert [o.status for o in loaded] == ["found"]  # last wins per unit
    pa.start_run(tmp_path, NOW)
    assert pa.load_run_observations(tmp_path) == []


def test_follow_up_next_page_for_incomplete_search():
    adapter = adapter_for("clickup")
    pages = [{"tasks": [], "has_more": True, "next_page": 1}]
    obs = adapter.observe("US-001", pages, None, NOW, kind="search", identity_field="f-id")
    calls = pa.follow_up_calls(adapter, DEST, "US-001", obs, pages)
    assert len(calls) == 1 and calls[0].arguments["page"] == 1
    jira = adapter_for("jira")
    jdest = Destination("jira", {"cloud_id": "c", "project_key": "PRJ"}, "customfield_10050")
    page = {"issues": [], "nextPageToken": "tok2"}
    obs = jira.observe("US-001", page, None, NOW, kind="search", identity_field=jdest.identity_field)
    assert pa.follow_up_calls(jira, jdest, "US-001", obs, page)[0].arguments["nextPageToken"] == "tok2"
    done = Observation("US-001", "absent", None, None, NOW)
    assert pa.follow_up_calls(adapter, DEST, "US-001", done, pages) == []
