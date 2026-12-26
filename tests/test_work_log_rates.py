"""Rate sets of a work log (AC-47), and rates and amounts of a work log found in knowledge/ (AC-48)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from zavisha_core.approval import approve
from zavisha_core.artifact import parse_artifact, parse_text
from zavisha_core.estimate_digest import content_digest, set_meta
from zavisha_core.estimate_leaks import check_no_rates
from zavisha_core.estimate_market import MARKET_REL
from zavisha_core.estimate_rates import RATES_REL
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.work_log_calc import write_totals
from zavisha_core.work_log_checks import NAMED_SET, check_work_log
from zavisha_core.work_log_edit import MARKET_SET, change_settings, create_log
from zavisha_core.work_log_spec import closed_rate_sets, load_work_log, log_path

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "estimate"
NOW = datetime(2026, 12, 23, 12, 0)
PERIOD = "2026-11"
FAILED, PASSED, UNVERIFIED = CheckStatus.FAILED, CheckStatus.PASSED, CheckStatus.UNVERIFIED
CLIENT = "SPEC-developer: 1013.50, SPEC-analyst: 1207.50"


@pytest.fixture(autouse=True)
def no_outer_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def _ok(results: list[CheckResult]) -> None:
    assert results and all(r.status is PASSED for r in results), results


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _text(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _replace(path: Path, old: str, new: str) -> None:
    text = _text(path)
    assert old in text, old
    _write(path, text.replace(old, new, 1))


def _row(number: int, spec: str, hours: str, *, work: str = "Meeting", day: str = "2026-11-03", billed: str = "yes",
         corrects: str = "", earlier: str = "") -> str:
    return f"| WL-{number:03d} | {day} | {work} | SPEC-{spec} | {hours} | {billed} | {corrects} | {earlier} |  |"


def _log(root: Path, *rows: str, currency: str = "EUR") -> Path:
    """An open log with these entries and totals that are up to date."""
    _write(root / ".zavisha" / "config.yml", "language: en\n")
    _ok(create_log(root, PERIOD, PLUGIN / "templates" / "work-log", NOW.date(), currency=currency, owner="ROLE-001",
                   pool="10"))
    path = log_path(root, PERIOD)
    template = next(line for line in _text(path).splitlines() if line.startswith("| WL-NNN"))
    _replace(path, template, "\n".join(rows))
    _ok(write_totals(path))
    return path


def _close(path: Path) -> None:
    text = _text(path)
    digest = content_digest(parse_text(text, path))
    _write(path, set_meta(set_meta(text, "status", "approved"), "digest", f'"{digest}"'))


def _rates(root: Path, currency: str = "EUR", **sets: str) -> Path:
    lines = [f"  {name}: {{date: 2026-12-01, currency: {'USD' if name == 'dollars' else currency}, amounts: net, "
             f"rates: {{{rates}}}}}\n" for name, rates in sets.items()]
    return _write(root / RATES_REL, "sets:\n" + "".join(lines))


def _estimate(root: Path, rate_set: str = "", text: str = "", name: str = "estimate-r1.md") -> Path:
    return _write(root / "knowledge" / "estimates" / "demo" / name, f"""---
artifact: {name.rsplit("-", 1)[0]}
inputs: []
---
<!-- section: context -->

| Field | Value |
|---|---|
| Currency | EUR |
| Amounts | net |
| Rate set | {rate_set} |

<!-- section: open-questions -->

