from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_checks import check_estimate_artifact
from zavisha_core.estimate_new import create_estimate
from zavisha_core.estimate_rounds import (_without_meta, add_feedback, changed_requirements, covered, next_round, reset_changed,
                                          set_outcome, store_covered)
from zavisha_core.estimate_spec import load_estimate
from zavisha_core.estimate_tables import replace_rows
from zavisha_core.results import CheckStatus

TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "estimate" / "templates" / "estimate"
NOW = datetime(2026, 3, 1, 12, 0)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _requirements(root: Path, text: str = "Order form", status: str = "approved", priority: str = "must") -> None:
    _write(root / "knowledge" / "analysis" / "requirements.md",
           f"---\nstatus: {status}\n---\n<!-- section: functional -->\n"
           f"| ID | Requirement | Priority |\n|---|---|---|\n| REQ-001 | {text} | {priority} |\n"
           "| REQ-002 | Reports | should |\n"
           "<!-- section: non-functional -->\n| ID | Requirement | Measure |\n|---|---|---|\n| NFR-001 | Fast | 2 s |\n")


def _project(root: Path) -> Path:
    _requirements(root)
    path, _ = create_estimate(root, "demo", TEMPLATES, date(2026, 1, 1), estimated="Orders", currency="EUR")
    text = path.read_bytes().decode("utf-8")
    text = replace_rows(text, "work-items", [
        {"ID": "WI-001", "Work item": "Form", "Kind": "build", "Release": "first", "Covers": "REQ-001", "Source": "s"},
        {"ID": "WI-002", "Work item": "Report", "Kind": "build", "Release": "first", "Covers": "REQ-002",
         "Source": "s"}])
    text = replace_rows(text, "effort", [
        {"Role": "ROLE-001", "Work item": item, "Proposed": "1 / 2 / 3", "Reason": "depends on size",
         "Confirmed": "4 / 5 / 6", "Status": "confirmed", "Confirmed by": "ROLE-002"}
        for item in ("WI-001", "WI-002")])
    text = replace_rows(text, "not-estimated", [{"Requirement": "NFR-001", "Reason": "later"}])
    _write(path, text)
    assert store_covered(path, root)[0].status is CheckStatus.PASSED
    return path


def _files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _coverage_messages(path: Path, root: Path) -> list[str]:
    results = check_estimate_artifact(parse_artifact(path), root, "en")
    return [r.message for r in results if r.check_id == "estimate.coverage" and "changed since" in r.message]


# AC-13
def test_only_text_and_measure_count_and_stored_sha_is_kept(tmp_path):
    path = _project(tmp_path)
    before = covered(tmp_path)
    _requirements(tmp_path, text="Order   form", priority="could")
    assert covered(tmp_path) == before
    _requirements(tmp_path, text="Order form with totals")
    assert store_covered(path, tmp_path)[0].status is CheckStatus.PASSED
    est = load_estimate(path)
    assert changed_requirements(est, tmp_path) == {"REQ-001": "changed"}
    assert sorted(est.art.meta["covered"]) == ["NFR-001", "REQ-001", "REQ-002"]
    assert len(_coverage_messages(path, tmp_path)) == 1


# AC-13
def test_removed_and_missing_line(tmp_path):
    path = _project(tmp_path)
    requirements = tmp_path / "knowledge" / "analysis" / "requirements.md"
    _write(requirements, requirements.read_text(encoding="utf-8").replace("| REQ-002 | Reports | should |\n", ""))
    assert changed_requirements(load_estimate(path), tmp_path) == {"REQ-002": "removed"}
    text = path.read_text(encoding="utf-8")
    _write(path, "".join(line for line in text.splitlines(keepends=True) if not line.startswith("covered:")))
    assert set(changed_requirements(load_estimate(path), tmp_path).values()) == {"changed"}
    assert _coverage_messages(path, tmp_path) == []


# AC-13
def test_sent_round_opens_the_next_and_resets_changed_hours(tmp_path):
    path = _project(tmp_path)
    _requirements(tmp_path, text="Order form with totals")
    new, results = next_round(tmp_path, "demo", NOW, TEMPLATES, sent=True)
    assert new.name == "estimate-r2.md", results
    old, est = load_estimate(path), load_estimate(new)
    assert old.art.meta["digest"] and [r.status for r in old.effort] == ["confirmed", "confirmed"]
    assert not {"digest", "sent"} & set(est.art.meta)
    assert est.art.meta["status"] == "draft" and str(est.art.meta["date"]) == "2026-03-01"
    assert est.context["Round"] == "2" and est.context["Currency"] == "EUR"
    assert est.feedback == [] and est.changes == [] and {"feedback", "changes"} <= set(est.art.sections)
    first, second = est.effort
    assert (first.status, first.proposed, first.confirmed, first.by) == ("proposed", "4 / 5 / 6", "", "")
    assert first.reason == "REQ-001 changed, confirm again: depends on size"
    assert (second.status, second.confirmed, second.reason) == ("confirmed", "4 / 5 / 6", "depends on size")
    assert changed_requirements(est, tmp_path) == {}
    assert "estimates/demo/estimate-r2.md" in (tmp_path / "knowledge" / "index.md").read_text(encoding="utf-8")


