import os
import threading
from datetime import datetime, timedelta, timezone

import pytest
import yaml

from zavisha_core import release_log as log
from zavisha_core.release_spec import ReleaseError, Step, log_path
from zavisha_core.results import CheckResult, CheckStatus

SHA = "a" * 40
SHA2 = "b" * 40
NOW = datetime(2026, 12, 28, 8, 0, tzinfo=timezone(timedelta(hours=1)))


def step(step_id, only="always"):
    return Step(step_id, step_id.title(), "manual", "do it", "it is done", "docs/deploy.md", only=only)


def refused(call, *args, **kwargs):
    with pytest.raises(ReleaseError) as info:
        call(*args, **kwargs)
    assert info.value.check_id == "release.log"
    return info.value.message


def test_load_without_a_file_is_empty(tmp_path):
    assert log.load(tmp_path, "REL-001") == []


def test_start_writes_one_entry(tmp_path):
    log.start(tmp_path, "REL-001", SHA, NOW, "first one")
    [entry] = log.load(tmp_path, "REL-001")
    assert (entry.at, entry.event, entry.id, entry.result, entry.note) == (
        "2026-12-28T08:00:00+01:00", "started", SHA, "ok", "first one")


def test_the_file_is_a_yaml_list(tmp_path):
    log.start(tmp_path, "REL-001", SHA, NOW)
    data = yaml.safe_load(log_path(tmp_path, "REL-001").read_text(encoding="utf-8"))
    assert data == [{"at": "2026-12-28T08:00:00+01:00", "event": "started", "id": SHA, "result": "ok", "note": ""}]


def test_a_bad_release_id_is_refused(tmp_path):
    with pytest.raises(ReleaseError):
        log.start(tmp_path, "../REL-001", SHA, NOW)


def test_a_time_without_a_zone_is_refused(tmp_path):
    with pytest.raises(ValueError):
        log.start(tmp_path, "REL-001", SHA, datetime(2026, 12, 28, 8, 0))
    assert log.load(tmp_path, "REL-001") == []


def test_only_one_release_at_a_time(tmp_path):
    log.start(tmp_path, "REL-001", SHA, NOW)
    assert "REL-001" in refused(log.start, tmp_path, "REL-002", SHA2, NOW)
    assert log.in_progress(tmp_path) == ["REL-001"]
    log.finish(tmp_path, "REL-001", "released", "", NOW)
    log.start(tmp_path, "REL-002", SHA2, NOW)
    assert log.in_progress(tmp_path) == ["REL-002"]


def test_a_release_is_started_only_once(tmp_path):
    log.start(tmp_path, "REL-001", SHA, NOW)
    refused(log.start, tmp_path, "REL-001", SHA, NOW)
    log.finish(tmp_path, "REL-001", "stopped", "not today", NOW)
    refused(log.start, tmp_path, "REL-001", SHA, NOW)
    assert len(log.load(tmp_path, "REL-001")) == 2


