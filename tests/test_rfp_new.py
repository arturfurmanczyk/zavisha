"""Creating a request, copying the requirements, the next round and its changes. All names and numbers are made up."""
from datetime import date
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_digest import content_digest, set_meta
from zavisha_core.results import CheckStatus
from zavisha_core.rfp_new import (approved_requirements, create_request, next_round, refresh_requirements,
                                  write_changes)
from zavisha_core.rfp_spec import Request, load_request

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "estimate" / "templates" / "rfp"
NOW = date(2027, 1, 4)

REQUIREMENTS = """---
artifact: requirements-spec
layer: product
version: "1.0"
date: 2026-12-01
owner: ROLE-001
review_by: 2027-06-01
status: {status}
ai_generated: true
sources: []
inputs: []
---

# Requirements specification

<!-- section: functional -->
## Functional requirements

| ID | Requirement | Priority | Stories | Goal | Verification | Source |
|----|-------------|----------|---------|------|--------------|--------|
{functional}

<!-- section: non-functional -->
## Non-functional requirements

| ID | Category | Requirement | Measure | Applies to | Verification | Source |
|----|----------|-------------|---------|------------|--------------|--------|
{non_functional}
"""

FUNCTIONAL = [
    "| REQ-001 | A buyer places an order (US-004) | Must | US-004 | GOAL-001 | test | S-002#page-4 |",
    "| REQ-002 | A buyer sees a \\| status (see Q-007, US-001) | should | US-001 | | demo | S-001 |",
    "| REQ-003 | Old orders are removed (REQ-001) | wont | | | test | S-001 |",
    "| REQ-NNN | <requirement> | <must, should or could> | US-NNN | | test | ASSUMPTION |",
]
NON_FUNCTIONAL = [
    "| NFR-001 | speed | Pages load fast S-002#page-4 | no data (Q-007) | REQ-001 | measurement | S-001 |",
    "| NFR-002 | uptime | The shop is available | 99 % in a month [US-002] | system | audit | S-001 |",
]


def make_project(tmp_path, status="approved", functional=FUNCTIONAL, non_functional=NON_FUNCTIONAL, language="en"):
    root = tmp_path / "project"
    (root / ".zavisha").mkdir(parents=True)
    (root / ".zavisha" / "config.yml").write_text(f"language: {language}\n", encoding="utf-8")
    write_requirements(root, status, functional, non_functional)
    return root


def write_requirements(root, status="approved", functional=FUNCTIONAL, non_functional=NON_FUNCTIONAL):
    path = root / "knowledge" / "analysis" / "requirements.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(REQUIREMENTS.format(status=status, functional="\n".join(functional),
                                         non_functional="\n".join(non_functional)).encode("utf-8"))


def new_request(root, slug="Portal", **kwargs):
    values = {"subject": "Example portal", "currency": "PLN", "answer_by": date(2027, 2, 1), "valid_days": 60,
              **kwargs}
    return create_request(root, slug, TEMPLATES, NOW, **values)


def loaded(path) -> Request:
    request = load_request(path)
    assert isinstance(request, Request), request
    return request


def assert_passed(results):
    assert results and all(r.status is CheckStatus.PASSED for r in results), results


def assert_refused(results, check_id):
    assert [(r.check_id, r.status) for r in results] == [(check_id, CheckStatus.FAILED)], results


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def set_approved(path):
    """What an approval leaves behind: the state, the role and the digest of the content."""
    text = path.read_bytes().decode("utf-8").replace("status: draft", "status: approved\nverified_by: ROLE-001", 1)
    path.write_bytes(text.encode("utf-8"))
    digest = content_digest(parse_artifact(path))
    path.write_bytes(set_meta(text, "digest", f'"{digest}"').encode("utf-8"))


def fill_parts(path, rows):
    lines = path.read_text(encoding="utf-8").split("\n")
    at = next(i for i, line in enumerate(lines) if line.startswith("| PART-NNN"))
    lines[at:at + 1] = rows
    path.write_bytes("\n".join(lines).encode("utf-8"))


