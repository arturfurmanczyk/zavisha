"""Specialisation codes as keys of the rates file, and rates written beside such a code."""
from __future__ import annotations

import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_leaks import _prepare, check_no_rates
from zavisha_core.estimate_rates import RATES_REL, load_rates, set_rates
from zavisha_core.results import CheckResult, CheckStatus

FAILED, PASSED = CheckStatus.FAILED, CheckStatus.PASSED
NOW = date(2026, 12, 24)
SECRET = "98173"
OWN = "SPEC-data-engineer"
KEY_RULE = "must be a ROLE- or STK- id or a known specialisation code"
WRONG_KEYS = ["SPEC-unknown", "SPEC-150", f"SPEC-{SECRET}", f"SPEC-developer-{SECRET}", "SPEC-Developer", "SPEC-"]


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
    root = tmp_path / "p"
    _write(root / ".gitignore", ".zavisha/estimate/\n")
    subprocess.run(["git", "-C", str(root), "init"], check=True, capture_output=True)
    return root


def _own_code(root: Path) -> None:
    _write(root / ".zavisha" / "config.yml",
           f"estimate:\n  extra_specialisations:\n    - id: {OWN}\n      name: data engineer\n")


def _rates(root: Path, rates: str) -> Path:
    return _write(root / RATES_REL, f"""sets:
  base-2026:
    date: 2026-12-22
    currency: PLN
    amounts: net
    rates: {{{rates}}}
""")


def _estimate(root: Path, extra: str = "", who: str = "SPEC-developer", hours: str = "100 / 150 / 200") -> Path:
    return _write(root / "knowledge" / "estimates" / "demo" / "estimate-r1.md", f"""---
artifact: estimate
inputs: []
---
<!-- section: context -->

| Field | Value |
|---|---|
| Round | 1 |
| Currency | PLN |
| Amounts | net |
| Rate set | base-2026 |

<!-- section: work-items -->

| ID | Work item | Kind | Release | Covers | Source |
|---|---|---|---|---|---|
| WI-001 | Order form | build | first | REQ-001 | S-001 |

<!-- section: effort -->

| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |
|---|---|---|---|---|---|---|
| {who} | WI-001 | {hours} | depends on the change rate | {hours} | confirmed | ROLE-002 |

<!-- section: open-questions -->

{extra}
""")


def _check(root: Path, path: Path) -> list[tuple[CheckStatus, str]]:
    results = check_no_rates(parse_artifact(path), root)
    assert {r.check_id for r in results} == {"estimate.no-rates"}
    assert not any(char.isdigit() for r in results for char in r.message), "a message must not repeat a number"
    return [(r.status, r.location) for r in results]


def _location(path: Path, text: str) -> str:
    lines = path.read_text(encoding="utf-8").splitlines()
    return f"{path}:{next(i for i, line in enumerate(lines, start=1) if text in line)}"


# --- the rates file ----------------------------------------------------------------------------------

# AC-27
def test_ac_27_load_accepts_catalog_and_own_codes(tmp_path):
    _own_code(tmp_path)
    _rates(tmp_path, f"SPEC-developer-ai: 150.10, {OWN}: 120, ROLE-001: no data, STK-001: 90")
    assert load_rates(tmp_path)["base-2026"].rates == {
        "SPEC-developer-ai": Decimal("150.10"), OWN: Decimal(120), "ROLE-001": None, "STK-001": Decimal(90)}


# AC-27
def test_ac_27_set_accepts_catalog_and_own_codes(tmp_path):
    root = _repo(tmp_path)
    _own_code(root)
    results = set_rates(root, "base", {"SPEC-developer": SECRET, OWN: "120", "ROLE-001": "90"}, NOW, currency="PLN")
    assert [r.status for r in results] == [PASSED]
    assert "SPEC-developer" in results[0].message and OWN in results[0].message
    assert SECRET not in repr(results)
    loaded = load_rates(root)
    assert loaded["base"].rates == {"SPEC-developer": Decimal(SECRET), OWN: Decimal(120), "ROLE-001": Decimal(90)}
    assert SECRET not in repr(loaded)


# AC-27: the last case is an own code that this project's config does not have
@pytest.mark.parametrize("key", [*WRONG_KEYS, OWN])
def test_ac_27_load_refuses_an_unknown_code_and_does_not_repeat_it(tmp_path, key):
    path = _rates(tmp_path, f"SPEC-developer: 100, {key}: {SECRET}")
    result = load_rates(tmp_path)
    assert isinstance(result, CheckResult)
    assert (result.check_id, result.status) == ("estimate.rates", CheckStatus.ERROR)
    assert result.message.endswith(f": a key {KEY_RULE}")
    assert result.location == f"{path}:6"
    assert SECRET not in repr(result) and "SPEC-" not in repr(result) and "150" not in result.message


