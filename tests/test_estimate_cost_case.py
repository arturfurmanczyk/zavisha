from __future__ import annotations

from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_checks import check_estimate_artifact
from zavisha_core.estimate_cost_case import PLACEHOLDERS, computed_sections, refresh
from zavisha_core.estimate_digest import content_digest
from zavisha_core.estimate_spec import load_estimate
from zavisha_core.results import CheckResult, CheckStatus

SECTIONS = ("decision", "cost-options", "range-drivers", "round-changes")


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _estimate(root: Path, number: int = 1, status: str = "approved", release: str = "later") -> Path:
    text = f"---\nartifact: estimate\nstatus: {status}\n---\n" + "".join([
        _table("context", "| Field | Value |", ["| Running years | 4 |"]),
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |",
               ["| WI-001 | Order form | build | first | REQ-001 | S-001 |",
                f"| WI-002 | Reports | training | {release} | scope | S-001 |"]),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |",
               ["| ROLE-001 | WI-001 | 4 / 8 / 12 | depends on form size | 4 / 8 / 12 | confirmed | ROLE-002 |",
                "| ROLE-003 | WI-002 | 2 / 4 / 6 | depends on report count |  | proposed |  |"]),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source |",
               ["| COST-001 | Licence | yearly | first | no data (Q-001) | no data | no data | vendor |"]),
        _table("feedback", "| ID | Feedback | Role | Outcome | Reason |",
               ["| FB-001 | add a filter | ROLE-001 | accepted |  |"]),
        _table("changes", "| Change | Item | Difference | Unit | Cause |",
               ["| changed | WI-001 | +1 / +2 / +3 | h | FB-001 |"] if number > 1 else []),
    ])
    return _write(root / "knowledge" / "estimates" / "demo" / f"estimate-r{number}.md", text)


def _case(root: Path, number: int = 1) -> Path:
    body = "".join(f"<!-- section: {s} -->\n## {s}\n\nWritten by hand: {s}.\n\n" for s in SECTIONS)
    return _write(root / "knowledge" / "estimates" / "demo" / f"cost-case-r{number}.md",
                  f"---\nartifact: cost-case\nstatus: draft\n---\n{body}")


def _check(root: Path, path: Path) -> list[CheckResult]:
    results = check_estimate_artifact(parse_artifact(path), root, "en")
    return [r for r in results if r.check_id == "cost-case.source"]


def _refreshed(root: Path, number: int = 1, status: str = "approved") -> Path:
    _estimate(root, number, status)
    path = _case(root, number)
    assert [r.status for r in refresh(path)] == [CheckStatus.PASSED]
    return path


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    _write(path, text.replace(old, new, 1))


# AC-15
def test_computed_parts_hold_hours_and_placeholders(tmp_path):
    est = load_estimate(_estimate(tmp_path))
    parts = computed_sections(est, "en")
    assert set(parts) == {"cost-options", "range-drivers"}
    options = parts["cost-options"]
    assert "|  | First release | Whole scope | Do nothing |" in options
    assert "{{money.first.one-off}}" in options and "{{money.all.yearly}}" in options
    assert "| Total for 4 years | {{money.first.total}} | {{money.all.total}} | see the problem section |" in options
    assert "| Hours of own people | 4 / 8 / 12 | 6 / 12 / 18 | 0 |" in options
    assert "unlikely" in options
    drivers = parts["range-drivers"]
    assert "| COST-001 Licence | no data | Q-001 |" in drivers
    assert "| WI-001 Order form | depends on form size | ROLE-001 |" in drivers


# AC-15
def test_no_later_work_gives_no_whole_scope_column(tmp_path):
    options = computed_sections(load_estimate(_estimate(tmp_path, release="first")), "en")["cost-options"]
    assert "Whole scope" not in options and "money.all." not in options