{text}
""")


def _settings(path: Path) -> tuple[bool, str, bool]:
    settings = load_work_log(path).settings
    return settings.amounts, settings.rate_set, settings.client_confirmed


def _refused(path: Path, before: bytes, results: list[CheckResult]) -> str:
    assert [(r.check_id, r.status) for r in results] == [("work-log.edit", FAILED)], results
    assert path.read_bytes() == before
    return results[0].message


# --- naming a rate set ---------------------------------------------------------------------------------

# AC-47
def test_ac47_set_named_by_any_round_needs_a_confirmation(tmp_path):
    path = _log(tmp_path, _row(1, "developer", "1"))
    _rates(tmp_path, internal=CLIENT, free=CLIENT)
    _estimate(tmp_path, "`internal`")
    _estimate(tmp_path, "newer", name="estimate-r2.md")
    before = path.read_bytes()
    changes = {"amounts": "yes", "rate_set": "internal"}
    assert _refused(path, before, change_settings(tmp_path, PERIOD, changes)) == NAMED_SET

    results = change_settings(tmp_path, PERIOD, changes, client_confirmed=True)
    _ok(results)
    assert not any("1013" in r.message or "1207" in r.message for r in results)
    assert _settings(path) == (True, "internal", True)
    before = path.read_bytes()  # the same set named again needs the confirmation again
    assert _refused(path, before, change_settings(tmp_path, PERIOD, {"rate_set": "internal"})) == NAMED_SET
    _ok(change_settings(tmp_path, PERIOD, {"pool": "20"}))
    assert _settings(path) == (True, "internal", True)

    _ok(change_settings(tmp_path, PERIOD, {"rate_set": "free"}))
    assert _settings(path) == (True, "free", False)
    _ok(change_settings(tmp_path, PERIOD, {}, client_confirmed=True))
    assert _settings(path) == (True, "free", True)
    _ok(change_settings(tmp_path, PERIOD, {"amounts": "no"}))
    assert _settings(path) == (False, "", False)


# AC-47
def test_ac47_unreadable_estimate_counts_as_naming_the_set(tmp_path):
    path = _log(tmp_path)
    _rates(tmp_path, client=CLIENT)
    _write(_estimate(tmp_path), "no frontmatter\n")
    before = path.read_bytes()
    assert _refused(path, before, change_settings(tmp_path, PERIOD, {"rate_set": "client"})) == NAMED_SET


# AC-47
@pytest.mark.parametrize("changes, confirmed", [
    ({"rate_set": "missing"}, False), ({"rate_set": "dollars"}, False), ({"rate_set": "1013.50"}, True),
    ({"rate_set": ""}, False), ({"amounts": "yes"}, False), ({}, True), ({"amounts": "maybe"}, False),
    ({"amounts": "no", "rate_set": "client"}, False), ({"amounts": "no"}, True),
    ({"rate_set": "client", "currency": "USD"}, False),
])
def test_ac47_wrong_rate_settings_are_refused(tmp_path, changes, confirmed):
    path = _log(tmp_path)
    _rates(tmp_path, client=CLIENT, dollars=CLIENT)
    before = path.read_bytes()
    message = _refused(path, before, change_settings(tmp_path, PERIOD, changes, client_confirmed=confirmed))
    assert "1013" not in message and "1207" not in message


# AC-47
def test_ac47_currency_cannot_leave_the_rate_set_behind(tmp_path):
    path = _log(tmp_path)
    _rates(tmp_path, client=CLIENT, dollars=CLIENT)
    _ok(change_settings(tmp_path, PERIOD, {"rate_set": "client"}))
    assert "currency" in _refused(path, path.read_bytes(), change_settings(tmp_path, PERIOD, {"currency": "USD"}))
    _ok(change_settings(tmp_path, PERIOD, {"currency": "USD", "rate_set": "dollars"}))


# AC-47
def test_ac47_unreadable_rates_stop_the_change(tmp_path):
    path = _log(tmp_path)
    _write(tmp_path / RATES_REL, "sets: [1013.50\n")
    before = path.read_bytes()
    results = change_settings(tmp_path, PERIOD, {"rate_set": "client"})
    assert [r.check_id for r in results] == ["estimate.rates"] and "1013" not in results[0].message
    assert path.read_bytes() == before


def _approve(root: Path, path: Path) -> list[CheckResult]:
    return approve(path, "ROLE-002", "", NOW, root / "knowledge" / "log.md")


# AC-47
def test_ac47_hand_edited_set_is_refused_at_approval(tmp_path):
    path = _log(tmp_path, _row(1, "developer", "1"))
    _rates(tmp_path, internal=CLIENT)
    _estimate(tmp_path, "internal")
    _replace(path, "| Amounts in report | no |", "| Amounts in report | yes |")
    _replace(path, "| Rate set |  |", "| Rate set | internal |")
    before = path.read_bytes()
    results = _approve(tmp_path, path)
    assert [(r.check_id, r.status, r.message) for r in results] == [("work-log.settings", FAILED, NAMED_SET)]
    assert path.read_bytes() == before

    _ok(change_settings(tmp_path, PERIOD, {}, client_confirmed=True))
    assert any(r.check_id == "approval.approve" and r.status is PASSED for r in _approve(tmp_path, path))


# AC-47
def test_ac47_closed_log_is_not_judged_by_a_later_estimate(tmp_path):
    path = _log(tmp_path, _row(1, "developer", "1"))
    _rates(tmp_path, client=CLIENT)
    _ok(change_settings(tmp_path, PERIOD, {"amounts": "yes", "rate_set": "client"}))

    def status() -> list[CheckStatus]:
        return [r.status for r in check_work_log(parse_artifact(path), tmp_path, "en")
                if r.check_id == "work-log.settings"]

    estimate = _estimate(tmp_path, "client")
    assert status() == [FAILED]
    estimate.unlink()
    assert any(r.check_id == "approval.approve" and r.status is PASSED for r in _approve(tmp_path, path))
    _estimate(tmp_path, "client")
    assert status() == [PASSED]


def _market(root: Path, name: str) -> Path:
    return _write(root / MARKET_REL, "observations: []\ntaken:\n"
                  f"- {{set: {name}, code: SPEC-tester, kind: client-price, level: typical, date: 2026-12-20}}\n")


# MR-AC-13
def test_a_set_with_market_rates_needs_a_confirmation(tmp_path):
    path = _log(tmp_path, _row(1, "developer", "1"))
    _rates(tmp_path, internal=CLIENT, free=CLIENT)
    _market(tmp_path, "internal")
    before = path.read_bytes()
    changes = {"amounts": "yes", "rate_set": "internal"}
    message = _refused(path, before, change_settings(tmp_path, PERIOD, changes))
    assert message == MARKET_SET and "internal" not in message
    _estimate(tmp_path, "internal")  # both reasons are named
    message = _refused(path, before, change_settings(tmp_path, PERIOD, changes))
    assert MARKET_SET in message and NAMED_SET in message

    _ok(change_settings(tmp_path, PERIOD, changes, client_confirmed=True))
    assert _settings(path) == (True, "internal", True)
    before = path.read_bytes()
    assert MARKET_SET in _refused(path, before, change_settings(tmp_path, PERIOD, {"rate_set": "internal"}))
    _ok(change_settings(tmp_path, PERIOD, {"rate_set": "free"}))
    assert _settings(path) == (True, "free", False)


# MR-AC-13
@pytest.mark.parametrize("confirmed", [False, True])
def test_a_malformed_market_file_lets_no_set_through(tmp_path, confirmed):
    path = _log(tmp_path)
    _rates(tmp_path, client=CLIENT)
    _write(tmp_path / MARKET_REL, "taken: [1013.50\n")
    before = path.read_bytes()
    results = change_settings(tmp_path, PERIOD, {"rate_set": "client"}, client_confirmed=confirmed)
    assert [r.check_id for r in results] == ["estimate.market-rates"] and "1013" not in results[0].message
    assert path.read_bytes() == before
    _ok(change_settings(tmp_path, PERIOD, {"pool": "20"}))  # a change that names no set does not read it


# --- the command line, and the set of a closed log -----------------------------------------------------

class Scripts:
    """Both scripts with the current core as their `lib`, and a project with a git repository."""

    def __init__(self, tmp_path: Path) -> None:
        base = tmp_path.resolve()
        self.plugin = base / "plugin"
        shutil.copytree(REPO / "core" / "zavisha_core", self.plugin / "lib" / "zavisha_core",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (self.plugin / "scripts").mkdir()
        for name in ("estimate.py", "work_log.py"):
            shutil.copy(PLUGIN / "scripts" / name, self.plugin / "scripts" / name)
        self.root = base / "p"
        _write(self.root / ".gitignore", ".zavisha/estimate/\nexports/estimates/\n")
        subprocess.run(["git", "-C", str(self.root), "init"], check=True, capture_output=True)

    def run(self, script: str, *args: str, code: int = 0) -> str:
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "PYTHONPATH")}
        done = subprocess.run([sys.executable, str(self.plugin / "scripts" / script), *args, "--root", str(self.root)],
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
        output = done.stdout + done.stderr
        assert done.returncode == code, output
        assert "1013" not in output and "1207" not in output, output
        return output


# AC-47
def test_ac47_command_line_of_the_settings(tmp_path):
    scripts = Scripts(tmp_path)
    path = _log(scripts.root)
    _rates(scripts.root, internal=CLIENT)
    _estimate(scripts.root, "internal")
    args = ("settings", "--period", PERIOD, "--amounts-in-report", "yes", "--rate-set", "internal")
    assert NAMED_SET in scripts.run("work_log.py", *args, code=1)
    scripts.run("work_log.py", *args, "--client-rates-confirmed")
    assert _settings(path) == (True, "internal", True)
    scripts.run("work_log.py", "settings", "--period", PERIOD, "--amounts-in-report", "1013.50", code=2)
    scripts.run("work_log.py", "settings", "--period", PERIOD, "--amounts-in-report", "no")
    assert _settings(path) == (False, "", False)


# AC-47
@pytest.mark.parametrize("amounts", ["yes", "no"])
def test_ac47_rates_set_cannot_change_the_set_of_a_closed_log(tmp_path, amounts):
    scripts = Scripts(tmp_path)
    root = scripts.root
    path = _log(root, _row(1, "developer", "1"), _row(2, "analyst", "1"), _row(3, "designer", "1"),
                _row(4, "tester", "1", billed="no"))
    rates = _rates(root, client="SPEC-developer: 1013.50, SPEC-analyst: no data, SPEC-tester: no data")
    _ok(change_settings(root, PERIOD, {"rate_set": "client"} | ({"amounts": "yes"} if amounts == "yes" else {})))
    assert closed_rate_sets(root) == frozenset()
    _close(path)
    assert closed_rate_sets(root) == {"client"}

    before = rates.read_bytes()
    command = ("rates", "set", "--set", "client")
    assert "make a new set" in scripts.run("estimate.py", *command, "SPEC-developer=1207.50", code=1)
    assert rates.read_bytes() == before
    if amounts == "yes":
        for code in ("SPEC-analyst", "SPEC-designer"):  # `no data`, and no rate at all
            output = scripts.run("estimate.py", *command, "SPEC-tester=1207.50", f"{code}=1207.50", code=1)
            assert "a closed period already uses this set; use a new set" in output and code in output
        assert rates.read_bytes() == before
    else:  # the report that was sent shows no amounts
        scripts.run("estimate.py", *command, "SPEC-analyst=1207.50")
    scripts.run("estimate.py", *command, "SPEC-analyst=no data" if amounts == "yes" else "SPEC-analyst=1207.50",
                "SPEC-tester=1207.50")
    scripts.run("estimate.py", "rates", "set", "--set", "newer", "--currency", "EUR", "SPEC-analyst=1207.50")


# AC-47
def test_ac47_rates_set_stops_on_a_broken_log(tmp_path):
    scripts = Scripts(tmp_path)
    rates = _rates(scripts.root, client=CLIENT)
    _write(log_path(scripts.root, PERIOD), "no frontmatter\n")
    before = rates.read_bytes()
    assert isinstance(closed_rate_sets(scripts.root), CheckResult)
    output = scripts.run("estimate.py", "rates", "set", "--set", "client", "SPEC-tester=1207.50", code=2)
    assert f"{PERIOD}.md" in output
    assert rates.read_bytes() == before


# --- rates and amounts in knowledge/ -------------------------------------------------------------------

def _check(root: Path, path: Path) -> list[tuple[CheckStatus, str]]:
    results = check_no_rates(parse_artifact(path), root)
    assert results and {r.check_id for r in results} == {"estimate.no-rates"}
    assert not any(char.isdigit() for r in results for char in r.message), "a message must not repeat a number"
    return [(r.status, r.location) for r in results]


def _location(path: Path, text: str) -> str:
    return f"{path}:{next(i for i, line in enumerate(_text(path).splitlines(), start=1) if text in line)}"


# AC-48
@pytest.mark.parametrize("work, currency", [
    ("Workshop for 500 EUR", "EUR"), ("Workshop for €500", "EUR"), ("Workshop for 500 SEK", "SEK"),
    ("Workshop at 90 EUR/h", "EUR"), ("Workshop, 90 per hour", "EUR"), ("Workshop, stawka 90", "EUR"),
])
def test_ac48_money_in_a_description_fails_without_rates(tmp_path, work, currency):
    path = _log(tmp_path, _row(1, "developer", "1"), _row(2, "developer", "2", work=work), currency=currency)
    # a number that a problem frame shows is no excuse here
    _write(tmp_path / "knowledge" / "analysis" / "problems" / "orders.md", "It costs 500 EUR and 500 SEK a year.\n")
    assert _check(tmp_path, path) == [(FAILED, _location(path, "Workshop"))]


# AC-48
def test_ac48_ordinary_log_passes_with_and_without_rates(tmp_path):
    path = _full_log(tmp_path)
    assert _check(tmp_path, path) == [(PASSED, str(path))]
    _rates(tmp_path, client=CLIENT)
    assert _check(tmp_path, path) == [(PASSED, str(path))]


def _full_log(root: Path) -> Path:
    return _log(root, _row(1, "developer", "10"), _row(2, "analyst", "20"), _row(3, "analyst", "11"),
                _row(4, "developer", "7", day="2026-10-30", earlier="yes"),
                _row(5, "analyst", "2", day="2026-10-30", earlier="yes"),
                _row(6, "developer", "-3", corrects="WL-900"), _row(7, "analyst", "-4", corrects="WL-901"),
                _row(8, "developer", "5", billed="no", work="Open work"))


VALUES = {
    "rate": "1 013,50",
    "entry": "24150",  # 20 h of the analyst
    "specialisation": "14189",  # (10 + 7 - 3) h of the developer
    "work": "47567.50",
    "earlier": "9509.50",
    "corrections": "7870.50",  # below zero in the log
    "total": "49 206.50",
    "rounded total": "49000",
}


# AC-48
@pytest.mark.parametrize("value", VALUES.values(), ids=VALUES.keys())
def test_ac48_rate_and_every_amount_are_found_everywhere(tmp_path, value):
    log = _full_log(tmp_path)
    estimate = _estimate(tmp_path)
    case = _estimate(tmp_path, name="cost-case-r1.md")
    other = _write(tmp_path / "knowledge" / "assumptions.md", "# Assumptions\n\nNothing yet.\n")
    rates = _rates(tmp_path, client=CLIENT)
    for path in (log, estimate, case):
        assert _check(tmp_path, path) == [(PASSED, str(path))]

    # in another file, whichever file is checked
    _write(other, f"# Assumptions\n\nIt came to {value} EUR in all.\n")
    for path in (log, estimate, case):
        assert _check(tmp_path, path) == [(FAILED, f"{other}:3")]
    other.unlink()

    # in the file itself, without a currency
    _replace(log, "Open work", f"It came to {value} in all")
    _estimate(tmp_path, text=f"It came to {value} in all.")
    _estimate(tmp_path, text=f"It came to {value} in all.", name="cost-case-r1.md")
    for path in (log, estimate, case):
        assert _check(tmp_path, path) == [(FAILED, _location(path, "It came to"))]
    rates.unlink()  # nobody can know it without the rates
    for path in (log, estimate, case):
        assert _check(tmp_path, path) == [(PASSED, str(path))]


# AC-48
def test_ac48_amount_of_work_that_is_not_billed_is_not_searched_for(tmp_path):
    path = _full_log(tmp_path)
    _rates(tmp_path, client=CLIENT)
    _replace(path, "Open work", "It came to 5067.50 in all")
    assert _check(tmp_path, path) == [(PASSED, str(path))]


# AC-48
def test_ac48_only_a_set_in_the_currency_of_the_log_gives_amounts(tmp_path):
    _log(tmp_path, _row(1, "developer", "10"), currency="SEK")
    path = _estimate(tmp_path)
    other = _write(tmp_path / "knowledge" / "assumptions.md", "It came to 10135 SEK in all.\n")
    _rates(tmp_path, client=CLIENT)
    assert _check(tmp_path, path) == [(PASSED, str(path))]
    _rates(tmp_path, currency="SEK", client=CLIENT)
    assert _check(tmp_path, path) == [(FAILED, f"{other}:1")]


# AC-48
@pytest.mark.parametrize("hours", ["7.5", "1200"])
def test_ac48_hours_that_equal_a_rate_pass(tmp_path, hours):
    path = _log(tmp_path, _row(1, "developer", hours), _row(2, "analyst", "1"))
    _rates(tmp_path, client=f"SPEC-developer: {hours}")
    estimate = _estimate(tmp_path, text=f"About {hours} hours.")
    assert _check(tmp_path, path) == [(PASSED, str(path))]
    assert _check(tmp_path, estimate) == [(PASSED, str(estimate))]
    _replace(path, "| Meeting | SPEC-analyst |", f"| Workshop for {hours} EUR | SPEC-analyst |")
    assert _check(tmp_path, path) == [(FAILED, _location(path, "Workshop"))]


# AC-48
def test_ac48_unreadable_log_is_unverified(tmp_path):
    path = _full_log(tmp_path)
    estimate = _estimate(tmp_path)
    _rates(tmp_path, client=CLIENT)
    broken = _write(log_path(tmp_path, "2026-10"), "no frontmatter\n")
    for checked in (path, estimate):
        assert _check(tmp_path, checked) == [(UNVERIFIED, str(broken))]


# AC-48: a year in the name of a rate set is no price; any other number there still is.
@pytest.mark.parametrize("name, status", [("client-rates-2027", PASSED), ("rate-2027-01", PASSED),
                                          ("client-rate-150", FAILED)])
def test_ac48_a_year_in_the_name_of_a_rate_set_is_no_price(tmp_path, name, status):
    path = _log(tmp_path, _row(1, "developer", "1"))
    _replace(path, "| Rate set |  |", f"| Rate set | {name} |")
    assert _check(tmp_path, path)[0][0] is status


# AC-48: hours x rate of a log may equal the price of a licence; that price blocks neither the log nor another estimate.
def test_ac48_a_known_cost_of_an_estimate_is_no_leak(tmp_path):
    log = _log(tmp_path, _row(1, "developer", "10"))
    _rates(tmp_path, client="SPEC-developer: 100")
    estimate = _estimate(tmp_path, text=COSTS)
    other = _write(tmp_path / "knowledge" / "vendors.md", "The licence costs 1000 EUR.\n")
    assert _check(tmp_path, log) == [(PASSED, str(log))]
    assert _check(tmp_path, estimate) == [(PASSED, str(estimate))]
    _write(other, "The licence costs 1000 EUR at a rate of 100 EUR.\n")
    assert _check(tmp_path, log) == [(FAILED, f"{other}:1")]


COSTS = """<!-- section: other-costs -->