# AC-27
@pytest.mark.parametrize("key", [*WRONG_KEYS, OWN])
def test_ac_27_set_refuses_an_unknown_code_and_does_not_repeat_it(tmp_path, key):
    root = _repo(tmp_path)
    results = set_rates(root, "base", {"SPEC-developer": "100", key: SECRET}, NOW, currency="PLN")
    assert [(r.check_id, r.status) for r in results] == [("estimate.rates", FAILED)]
    assert results[0].message == f"set 'base': the key of entry 2 {KEY_RULE}"
    assert SECRET not in repr(results) and "SPEC-" not in repr(results)
    assert not (root / RATES_REL).exists()


# --- leaks without a rates file ----------------------------------------------------------------------

# AC-27
@pytest.mark.parametrize("line", [
    "rate SPEC-developer: 150", "rate SPEC-developer-ai: 150", "stawka SPEC-analyst 150",
    "| SPEC-developer-ai | 150 PLN |", "SPEC-tester: 150/h", f"rate {OWN}: 150",
    "rate SPEC-developer-150",  # the number after the code is not hidden with it
    # a number typed against the code without a space stays visible
    "SPEC-developer150 PLN", "SPEC-developer-x150 PLN", "SPEC-tester150/h", "SPEC-developer1,50 PLN",
    "rate SPEC-web3: 150", "rate SPEC-k8s: 150",  # a single digit inside a code does not hide the rate after it
])
def test_ac_27_rate_beside_a_code_fails_without_a_rates_file(tmp_path, line):
    path = _estimate(tmp_path, line)
    assert _check(tmp_path, path) == [(FAILED, _location(path, line))]


# AC-27
def test_ac_27_rate_column_beside_codes_fails_without_a_rates_file(tmp_path):
    path = _estimate(tmp_path, "| Who | Rate |\n|---|---|\n| SPEC-developer | 150 |")
    assert _check(tmp_path, path) == [(FAILED, _location(path, "| Who | Rate |"))]


# AC-27
@pytest.mark.parametrize("who", ["SPEC-developer", "SPEC-developer-ai", OWN])
def test_ac_27_row_of_hours_passes(tmp_path, who):
    path = _estimate(tmp_path, who=who, hours="8 / 16 / 30")
    assert f"| {who} | WI-001 | 8 / 16 / 30 |" in path.read_text(encoding="utf-8")
    assert _check(tmp_path, path) == [(PASSED, str(path))]


# AC-27
@pytest.mark.parametrize("text, expected", [
    ("SPEC-developer-ai: 150", "#" * len("SPEC-developer-ai") + ": 150"),
    ("SPEC-developer-150", "#" * len("SPEC-developer") + "-150"),
    ("SPEC-developer150", "#" * len("SPEC-developer") + "150"),
    ("SPEC-web3", "#" * len("SPEC-web3")),
    ("SPEC-150", "SPEC-150"),
    ("spec-tester 150", "spec-tester 150"),
    ("XSPEC-tester 150", "XSPEC-tester 150"),
])
def test_ac_27_only_a_code_is_masked(text, expected):
    assert _prepare(text) == expected


# --- leaks with a rates file keyed by codes ----------------------------------------------------------

# AC-27: 100 / 150 / 200 hours at 150.50 give 15050 / 22575 / 30100
@pytest.mark.parametrize("who", ["SPEC-developer", OWN])
@pytest.mark.parametrize("value", ["150,50", "22 575"])
def test_ac_27_known_rate_and_amount_are_found_in_the_estimate(tmp_path, who, value):
    _own_code(tmp_path)
    path = _estimate(tmp_path, f"It is {value} now.", who=who)
    assert _check(tmp_path, path) == [(PASSED, str(path))]  # nobody can know it without the rates
    _rates(tmp_path, f"{who}: 150.50")
    assert _check(tmp_path, path) == [(FAILED, _location(path, "It is"))]


# AC-27
@pytest.mark.parametrize("who", ["SPEC-developer", OWN])
@pytest.mark.parametrize("line", ["rate {}: 150.50", "{} costs 150.50 PLN.", "{}: 150.50/h",
                                  "In all {} is 22 575 PLN."])
def test_ac_27_known_rate_and_amount_are_found_in_another_file(tmp_path, who, line):
    _own_code(tmp_path)
    path = _estimate(tmp_path, who=who)
    other = _write(tmp_path / "knowledge" / "assumptions.md", f"# Assumptions\n\n{line.format(who)}\n")
    assert _check(tmp_path, path) == [(PASSED, str(path))]
    _rates(tmp_path, f"{who}: 150.50")
    assert _check(tmp_path, path) == [(FAILED, f"{other}:3")]
