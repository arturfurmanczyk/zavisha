"""The rate of a code with a mode (AC-58), and the search for leaks in every mode and scenario (AC-59)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_leaks import _prepare, check_no_rates
from zavisha_core.estimate_money import options
from zavisha_core.estimate_rates import RATES_REL, RateSet, load_rates, rate_of, set_rates
from zavisha_core.estimate_spec import load_estimate
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
FAILED, PASSED = CheckStatus.FAILED, CheckStatus.PASSED
NOW = date(2026, 12, 25)
SECRET = "98173"  # the digits of every rate that must stay hidden
OTHER = f"{SECRET}.7"
DEV, AI, NATIVE = "SPEC-developer", "SPEC-developer+ai", "SPEC-developer+native"
SCENARIOS = (f"| main | {DEV} | native |", f"| by hand | {DEV} | without-ai |")
MODE_ROWS = ((NATIVE, "10 / 20 / 30"), (DEV, "100 / 150 / 200"))


@pytest.fixture(autouse=True)
def no_outer_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _repo(tmp_path: Path) -> Path:
    root = tmp_path.resolve() / "p"
    _write(root / ".gitignore", ".zavisha/estimate/\nexports/estimates/\n")
    subprocess.run(["git", "-C", str(root), "init"], check=True, capture_output=True)
    return root


def _rates(root: Path, rates: str) -> Path:
    return _write(root / RATES_REL, "sets:\n  base:\n    date: 2026-12-01\n    currency: PLN\n    amounts: net\n"
                                    f"    rates: {{{rates}}}\n")


def _estimate(root: Path, rows=MODE_ROWS, scenarios: tuple[str, ...] = (), extra: str = "", front: str = "") -> Path:
    effort = "\n".join(f"| {code} | WI-001 | {hours} | depends on form size |  | proposed |  |" for code, hours in rows)
    section = ("<!-- section: scenarios -->\n\n| Scenario | Specialisation | Mode |\n|---|---|---|\n"
               + "\n".join(scenarios) + "\n") if scenarios else ""
    return _write(root / "knowledge" / "estimates" / "demo" / "estimate-r1.md", f"""---
artifact: estimate
inputs: []
{front}
---
<!-- section: context -->

| Field | Value |
|---|---|
| Currency | PLN |
| Amounts | net |
| Rate set | base |

{section}
<!-- section: work-items -->

| ID | Work item | Kind | Release | Covers | Source |
|---|---|---|---|---|---|
| WI-001 | Order form | build | first | REQ-001 | S-001 |

<!-- section: effort -->

| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |
|---|---|---|---|---|---|---|
{effort}

<!-- section: open-questions -->

