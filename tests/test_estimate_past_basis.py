"""Estimates whose basis is past work. Every test here proves AC-31."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_checks import check_estimate_artifact
from zavisha_core.estimate_new import create_estimate
from zavisha_core.estimate_spec import KINDS, load_estimate
from zavisha_core.results import CheckResult, CheckStatus

TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "estimate" / "templates" / "estimate"
NOW = date(2026, 12, 25)

ITEMS = ["| WI-001 | Order form | build | first | done | S-001 |",
         "| WI-002 | Checks | testing | first | done | S-001 |"]
EFFORT = ["| ROLE-001 | WI-001 | 4 / 8 / 12 | depends on form size | 4 / 8 / 12 | confirmed | ROLE-002 |",
          "| ROLE-001 | WI-002 | 2 / 4 / 6 | depends on check count | 2 / 4 / 6 | confirmed | ROLE-002 |"]
COSTS = ["| COST-001 | Licence | one-off | first | 10 | 20 | 30 | vendor price page |"]


def _coverage() -> list[str]:
    used = {"build": "WI-001", "testing": "WI-002"}
    return [f"| {k} | {used.get(k, 'none')} | {'' if k in used else 'not needed here'} |" for k in KINDS]


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _check(root: Path, *, basis: str | None = "past work", items=ITEMS, costs=COSTS, coverage=None,
           not_estimated=()) -> list[CheckResult]:
    context = [] if basis is None else [f"| Basis | {basis} |"]
    text = "---\nartifact: estimate\ninputs: []\n---\n" + "".join([
        _table("context", "| Field | Value |", context),
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |", list(items)),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |", EFFORT),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source |", list(costs)),
        _table("coverage", "| Kind | Items | Reason |", _coverage() if coverage is None else coverage),
        _table("not-estimated", "| Requirement | Reason |", list(not_estimated)),
    ])
    path = _write(root / "knowledge" / "estimates" / "demo" / "estimate-r1.md", text)
    return check_estimate_artifact(parse_artifact(path), root, "en")


def _of(results: list[CheckResult], check_id: str) -> list[tuple[CheckStatus, str]]:
    return [(r.status, r.message) for r in results if r.check_id == check_id]


def _create(tmp_path: Path, name: str, **kwargs) -> tuple[Path, list[CheckResult]]:
    root = tmp_path / name
    (root / ".zavisha").mkdir(parents=True)
    _write(root / ".zavisha" / "config.yml", "language: en\n")
    return create_estimate(root, "portal", TEMPLATES, NOW, estimated="Portal", currency="PLN", **kwargs)


# AC-31
def test_ac31_new_file_of_each_basis(tmp_path):
    plain, _ = _create(tmp_path, "plain")
    named, _ = _create(tmp_path, "named", basis="requirements")
    past, results = _create(tmp_path, "past", basis="past work", covered="A | B")
    assert all(r.status is CheckStatus.PASSED for r in results)
    assert named.read_bytes() == plain.read_bytes()
    assert b"| Basis |" not in plain.read_bytes()
    added = "| Rate set |  |\n| Basis | past work |\n| Covered | A \\| B |\n| Last commit | none |\n"
    assert past.read_text(encoding="utf-8") == plain.read_text(encoding="utf-8").replace("| Rate set |  |\n", added)
    old, new = load_estimate(plain), load_estimate(past)
    assert (old.basis, old.past_work) == ("requirements", False)
    assert (new.basis, new.past_work) == ("past work", True)
    assert new.context["Last commit"] == "none"


# AC-31
def test_ac31_last_commit_is_written(tmp_path):
    path, _ = _create(tmp_path, "p", basis="past work", covered="all", last_commit="0ab3e6a5")
    assert load_estimate(path).context["Last commit"] == "0ab3e6a5"


# AC-31
@pytest.mark.parametrize("values", [
    {"basis": "guess", "covered": "all"},
    {"basis": "past work"},
    {"basis": "past work", "covered": "  "},
    {"basis": "past work", "covered": "all", "last_commit": "abc"},
    {"basis": "past work", "covered": "all", "last_commit": "ABCDEF"},
    {"basis": "past work", "covered": "all", "last_commit": "a" * 41},
])
def test_ac31_create_refused(tmp_path, values):
    path, results = _create(tmp_path, "p", **values)
    assert [(r.check_id, r.status) for r in results] == [("estimate.create", CheckStatus.FAILED)]
    assert not path.exists()


# AC-31
def test_ac31_past_work_passes_without_requirements(tmp_path):
    results = _check(tmp_path)
    assert _of(results, "estimate.range") == [(CheckStatus.PASSED, "every range, cost and listed value is valid")]
    assert _of(results, "estimate.coverage") == [(CheckStatus.PASSED, "every kind of work is covered")]


# AC-31
@pytest.mark.parametrize("check_id, change, message", [
    ("estimate.range", {"basis": "guess"}, "Basis 'guess' must be one of requirements | past work"),
    ("estimate.range", {"items": [ITEMS[0].replace("| first |", "| later |"), ITEMS[1]]},
     "WI-001: Release must be 'first' in past work"),
    ("estimate.range", {"items": [ITEMS[0].replace("| build |", "| maintenance |"), ITEMS[1]]},
     "WI-001: yearly work is not part of past work"),
    ("estimate.range", {"costs": [COSTS[0].replace("one-off", "yearly")]},
     "COST-001: a yearly cost is not part of past work"),
    ("estimate.coverage", {"items": [ITEMS[0].replace("| done |", "| REQ-001 |"), ITEMS[1]]},
     "WI-001: Covers must be 'done' in past work"),
    ("estimate.coverage", {"items": [ITEMS[0].replace("| done |", "| done, scope |"), ITEMS[1]]},
     "WI-001: Covers must be 'done' in past work"),
    ("estimate.coverage", {"items": [ITEMS[0].replace("| done |", "|  |"), ITEMS[1]]},
     "WI-001: Covers must be 'done' in past work"),
    ("estimate.coverage", {"coverage": _coverage()[:-1]}, "maintenance: has no row in the coverage table"),
    ("estimate.coverage", {"coverage": [*_coverage()[:-1], "| maintenance | none |  |"]},
     "maintenance: 'none' needs a reason"),
    ("estimate.coverage", {"not_estimated": ["| REQ-002 |  |"]}, "REQ-002: listed in not-estimated without a reason"),
])
def test_ac31_past_work_failures(tmp_path, check_id, change, message):
    assert _of(_check(tmp_path, **change), check_id) == [(CheckStatus.FAILED, message)]


# AC-31
def test_ac31_old_file_gives_the_same_results(tmp_path):
    _write(tmp_path / "knowledge" / "analysis" / "requirements.md",
           _table("functional", "| ID | Requirement | Priority |", ["| REQ-001 | a | must |"]))
    items = [ITEMS[0].replace("| done |", "| REQ-001, done |"),
             ITEMS[1].replace("| first | done |", "| later | scope |")]
    results = _check(tmp_path, basis=None, items=items, costs=[COSTS[0].replace("one-off", "yearly")])
    assert _of(results, "estimate.range") == [(CheckStatus.PASSED, "every range, cost and listed value is valid")]
    assert _of(results, "estimate.coverage") == [
        (CheckStatus.FAILED, "WI-001: Covers 'done' is not an in-scope requirement, a later capability or 'scope'")]
    clean = [items[0].replace(", done", ""), items[1]]
    assert _of(_check(tmp_path, basis=None, items=clean), "estimate.coverage") == [
        (CheckStatus.PASSED, "every requirement and kind of work is covered")]
