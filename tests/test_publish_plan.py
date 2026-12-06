"""Three-way plan: local vs ledger vs tracker. Fail closed; orphans reported, never deleted."""
import json

import pytest
from datetime import datetime, timedelta, timezone

from zavisha_core.publish_config import Destination
from zavisha_core.publish_ledger import Ledger, LedgerEntry
from zavisha_core.publish_plan import (Observation, build_plan, load_observations, load_plan, plan_path,
                                       save_observations, save_plan)
from zavisha_core.publish_units import Unit, canonical_sha
from zavisha_core.results import CheckResult, CheckStatus

NOW = datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc)
DEST = Destination("clickup", {"list_id": "L1"}, "f-id")


def unit(uid="US-001", body="Plain text.\n", title="A title", problems=()):
    return Unit(uid, "story", title, body, "knowledge/analysis/user-stories/a.md", tuple(problems))


def entry(u, target="clickup", **kw):
    base = dict(target=target, unit_id=u.id, remote_id="r1", remote_url="https://x/r1", local_sha=canonical_sha(u),
                remote_sha="rs1", published_at=NOW, operation_id="c" * 32, state="published")
    return LedgerEntry(**{**base, **kw})


def obs(u, status="found", remote_id="r1", remote_sha="rs1", detail=""):
    return Observation(u.id, status, remote_id, remote_sha, NOW, detail)


def plan_for(units, ledger=(), observations=(), **kw):
    return build_plan(units, Ledger(list(ledger)), list(observations), DEST, NOW, **kw)


def item(plan, uid):
    return next(i for i in plan.items if i.unit_id == uid)


def test_plan_new_unit_is_create():
    u = unit()
    plan = plan_for([u], observations=[obs(u, "absent", None, None)])
    assert item(plan, u.id).action == "create"
    assert len(item(plan, u.id).operation_id) == 32
    assert plan.local_shas == {u.id: canonical_sha(u)}
    assert len(plan.plan_id) == 32 and plan.target == "clickup"


def test_plan_unchanged():
    u = unit()
    i = item(plan_for([u], [entry(u)], [obs(u)]), u.id)
    assert i.action == "unchanged" and i.operation_id is None


def test_plan_local_change_is_update():
    u = unit()
    old = entry(u, local_sha="0" * 64)
    i = item(plan_for([u], [old], [obs(u)]), u.id)
    assert i.action == "update" and len(i.operation_id) == 32


def test_plan_remote_change_is_conflict():
    u = unit()
    i = item(plan_for([u], [entry(u)], [obs(u, remote_sha="other")]), u.id)
    assert i.action == "conflict" and "changed in tracker" in i.reason and i.operation_id is None


def test_plan_both_changed_is_conflict():
    u = unit()
    i = item(plan_for([u], [entry(u, local_sha="0" * 64)], [obs(u, remote_sha="other")]), u.id)
    assert i.action == "conflict" and "changed in both" in i.reason


def test_plan_access_error_is_undetermined_not_create():
    """Review focus: a tracker we could not read must never lead to a duplicate create."""
    u = unit()
    for ledger in ([], [entry(u)]):
        for observations in ([obs(u, "error", None, None, "HTTP 403")], ):
            i = item(plan_for([u], ledger, observations), u.id)
            assert i.action == "undetermined" and i.operation_id is None
            assert "HTTP 403" in i.reason
    assert item(plan_for([u], [entry(u)]), u.id).action == "undetermined"  # ledgered, not observed


def test_plan_absent_after_publish_is_conflict():
    u = unit()
    i = item(plan_for([u], [entry(u)], [obs(u, "absent", None, None)]), u.id)
    assert i.action == "conflict" and "deleted in tracker" in i.reason


def test_plan_orphan_reported_never_deleted():
    """Review focus: a ledger entry without a unit is only reported, with no operation to run."""
    u, gone = unit(), unit("US-009")
    ledger = Ledger([entry(u), entry(gone), entry(unit("US-777"), target="jira")])
    plan = build_plan([u], ledger, [obs(u)], DEST, NOW)
    orphans = [i for i in plan.items if i.action == "orphan"]
    assert [o.unit_id for o in orphans] == ["US-009"]  # the jira entry is not ours
    assert orphans[0].operation_id is None
    assert all(i.action not in ("delete", "update", "create") or i.unit_id == u.id for i in plan.items)
    assert len(ledger.entries) == 3  # the ledger itself is untouched


def test_plan_blocked_on_unsupported_markdown():
    u = unit(body="# H1 heading\n")
    i = item(plan_for([u], observations=[obs(u, "absent", None, None)]), u.id)
    assert i.action == "blocked" and i.operation_id is None and i.reason