| ID | Cost | Kind | Release | Low | Likely | High | Source |
|---|---|---|---|---|---|---|---|
| COST-001 | licence | one-off | first | 1000 | 1000 | 1000 | offer |
"""


# MR-AC-13
@pytest.mark.parametrize("market", ["taken", "malformed"])
def test_a_hand_edited_set_with_market_rates_is_refused_at_approval(tmp_path, market):
    path = _log(tmp_path, _row(1, "developer", "1"))
    _rates(tmp_path, internal=CLIENT)
    if market == "taken":
        _market(tmp_path, "internal")
    else:
        _write(tmp_path / MARKET_REL, "taken: [1013.50\n")
    _replace(path, "| Amounts in report | no |", "| Amounts in report | yes |")
    _replace(path, "| Rate set |  |", "| Rate set | internal |")
    before = path.read_bytes()
    results = _approve(tmp_path, path)
    assert path.read_bytes() == before
    assert len(results) == 1 and results[0].status is not PASSED and "1013" not in results[0].message
    if market == "taken":
        assert (results[0].check_id, results[0].message) == ("work-log.settings", MARKET_SET)
        _ok(change_settings(tmp_path, PERIOD, {}, client_confirmed=True))
        assert any(r.check_id == "approval.approve" and r.status is PASSED for r in _approve(tmp_path, path))


# MR-AC-13
@pytest.mark.parametrize("by_hand", [False, True])
def test_a_renamed_set_or_a_lost_market_file_still_needs_a_confirmation(tmp_path, by_hand):
    path = _log(tmp_path, _row(1, "developer", "1"))
    _rates(tmp_path, client=CLIENT)
    rates = tmp_path / RATES_REL
    marked = rates.read_text(encoding="utf-8").replace("amounts: net", "amounts: net, market: true", 1)
    assert "market: true" in marked
    rates.write_text(marked, encoding="utf-8")
    if by_hand:
        _replace(path, "| Amounts in report | no |", "| Amounts in report | yes |")
        _replace(path, "| Rate set |  |", "| Rate set | client |")
        (result,) = _approve(tmp_path, path)
        assert (result.check_id, result.message) == ("work-log.settings", MARKET_SET)
    else:
        changes = {"amounts": "yes", "rate_set": "client"}
        assert _refused(path, path.read_bytes(), change_settings(tmp_path, PERIOD, changes)) == MARKET_SET
        _ok(change_settings(tmp_path, PERIOD, changes, client_confirmed=True))
