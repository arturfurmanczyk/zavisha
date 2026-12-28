from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pytest
import yaml

from zavisha_core import release_profile as profile_module
from zavisha_core import release_spec as spec
from zavisha_core.release_profile import check, digest, in_window, load
from zavisha_core.results import CheckStatus

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "release" / "release.yml"
TEXT = FIXTURE.read_text(encoding="utf-8")
TODAY = date(2026, 12, 28)
WARSAW = ZoneInfo("Europe/Warsaw")


def _write(root: Path, text: str) -> Path:
    path = root / spec.PROFILE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return root


def _data() -> dict:
    return yaml.safe_load(TEXT)


def _save(root: Path, data: object) -> Path:
    return _write(root, yaml.safe_dump(data, sort_keys=False, allow_unicode=True))


def _set(data: dict, path: str, value: object) -> dict:
    """`steps.0.title` -> data["steps"][0]["title"] = value."""
    *parents, last = [int(p) if p.isdigit() else p for p in path.split(".")]
    node = data
    for part in parents:
        node = node[part]
    node[last] = value
    return data


def _changed(root: Path, path: str, value: object) -> Path:
    return _save(root, _set(_data(), path, value))


def _messages(root: Path, today: date = TODAY) -> list[str]:
    return [r.message for r in check(root, today) if r.status is not CheckStatus.PASSED]


def _refused(root: Path, *words: str) -> str:
    """`load` refuses, `check` has the same first problem, and the message holds every word."""
    with pytest.raises(spec.ReleaseError) as caught:
        load(root)
    assert caught.value.check_id == "release.profile"
    for word in words:
        assert word in caught.value.message
    assert _messages(root)[0] == caught.value.message
    return caught.value.message


def test_the_fixture_loads_into_the_dataclasses(tmp_path):
    step = spec.Step
    assert load(_write(tmp_path, TEXT)) == spec.Profile(
        source_ref="origin/release",
        tests=(spec.TestCommand("all", ("npm", "test"), 30),),
        steps=(
            step("backup", "Database backup", "command", 'ssh shop.example "/srv/backup.sh"',
                 "the last line says OK", "docs/deployment.md"),
            step("deploy", "New version", "manual", "Click Redeploy in the panel",
                 "the panel says Finished", "docs/deployment.md"),
            step("migrate", "Database migration", "command", 'ssh shop.example "/srv/migrate.sh"',
                 "no line says Pending", "docs/deployment.md", "migrations", False),
        ),
        rollback=(step("previous", "Previous version", "manual", "Redeploy the previous version in the panel",
                       "the panel says Finished", "docs/deployment.md"),),
        health=(spec.Health("api", "https://shop.example.com/api/health", 200, '"ok":true'),),
        migrations=("server/migrations/*",),
        window=spec.Window(("mon", "tue", "wed", "thu"), "07:00", "09:00", "Europe/Warsaw"),
        backup=spec.Backup("backup", "2026-12-01", 90),
        scan_secrets="auto",
        scan_dependencies="auto",
    )


def test_a_good_profile_is_one_passed_row(tmp_path):
    results = check(_write(tmp_path, TEXT), TODAY)
    assert [(r.check_id, r.status) for r in results] == [("release.profile", CheckStatus.PASSED)]


def test_the_smallest_profile_gets_the_defaults(tmp_path):
    data = {key: value for key, value in _data().items()
            if key in ("version", "source_ref", "tests", "steps", "rollback", "health")}
    del data["tests"][0]["timeout_min"]
    data["rollback"], data["health"] = [], []
    loaded = load(_save(tmp_path, data))
    assert loaded.tests[0].timeout_min == 30
    assert (loaded.migrations, loaded.window, loaded.backup) == ((), None, None)
    assert (loaded.scan_secrets, loaded.scan_dependencies) == ("auto", "auto")


def test_crlf_a_bom_and_a_folder_with_polish_letters(tmp_path):
    root = tmp_path / "Zażółć projekt"
    path = root / spec.PROFILE_PATH
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xef\xbb\xbf" + TEXT.replace("\n", "\r\n").encode("utf-8"))
    assert load(root).source_ref == "origin/release"


def test_a_bare_off_switches_a_scan_off(tmp_path):
    loaded = load(_write(tmp_path, TEXT.replace("secrets: auto", "secrets: off")))
    assert (loaded.scan_secrets, loaded.scan_dependencies) == ("off", "auto")


def test_a_missing_file(tmp_path):
    _refused(tmp_path, "release.yml", "missing")


