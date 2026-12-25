"""Specialisation codes with a mode (`+ai`, `+native`) on hour rows and rate keys, never on a person (AC-56)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from zavisha_core.estimate_checks import _check_confirmed
from zavisha_core.estimate_confirm import confirm
from zavisha_core.estimate_effort_edit import set_hours
from zavisha_core.estimate_people import (add_specialisation, code_names, display_name, is_hour_code, mode_name,
                                          split_code, with_mode)
from zavisha_core.estimate_rates import RATES_REL, load_rates, set_rates
from zavisha_core.estimate_rounds import add_feedback
from zavisha_core.estimate_spec import load_estimate
from zavisha_core.results import CheckStatus
from zavisha_core.work_log_spec import log_path

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "estimate"
NOW = date(2026, 12, 24)
FAILED, PASSED = CheckStatus.FAILED, CheckStatus.PASSED
OWN, OWN_NAME = "SPEC-lawyer", "prawnik"

TEMPLATE = """---
artifact: estimate
status: draft
---

<!-- section: context -->

| Field | Value |
|---|---|
| Currency | PLN |

<!-- section: work-items -->

| ID | Work item | Kind | Release | Covers | Source |
|---|---|---|---|---|---|
| WI-001 | Order form | build | first | REQ-001 | S-001 |
| WI-002 | Order export | build | later | REQ-002 | S-001 |

<!-- section: effort -->

| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |
|---|---|---|---|---|---|---|
{rows}

<!-- section: totals -->