# RFP-AC-1
def test_ac1_requirements_are_copied_without_internal_references(tmp_path):
    root = make_project(tmp_path)
    path, results = new_request(root, estimate="none")
    assert_passed(results)
    assert path == root / "knowledge" / "rfps" / "portal" / "rfp-r1.md"
    request = loaded(path)
    assert [(r.id, r.text, r.priority, r.measure) for r in request.requirements] == [
        ("REQ-001", "A buyer places an order", "must", ""),
        ("REQ-002", "A buyer sees a | status", "should", ""),
        ("NFR-001", "Pages load fast", "", "no data"),
        ("NFR-002", "The shop is available", "", "99 % in a month"),
    ]
    assert request.context == {"Subject": "Example portal", "Round": "1", "Currency": "PLN", "Amounts": "net",
                               "Answer by": "2027-02-01", "Valid for days": "60", "Running years": "3",
                               "Estimate": "none"}
    meta = parse_artifact(path).meta
    assert meta["status"] == "draft" and sorted(meta["requirement_marks"]) == ["NFR-001", "NFR-002", "REQ-001",
                                                                               "REQ-002"]
    text = path.read_text(encoding="utf-8")
    assert "<!-- section: changes -->" not in text and "US-004" not in text and "S-002" not in text
    assert "rfps/portal/rfp-r1.md" in (root / "knowledge" / "index.md").read_text(encoding="utf-8")


def test_headings_follow_the_project_language(tmp_path):
    root = make_project(tmp_path, language="pl")
    path, results = new_request(root)
    assert_passed(results)
    assert "## Contex" not in path.read_text(encoding="utf-8")


# RFP-AC-1
@pytest.mark.parametrize("status", ["draft", "none"])
def test_ac1_without_approved_requirements_nothing_is_made(tmp_path, status):
    root = make_project(tmp_path, status="draft")
    if status == "none":
        (root / "knowledge" / "analysis" / "requirements.md").unlink()
    path, results = new_request(root)
    assert_refused(results, "rfp.create")
    assert "/analyst:requirements-spec" in results[0].message
    assert not path.exists() and approved_requirements(root) is None


@pytest.mark.parametrize("kwargs", [
    {"currency": "pln"}, {"amounts": "brutto"}, {"valid_days": 0}, {"running_years": 0}, {"subject": " "},
    {"estimate": "portal"}, {"estimate": "portal r1"}, {"estimate": "../x r1"},
])
def test_bad_values_are_refused(tmp_path, kwargs):
    root = make_project(tmp_path)
    before = snapshot(root)
    _, results = new_request(root, **kwargs)
    assert_refused(results, "rfp.create")
    assert snapshot(root) == before


def test_an_existing_request_is_not_overwritten(tmp_path):
    root = make_project(tmp_path)
    assert_passed(new_request(root)[1])
    before = snapshot(root)
    assert_refused(new_request(root)[1], "rfp.create")
    assert snapshot(root) == before


def test_an_existing_estimate_round_is_accepted(tmp_path):
    root = make_project(tmp_path)
    estimate = root / "knowledge" / "estimates" / "portal" / "estimate-r2.md"
    estimate.parent.mkdir(parents=True)
    estimate.write_text("---\nartifact: estimate\n---\n", encoding="utf-8")
    path, results = new_request(root, estimate="portal r2")
    assert_passed(results)
    assert loaded(path).estimate == ("portal", 2)


def test_refresh_takes_the_requirements_of_today(tmp_path):
    root = make_project(tmp_path)
    path, _ = new_request(root)
    write_requirements(root, functional=["| REQ-001 | A buyer places two orders | must | | | test | S-1 |"],
                       non_functional=NON_FUNCTIONAL[:1])
    assert_passed(refresh_requirements(path, root))
    assert [(r.id, r.text) for r in loaded(path).requirements] == [("REQ-001", "A buyer places two orders"),
                                                                   ("NFR-001", "Pages load fast")]
    assert sorted(parse_artifact(path).meta["requirement_marks"]) == ["NFR-001", "REQ-001"]