def test_a_file_that_cannot_be_read(tmp_path):
    (tmp_path / spec.PROFILE_PATH).mkdir(parents=True)
    _refused(tmp_path, "cannot be read")


def test_a_file_that_is_not_utf8(tmp_path):
    _write(tmp_path, "")
    (tmp_path / spec.PROFILE_PATH).write_bytes(b"version: \xff")
    _refused(tmp_path, "UTF-8")


@pytest.mark.parametrize("text", ["", "# only a comment\n"])
def test_an_empty_file(tmp_path, text):
    _refused(_write(tmp_path, text), "empty")


@pytest.mark.parametrize("text", ["- a\n", "just text\n"])
def test_not_a_mapping(tmp_path, text):
    _refused(_write(tmp_path, text), "mapping")


@pytest.mark.parametrize("text", [
    "steps: [", "a: !!python/object:os.system x", "a: !!timestamp 2026-13-45", "a: " + "[" * 5000, "a: !!float ''",
])
def test_not_valid_yaml(tmp_path, text):
    _refused(_write(tmp_path, text), "YAML")


@pytest.mark.parametrize("text, key", [
    (TEXT + "source_ref: origin/main\n", "source_ref"),
    (TEXT.replace("{id: all, ", "{id: all, id: other, "), "id"),
])
def test_duplicate_keys_are_refused(tmp_path, text, key):
    _refused(_write(tmp_path, text), "twice", key)


def test_a_merge_key_is_not_a_duplicate(tmp_path):
    text = TEXT.replace("- {id: backup, ", "- &first {id: backup, ").replace(
        "- {id: deploy, ", "- {<<: *first, id: deploy, ")
    assert load(_write(tmp_path, text)).steps[1].id == "deploy"


def test_an_alias_to_itself_does_not_hang(tmp_path):
    assert _messages(_write(tmp_path, TEXT + "extra: &x [*x]\n"))


@pytest.mark.parametrize("path, value, field", [
    ("extra", 1, "extra: unknown field"),
    ("steps.0.extra", 1, "steps[0].extra: unknown field"),
    ("version", 2, "version:"),
    ("source_ref", " ", "source_ref:"),
    ("tests", [], "tests:"),
    ("tests.0.run", "npm test", "tests[0].run:"),
    ("tests.0.timeout_min", 0, "tests[0].timeout_min:"),
    ("tests.0.id", "All", "tests[0].id:"),
    ("tests.0.id", "all\n", "tests[0].id:"),
    ("steps", [], "steps:"),
    ("steps.0.how", "auto", "steps[0].how:"),
    ("steps.2.reversible", "no way", "steps[2].reversible:"),
    ("window.from", "7:00", "window.from:"),
    ("window.days", ["monday"], "window.days[0]:"),
    ("window.days", ["mon", "mon"], "window.days:"),
    ("health.0.url", "ftp://shop.example.com", "health[0].url:"),
    ("health.0.status", 99, "health[0].status:"),
    ("scan.secrets", "yes", "scan.secrets:"),
    ("backup.last_restore_test", "December", "backup.last_restore_test:"),
    ("window", [], "window:"),
    ("steps.0", "text", "steps[0]:"),
])
def test_a_wrong_field_is_named(tmp_path, path, value, field):
    assert _refused(_changed(tmp_path, path, value)).startswith(field)


def test_a_missing_field_is_named(tmp_path):
    data = _data()
    del data["steps"][1]["done_when"]
    del data["source_ref"]
    _save(tmp_path, data)
    _refused(tmp_path, "steps[1].done_when: is missing")
    assert _messages(tmp_path)[-1] == "source_ref: is missing"  # a missing field stands after the written ones


def test_check_lists_every_problem_once_in_file_order(tmp_path):
    data = _data()
    data["source_ref"] = 5
    data["steps"][1].pop("title")
    data["steps"][1].pop("text")
    data["window"]["zone"] = "Europe/Nowhere"
    results = check(_save(tmp_path, data), TODAY)
    assert {r.check_id for r in results} == {"release.profile"}
    assert {r.status for r in results} == {CheckStatus.FAILED}
    assert [r.message.split(":")[0] for r in results] == [
        "source_ref", "steps[1].title", "steps[1].text", "window.zone"]


@pytest.mark.parametrize("key", ["steps", "rollback", "health", "tests"])
def test_ids_are_unique(tmp_path, key):
    data = _data()
    data[key].append(dict(data[key][0]))
    index = len(data[key]) - 1
    _refused(_save(tmp_path, data), f"{key}[{index}].id", "twice")


def test_steps_and_rollback_may_share_an_id(tmp_path):
    assert load(_changed(tmp_path, "rollback.0.id", "deploy")).rollback[0].id == "deploy"