# AC-15
def test_refresh_keeps_other_text_and_stores_the_digest(tmp_path):
    path = _refreshed(tmp_path, 2)
    text = path.read_text(encoding="utf-8")
    assert all(f"Written by hand: {s}." in text for s in SECTIONS)
    assert text.count("<!-- computed -->") == 3
    assert "FB-001 (add a filter)" in text and "{{money.change.rates}}" in text
    meta = parse_artifact(path).meta
    assert meta["estimate"] == "estimate-r2.md"
    assert meta["estimate_digest"] == content_digest(parse_artifact(path.parent / "estimate-r2.md"))
    assert [r.status for r in refresh(path)] == [CheckStatus.PASSED]
    assert path.read_text(encoding="utf-8") == text
    assert [r.status for r in _check(tmp_path, path)] == [CheckStatus.PASSED]


# AC-15
def test_refresh_refuses_a_frozen_file(tmp_path):
    _estimate(tmp_path)
    path = _case(tmp_path)
    _replace(path, "status: draft", "status: approved")
    before = path.read_bytes()
    assert [r.status for r in refresh(path)] == [CheckStatus.FAILED]
    assert path.read_bytes() == before


# AC-15
def test_draft_estimate_is_unverified(tmp_path):
    results = _check(tmp_path, _refreshed(tmp_path, status="draft"))
    assert [r.status for r in results] == [CheckStatus.UNVERIFIED]
    assert results[0].message == "approve the estimate first"


# AC-15
def test_text_in_another_language_passes(tmp_path):
    path = _refreshed(tmp_path)
    est = load_estimate(path.parent / "estimate-r1.md")
    english, polish = computed_sections(est, "en"), computed_sections(est, "pl")
    for section, body in english.items():
        _replace(path, body, polish[section])
    assert [r.status for r in _check(tmp_path, path)] == [CheckStatus.PASSED]


# AC-15
@pytest.mark.parametrize("name, old, new", [
    ("cost-case-r1.md", "{{money.first.total}}", "1000"),
    ("cost-case-r1.md", "depends on form size", "something else"),
    ("cost-case-r1.md", "Written by hand: decision.", "Costs {{money.first.profit}}."),
    ("estimate-r1.md", "add a filter", "add two filters"),
])
def test_each_difference_fails_and_names_the_command(tmp_path, name, old, new):
    path = _refreshed(tmp_path)
    _replace(path.parent / name, old, new)
    results = _check(tmp_path, path)
    assert [r.status for r in results] == [CheckStatus.FAILED]
    assert "estimate.py cost-case" in results[0].message


# AC-15
def test_missing_estimate_fails(tmp_path):
    results = _check(tmp_path, _case(tmp_path))
    assert [r.status for r in results] == [CheckStatus.FAILED]
    assert "estimate.py cost-case" in results[0].message


# AC-15
def test_placeholder_names():
    assert len(PLACEHOLDERS) == 9
    assert {"money.first.one-off", "money.all.total", "money.change.scope"} <= PLACEHOLDERS


# AC-15
def test_markers_in_a_code_block_and_spaces_in_a_placeholder_are_fine(tmp_path):
    _estimate(tmp_path)
    path = _case(tmp_path)
    text = path.read_text(encoding="utf-8")
    _write(path, text.replace("Written by hand: cost-options.",
                              "{{ money.first.total }}\n\n```\n<!-- computed -->\n<!-- /computed -->\n```"))
    assert [r.status for r in refresh(path)] == [CheckStatus.PASSED]
    assert [r.status for r in _check(tmp_path, path)] == [CheckStatus.PASSED]


# AC-15
def test_note_to_confirm_again_is_not_shown_to_the_decision_maker(tmp_path):
    path = _estimate(tmp_path)
    text = path.read_text(encoding="utf-8").replace(
        "| depends on form size |", "| REQ-001, NFR-002 changed, confirm again: depends on form size |")
    _write(path, text)
    drivers = computed_sections(load_estimate(path), "pl")["range-drivers"]
    assert "depends on form size" in drivers and "confirm again" not in drivers