def test_refresh_leaves_an_approved_round_alone(tmp_path):
    root = make_project(tmp_path)
    path, _ = new_request(root)
    set_approved(path)
    before = path.read_bytes()
    assert_refused(refresh_requirements(path, root), "rfp.requirements")
    assert path.read_bytes() == before


def test_refresh_without_approved_requirements_changes_nothing(tmp_path):
    root = make_project(tmp_path)
    path, _ = new_request(root)
    write_requirements(root, status="draft")
    before = path.read_bytes()
    assert_refused(refresh_requirements(path, root), "rfp.requirements")
    assert path.read_bytes() == before


# RFP-AC-3
def test_ac3_next_round_needs_an_approved_round(tmp_path):
    root = make_project(tmp_path)
    new_request(root)
    before = snapshot(root)
    assert_refused(next_round(root, "portal", NOW)[1], "rfp.next-round")
    assert snapshot(root) == before


# RFP-AC-3
def test_ac3_next_round_copies_and_lists_the_changes(tmp_path):
    root = make_project(tmp_path)
    first, _ = new_request(root)
    fill_parts(first, ["| PART-001 | Ordering | Screens | one-off | first | REQ-001, NFR-001 |",
                       "| PART-002 | Care | Help | yearly | later | |"])
    set_approved(first)
    frozen = first.read_bytes()

    second, results = next_round(root, "portal", NOW)
    assert_passed(results)
    assert second == first.parent / "rfp-r2.md" and first.read_bytes() == frozen
    meta = parse_artifact(second).meta
    assert meta["status"] == "draft" and "verified_by" not in meta and "digest" not in meta
    assert loaded(second).context["Round"] == "2"
    assert [p.id for p in loaded(second).parts] == ["PART-001", "PART-002"]
    assert "rfps/portal/rfp-r2.md" in (root / "knowledge" / "index.md").read_text(encoding="utf-8")

    changed = second.read_text(encoding="utf-8")
    changed = changed.replace("| PART-001 | Ordering | Screens |", "| PART-001 | Ordering | Screens and rules |")
    changed = changed.replace("| PART-002 | Care | Help | yearly | later | |",
                              "| PART-003 | Training | Courses | one-off | first | |")
    second.write_bytes(changed.encode("utf-8"))
    write_requirements(root, non_functional=NON_FUNCTIONAL[:1])
    assert_passed(refresh_requirements(second, root))
    assert_passed(write_changes(second))
    rows = [line for line in second.read_text(encoding="utf-8").split("\n")
            if line.startswith(("| added", "| removed", "| changed"))]
    assert rows == ["| changed | PART-001 |", "| removed | PART-002 |", "| added | PART-003 |",
                    "| removed | NFR-002 |"]


def test_write_changes_needs_an_earlier_round_and_a_draft(tmp_path):
    root = make_project(tmp_path)
    first, _ = new_request(root)
    assert_refused(write_changes(first), "rfp.changes")
    set_approved(first)
    second, _ = next_round(root, "portal", NOW)
    set_approved(second)
    before = second.read_bytes()
    assert_refused(write_changes(second), "rfp.changes")
    assert second.read_bytes() == before


def test_a_round_changed_after_approval_opens_no_next_round(tmp_path):
    root = make_project(tmp_path)
    first, _ = new_request(root)
    set_approved(first)
    first.write_bytes(first.read_bytes().replace(b"Example portal", b"Another portal"))
    before = snapshot(root)
    assert_refused(next_round(root, "portal", NOW)[1], "rfp.next-round")
    assert snapshot(root) == before


def test_next_round_of_an_unknown_request(tmp_path):
    root = make_project(tmp_path)
    assert_refused(next_round(root, "nothing", NOW)[1], "rfp.next-round")