@pytest.mark.parametrize("run", [
    ["git", "push"], ["GIT.EXE", "pull"], ["gh.Cmd"], ["ssh.bat"], ["/usr/bin/curl"],
    [r"C:\Program Files\Git\bin\scp.exe"], ["kubectl"], ["helm"], ["wget"], ["rsync"], ["sftp"],
    ["docker", "push", "shop"], ["docker", "image", "push", "shop"], ["docker", "compose", "push"],
    ["docker.exe", "compose", "-f", "a.yml", "PUSH"], ["docker-compose", "push"],
    ["docker", "buildx", "build", "--push", "."],
])
def test_tests_never_start_a_way_to_production(tmp_path, run):
    _refused(_changed(tmp_path, "tests.0.run", run), "tests[0].run[0]")


@pytest.mark.parametrize("run", [
    ["npm.cmd", "test"], ["docker", "compose", "run", "test"], ["pytest", "-k", "git"], ["./git-check.sh"],
    ["docker", "build", "-t", "shop:pushed", "."],
])
def test_other_test_commands_are_fine(tmp_path, run):
    assert load(_changed(tmp_path, "tests.0.run", run)).tests[0].run == tuple(run)


def test_the_backup_step_must_exist(tmp_path):
    _refused(_changed(tmp_path, "backup.step", "previous"), "backup.step")


@pytest.mark.parametrize("end", ["07:00", "06:00"])
def test_the_window_ends_after_it_starts(tmp_path, end):
    _refused(_changed(tmp_path, "window.to", end), "window.to")


@pytest.mark.parametrize("zone", ["Europe/Nowhere", "../etc", "Europe", "x" * 500])
def test_the_zone_must_exist(tmp_path, zone):
    message = _refused(_changed(tmp_path, "window.zone", zone), "window.zone", "tzdata")
    assert zone not in message or zone == "Europe"


def test_missing_time_zone_data_is_mentioned(tmp_path, monkeypatch):
    def no_data(name):
        raise ZoneInfoNotFoundError(name)

    monkeypatch.setattr(profile_module, "ZoneInfo", no_data)
    _refused(_write(tmp_path, TEXT), "tzdata")


@pytest.mark.parametrize("written", ["2026-12-01", '"2026-12-01"'])
def test_a_date_with_or_without_quotes(tmp_path, written):
    loaded = load(_write(tmp_path, TEXT.replace('"2026-12-01"', written)))
    assert loaded.backup.last_restore_test == "2026-12-01"


def test_a_backup_never_tested(tmp_path):
    assert load(_changed(tmp_path, "backup.last_restore_test", None)).backup.last_restore_test is None


@pytest.mark.parametrize("written", ["2026-02-30", '"2026-02-30"', "2026-13-01"])
def test_an_impossible_date(tmp_path, written):
    _refused(_write(tmp_path, TEXT.replace('"2026-12-01"', written)), "backup.last_restore_test", "date")


def test_a_date_in_the_future_is_refused_by_check(tmp_path):
    _write(tmp_path, TEXT)
    assert _messages(tmp_path, date(2026, 12, 1)) == []
    assert _messages(tmp_path, date(2026, 11, 30)) == ["backup.last_restore_test: the date is in the future"]
    assert load(tmp_path).backup.last_restore_test == "2026-12-01"  # `load` has no clock


def test_check_uses_today_by_default(tmp_path):
    _changed(tmp_path, "backup.last_restore_test", "9999-01-01")
    assert [r.status for r in check(tmp_path)] == [CheckStatus.FAILED]


@pytest.mark.parametrize("path, field", [
    ("source_ref", "source_ref"),
    ("tests.0.run.1", "tests[0].run[1]"),
    ("steps.1.text", "steps[1].text"),
    ("steps.0.source", "steps[0].source"),
    ("rollback.0.done_when", "rollback[0].done_when"),
    ("health.0.url", "health[0].url"),
    ("health.0.contains", "health[0].contains"),
    ("migrations.0", "migrations[0]"),
])
@pytest.mark.parametrize("url", [
    "https://admin:hunter2@shop.example.com", "https://admin@shop.example.com/x",
    "postgres://:hunter2@db:5432/shop", 'https://admin:hun"ter2@shop.example.com',
])
def test_a_url_with_a_login_is_refused_and_not_repeated(tmp_path, path, field, url):
    if path == "health.0.url":  # another scheme would be refused for that first
        value = url.replace("postgres://", "https://")
    else:
        value = f"open {url} now"
    _changed(tmp_path, path, value)
    message = _refused(tmp_path, field, "user name or password")
    for row in check(tmp_path, TODAY):
        assert "hunter2" not in row.message and 'ter2' not in row.message and "admin" not in row.message
    assert "shop.example.com" not in message