{extra}
""")


def _set(**rates: str | None) -> RateSet:
    """`developer_ai="5"` is the key `SPEC-developer+ai`; None is `no data`."""
    return RateSet("base", NOW, "PLN", "net", {f"SPEC-{key.replace('_', '+')}": None if rate is None else Decimal(rate)
                                               for key, rate in rates.items()})


# --- the rate of a code ------------------------------------------------------------------------------

# AC-58
@pytest.mark.parametrize("rate_set, code, expected", [
    (_set(developer="10", developer_ai="7"), AI, "7"),  # own
    (_set(developer="10", developer_ai="7"), NATIVE, "10"),  # general
    (_set(developer="10", developer_ai="7"), DEV, "10"),
    (_set(developer="10", developer_ai=None), AI, "10"),  # an own `no data` counts as empty
    (_set(developer=None, developer_ai=None), AI, None),
    (_set(developer_ai="7"), DEV, None),  # a base code never takes the rate of a mode
    (_set(developer=None, developer_ai="7"), DEV, None),
    (_set(developer_ai="7"), NATIVE, None),
    (_set(developer="10"), "SPEC-tester+ai", None),
    (_set(developer="10"), "ROLE-001", None),
    (None, DEV, None),
    (None, AI, None),
])
def test_ac_58_rate_of(rate_set, code, expected):
    assert rate_of(rate_set, code) == (None if expected is None else Decimal(expected))


# AC-58
def test_ac_58_options_use_the_general_rate_and_name_the_code_of_the_row(tmp_path):
    est = load_estimate(_estimate(tmp_path, ((AI, "1 / 2 / 3"), (NATIVE, "10 / 20 / 30"))))

    def one_off(rate_set: RateSet | None) -> tuple[Decimal, tuple[str, ...]]:
        amount = options(est, rate_set)["first"]["one-off"]
        return amount.value.likely, amount.missing

    assert one_off(_set(developer="10")) == (Decimal(220), ())
    assert one_off(_set(developer="10", developer_native="5", developer_ai=None)) == (Decimal(120), ())
    assert one_off(_set(developer_native="5")) == (Decimal(100), (AI,))
    assert one_off(_set(tester="5")) == (Decimal(0), (AI, NATIVE))
    assert one_off(None) == (Decimal(0), (AI, NATIVE))


# --- a used set --------------------------------------------------------------------------------------

USED = f"{DEV}: {SECRET}, {AI}: no data, SPEC-tester: no data, SPEC-designer+ai: {SECRET}.5"


# AC-58
@pytest.mark.parametrize("values, named", [
    ({NATIVE: OTHER}, [NATIVE]),
    ({NATIVE: SECRET}, [NATIVE]),  # the same number as the general one is an own rate all the same
    ({AI: OTHER}, [AI]),  # an own `no data` before
    ({"SPEC-tester": OTHER, NATIVE: OTHER}, [NATIVE]),  # all or nothing
    ({"SPEC-designer+ai": OTHER}, ["SPEC-designer+ai"]),
    ({"SPEC-designer+ai": "no data"}, ["SPEC-designer+ai"]),
    ({DEV: OTHER, NATIVE: OTHER}, [DEV, NATIVE]),
    ({DEV: "no data", NATIVE: OTHER}, [DEV, NATIVE]),
])
def test_ac_58_used_set_refuses_a_change_of_a_rate_in_force(tmp_path, values, named):
    root = _repo(tmp_path)
    path = _rates(root, USED)
    before = path.read_bytes()
    results = set_rates(root, "base", values, NOW, used_sets=frozenset({"base"}))
    assert [(r.check_id, r.status, r.message) for r in results] == [
        ("estimate.rates", FAILED, f"set 'base' is used by an approved or sent round, so the rate of {code} cannot "
                                   "change: make a new set") for code in named]
    assert SECRET not in repr(results)
    assert path.read_bytes() == before


# AC-58
@pytest.mark.parametrize("values", [
    {NATIVE: "no data"},
    {"SPEC-tester+ai": OTHER},  # the general one is `no data`
    {"SPEC-analyst+ai": OTHER},  # there is no general one
    {"SPEC-tester": OTHER, "SPEC-tester+native": f"{SECRET}.8"},
    {"SPEC-analyst+native": f"{SECRET}.8", "SPEC-analyst": OTHER},
    {"SPEC-designer": OTHER},
])
def test_ac_58_used_set_accepts_what_was_empty(tmp_path, values):
    root = _repo(tmp_path)
    _rates(root, USED)
    before = load_rates(root)["base"]
    results = set_rates(root, "base", values, NOW, used_sets=frozenset({"base"}))
    assert [r.status for r in results] == [PASSED]
    assert SECRET not in repr(results)
    after = load_rates(root)["base"]
    assert after.date == before.date
    assert after.rates == {**before.rates, **{code: None if rate == "no data" else Decimal(rate)
                                              for code, rate in values.items()}}


# AC-58
def test_ac_58_a_set_that_is_not_used_takes_an_own_rate(tmp_path):
    root = _repo(tmp_path)
    _rates(root, USED)
    results = set_rates(root, "base", {NATIVE: OTHER}, NOW, used_sets=frozenset({"other"}))
    assert [r.status for r in results] == [PASSED] and SECRET not in repr(results)
    assert load_rates(root)["base"].rates[NATIVE] == Decimal(OTHER)


# --- the command line --------------------------------------------------------------------------------

class Script:
    """The script with the current core as its `lib`, and a project with a git repository."""

    def __init__(self, tmp_path: Path) -> None:
        plugin = tmp_path.resolve() / "plugin"
        shutil.copytree(REPO / "core" / "zavisha_core", plugin / "lib" / "zavisha_core",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (plugin / "scripts").mkdir()
        self.path = shutil.copy(REPO / "plugins" / "estimate" / "scripts" / "estimate.py", plugin / "scripts")
        self.root = _repo(tmp_path)

    def run(self, *args: str, code: int = 0) -> str:
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "PYTHONPATH")}
        done = subprocess.run([sys.executable, str(self.path), *args, "--root", str(self.root)], capture_output=True,
                              text=True, encoding="utf-8", env=env, timeout=120)
        output = done.stdout + done.stderr
        assert done.returncode == code, output
        assert "Traceback" not in output and SECRET not in output, output
        return output


# AC-58
def test_ac_58_rates_status_names_the_codes_at_the_general_rate(tmp_path):
    script = Script(tmp_path)
    _estimate(script.root, tuple((code, "1 / 2 / 3") for code in (NATIVE, DEV, AI, "SPEC-tester+ai")))
    output = script.run("rates", "status")
    assert f"no rate set: with a rate: none; without a rate: {DEV}, {AI}, {NATIVE}, SPEC-tester+ai" in output
    assert "general rate" not in output

    script.run("rates", "set", "--set", "base", "--currency", "PLN", f"{AI}={SECRET}")
    output = script.run("rates", "status")
    assert f"set 'base': with a rate: {AI}; without a rate: {DEV}, {NATIVE}, SPEC-tester+ai" in output
    assert "general rate" not in output  # the base code does not take the rate of a mode

    results = set_rates(script.root, "base", {DEV: OTHER}, NOW)
    assert [r.status for r in results] == [PASSED]
    output = script.run("rates", "status")
    assert (f"set 'base': with a rate: {DEV}, {AI}, {NATIVE}; without a rate: SPEC-tester+ai; "
            f"general rate used for: {NATIVE}") in output

    script.run("rates", "set", "--set", "base", f"{AI}=no data")
    assert f"; general rate used for: {AI}, {NATIVE}" in script.run("rates", "status")


# AC-58
def test_ac_58_command_line_protects_the_set_of_a_sent_round(tmp_path):
    script = Script(tmp_path)
    _estimate(script.root, front='digest: "x"')
    path = _rates(script.root, USED)
    before = path.read_bytes()
    output = script.run("rates", "set", "--set", "base", f"{NATIVE}={OTHER}", code=1)
    assert f"the rate of {NATIVE} cannot change: make a new set" in output
    assert path.read_bytes() == before
    script.run("rates", "set", "--set", "base", f"{NATIVE}=no data", f"SPEC-tester+ai={OTHER}")
    assert load_rates(script.root)["base"].rates["SPEC-tester+ai"] == Decimal(OTHER)


# --- leaks -------------------------------------------------------------------------------------------

def _check(root: Path, path: Path) -> list[tuple[CheckStatus, str]]:
    results = check_no_rates(parse_artifact(path), root)
    assert results and {r.check_id for r in results} == {"estimate.no-rates"}
    assert not any(char.isdigit() for r in results for char in r.message), "a message must not repeat a number"
    return [(r.status, r.location) for r in results]


def _location(path: Path, text: str) -> str:
    lines = path.read_text(encoding="utf-8").splitlines()
    return f"{path}:{next(i for i, line in enumerate(lines, start=1) if text in line)}"


# AC-59: at 151 the main scenario gives 1510 / 3020 / 4530, the other one 15100 / 22650 / 30200
@pytest.mark.parametrize("value", ["3 020", "15 100", "22 650", "30 200"])
def test_ac_59_amount_of_every_scenario_is_found(tmp_path, value):
    path = _estimate(tmp_path, scenarios=SCENARIOS)
    other = _write(tmp_path / "knowledge" / "assumptions.md", f"# Assumptions\n\nIn all {value} PLN.\n")
    assert _check(tmp_path, path) == [(PASSED, str(path))]  # nobody can know it without the rates
    _rates(tmp_path, f"{DEV}: 151")
    assert _check(tmp_path, path) == [(FAILED, f"{other}:3")]
    other.unlink()
    path = _estimate(tmp_path, scenarios=SCENARIOS, extra=f"It takes {value} in all.")
    assert _check(tmp_path, path) == [(FAILED, _location(path, "It takes"))]


# AC-59
def test_ac_59_other_values_and_hours_pass(tmp_path):
    _rates(tmp_path, f"{DEV}: 151")
    _write(tmp_path / "knowledge" / "assumptions.md", "The fine is 22 651 PLN.\n")
    path = _estimate(tmp_path, scenarios=SCENARIOS)
    assert _check(tmp_path, path) == [(PASSED, str(path))]


# AC-59
def test_ac_59_a_scenario_that_cannot_be_computed_does_not_hide_another(tmp_path):
    path = _estimate(tmp_path, ((NATIVE, "unclear"), (DEV, "100 / 150 / 200")), SCENARIOS)
    other = _write(tmp_path / "knowledge" / "assumptions.md", "In all 22 650 PLN.\n")
    _rates(tmp_path, f"{DEV}: 151")
    assert _check(tmp_path, path) == [(FAILED, f"{other}:1")]


# AC-59
def test_ac_59_amount_at_the_general_rate_is_found_without_scenarios(tmp_path):
    path = _estimate(tmp_path, ((NATIVE, "100 / 150 / 200"),))
    other = _write(tmp_path / "knowledge" / "assumptions.md", "In all 22 650 PLN.\n")
    assert _check(tmp_path, path) == [(PASSED, str(path))]
    _rates(tmp_path, f"{DEV}: 151")
    assert _check(tmp_path, path) == [(FAILED, f"{other}:1")]


# AC-59
def test_ac_59_rate_of_an_own_key_is_found(tmp_path):
    path = _estimate(tmp_path)
    other = _write(tmp_path / "knowledge" / "assumptions.md", "It costs 163.50 PLN.\n")
    _rates(tmp_path, f"{DEV}: 151")
    assert _check(tmp_path, path) == [(PASSED, str(path))]
    _rates(tmp_path, f"{DEV}: 151, {AI}: 163.50")
    assert _check(tmp_path, path) == [(FAILED, f"{other}:1")]


# AC-59
@pytest.mark.parametrize("line", [
    f"rate {NATIVE}: 150", f"rate {AI}: 150", f"| {AI} | 150 PLN |", f"stawka {NATIVE} 150", f"{AI}: 150/h",
    f"rate {AI}-150", f"{AI}150 PLN", f"{NATIVE}150/h",  # a number typed against the ending stays visible
])
def test_ac_59_rate_beside_a_code_with_a_mode_fails_without_a_rates_file(tmp_path, line):
    path = _estimate(tmp_path, extra=line)
    assert _check(tmp_path, path) == [(FAILED, _location(path, line))]


# AC-59
def test_ac_59_row_of_hours_passes(tmp_path):
    path = _estimate(tmp_path, ((NATIVE, "8 / 16 / 30"),), extra=f"| {NATIVE} | WI-001 | 8 / 16 / 30 |")
    assert _check(tmp_path, path) == [(PASSED, str(path))]


# AC-59
@pytest.mark.parametrize("text, expected", [
    (f"{AI}: 150", "#" * len(AI) + ": 150"),
    (f"{NATIVE}150", "#" * len(NATIVE) + "150"),
    (f"{DEV}+aid 150", "#" * len(DEV) + "+aid 150"),
    (f"{DEV}+150", "#" * len(DEV) + "+150"),
])
def test_ac_59_only_a_known_ending_is_masked(text, expected):
    assert _prepare(text) == expected
