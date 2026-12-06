"""Publish ledger: versioned JSON, UTC timestamps, per-target view, never an empty ledger from a bad file."""
import json
from datetime import datetime, timedelta, timezone

from zavisha_core.publish_ledger import Ledger, LedgerEntry, ledger_path, load_ledger, save_ledger
from zavisha_core.results import CheckResult, CheckStatus

T0 = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)


def entry(target="clickup", unit_id="US-001", **kw):
    base = dict(target=target, unit_id=unit_id, remote_id="r1", remote_url="https://x/r1", local_sha="a" * 64,
                remote_sha="b" * 64, published_at=T0, operation_id="c" * 32, state="published")
    return LedgerEntry(**{**base, **kw})


def test_missing_ledger_is_empty(tmp_path):
    assert load_ledger(tmp_path) == Ledger()


def test_roundtrip_keeps_both_targets_and_utc(tmp_path):
    local = timezone(timedelta(hours=2))
    ledger = Ledger([entry("clickup"), entry("jira", published_at=datetime(2026, 12, 6, 12, 0, tzinfo=local))])
    save_ledger(tmp_path, ledger)
    data = json.loads(ledger_path(tmp_path).read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["entries"][1]["published_at"] == "2026-12-06T10:00:00+00:00"
    loaded = load_ledger(tmp_path)
    assert loaded.entries == [entry("clickup"), entry("jira")]
    assert loaded.entries[1].published_at.tzinfo is not None
    assert set(loaded.for_target("jira")) == {"US-001"}
    assert loaded.for_target("jira")["US-001"].target == "jira"


def test_upsert_replaces_same_target_and_unit(tmp_path):
    ledger = Ledger([entry("clickup"), entry("jira")])
    ledger.upsert(entry("clickup", state="in_flight"))
    assert len(ledger.entries) == 2
    assert ledger.for_target("clickup")["US-001"].state == "in_flight"


def test_corrupt_ledger_is_error(tmp_path):
    path = ledger_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    result = load_ledger(tmp_path)
    assert isinstance(result, CheckResult) and result.status == CheckStatus.ERROR


def test_wrong_schema_is_error(tmp_path):
    path = ledger_path(tmp_path)
    path.parent.mkdir(parents=True)
    good = {**json.loads(json.dumps({"version": 1, "entries": []}))}
    cases = [
        {"version": 2, "entries": []},
        {"entries": []},
        {"version": 1},
        {**good, "entries": [{"target": "clickup"}]},
        {**good, "entries": [{**_dict(entry()), "state": "weird"}]},
        {**good, "entries": [{**_dict(entry()), "published_at": "yesterday"}]},
        [],
    ]
    for case in cases:
        path.write_text(json.dumps(case), encoding="utf-8")
        result = load_ledger(tmp_path)
        assert isinstance(result, CheckResult) and result.status == CheckStatus.ERROR, case


def _dict(e):
    return {**e.__dict__, "published_at": e.published_at.isoformat()}


def test_ledger_path_is_directory_is_error(tmp_path):
    ledger_path(tmp_path).mkdir(parents=True)
    result = load_ledger(tmp_path)
    assert isinstance(result, CheckResult) and result.status == CheckStatus.ERROR


def test_duplicate_entries_are_error(tmp_path):
    ledger = Ledger([entry(), entry(state="in_flight")])
    save_ledger(tmp_path, ledger)
    result = load_ledger(tmp_path)
    assert isinstance(result, CheckResult) and result.status == CheckStatus.ERROR
    assert "duplicate" in result.message
    save_ledger(tmp_path, Ledger([entry("clickup"), entry("jira")]))  # same unit, other target is fine
    assert isinstance(load_ledger(tmp_path), Ledger)


def test_naive_timestamp_is_error(tmp_path):
    save_ledger(tmp_path, Ledger([entry()]))
    path = ledger_path(tmp_path)
    path.write_text(path.read_text(encoding="utf-8").replace("+00:00", ""), encoding="utf-8")
    assert load_ledger(tmp_path).status == CheckStatus.ERROR


def test_states_include_unverified(tmp_path):
    from zavisha_core.publish_ledger import STATES
    assert STATES == ("published", "in_flight", "unverified")
    save_ledger(tmp_path, Ledger([entry(state="unverified")]))
    assert load_ledger(tmp_path).entries[0].state == "unverified"