@pytest.mark.parametrize("text", [
    "send a mail to admin@shop.example.com", "https://shop.example.com/users/@me",
    "https://shop.example.com/?mail=a@b.example", "ssh deploy@shop.example",
])
def test_an_at_sign_elsewhere_is_fine(tmp_path, text):
    assert load(_changed(tmp_path, "steps.1.text", text)).steps[1].text == text


def test_no_message_repeats_a_value(tmp_path):
    data = _data()
    data["version"] = "hunter2"
    data["steps"][0]["how"] = "hunter2"
    data["health"][0]["url"] = "hunter2"
    data["https://admin:hunter2@shop.example.com"] = 1
    _save(tmp_path, data)
    assert len(_messages(tmp_path)) >= 4
    assert not any("hunter2" in m for m in _messages(tmp_path))


def test_the_digest_ignores_how_the_file_is_written(tmp_path):
    first = digest(load(_write(tmp_path, TEXT)))
    assert len(first) == 64 and set(first) <= set("0123456789abcdef")
    data = _data()
    data["steps"][0].update(only="always", reversible=True)
    data = dict(reversed(list(data.items())))
    again = "# a comment\n" + yaml.safe_dump(data, sort_keys=True)
    assert digest(load(_write(tmp_path, again))) == first
    assert digest(load(_write(tmp_path, TEXT.replace("timeout_min: 30", "timeout_min: 30.0")))) == first
    del data["scan"]
    assert digest(load(_save(tmp_path, data))) == first


def test_the_digest_changes_with_a_step(tmp_path):
    loaded = load(_write(tmp_path, TEXT))
    changed = load(_changed(tmp_path, "steps.1.text", "Click Deploy in the panel"))
    assert digest(changed) != digest(loaded)
    assert digest(replace(loaded, steps=loaded.steps[::-1])) != digest(loaded)


def _window_profile(tmp_path, **changes):
    loaded = load(_write(tmp_path, TEXT))
    return replace(loaded, window=replace(loaded.window, **changes))


@pytest.mark.parametrize("hour, minute, inside", [(6, 59, False), (7, 0, True), (8, 59, True), (9, 0, False)])
def test_the_edges_of_the_window(tmp_path, hour, minute, inside):
    monday = datetime(2026, 12, 28, hour, minute, tzinfo=WARSAW)
    assert in_window(load(_write(tmp_path, TEXT)), monday) is inside


def test_a_wrong_day(tmp_path):
    friday = datetime(2027, 1, 1, 8, 0, tzinfo=WARSAW)
    assert in_window(load(_write(tmp_path, TEXT)), friday) is False


@pytest.mark.parametrize("hour, inside", [(5, False), (6, True), (7, True), (8, False)])
def test_now_in_utc(tmp_path, hour, inside):
    now = datetime(2026, 12, 28, hour, 0, tzinfo=timezone.utc)  # Warsaw is one hour ahead
    assert in_window(load(_write(tmp_path, TEXT)), now) is inside


def test_the_day_is_the_day_in_the_zone(tmp_path):
    night = _window_profile(tmp_path, days=("mon",), start="00:00", end="01:00")
    assert in_window(night, datetime(2026, 12, 27, 23, 30, tzinfo=timezone.utc))  # Sunday in UTC


@pytest.mark.parametrize("day, offset", [(date(2026, 3, 29), 2), (date(2026, 10, 25), 1)])
def test_the_days_of_the_daylight_saving_change(tmp_path, day, offset):
    sunday = _window_profile(tmp_path, days=("sun",))

    def utc(hour, minute):
        return datetime(day.year, day.month, day.day, hour - offset, minute, tzinfo=timezone.utc)

    assert [in_window(sunday, utc(*t)) for t in ((6, 59), (7, 0), (8, 59), (9, 0))] == [False, True, True, False]


def test_without_a_window_every_time_is_inside(tmp_path):
    loaded = replace(load(_write(tmp_path, TEXT)), window=None)
    assert in_window(loaded, datetime(2027, 1, 2, 3, 0, tzinfo=timezone.utc)) is True


@pytest.mark.parametrize("window", [True, False])
def test_now_needs_a_zone(tmp_path, window):
    loaded = load(_write(tmp_path, TEXT))
    if not window:
        loaded = replace(loaded, window=None)
    with pytest.raises(ValueError):
        in_window(loaded, datetime(2026, 12, 28, 8, 0))