def test_plan_blocked_on_unit_problems():
    u = unit(problems=["unresolved role ROLE-3", "placeholder row"])
    i = item(plan_for([u]), u.id)
    assert i.action == "blocked" and i.reason.startswith("unresolved role ROLE-3; placeholder row")


def test_plan_blocked_on_title_markup():
    u = unit(title="Use `# x` and **bold** | <b>")
    i = item(plan_for([u]), u.id)
    assert i.action == "blocked"
    custom = plan_for([unit()], check=lambda unit_: ["too long"])
    assert custom.items[0].action == "blocked" and custom.items[0].reason == "too long"


def test_plan_blocked_wins_over_ledger_state():
    u = unit(problems=["placeholder row"])
    i = item(plan_for([u], [entry(u, state="in_flight")], [obs(u)]), u.id)
    assert i.action == "blocked"


def test_plan_unledgered_found_is_conflict():
    u = unit()
    i = item(plan_for([u], observations=[obs(u)]), u.id)
    assert i.action == "conflict" and "adopt" in i.reason and i.operation_id is None


def test_plan_unledgered_error_is_undetermined():
    u = unit()
    i = item(plan_for([u], observations=[obs(u, "error", None, None, "timeout")]), u.id)
    assert i.action == "undetermined"


def test_plan_in_flight_is_undetermined():
    u = unit()
    i = item(plan_for([u], [entry(u, state="in_flight")], [obs(u)]), u.id)
    assert i.action == "undetermined" and "search by identity first" in i.reason


def test_plan_found_without_readable_content_is_undetermined():
    u = unit()
    i = item(plan_for([u], [entry(u)], [obs(u, remote_sha=None)]), u.id)
    assert i.action == "undetermined" and "not readable" in i.reason


def test_plan_remote_id_mismatch_is_conflict():
    u = unit()
    i = item(plan_for([u], [entry(u)], [obs(u, remote_id="r2")]), u.id)
    assert i.action == "conflict" and "remote id differs from ledger" in i.reason


def test_plan_ignores_ledger_entries_of_other_target():
    u = unit()
    i = item(plan_for([u], [entry(u, target="jira")], [obs(u, "absent", None, None)]), u.id)
    assert i.action == "create"


def test_plan_skipped_drafts_listed():
    rows = [CheckResult("publish.unit.draft", CheckStatus.SKIPPED, "a.md is not approved", "knowledge/a.md")]
    plan = plan_for([unit()], skipped=rows)
    skipped = [i for i in plan.items if i.action == "skipped"]
    assert [(s.unit_id, s.reason, s.operation_id) for s in skipped] == [("knowledge/a.md", "a.md is not approved", None)]


def test_plan_stale_or_changed_is_refused(tmp_path):
    u = unit()
    plan = plan_for([u])
    save_plan(tmp_path, plan)
    assert plan_path(tmp_path, plan.plan_id).is_file()

    ok = load_plan(tmp_path, plan.plan_id, [u], NOW + timedelta(minutes=29))
    assert ok.plan_id == plan.plan_id and ok.items == plan.items and ok.created_at == NOW
    assert ok.local_shas == plan.local_shas

    stale = load_plan(tmp_path, plan.plan_id, [u], NOW + timedelta(minutes=31))
    assert isinstance(stale, CheckResult) and stale.status == CheckStatus.FAILED

    changed = load_plan(tmp_path, plan.plan_id, [unit(body="Edited.\n")], NOW)
    assert isinstance(changed, CheckResult) and changed.status == CheckStatus.FAILED

    gone = load_plan(tmp_path, plan.plan_id, [], NOW)
    assert isinstance(gone, CheckResult) and gone.status == CheckStatus.FAILED


def test_load_plan_missing_or_corrupt_is_error(tmp_path):
    missing = load_plan(tmp_path, "a" * 32, [], NOW)
    assert isinstance(missing, CheckResult) and missing.status == CheckStatus.ERROR
    bad = plan_path(tmp_path, "b" * 32)
    bad.parent.mkdir(parents=True)
    bad.write_text("{oops", encoding="utf-8")
    assert load_plan(tmp_path, "b" * 32, [], NOW).status == CheckStatus.ERROR
    bad.write_text(json.dumps({"plan_id": "b" * 32}), encoding="utf-8")
    assert load_plan(tmp_path, "b" * 32, [], NOW).status == CheckStatus.ERROR
    assert load_plan(tmp_path, "../../x", [], NOW).status == CheckStatus.ERROR