# AC-13
def test_unsent_draft_is_corrected_in_place(tmp_path):
    path = _project(tmp_path)
    _requirements(tmp_path, text="Order form with totals")
    same, results = next_round(tmp_path, "demo", NOW, TEMPLATES, sent=False)
    assert same == path and results[0].status is CheckStatus.PASSED
    assert "correct this round in place" in results[0].message
    assert [r.status for r in load_estimate(path).effort] == ["proposed", "confirmed"]
    assert reset_changed(path, tmp_path) == 0
    assert not (path.parent / "estimate-r2.md").exists()


# AC-13
@pytest.mark.parametrize("sent", [True, False])
def test_unapproved_change_writes_nothing(tmp_path, sent):
    _project(tmp_path)
    _requirements(tmp_path, text="Other", status="draft")
    before = _files(tmp_path)
    _, results = next_round(tmp_path, "demo", NOW, TEMPLATES, sent=sent)
    assert results[0].status is CheckStatus.FAILED
    assert results[0].message == "approve the changed requirements first"
    assert _files(tmp_path) == before


# AC-13
def test_failure_leaves_all_files(tmp_path):
    _project(tmp_path)
    before = _files(tmp_path)
    _, results = next_round(tmp_path, "demo", NOW, tmp_path / "no-templates", sent=True)
    assert results[-1].status is CheckStatus.FAILED
    assert _files(tmp_path) == before


# AC-13
@pytest.mark.parametrize("slug", ["missing", ""])
def test_unknown_estimate_fails_and_writes_nothing(tmp_path, slug):
    _project(tmp_path)
    before = _files(tmp_path)
    folder, results = next_round(tmp_path, slug, NOW, TEMPLATES, sent=True)
    assert folder.is_relative_to(tmp_path / "knowledge" / "estimates")
    assert [(r.check_id, r.status, r.message) for r in results] == [
        ("estimate.revise", CheckStatus.FAILED, f"there is no estimate '{slug}'")]
    assert _files(tmp_path) == before


# AC-13
def test_feedback_rows(tmp_path):
    path = _project(tmp_path)
    assert add_feedback(path, "too | high", "ROLE-001", "open")[0].status is CheckStatus.PASSED
    assert add_feedback(path, "no", "STK-001", "rejected")[0].status is CheckStatus.FAILED
    assert add_feedback(path, "no", "someone", "open")[0].status is CheckStatus.FAILED
    assert add_feedback(path, "no", "STK-001", "rejected", "out of scope")[0].status is CheckStatus.PASSED
    assert set_outcome(path, "FB-001", "accepted")[0].status is CheckStatus.PASSED
    assert set_outcome(path, "FB-009", "accepted")[0].status is CheckStatus.FAILED
    rows = load_estimate(path).feedback
    assert [(r.id, r.text, r.outcome) for r in rows] == [("FB-001", "too | high", "accepted"),
                                                         ("FB-002", "no", "rejected")]
    new, _ = next_round(tmp_path, "demo", NOW, TEMPLATES, sent=True)
    assert load_estimate(new).feedback == []
    add_feedback(new, "again", "ROLE-001", "open")
    assert [r.id for r in load_estimate(new).feedback] == ["FB-003"]
    assert add_feedback(path, "late", "ROLE-001", "open")[0].status is CheckStatus.FAILED


# AC-13
def test_stored_value_that_is_not_json_leaves_all_files(tmp_path):
    path = _project(tmp_path)
    text = path.read_text(encoding="utf-8")
    assert text.count('"name": "Fast"') == 1
    _write(path, text.replace('"name": "Fast"', '"name": 2026-01-01'))  # YAML reads a date
    _requirements(tmp_path, text="Order form with totals")
    before = _files(tmp_path)
    assert [r.status for r in store_covered(path, tmp_path)] == [CheckStatus.FAILED]
    for sent in (True, False):
        _, results = next_round(tmp_path, "demo", NOW, TEMPLATES, sent=sent)
        assert [r.status for r in results] == [CheckStatus.FAILED] and "not JSON" in results[0].message
    assert _files(tmp_path) == before


# AC-13
def test_any_exception_leaves_all_files(tmp_path, monkeypatch):
    _project(tmp_path)
    before = _files(tmp_path)

    def broken(*_args):
        raise TypeError("broken")

    monkeypatch.setattr("zavisha_core.estimate_rounds.reset_changed", broken)
    _, results = next_round(tmp_path, "demo", NOW, TEMPLATES, sent=True)
    assert [r.status for r in results] == [CheckStatus.FAILED]
    assert _files(tmp_path) == before


# AC-13
def test_multi_line_values_with_a_blank_line_are_not_copied():
    text = "---\nverified_by: |\n  one\n\n  two\nowner: x\n---\nbody\n"
    assert _without_meta(text, ("verified_by",)) == "---\nowner: x\n---\nbody\n"


# AC-13
def test_feedback_section_without_a_table(tmp_path):
    path = _project(tmp_path)
    text = path.read_text(encoding="utf-8")
    marker = "<!-- section: open-questions -->"
    _write(path, text.replace(marker, f"<!-- section: feedback -->\n## Feedback\n\n{marker}"))
    assert add_feedback(path, "add a filter", "ROLE-001", "open")[0].status is CheckStatus.PASSED
    assert path.read_text(encoding="utf-8").count("<!-- section: feedback -->") == 1
    _write(path, text.replace(marker, f"<!-- section: feedback -->\n## Feedback\n\nA note.\n\n{marker}"))
    before = path.read_bytes()
    assert add_feedback(path, "add a filter", "ROLE-001", "open")[0].status is CheckStatus.FAILED
    assert path.read_bytes() == before