def test_two_releases_started_at_once(tmp_path):
    barrier = threading.Barrier(8)
    outcomes = []

    def run(number):
        barrier.wait()
        try:
            log.start(tmp_path, f"REL-{number:03d}", SHA, NOW)
            outcomes.append("started")
        except ReleaseError:
            outcomes.append("refused")

    threads = [threading.Thread(target=run, args=(n,)) for n in range(1, 9)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["refused"] * 7 + ["started"]
    assert len(log.in_progress(tmp_path)) == 1


def test_a_held_lock_refuses_the_write(tmp_path, monkeypatch):
    monkeypatch.setattr(log, "LOCK_SECONDS", 0.1)
    with log._locked(tmp_path):
        refused(log.start, tmp_path, "REL-001", SHA, NOW)
    assert log.load(tmp_path, "REL-001") == []


@pytest.mark.parametrize("call", [
    lambda root: log.record_step(root, "REL-001", "deploy", "done", "", NOW),
    lambda root: log.record_health(root, "REL-001", [], NOW),
    lambda root: log.finish(root, "REL-001", "released", "", NOW),
])
def test_writes_need_a_started_and_unfinished_release(tmp_path, call):
    refused(call, tmp_path)
    log.start(tmp_path, "REL-001", SHA, NOW)
    log.finish(tmp_path, "REL-001", "released", "", NOW)
    refused(call, tmp_path)


def test_steps_and_rollback_steps_are_recorded(tmp_path):
    log.start(tmp_path, "REL-001", SHA, NOW)
    log.record_step(tmp_path, "REL-001", "deploy", "done", "", NOW)
    log.record_step(tmp_path, "REL-001", "previous", "done", "", NOW, rollback=True)
    assert [(e.event, e.id, e.result) for e in log.load(tmp_path, "REL-001")[1:]] == [
        ("step", "deploy", "done"), ("rollback-step", "previous", "done")]


@pytest.mark.parametrize("result", ["failed", "skipped"])
def test_a_failed_or_skipped_step_needs_a_note(tmp_path, result):
    log.start(tmp_path, "REL-001", SHA, NOW)
    refused(log.record_step, tmp_path, "REL-001", "deploy", result, "  \n ", NOW)
    log.record_step(tmp_path, "REL-001", "deploy", result, "the panel is down", NOW)
    assert log.load(tmp_path, "REL-001")[-1].result == result


@pytest.mark.parametrize("outcome", ["rolled-back", "stopped"])
def test_an_outcome_that_is_not_a_release_needs_a_note(tmp_path, outcome):
    log.start(tmp_path, "REL-001", SHA, NOW)
    refused(log.finish, tmp_path, "REL-001", outcome, "", NOW)
    log.finish(tmp_path, "REL-001", outcome, "broken", NOW)
    last = log.load(tmp_path, "REL-001")[-1]
    assert (last.event, last.id, last.result, last.note) == ("finished", outcome, outcome, "broken")


def test_unknown_values_are_refused(tmp_path):
    log.start(tmp_path, "REL-001", SHA, NOW)
    refused(log.record_step, tmp_path, "REL-001", "deploy", "ok", "note", NOW)
    refused(log.finish, tmp_path, "REL-001", "done", "note", NOW)


def test_health_writes_one_entry_per_address(tmp_path):
    log.start(tmp_path, "REL-001", SHA, NOW)
    log.record_health(tmp_path, "REL-001", [
        CheckResult("release.health.api", CheckStatus.PASSED, "status 200"),
        CheckResult("release.health.web", CheckStatus.FAILED, "status 500"),
    ], NOW)
    assert [(e.event, e.id, e.result, e.note) for e in log.load(tmp_path, "REL-001")[1:]] == [
        ("health", "api", "passed", "status 200"), ("health", "web", "failed", "status 500")]


def test_notes_are_one_line_and_cut(tmp_path):
    log.start(tmp_path, "REL-001", SHA, NOW, "a\nb | c")
    log.record_step(tmp_path, "REL-001", "deploy", "done", "x" * 600, NOW)
    first, second = log.load(tmp_path, "REL-001")
    assert first.note == "a b \\| c"
    assert len(second.note) == 500


def test_polish_notes_round_trip_as_utf8(tmp_path):
    root = tmp_path / "projekt z żółwiem"
    log.start(root, "REL-001", SHA, NOW, "wdrożenie: zażółć")
    assert log.load(root, "REL-001")[0].note == "wdrożenie: zażółć"
    assert "zażółć" in log_path(root, "REL-001").read_bytes().decode("utf-8")


def test_crlf_is_accepted_and_earlier_bytes_are_never_changed(tmp_path):
    log.start(tmp_path, "REL-001", SHA, NOW)
    path = log_path(tmp_path, "REL-001")
    crlf = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    path.write_bytes(crlf)
    log.record_step(tmp_path, "REL-001", "deploy", "done", "", NOW)
    assert path.read_bytes().startswith(crlf)
    assert len(log.load(tmp_path, "REL-001")) == 2


def test_an_interrupted_write_leaves_the_old_log_whole(tmp_path, monkeypatch):
    log.start(tmp_path, "REL-001", SHA, NOW)
    path = log_path(tmp_path, "REL-001")
    before = path.read_bytes()

    def crash(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(KeyboardInterrupt):
        log.record_step(tmp_path, "REL-001", "deploy", "done", "", NOW)
    monkeypatch.undo()
    assert path.read_bytes() == before
    assert list(path.parent.iterdir()) == [path]


def test_a_write_that_cannot_replace_is_refused(tmp_path, monkeypatch):
    def busy(*args):
        raise PermissionError("in use")

    monkeypatch.setattr(os, "replace", busy)
    refused(log.start, tmp_path, "REL-001", SHA, NOW)


GOOD = "- {at: '2026-12-28T08:00:00+01:00', event: started, id: abc, result: ok, note: ''}\n"


@pytest.mark.parametrize("content", [
    "",
    "- {at: '2026-12-28T08:00:00+01:00', event: started, id: ",
    GOOD + "- {at: '2026-12-28T08:0",
    "at: x\n",
    "- just text\n",
    "- {at: '2026-12-28T08:00:00+01:00', event: started}\n",
    GOOD.replace("note: ''", "note: '', extra: x"),
    GOOD.replace("started", "paused"),
    GOOD.replace("'2026-12-28T08:00:00+01:00'", "'yesterday'"),
    GOOD.replace("'2026-12-28T08:00:00+01:00'", "'2026-12-28T08:00:00'"),
    GOOD.replace("id: abc", "id: 7"),
])
def test_a_damaged_file_is_an_error_never_an_empty_log(tmp_path, content):
    path = log_path(tmp_path, "REL-001")
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    refused(log.load, tmp_path, "REL-001")
    refused(log.in_progress, tmp_path)
    refused(log.start, tmp_path, "REL-002", SHA, NOW)
    assert path.read_text(encoding="utf-8") == content


def test_a_file_that_is_not_utf8_is_damaged(tmp_path):
    path = log_path(tmp_path, "REL-001")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe\x00")
    refused(log.load, tmp_path, "REL-001")


def test_in_progress_is_in_number_order(tmp_path):
    for number in (1000, 999):
        path = log_path(tmp_path, f"REL-{number}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(GOOD, encoding="utf-8")
    assert log.in_progress(tmp_path) == ["REL-999", "REL-1000"]


# --- next_step ---

STEPS = (step("backup"), step("deploy"), step("migrate", only="migrations"), step("check"))


def entry(step_id, result, event="step"):
    return log.LogEntry("2026-12-28T08:00:00+01:00", event, step_id, result, "")


@pytest.mark.parametrize("entries, migrations, expected", [
    ([], False, "backup"),
    ([entry("backup", "done")], False, "deploy"),
    ([entry("backup", "done"), entry("deploy", "done")], False, "check"),
    ([entry("backup", "done"), entry("deploy", "done")], True, "migrate"),
    ([entry("backup", "skipped")], False, "deploy"),
    ([entry("backup", "done"), entry("deploy", "failed")], False, "deploy"),
    ([entry("backup", "done"), entry("deploy", "failed"), entry("deploy", "done")], False, "check"),
    ([entry("backup", "done"), entry("backup", "failed")], False, "backup"),
    ([entry("backup", "done", "rollback-step")], False, "backup"),
    ([entry("backup", "passed", "health")], False, "backup"),
])
def test_next_step(entries, migrations, expected):
    assert log.next_step(STEPS, entries, migrations).id == expected


def test_next_step_is_none_when_all_are_done():
    entries = [entry(s, "done") for s in ("backup", "deploy", "check")]
    assert log.next_step(STEPS, entries, False) is None


def test_rollback_steps_come_in_their_own_order():
    rollback = (step("previous"), step("restore", only="migrations"), step("verify"))
    entries = [entry("previous", "done", "step")]
    assert log.next_step(rollback, entries, False, rollback=True).id == "previous"
    entries.append(entry("previous", "done", "rollback-step"))
    assert log.next_step(rollback, entries, False, rollback=True).id == "verify"
    assert log.next_step(rollback, entries, True, rollback=True).id == "restore"


def test_the_next_step_survives_a_restart(tmp_path):
    log.start(tmp_path, "REL-001", SHA, NOW)
    log.record_step(tmp_path, "REL-001", "backup", "done", "", NOW)
    assert log.next_step(STEPS, log.load(tmp_path, "REL-001"), False).id == "deploy"


# --- last_released ---

def release(root, number, commit, finished_at, outcome="released"):
    release_id = f"REL-{number:03d}"
    log.start(root, release_id, commit, finished_at - timedelta(minutes=5))
    log.finish(root, release_id, outcome, "why", finished_at)


def test_last_released_is_none_without_a_release(tmp_path):
    assert log.last_released(tmp_path) is None
    log.start(tmp_path, "REL-001", SHA, NOW)
    assert log.last_released(tmp_path) is None


def test_last_released_compares_times_not_text(tmp_path):
    later = datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc)                        # 09:00Z
    earlier = datetime(2026, 12, 28, 10, 30, tzinfo=timezone(timedelta(hours=2)))   # 08:30Z, larger as text
    release(tmp_path, 1, SHA, later)
    release(tmp_path, 2, SHA2, earlier)
    assert log.last_released(tmp_path) == SHA


def test_a_later_rolled_back_or_stopped_release_does_not_count(tmp_path):
    release(tmp_path, 1, SHA, NOW)
    release(tmp_path, 2, SHA2, NOW + timedelta(hours=1), "rolled-back")
    release(tmp_path, 3, "c" * 40, NOW + timedelta(hours=2), "stopped")
    assert log.last_released(tmp_path) == SHA