def test_observations_roundtrip(tmp_path):
    u = unit()
    saved = [obs(u), obs(unit("US-002"), "error", None, None, "boom")]
    save_observations(tmp_path, "d" * 32, saved)
    assert load_observations(tmp_path, "d" * 32) == saved
    missing = load_observations(tmp_path, "e" * 32)
    assert isinstance(missing, CheckResult) and missing.status == CheckStatus.ERROR


def test_plan_unledgered_unobserved_is_undetermined():
    u = unit()
    i = item(plan_for([u]), u.id)
    assert i.action == "undetermined" and i.operation_id is None and "run observe first" in i.reason


def test_plan_duplicate_observations_fail_closed():
    u = unit()
    err, absent = obs(u, "error", None, None, "timeout"), obs(u, "absent", None, None)
    for pair in ([err, absent], [absent, err]):
        i = item(plan_for([u], observations=pair), u.id)
        assert i.action == "undetermined" and "conflicting observations" in i.reason
    disagree = [obs(u), obs(u, remote_sha="other")]
    assert item(plan_for([u], [entry(u)], disagree), u.id).action == "undetermined"
    same = [obs(u, "absent", None, None), obs(u, "absent", None, None)]
    assert item(plan_for([u], observations=same), u.id).action == "create"


def test_plan_rejects_naive_now(tmp_path):
    u = unit()
    with pytest.raises(ValueError):
        build_plan([u], Ledger(), [], DEST, datetime(2026, 12, 6, 10, 0))
    plan = plan_for([u])
    save_plan(tmp_path, plan)
    assert load_plan(tmp_path, plan.plan_id, [u], datetime(2026, 12, 6, 10, 0)).status == CheckStatus.ERROR


def test_plan_age_boundary_and_future(tmp_path):
    u = unit()
    plan = plan_for([u])
    save_plan(tmp_path, plan)
    assert isinstance(load_plan(tmp_path, plan.plan_id, [u], NOW + timedelta(minutes=30)), type(plan))
    assert load_plan(tmp_path, plan.plan_id, [u], NOW + timedelta(minutes=30, seconds=1)).status == CheckStatus.FAILED
    future = load_plan(tmp_path, plan.plan_id, [u], NOW - timedelta(seconds=1))
    assert isinstance(future, CheckResult) and future.status == CheckStatus.FAILED


def test_plan_file_validation(tmp_path):
    u = unit()
    plan = plan_for([u], observations=[obs(u, "absent", None, None)])
    path = save_plan(tmp_path, plan)
    good = json.loads(path.read_text(encoding="utf-8"))
    for mutate in (lambda d: d["items"][0].update(action="explode"),
                   lambda d: d["items"][0].update(operation_id=None),
                   lambda d: d["items"][0].update(operation_id="short"),
                   lambda d: d["items"][0].update(action="unchanged")):
        data = json.loads(json.dumps(good))
        mutate(data)
        path.write_text(json.dumps(data), encoding="utf-8")
        assert load_plan(tmp_path, plan.plan_id, [u], NOW).status == CheckStatus.ERROR


def test_operation_ids_distinct_and_survive_save_load(tmp_path):
    units = [unit(f"US-{n:03d}") for n in range(5)]
    plan = plan_for(units, observations=[obs(x, "absent", None, None) for x in units])
    ids = [i.operation_id for i in plan.items]
    assert len(set(ids)) == 5
    save_plan(tmp_path, plan)
    assert [i.operation_id for i in load_plan(tmp_path, plan.plan_id, units, NOW).items] == ids


def test_observations_bad_status_is_error(tmp_path):
    u = unit()
    path = save_observations(tmp_path, "f" * 32, [obs(u)])
    data = json.loads(path.read_text(encoding="utf-8"))
    data[0]["status"] = "maybe"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load_observations(tmp_path, "f" * 32).status == CheckStatus.ERROR


def test_plan_blocked_when_too_long():
    from zavisha_core.adapters.tracker import adapter_for
    from zavisha_core.publish_plan import default_check

    def check(u):
        return [*default_check(u), *adapter_for("clickup").limits_check(u)]

    long_name = unit(title="t" * 256)
    long_body = unit("US-002", body="b" * 50001)
    fine = unit("US-003")
    plan = plan_for([long_name, long_body, fine], observations=[obs(u, "absent", None, None) for u in (long_name, long_body, fine)],
                    check=check)
    assert item(plan, "US-001").action == "blocked" and item(plan, "US-001").reason == "too long: name"
    assert item(plan, "US-002").action == "blocked" and item(plan, "US-002").reason == "too long: description"
    assert item(plan, "US-003").action == "create"