| Scope | Hours | Low | Likely | High |
|---|---|---|---|---|
"""
PROPOSED_MODE_ROW = "| SPEC-developer+native | WI-001 | 8 / 16 / 24 | depends on form size |  | proposed |  |"
CONFIRMED_MODE_ROW = ("| SPEC-developer+native | WI-001 | 8 / 16 / 24 | depends on form size | 8 / 16 / 24 | confirmed "
                      "| SPEC-tester |")
CONFIRMED_BY_MODE = ("| SPEC-developer | WI-001 | 8 / 16 / 24 | depends on form size | 8 / 16 / 24 | confirmed "
                     "| SPEC-developer+ai |")
CONFIRMED_BY_PERSON = ("| SPEC-developer | WI-001 | 8 / 16 / 24 | depends on form size | 8 / 16 / 24 | confirmed "
                       "| SPEC-tester |")


@pytest.fixture(autouse=True)
def no_outer_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _own_config(root: Path) -> None:
    _write(root / ".zavisha" / "config.yml",
           f"estimate:\n  extra_specialisations:\n    - id: {OWN}\n      name: {OWN_NAME}\n")


def _estimate(root: Path, *rows: str) -> Path:
    return _write(root / "knowledge" / "estimates" / "demo" / "estimate-r1.md",
                  TEMPLATE.replace("{rows}", "\n".join(rows)))


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "p"
    _write(root / ".gitignore", ".zavisha/estimate/\n")
    subprocess.run(["git", "-C", str(root), "init"], check=True, capture_output=True)
    return root


# --- codes -------------------------------------------------------------------------------------------

# AC-56
@pytest.mark.parametrize(("ident", "expected"), [
    ("SPEC-developer+native", ("SPEC-developer", "native")),
    ("SPEC-developer+ai", ("SPEC-developer", "ai")),
    ("SPEC-developer", ("SPEC-developer", "")),
    ("SPEC-developer-ai", ("SPEC-developer-ai", "")),
    ("ROLE-001+ai", ("ROLE-001+ai", "")),
    ("SPEC-x+other", ("SPEC-x+other", "")),
    ("SPEC-developer+ai ", ("SPEC-developer+ai ", "")),
])
def test_ac56_split_code(ident, expected):
    assert split_code(ident) == expected


# AC-56
@pytest.mark.parametrize(("base", "mode", "code"), [
    ("SPEC-developer", "ai", "SPEC-developer+ai"),
    ("SPEC-developer", "native", "SPEC-developer+native"),
    ("SPEC-developer", "", "SPEC-developer"),
])
def test_ac56_with_mode(base, mode, code):
    assert with_mode(base, mode) == code
    assert split_code(code) == (base, mode)


# AC-56
@pytest.mark.parametrize("ident", ["ROLE-001", "STK-7", "SPEC-developer", "SPEC-developer+ai",
                                   "SPEC-developer+native"])
def test_ac56_hour_codes_accepted(ident):
    assert is_hour_code(ident, None)


# AC-56
@pytest.mark.parametrize("ident", [
    "", "+ai", "SPEC-developer+", "SPEC-developer+x", "SPEC-developer+ai+native", "SPEC-developer+AI",
    "SPEC-developer-ai", "SPEC-Developer+ai", "ROLE-001+ai", "STK-7+native", "SPEC-unknown", "SPEC-unknown+ai",
    "XYZ-1",
])
def test_ac56_hour_codes_refused(ident):
    assert not is_hour_code(ident, None)
    assert not is_hour_code(None, None)  # type: ignore[arg-type]


# AC-56
def test_ac56_own_specialisation_with_a_mode(tmp_path):
    _own_config(tmp_path)
    assert is_hour_code(OWN, tmp_path) and is_hour_code(f"{OWN}+ai", tmp_path)
    assert not is_hour_code(f"{OWN}+ai", None)
    assert not is_hour_code("SPEC-other+ai", tmp_path)


# --- names -------------------------------------------------------------------------------------------

# AC-56
@pytest.mark.parametrize(("ident", "lang", "scenarios", "expected"), [
    ("SPEC-developer+ai", "en", False, "developer (with AI's help)"),
    ("SPEC-developer+ai", "pl", False, "programista (z pomocą AI)"),
    ("SPEC-developer+native", "en", False, "developer (AI-Native)"),
    ("SPEC-developer+native", "pl", False, "programista (AI-Native)"),
    ("SPEC-developer", "en", False, "developer"),
    ("SPEC-developer", "pl", False, "programista"),
    ("SPEC-developer", "en", True, "developer (without AI)"),
    ("SPEC-developer", "pl", True, "programista (bez AI)"),
    ("SPEC-developer+ai", "en", True, "developer (with AI's help)"),
    ("SPEC-developer+native", "pl", True, "programista (AI-Native)"),
    ("SPEC-developer+ai", "de", False, "developer (with AI's help)"),
    ("ROLE-001+ai", "en", False, "ROLE-001+ai"),
    ("ROLE-001", "en", True, "ROLE-001"),
    ("SPEC-nobody+ai", "en", False, "SPEC-nobody+ai"),
    ("SPEC-nobody", "en", True, "SPEC-nobody"),
])
def test_ac56_display_names(ident, lang, scenarios, expected):
    assert display_name(ident, None, lang, scenarios=scenarios) == expected


# AC-56
def test_ac56_own_display_names(tmp_path):
    _own_config(tmp_path)
    assert display_name(f"{OWN}+native", tmp_path, "pl") == f"{OWN_NAME} (AI-Native)"
    assert display_name(OWN, tmp_path, "en", scenarios=True) == f"{OWN_NAME} (without AI)"


# AC-56
def test_ac56_mode_names():
    assert [mode_name(m, "pl") for m in ("", "ai", "native")] == ["bez AI", "z pomocą AI", "AI-Native"]
    assert [mode_name(m, "en") for m in ("", "ai", "native")] == ["without AI", "with AI's help", "AI-Native"]


# AC-56
def test_ac56_code_names_leave_out_other_codes():
    codes = ["SPEC-developer", "SPEC-developer+ai", "SPEC-tester+native", "ROLE-001", "SPEC-nobody",
             "SPEC-nobody+ai"]
    assert code_names(codes, None, "en") == {
        "SPEC-developer": "developer", "SPEC-developer+ai": "developer (with AI's help)",
        "SPEC-tester+native": "tester (AI-Native)"}
    assert code_names(codes, None, "pl", scenarios=True) == {
        "SPEC-developer": "programista (bez AI)", "SPEC-developer+ai": "programista (z pomocą AI)",
        "SPEC-tester+native": "tester (AI-Native)"}


# AC-56
def test_ac56_own_code_with_a_mode_is_not_added(tmp_path):
    path = _write(tmp_path / ".zavisha" / "config.yml", "language: en\n")
    before = path.read_bytes()
    (result,) = add_specialisation(tmp_path, "SPEC-a+ai", "a")
    assert result.status is FAILED and "SPEC-" in result.message
    assert path.read_bytes() == before


# --- hour rows ---------------------------------------------------------------------------------------

# AC-56
def test_ac56_set_hours_accepts_a_row_with_a_mode(tmp_path):
    path = _estimate(tmp_path, CONFIRMED_MODE_ROW)
    results = set_hours(path, "WI-001", "SPEC-developer+native", "4 / 8 / 12", "smaller form now")
    assert [(r.check_id, r.status) for r in results] == [("estimate.effort", PASSED)]
    text = path.read_text(encoding="utf-8")
    assert "| SPEC-developer+native | WI-001 | 4 / 8 / 12 | smaller form now |  | proposed |  |" in text


# AC-56
@pytest.mark.parametrize("role", ["SPEC-developer+x", "ROLE-001+ai", "SPEC-developer+ai+native", "SPEC-unknown+ai"])
def test_ac56_set_hours_refuses_a_bad_ending(tmp_path, role):
    path = _estimate(tmp_path, CONFIRMED_MODE_ROW)
    before = path.read_bytes()
    results = set_hours(path, "WI-001", role, "4 / 8 / 12", "smaller form now")
    assert results and all(r.status is FAILED for r in results)
    assert path.read_bytes() == before


# AC-56
def test_ac56_confirm_accepts_a_row_with_a_mode(tmp_path):
    path = _estimate(tmp_path, PROPOSED_MODE_ROW)
    results = confirm(path, [("SPEC-developer+native", "WI-001")], by="SPEC-tester")
    assert [(r.check_id, r.status) for r in results] == [("estimate.confirm", PASSED)]
    (row,) = load_estimate(path).effort
    assert (row.role.strip(), row.status.strip(), row.by.strip()) == (
        "SPEC-developer+native", "confirmed", "SPEC-tester")


# AC-56
@pytest.mark.parametrize("by", ["SPEC-developer+ai", "SPEC-developer+native", "SPEC-tester+x"])
def test_ac56_confirm_refuses_a_person_with_a_mode(tmp_path, by):
    path = _estimate(tmp_path, PROPOSED_MODE_ROW)
    before = path.read_bytes()
    results = confirm(path, [("SPEC-developer+native", "WI-001")], by=by)
    assert results and all(r.status is FAILED for r in results)
    assert path.read_bytes() == before


# AC-56
def test_ac56_confirm_refuses_a_row_with_a_bad_ending(tmp_path):
    path = _estimate(tmp_path, PROPOSED_MODE_ROW)
    before = path.read_bytes()
    results = confirm(path, [("ROLE-001+ai", "WI-001")], by="SPEC-tester")
    assert results and all(r.status is FAILED for r in results)
    assert path.read_bytes() == before


# AC-56
@pytest.mark.parametrize("role", ["SPEC-developer+ai", "SPEC-developer+native"])
def test_ac56_feedback_refuses_a_person_with_a_mode(tmp_path, role):
    path = _estimate(tmp_path, PROPOSED_MODE_ROW)
    before = path.read_bytes()
    (result,) = add_feedback(path, "the form is too long", role, "accepted")
    assert result.status is FAILED
    assert path.read_bytes() == before


# AC-56
def test_ac56_confirmed_by_with_a_mode_fails(tmp_path):
    path = _estimate(tmp_path, CONFIRMED_BY_MODE)
    results = _check_confirmed(load_estimate(path), tmp_path)
    assert [(r.check_id, r.status) for r in results] == [("estimate.confirmed", FAILED)]
    assert "Confirmed by" in results[0].message


# AC-56
def test_ac56_confirmed_by_a_person_passes(tmp_path):
    path = _estimate(tmp_path, CONFIRMED_BY_PERSON)
    results = _check_confirmed(load_estimate(path), tmp_path)
    assert [(r.check_id, r.status) for r in results] == [("estimate.confirmed", PASSED)]


# --- rate keys ---------------------------------------------------------------------------------------

# AC-56
def test_ac56_rate_key_with_a_mode_loads(tmp_path):
    _write(tmp_path / RATES_REL,
           "sets:\n  base:\n    date: 2026-12-22\n    currency: PLN\n    amounts: net\n"
           "    rates: {SPEC-developer+native: 150.10, SPEC-developer+ai: no data}\n")
    assert load_rates(tmp_path)["base"].rates == {"SPEC-developer+native": Decimal("150.10"),
                                                  "SPEC-developer+ai": None}


# AC-56
def test_ac56_rate_key_with_a_mode_is_set(tmp_path):
    root = _repo(tmp_path)
    results = set_rates(root, "base", {"SPEC-developer+native": "140", "SPEC-developer+ai": "120"}, NOW,
                        currency="PLN")
    assert [(r.check_id, r.status) for r in results] == [("estimate.rates", PASSED)]
    assert load_rates(root)["base"].rates == {"SPEC-developer+native": Decimal(140),
                                              "SPEC-developer+ai": Decimal(120)}


# AC-56
@pytest.mark.parametrize("key", ["SPEC-developer+x", "ROLE-001+ai", "SPEC-developer+ai+native", "SPEC-unknown+ai"])
def test_ac56_rate_key_with_a_bad_ending_is_refused(tmp_path, key):
    root = _repo(tmp_path)
    results = set_rates(root, "base", {key: "140"}, NOW, currency="PLN")
    assert [(r.check_id, r.status) for r in results] == [("estimate.rates", FAILED)]
    assert not (root / RATES_REL).exists()


# --- command line ------------------------------------------------------------------------------------

# AC-56
def test_ac56_work_log_command_line_refuses_a_person_with_a_mode(tmp_path):
    base = tmp_path.resolve()
    plugin = base / "plugin"
    shutil.copytree(REPO / "core" / "zavisha_core", plugin / "lib" / "zavisha_core",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(PLUGIN / "templates", plugin / "templates")
    (plugin / "scripts").mkdir()
    script = shutil.copy(PLUGIN / "scripts" / "work_log.py", plugin / "scripts" / "work_log.py")
    root = base / "p"
    root.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "PYTHONPATH")}

    def run(*args: str) -> tuple[int, str]:
        done = subprocess.run([sys.executable, str(script), *args, "--root", str(root)], capture_output=True,
                              text=True, encoding="utf-8", env=env, timeout=120)
        assert "Traceback" not in done.stdout + done.stderr
        return done.returncode, done.stdout + done.stderr

    options = ("--currency", "EUR", "--pool", "40", "--warn", "70,90", "--step", "0.25", "--carry-over", "no")
    code, output = run("new", "--period", "2026-11", "--owner", "ROLE-001", *options)
    assert code == 0, output  # the same command with a person's id works
    code, output = run("new", "--period", "2026-12", "--owner", "SPEC-developer+ai", *options)
    assert code != 0, output
    assert not log_path(root, "2026-12").exists()
