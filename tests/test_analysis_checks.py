import re
from datetime import date
from pathlib import Path

import pytest

from zavisha_core.analysis_checks import check_artifact
from zavisha_core.analysis_spec import create_artifact
from zavisha_core.artifact import parse_artifact
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "analyst" / "templates" / "analysis"
NOW = date(2026, 3, 1)

ROLE_ROW = "| ROLE-001 | Example: support agent | Decides on return requests |"


def _make(root, type_name, **kw):
    path, results = create_artifact(root, type_name, TEMPLATES, NOW, **kw)
    assert not [r for r in results if r.status is CheckStatus.FAILED], results
    return path


def _replace_line(path, start, new_lines):
    """Replace the (only) line starting with `start` by `new_lines` (a list of lines)."""
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(rf"(?m)^{re.escape(start)}.*$")
    assert pattern.search(text), start
    path.write_text(pattern.sub("\n".join(new_lines).replace("\\", "\\\\"), text, count=1), encoding="utf-8")


def _statuses(results, check_id):
    return [r.status for r in results if r.check_id == check_id]


def _run(path, root, lang="en"):
    art = parse_artifact(path)
    assert not isinstance(art, type(None)) and hasattr(art, "meta"), art
    return check_artifact(art, root, lang)


def _add_role(root, name="kierownik zmiany", id_="ROLE-002"):
    domain = root / "knowledge" / "domain.md"
    text = domain.read_text(encoding="utf-8")
    domain.write_text(text.replace(ROLE_ROW, f"{ROLE_ROW}\n| {id_} | {name} | Prowadzi zmiane |", 1), encoding="utf-8")


REAL_ROLE_ROW = "| ROLE-001 | support agent | Decides on return requests |"


def _real_role(root):
    """Turn the template's `Example:` role (a placeholder) into a real ROLE-001."""
    domain = root / "knowledge" / "domain.md"
    domain.write_text(domain.read_text(encoding="utf-8").replace(ROLE_ROW, REAL_ROLE_ROW, 1), encoding="utf-8")


def _cells(row):
    return len(row.strip().strip("|").split("|"))


# Headers of the 0.3.0 templates (before Goal and Path). Rows written with 6 cells get these headers, so a
# test row keeps its meaning and the new checks report `skipped`, as for a project still on 0.3.0.
OLD_HEADERS = {
    "| ID | As a |": ["| ID | As a | I want | So that | Priority | Source |",
                   "|----|------|--------|---------|----------|--------|"],
    "| ID | Story |": ["| ID | Story | Given | When | Then | Source |", "|----|-------|-------|------|------|--------|"],
    "| ID | Requirement |": ["| ID | Requirement | Priority | Stories | Verification | Source |",
                           "|----|-------------|----------|---------|--------------|--------|"],
}


def _old_header(path, start):
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(rf"(?m)^{re.escape(start)}.*\n\|-.*$")
    assert pattern.search(text), start
    path.write_text(pattern.sub("\n".join(OLD_HEADERS[start]), text, count=1), encoding="utf-8")


def _goal(root, gid="GOAL-001"):
    """A product.md with one real goal, so stories and requirements can cite it."""
    product = root / "knowledge" / "product.md"
    product.write_text("# Product\n\n<!-- section: goals -->\n## Goals\n\n"
                       "| ID | Change | Current | Target | By when | Measure | Source |\n"
                       "|----|--------|---------|--------|---------|---------|--------|\n"
                       f"| {gid} | fewer late orders | 20% | 5% | 2026-12-31 | share of late orders | S-001#page-1 |\n",
                       encoding="utf-8")


def _stories(root, stories, criteria, slug="s", real_role=True, questions=None):
    path = _make(root, "user-stories", slug=slug)
    if real_role:
        _real_role(root)
    if stories and _cells(stories[0]) == 6:
        _old_header(path, "| ID | As a |")
    if criteria and _cells(criteria[0]) == 6:
        _old_header(path, "| ID | Story |")
    _replace_line(path, "| US-NNN", stories)
    _replace_line(path, "| AC-NNN", criteria)
    if questions is not None:
        _replace_line(path, "| Q-NNN", questions)
    return path


GOOD_STORY = "| US-001 | ROLE-001 | see orders | plan work | must | S-001#page-1 |"
GOOD_AC = "| AC-001 | US-001 | an order exists | I open the list | it is shown within 2 s | ASSUMPTION |"


def test_template_placeholder_row_does_not_crash(tmp_path):
    path = _make(tmp_path, "user-stories")
    results = _run(path, tmp_path)
    assert CheckStatus.FAILED in _statuses(results, "analysis.id")
    assert CheckStatus.FAILED in _statuses(results, "analysis.priority")


NEW_STORY = "| US-001 | ROLE-001 | see orders | plan work | GOAL-001 |  | must | S-001#page-1 |"
NEW_AC = "| AC-001 | US-001 | happy | an order exists | I open the list | it is shown within 2 s | ASSUMPTION |"
NEW_AC_NEG = ("| AC-002 | US-001 | negative | the order service is down | I open the list "
              "| an error message is shown | S-001#page-2 |")


EPIC_CHECKS = ["analysis.epic-defined", "analysis.epic-stories", "analysis.epic-goal", "analysis.epic-consistency"]


def test_good_user_stories_pass(tmp_path):
    path = _stories(tmp_path, [NEW_STORY], [NEW_AC, NEW_AC_NEG])
    _goal(tmp_path)
    results = _run(path, tmp_path)
    assert not [r for r in results
                if r.status is not CheckStatus.PASSED and r.check_id not in EPIC_CHECKS], results


def test_fresh_template_epics_section_not_failed(tmp_path):
    path = _stories(tmp_path, [NEW_STORY], [NEW_AC, NEW_AC_NEG])
    _goal(tmp_path)
    assert "EP-NNN" in path.read_text(encoding="utf-8")
    results = _run(path, tmp_path)
    assert not [r for r in results if r.check_id == "analysis.id" and "EP-NNN" in r.message], results
    for check in EPIC_CHECKS:
        assert _statuses(results, check) == [CheckStatus.SKIPPED], check


def test_old_file_without_epics_unchanged(tmp_path):
    path = _stories(tmp_path, [NEW_STORY], [NEW_AC, NEW_AC_NEG])
    _goal(tmp_path)
    results = _run(path, tmp_path)
    before = [("section.context", "PASSED"), ("section.stories", "PASSED"),
              ("section.acceptance-criteria", "PASSED"), ("section.open-questions", "PASSED"),
              ("analysis.quote", "PASSED"), ("analysis.inputs", "PASSED"), ("analysis.story-role", "PASSED"),
              ("analysis.story-criteria", "PASSED"), ("analysis.criterion-gwt", "PASSED"),
              ("analysis.criterion-path", "PASSED"), ("analysis.story-negative", "PASSED"),
              ("analysis.story-goal", "PASSED"), ("analysis.priority", "PASSED"),
              ("analysis.source", "PASSED"), ("b1.forbidden-term", "PASSED")]
    assert [(r.check_id, r.status.name) for r in results if r.check_id not in EPIC_CHECKS] == before
    skipped = [r for r in results if r.check_id in EPIC_CHECKS]
    assert [r.check_id for r in skipped] == EPIC_CHECKS
    assert all(r.status is CheckStatus.SKIPPED and r.message == "no epics in this file" for r in skipped)


def test_real_epic_row_with_bad_id_fails_analysis_id(tmp_path):
    path = _stories(tmp_path, [NEW_STORY], [NEW_AC, NEW_AC_NEG])
    _goal(tmp_path)
    _replace_line(path, "| EP-NNN", ["| EPIC-1 | Order handling | fewer late orders | GOAL-001 | must | S-001#page-1 |"])
    found = [r for r in _run(path, tmp_path) if r.check_id == "analysis.id"]
    assert [r.status for r in found] == [CheckStatus.FAILED] and "EPIC-1" in found[0].message


def test_old_stories_table_skips_path_and_goal(tmp_path):
    path = _stories(tmp_path, [GOOD_STORY], [GOOD_AC])
    results = _run(path, tmp_path)
    for check in ("analysis.criterion-path", "analysis.story-negative", "analysis.story-goal"):
        assert _statuses(results, check) == [CheckStatus.SKIPPED], check
    assert not [r for r in results if r.status is CheckStatus.FAILED], results


@pytest.mark.parametrize("value,ok", [("happy", True), ("Negative", True), ("alternative", True),
                                      ("sad", False), ("", False)])
def test_criterion_path_vocabulary(tmp_path, value, ok):
    ac = NEW_AC_NEG.replace("| negative |", f"| {value} |")
    path = _stories(tmp_path, [NEW_STORY], [NEW_AC, ac])
    _goal(tmp_path)
    assert (CheckStatus.FAILED not in _statuses(_run(path, tmp_path), "analysis.criterion-path")) is ok


def test_must_story_without_negative_path_fails(tmp_path):
    path = _stories(tmp_path, [NEW_STORY], [NEW_AC])
    _goal(tmp_path)
    found = [r for r in _run(path, tmp_path) if r.check_id == "analysis.story-negative"]
    assert [r.status for r in found] == [CheckStatus.FAILED] and "US-001" in found[0].message


def test_must_story_with_question_is_unverified(tmp_path):
    path = _stories(tmp_path, [NEW_STORY], [NEW_AC],
                    questions=["| Q-001 | What happens in US-001 when the order service is down? | TBD | open |"])
    _goal(tmp_path)
    assert _statuses(_run(path, tmp_path), "analysis.story-negative") == [CheckStatus.UNVERIFIED]


def test_should_story_needs_no_negative_path(tmp_path):
    path = _stories(tmp_path, [NEW_STORY.replace("| must |", "| should |")], [NEW_AC])
    _goal(tmp_path)
    assert _statuses(_run(path, tmp_path), "analysis.story-negative") == [CheckStatus.PASSED]


@pytest.mark.parametrize("goal,status", [
    ("GOAL-001", CheckStatus.PASSED), ("GOAL-999", CheckStatus.FAILED),
    ("", CheckStatus.UNVERIFIED), ("faster work", CheckStatus.FAILED)])
def test_story_goal(tmp_path, goal, status):
    path = _stories(tmp_path, [NEW_STORY.replace("| GOAL-001 |", f"| {goal} |")], [NEW_AC, NEW_AC_NEG])
    _goal(tmp_path)
    assert _statuses(_run(path, tmp_path), "analysis.story-goal") == [status]


def test_placeholder_role_is_not_a_role(tmp_path):
    """The template's `ROLE-001 | Example: support agent` row is a placeholder: citing it fails."""
    path = _stories(tmp_path, [GOOD_STORY, "| US-002 | Example: support agent | x | y | must | ASSUMPTION |"],
                    ["| AC-001 | US-001 US-002 | a | b | c 1 | ASSUMPTION |"], real_role=False)
    failed = [r for r in _run(path, tmp_path)
              if r.check_id == "analysis.story-role" and r.status is CheckStatus.FAILED]
    assert len(failed) == 2, failed


def test_is_placeholder():
    from zavisha_core.knowledge_checks import TableRow, is_placeholder
    row = lambda *cells: TableRow(Path("x.md"), 1, list(cells), "roles", None)  # noqa: E731
    assert is_placeholder(row("ROLE-001", "Example: support agent", "x"))
    assert is_placeholder(row("ROLE-001", "**Example: support agent**", "x"))
    assert is_placeholder(row("GOAL-001", "PROB-NNN", "Example: fewer abandoned orders"))
    assert not is_placeholder(row("ROLE-001", "support agent", "decides", "Example: x"))
    assert not is_placeholder(row("ROLE-001"))


def test_story_role_polish_normalized(tmp_path):
    _make(tmp_path, "user-stories", slug="warmup")  # creates domain.md
    _add_role(tmp_path)
    path = _stories(tmp_path, ["| US-001 | Kierownik zmiany | x | y | must | ASSUMPTION |",
                               "| US-002 | Magazynier | x | y | must | ASSUMPTION |"],
                    ["| AC-001 | US-001 | a | b | c 1 | ASSUMPTION |", "| AC-002 | US-002 | a | b | c 1 | ASSUMPTION |"])
    results = [r for r in _run(path, tmp_path) if r.check_id == "analysis.story-role"]
    failed = [r for r in results if r.status is CheckStatus.FAILED]
    assert len(failed) == 1 and "Magazynier" in failed[0].message


def test_story_role_unknown_role_id_fails(tmp_path):
    path = _stories(tmp_path, ["| US-001 | ROLE-099 | x | y | must | ASSUMPTION |"], [GOOD_AC])
    assert CheckStatus.FAILED in _statuses(_run(path, tmp_path), "analysis.story-role")


def test_story_role_unverified_without_domain(tmp_path):
    path = _stories(tmp_path, [GOOD_STORY], [GOOD_AC])
    (tmp_path / "knowledge" / "domain.md").unlink()
    assert _statuses(_run(path, tmp_path), "analysis.story-role") == [CheckStatus.UNVERIFIED]


def test_story_without_criterion_fails(tmp_path):
    path = _stories(tmp_path, [GOOD_STORY, "| US-002 | ROLE-001 | x | y | must | ASSUMPTION |"], [GOOD_AC])
    failed = [r for r in _run(path, tmp_path) if r.check_id == "analysis.story-criteria" and r.status is CheckStatus.FAILED]
    assert len(failed) == 1 and "US-002" in failed[0].message


@pytest.mark.parametrize("ac", [
    "| AC-001 | US-001 |  | b | c | ASSUMPTION |",
    "| AC-001 | US-001 | a |  | c | ASSUMPTION |",
    "| AC-001 | US-001 | a | b |  | ASSUMPTION |",
])
def test_criterion_gwt_empty_fails(tmp_path, ac):
    path = _stories(tmp_path, [GOOD_STORY], [ac])
    assert CheckStatus.FAILED in _statuses(_run(path, tmp_path), "analysis.criterion-gwt")


@pytest.mark.parametrize("value,ok", [("must", True), ("Should", True), ("wont", True), ("urgent", False), ("", False)])
def test_priority(tmp_path, value, ok):
    path = _stories(tmp_path, [f"| US-001 | ROLE-001 | x | y | {value} | ASSUMPTION |"], [GOOD_AC])
    status = _statuses(_run(path, tmp_path), "analysis.priority")
    assert (CheckStatus.FAILED not in status) is ok


def test_source_empty_fails_in_story_and_criterion(tmp_path):
    path = _stories(tmp_path, ["| US-001 | ROLE-001 | x | y | must |  |"],
                    ["| AC-001 | US-001 | a | b | c |  |"])
    assert _statuses(_run(path, tmp_path), "analysis.source").count(CheckStatus.FAILED) == 2


def test_story_forbidden_term_pl(tmp_path):
    path = _stories(tmp_path, [GOOD_STORY], ["| AC-001 | US-001 | a | b | Wtedy system działa szybko | ASSUMPTION |"])
    failed = [r for r in _run(path, tmp_path, "pl") if r.status is CheckStatus.FAILED and "szybk" in r.message]
    line = next(i for i, t in enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if t.startswith("| AC-001"))
    assert failed and failed[0].location == f"{path}:{line}"


def test_story_forbidden_term_en(tmp_path):
    path = _stories(tmp_path, ["| US-001 | ROLE-001 | an intuitive screen | y | must | ASSUMPTION |"], [GOOD_AC])
    assert [r for r in _run(path, tmp_path) if r.status is CheckStatus.FAILED and "intuitive" in r.message]


# --- requirements ---------------------------------------------------------------------------------------

def _requirements(root, functional, nonfunctional):
    path = _make(root, "requirements-spec")
    if functional and _cells(functional[0]) == 6:
        _old_header(path, "| ID | Requirement |")
    _replace_line(path, "| REQ-NNN | <requirement>", functional)
    _replace_line(path, "| NFR-NNN", nonfunctional)
    return path


def test_requirements_pass_and_fail(tmp_path):
    _stories(tmp_path, [GOOD_STORY], [GOOD_AC])
    path = _requirements(
        tmp_path,
        ["| REQ-001 | List orders | must | US-001 | test | S-001#page-1 |"],
        ["| NFR-001 | performance | List loads | 95% of requests under 2 s | REQ-001 | measurement | ASSUMPTION |"])
    results = _run(path, tmp_path)
    for check in ("analysis.priority", "analysis.source", "analysis.req-stories", "analysis.nfr-measurable"):
        assert _statuses(results, check) == [CheckStatus.PASSED], check


@pytest.mark.parametrize("stories,goal,status", [
    ("US-001", "", CheckStatus.PASSED), ("", "GOAL-001", CheckStatus.PASSED), ("", "", CheckStatus.FAILED)])
def test_req_orphan(tmp_path, stories, goal, status):
    _stories(tmp_path, [NEW_STORY], [NEW_AC, NEW_AC_NEG])
    _goal(tmp_path)
    path = _requirements(tmp_path, [f"| REQ-001 | List orders | must | {stories} | {goal} | test | S-001#page-1 |"],
                         [NFR_GOOD])
    assert _statuses(_run(path, tmp_path), "analysis.req-orphan") == [status]


def test_req_goal_must_exist(tmp_path):
    _stories(tmp_path, [NEW_STORY], [NEW_AC, NEW_AC_NEG])
    _goal(tmp_path)
    path = _requirements(tmp_path, ["| REQ-001 | List orders | must |  | GOAL-404 | test | S-001#page-1 |"],
                         [NFR_GOOD])
    results = _run(path, tmp_path)
    assert _statuses(results, "analysis.req-goal") == [CheckStatus.FAILED]


@pytest.mark.parametrize("text,status", [
    ("List orders", CheckStatus.PASSED),
    ("List orders within 2 s", CheckStatus.UNVERIFIED),
    ("Serve 500 users at once", CheckStatus.UNVERIFIED),
    ("Pokaz liste w czasie ponizej 3 sekund", CheckStatus.UNVERIFIED),
    ("Refund the payment within 14 days", CheckStatus.PASSED),
])
def test_req_threshold(tmp_path, text, status):
    _stories(tmp_path, [NEW_STORY], [NEW_AC, NEW_AC_NEG])
    _goal(tmp_path)
    path = _requirements(tmp_path, [f"| REQ-001 | {text} | must | US-001 |  | test | S-001#page-1 |"], [NFR_GOOD])
    assert _statuses(_run(path, tmp_path), "analysis.req-threshold") == [status]


def test_req_threshold_with_nfr_reference_passes(tmp_path):
    _stories(tmp_path, [NEW_STORY], [NEW_AC, NEW_AC_NEG])
    _goal(tmp_path)
    path = _requirements(tmp_path, ["| REQ-001 | List orders within 2 s (NFR-001) | must | US-001 |  | test "
                                    "| S-001#page-1 |"], [NFR_GOOD])
    assert _statuses(_run(path, tmp_path), "analysis.req-threshold") == [CheckStatus.PASSED]


def test_old_functional_table_skips_orphan(tmp_path):
    _stories(tmp_path, [GOOD_STORY], [GOOD_AC])
    path = _requirements(tmp_path, ["| REQ-001 | List orders | must |  | test | S-001#page-1 |"], [NFR_GOOD])
    assert _statuses(_run(path, tmp_path), "analysis.req-orphan") == [CheckStatus.SKIPPED]


def test_requirements_failures(tmp_path):
    path = _requirements(
        tmp_path,
        ["| REQ-001 | List orders quickly | soon | US-404 | test |  |"],
        ["| NFR-001 | performance | List loads | as fast as possible | REQ-001 | measurement | ASSUMPTION |"])
    results = _run(path, tmp_path)
    for check in ("analysis.priority", "analysis.source", "analysis.req-stories", "analysis.nfr-measurable"):
        assert CheckStatus.FAILED in _statuses(results, check), check
    nfr = [r for r in results if r.check_id == "analysis.nfr-measurable"]
    assert "state a measurable threshold" in nfr[0].message
    assert [r for r in results if r.status is CheckStatus.FAILED and "quickly" in r.message]


# --- non-functional requirements: measure, honest "no data", scope, verification, category ----------------

def _nfr(root, rows, questions=None):
    """A requirements spec with one valid REQ-001 and the given NFR rows (full template columns)."""
    _stories(root, [GOOD_STORY], [GOOD_AC])
    path = _requirements(root, ["| REQ-001 | List orders | must | US-001 | test | S-001#page-1 |"], rows)
    if questions is not None:
        _replace_line(path, "| Q-NNN", questions)
    return path


NFR_GOOD = "| NFR-001 | performance | List loads | 95% of requests under 2 s | REQ-001 | measurement | S-001#page-2 |"


def test_nfr_full_row_passes(tmp_path):
    path = _nfr(tmp_path, [NFR_GOOD], ["| Q-001 | Who owns backups? | TBD | open |"])
    results = _run(path, tmp_path)
    for check in ("analysis.nfr-measurable", "analysis.nfr-applies", "analysis.nfr-verification",
                  "analysis.nfr-category", "analysis.source"):
        assert _statuses(results, check) == [CheckStatus.PASSED], (check, results)


@pytest.mark.parametrize("measure", ["95", "see S-001#page-3", "version 2", "Q-004"])
def test_nfr_measure_needs_number_with_unit_outside_references(tmp_path, measure):
    row = f"| NFR-001 | performance | List loads | {measure} | REQ-001 | measurement | S-001#page-2 |"
    results = _run(_nfr(tmp_path, [row]), tmp_path)
    assert _statuses(results, "analysis.nfr-measurable") == [CheckStatus.FAILED], measure


@pytest.mark.parametrize("measure", ["99.9 % per month", "p95 < 300 ms", "1000 concurrent users",
                                     'S-004@00:03:12 "within 14 days"', "1000 użytkowników"])
def test_nfr_measure_accepts_numbers_with_units(tmp_path, measure):
    row = f"| NFR-001 | performance | List loads | {measure} | REQ-001 | measurement | S-001#page-2 |"
    results = _run(_nfr(tmp_path, [row]), tmp_path)
    assert _statuses(results, "analysis.nfr-measurable") == [CheckStatus.PASSED], measure


@pytest.mark.parametrize("nodata", ["no data", "No data", "brak danych"])
def test_nfr_no_data_with_open_question_is_unverified(tmp_path, nodata):
    row = f"| NFR-001 | reliability | Booking is available | {nodata} | system | measurement | S-001#page-2 |"
    path = _nfr(tmp_path, [row], ["| Q-001 | What availability does NFR-001 need? | TBD | open |"])
    results = _run(path, tmp_path)
    assert _statuses(results, "analysis.nodata-question") == [CheckStatus.UNVERIFIED]
    assert CheckStatus.FAILED not in _statuses(results, "analysis.nfr-measurable")


def test_nfr_no_data_citing_question_in_row_is_unverified(tmp_path):
    row = "| NFR-001 | reliability | Booking is available | no data (Q-001) | system | measurement | S-001#page-2 |"
    path = _nfr(tmp_path, [row], ["| Q-001 | What availability is needed? | TBD | open |"])
    assert _statuses(_run(path, tmp_path), "analysis.nodata-question") == [CheckStatus.UNVERIFIED]


def test_nfr_no_data_without_question_fails(tmp_path):
    row = "| NFR-001 | reliability | Booking is available | no data | system | measurement | S-001#page-2 |"
    path = _nfr(tmp_path, [row], ["| Q-001 | Who owns backups? | TBD | open |"])
    failed = [r for r in _run(path, tmp_path) if r.check_id == "analysis.nodata-question"]
    assert [r.status for r in failed] == [CheckStatus.FAILED]
    assert "open question" in failed[0].message


def test_nfr_no_data_citing_missing_question_fails(tmp_path):
    row = "| NFR-001 | reliability | Booking is available | no data (Q-404) | system | measurement | S-001#page-2 |"
    path = _nfr(tmp_path, [row], ["| Q-001 | Who owns backups? | TBD | open |"])
    assert _statuses(_run(path, tmp_path), "analysis.nodata-question") == [CheckStatus.FAILED]


@pytest.mark.parametrize("applies, status", [
    ("REQ-001", CheckStatus.PASSED), ("system", CheckStatus.PASSED), ("US-001, REQ-001", CheckStatus.PASSED),
    ("REQ-999", CheckStatus.FAILED), ("", CheckStatus.FAILED), ("the list", CheckStatus.FAILED)])
def test_nfr_applies_to(tmp_path, applies, status):
    row = f"| NFR-001 | performance | List loads | 95% under 2 s | {applies} | measurement | S-001#page-2 |"
    assert status in _statuses(_run(_nfr(tmp_path, [row]), tmp_path), "analysis.nfr-applies")


@pytest.mark.parametrize("verification, status", [
    ("measurement", CheckStatus.PASSED), ("Audit", CheckStatus.PASSED), ("external", CheckStatus.PASSED),
    ("someday", CheckStatus.FAILED), ("", CheckStatus.FAILED)])
def test_nfr_verification(tmp_path, verification, status):
    row = f"| NFR-001 | performance | List loads | 95% under 2 s | REQ-001 | {verification} | S-001#page-2 |"
    assert status in _statuses(_run(_nfr(tmp_path, [row]), tmp_path), "analysis.nfr-verification")


@pytest.mark.parametrize("category, status", [
    ("performance efficiency", CheckStatus.PASSED), ("Security", CheckStatus.PASSED),
    ("interaction capability", CheckStatus.PASSED), ("usability", CheckStatus.PASSED),
    ("wydajność", CheckStatus.PASSED), ("niezawodność", CheckStatus.PASSED),
    ("other: legal", CheckStatus.PASSED), ("speed", CheckStatus.UNVERIFIED), ("other:", CheckStatus.UNVERIFIED)])
def test_nfr_category(tmp_path, category, status):
    row = f"| NFR-001 | {category} | List loads | 95% under 2 s | REQ-001 | measurement | S-001#page-2 |"
    assert _statuses(_run(_nfr(tmp_path, [row]), tmp_path), "analysis.nfr-category") == [status], category


def test_nfr_old_table_without_new_columns_is_skipped(tmp_path):
    """A spec written with the 0.3.0 template (no Applies to / Verification) keeps working."""
    _stories(tmp_path, [GOOD_STORY], [GOOD_AC])
    path = _make(tmp_path, "requirements-spec")
    _old_header(path, "| ID | Requirement |")
    _replace_line(path, "| REQ-NNN | <requirement>", ["| REQ-001 | List orders | must | US-001 | test | S-001#page-1 |"])
    _replace_line(path, "| ID | Category |", ["| ID | Category | Requirement | Measure | Source |"])
    _replace_line(path, "|----|----------|-------------|", ["|----|----------|-------------|---------|--------|"])
    _replace_line(path, "| NFR-NNN", ["| NFR-001 | performance | List loads | 95% under 2 s | S-001#page-2 |"])
    results = _run(path, tmp_path)
    assert _statuses(results, "analysis.nfr-applies") == [CheckStatus.SKIPPED]
    assert _statuses(results, "analysis.nfr-verification") == [CheckStatus.SKIPPED]
    assert _statuses(results, "analysis.nfr-measurable") == [CheckStatus.PASSED]
    assert _statuses(results, "analysis.source") == [CheckStatus.PASSED]


# --- stakeholders ---------------------------------------------------------------------------------------

def _stakeholders(root, raci_rows, header="| Activity | STK-001 | STK-002 |"):
    path = _make(root, "stakeholders")
    _replace_line(path, "| STK-NNN", ["| STK-001 | Ann | boss | pay | high | ASSUMPTION |",
                                      "| STK-002 | Bob | clerk | work | low | ASSUMPTION |"])
    _replace_line(path, "| Activity", [header])
    _replace_line(path, "| <activity>", raci_rows)
    return path


@pytest.mark.parametrize("row,ok", [
    ("| plan | R | A |", True),
    ("| plan | R/A | I |", True),
    ("| plan | R/A |  |", True),
    ("| plan | A | C |", False),        # no R
    ("| plan | R | R |", False),        # no A
    ("| plan | R/A | A |", False),      # two A
    ("| plan | R | X |", False),        # bad value
])
def test_raci_rows(tmp_path, row, ok):
    path = _stakeholders(tmp_path, [row])
    assert (CheckStatus.FAILED not in _statuses(_run(path, tmp_path), "analysis.raci")) is ok


def test_raci_unknown_column_fails(tmp_path):
    path = _stakeholders(tmp_path, ["| plan | R | A |"], header="| Activity | STK-001 | STK-009 |")
    assert CheckStatus.FAILED in _statuses(_run(path, tmp_path), "analysis.raci")


# --- interviews -----------------------------------------------------------------------------------------

def _transcript(root, body, findings):
    path = _make(root, "interview-transcript", int_id="INT-001")
    _replace_line(path, "[00:00:00]", body)
    _replace_line(path, "| F-NNN", findings)
    return path


def test_transcript_pass(tmp_path):
    path = _transcript(tmp_path, ["[00:00:05] A: hello", "[00:01:10] B: orders ship after payment"],
                       ["| F-001 | observation | ships after payment | 00:01:12 | B |"])
    results = _run(path, tmp_path)
    for check in ("analysis.timestamps", "analysis.kind", "analysis.finding-time"):
        assert _statuses(results, check) == [CheckStatus.PASSED], check


def test_transcript_timestamps_decreasing_fails(tmp_path):
    path = _transcript(tmp_path, ["[00:02:00] A: x", "[00:01:00] B: y"],
                       ["| F-001 | observation | x | 00:02:00 | A |"])
    assert CheckStatus.FAILED in _statuses(_run(path, tmp_path), "analysis.timestamps")


def test_transcript_bad_kind_and_time_fail(tmp_path):
    path = _transcript(tmp_path, ["[00:00:05] A: hello"],
                       ["| F-001 | opinion | x | 00:00:05 | A |", "| F-002 | observation | y | 00:09:00 | A |"])
    results = _run(path, tmp_path)
    assert CheckStatus.FAILED in _statuses(results, "analysis.kind")
    assert _statuses(results, "analysis.finding-time") == [CheckStatus.FAILED]


def test_finding_time_tolerance(tmp_path):
    path = _transcript(tmp_path, ["[00:01:00] A: x"],
                       ["| F-001 | observation | x | 00:01:05 | A |", "| F-002 | observation | x | 00:00:55 | A |"])
    assert _statuses(_run(path, tmp_path), "analysis.finding-time") == [CheckStatus.PASSED]
    text = path.read_text(encoding="utf-8").replace("00:01:05", "00:01:06")
    path.write_text(text, encoding="utf-8")
    assert CheckStatus.FAILED in _statuses(_run(path, tmp_path), "analysis.finding-time")


def _plan(root, questions, goals=("- Learn the returns flow", "- Find the owner")):
    path = _make(root, "interview-plan", int_id="INT-001")
    _replace_line(path, "- <goal>", list(goals))
    _replace_line(path, "| 1 | <question>", questions)
    return path


def test_plan_question_goal(tmp_path):
    path = _plan(tmp_path, ["| 1 | How do returns start? | G1 | why |", "| 2 | Who decides? | G2 | |"])
    assert _statuses(_run(path, tmp_path), "analysis.question-goal") == [CheckStatus.PASSED]


@pytest.mark.parametrize("goal", ["G3", "", "returns"])
def test_plan_question_goal_fails(tmp_path, goal):
    path = _plan(tmp_path, [f"| 1 | How do returns start? | {goal} | why |"])
    assert CheckStatus.FAILED in _statuses(_run(path, tmp_path), "analysis.question-goal")


# --- inputs ---------------------------------------------------------------------------------------------

def test_missing_input_fails(tmp_path):
    path = _stories(tmp_path, [GOOD_STORY], [GOOD_AC])
    path.write_text(path.read_text(encoding="utf-8").replace("inputs: []", "inputs: [knowledge/nope.md]", 1), encoding="utf-8")
    assert CheckStatus.FAILED in _statuses(_run(path, tmp_path), "analysis.inputs")


def test_draft_input_unverified(tmp_path):
    other = _make(tmp_path, "stakeholders")
    path = _stories(tmp_path, [GOOD_STORY], [GOOD_AC])
    path.write_text(path.read_text(encoding="utf-8").replace(
        "inputs: []", f"inputs: [knowledge/analysis/{other.name}]", 1), encoding="utf-8")
    results = [r for r in _run(path, tmp_path) if r.check_id == "analysis.inputs"]
    assert [r.status for r in results] == [CheckStatus.UNVERIFIED]
    assert "stakeholders.md" in results[0].message


def test_inputs_present_passes(tmp_path):
    path = _stories(tmp_path, [GOOD_STORY], [GOOD_AC])
    assert _statuses(_run(path, tmp_path), "analysis.inputs") == [CheckStatus.PASSED]


def test_process_artifacts_only_sections_and_inputs(tmp_path):
    path = _make(tmp_path, "process-card", proc_id="PROC-001")
    results = _run(path, tmp_path)
    assert {r.check_id.split(".")[0] for r in results} <= {"section", "analysis"}
    assert not [r for r in results if r.status is CheckStatus.FAILED]



# --- epic gate checks --------------------------------------------------------------------------------

def _ep(eid="EP-001", name="Order handling", outcome="fewer late orders", goal="GOAL-001", prio="must",
        source="S-001#page-1"):
    return f"| {eid} | {name} | {outcome} | {goal} | {prio} | {source} |"


def _us(epic="EP-001", goal="GOAL-001", prio="must", sid="US-001"):
    return f"| {sid} | ROLE-001 | see orders | plan work | {goal} | {epic} | {prio} | S-001#page-1 |"


def _epic_file(root, epics, stories, slug="s"):
    path = _stories(root, stories, [NEW_AC, NEW_AC_NEG], slug=slug)
    _goal(root)
    if epics:
        _replace_line(path, "| EP-NNN", epics)
    return path


def _epic_result(results, check_id):
    return [(r.status, r.message) for r in results if r.check_id == check_id]


def test_epic_defined_passes(tmp_path):
    path = _epic_file(tmp_path, [_ep()], [_us()])
    results = _run(path, tmp_path)
    assert _statuses(results, "analysis.epic-defined") == [CheckStatus.PASSED]
    assert _statuses(results, "analysis.epic-stories") == [CheckStatus.PASSED]
    assert _statuses(results, "analysis.epic-goal") == [CheckStatus.PASSED]
    assert _statuses(results, "analysis.epic-consistency") == [CheckStatus.PASSED]
    assert not [r for r in results if r.status is not CheckStatus.PASSED], results


def test_epic_undefined_fails(tmp_path):
    path = _epic_file(tmp_path, None, [_us(epic="EP-009")])
    found = _epic_result(_run(path, tmp_path), "analysis.epic-defined")
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "EP-009" in found[0][1]


def test_epic_defined_in_other_file_passes(tmp_path):
    _epic_file(tmp_path, [_ep()], [_us(epic="")], slug="t")
    path = _epic_file(tmp_path, None, [_us()], slug="s")
    results = _run(path, tmp_path)
    assert _statuses(results, "analysis.epic-defined") == [CheckStatus.PASSED]
    assert _statuses(results, "analysis.epic-consistency") == [CheckStatus.PASSED]


def test_epic_defined_twice_fails(tmp_path):
    _epic_file(tmp_path, [_ep()], [_us(epic="")], slug="t")
    path = _epic_file(tmp_path, [_ep()], [_us()], slug="s")
    found = _epic_result(_run(path, tmp_path), "analysis.epic-defined")
    assert [s for s, _ in found] == [CheckStatus.FAILED]
    assert "s.md" in found[0][1] and "t.md" in found[0][1] and "EP-001" in found[0][1]


def test_story_with_two_epics_fails(tmp_path):
    path = _epic_file(tmp_path, [_ep(), _ep("EP-002", "Returns")], [_us(epic="EP-001, EP-002")])
    found = _epic_result(_run(path, tmp_path), "analysis.epic-defined")
    assert CheckStatus.FAILED in [s for s, _ in found]
    assert any("one epic per story" in m for _, m in found)


def test_empty_epic_cells_skip(tmp_path):
    path = _epic_file(tmp_path, None, [_us(epic="")])
    results = _run(path, tmp_path)
    for check in EPIC_CHECKS:
        assert _statuses(results, check) == [CheckStatus.SKIPPED], check


def test_placeholder_epic_cell_skips_all_epic_checks(tmp_path):
    path = _epic_file(tmp_path, None, [_us(epic="EP-NNN")])
    results = _run(path, tmp_path)
    for check in EPIC_CHECKS:
        assert _statuses(results, check) == [CheckStatus.SKIPPED], check


def test_epic_without_story_unverified(tmp_path):
    path = _epic_file(tmp_path, [_ep(), _ep("EP-002", "Returns")], [_us()])
    found = _epic_result(_run(path, tmp_path), "analysis.epic-stories")
    assert [s for s, _ in found] == [CheckStatus.UNVERIFIED] and "EP-002" in found[0][1]


def test_epic_goal_missing_fails(tmp_path):
    path = _epic_file(tmp_path, [_ep(goal="GOAL-099")], [_us()])
    found = _epic_result(_run(path, tmp_path), "analysis.epic-goal")
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "GOAL-099" in found[0][1]


def test_epic_goal_empty_unverified(tmp_path):
    path = _epic_file(tmp_path, [_ep(goal="")], [_us(goal="")])
    results = _run(path, tmp_path)
    assert _statuses(results, "analysis.epic-goal") == [CheckStatus.UNVERIFIED]
    assert _statuses(results, "analysis.story-goal") == [CheckStatus.UNVERIFIED]
    assert _statuses(results, "analysis.epic-consistency") == [CheckStatus.PASSED]


def test_story_goal_differs_from_epic_unverified(tmp_path):
    path = _epic_file(tmp_path, [_ep(goal="GOAL-002")], [_us(goal="GOAL-001")])
    product = tmp_path / "knowledge" / "product.md"
    product.write_text(product.read_text(encoding="utf-8").rstrip("\n") + "\n"
                       "| GOAL-002 | fewer returns | 10% | 5% | 2026-12-31 | share | S-001#page-1 |\n",
                       encoding="utf-8")
    found = _epic_result(_run(path, tmp_path), "analysis.epic-consistency")
    assert [s for s, _ in found] == [CheckStatus.UNVERIFIED] and "US-001" in found[0][1]


@pytest.mark.parametrize("epic_prio", ["could", "wont"])
def test_must_story_in_could_epic_unverified(tmp_path, epic_prio):
    path = _epic_file(tmp_path, [_ep(prio=epic_prio)], [_us(prio="must")])
    found = _epic_result(_run(path, tmp_path), "analysis.epic-consistency")
    assert [s for s, _ in found] == [CheckStatus.UNVERIFIED] and "EP-001" in found[0][1]


def test_wont_epic_priority_valid(tmp_path):
    path = _epic_file(tmp_path, [_ep(prio="wont")], [_us(prio="wont")])
    results = _run(path, tmp_path)
    assert _statuses(results, "analysis.priority") == [CheckStatus.PASSED]
    assert _statuses(results, "analysis.epic-consistency") == [CheckStatus.PASSED]


def test_epic_bad_priority_fails_once(tmp_path):
    path = _epic_file(tmp_path, [_ep(prio="urgent")], [_us()])
    found = [r for r in _run(path, tmp_path) if r.check_id == "analysis.priority"]
    assert [r.status for r in found] == [CheckStatus.FAILED]


def test_epic_vague_outcome_fails(tmp_path):
    path = _epic_file(tmp_path, [_ep(outcome="a fast process")], [_us()])
    results = _run(path, tmp_path)
    assert any(r.check_id == "b1.forbidden-term" and r.status is CheckStatus.FAILED for r in results), results


def test_epic_without_source_fails(tmp_path):
    path = _epic_file(tmp_path, [_ep(source="")], [_us()])
    found = [r for r in _run(path, tmp_path) if r.check_id == "analysis.source"]
    assert [r.status for r in found] == [CheckStatus.FAILED]


def test_epic_cell_with_name_fails_and_counts_as_epics(tmp_path):
    path = _epic_file(tmp_path, None, [_us(epic="Returns handling")])
    results = _run(path, tmp_path)
    found = _epic_result(results, "analysis.epic-defined")
    assert [s for s, _ in found] == [CheckStatus.FAILED]
    assert "US-001: Epic must be an EP-NNN id or empty" in found[0][1]
    assert CheckStatus.SKIPPED not in {r.status for r in results if r.check_id in EPIC_CHECKS}


def test_epic_cell_with_lowercase_id_fails(tmp_path):
    path = _epic_file(tmp_path, [_ep()], [_us(epic="ep-001")])
    found = _epic_result(_run(path, tmp_path), "analysis.epic-defined")
    assert CheckStatus.FAILED in [s for s, _ in found]
    assert any("Epic must be an EP-NNN id or empty" in m for _, m in found)


def test_file_citing_epic_defined_twice_elsewhere_fails(tmp_path):
    _epic_file(tmp_path, [_ep()], [_us(epic="", sid="US-010")], slug="a")
    _epic_file(tmp_path, [_ep()], [_us(epic="", sid="US-020")], slug="b")
    path = _epic_file(tmp_path, None, [_us(sid="US-030")], slug="c")
    results = _run(path, tmp_path)
    found = _epic_result(results, "analysis.epic-defined")
    assert [s for s, _ in found] == [CheckStatus.FAILED]
    assert "a.md" in found[0][1] and "b.md" in found[0][1] and "EP-001" in found[0][1]
    # no arbitrary definition is picked for the consistency check
    assert _statuses(results, "analysis.epic-consistency") == [CheckStatus.PASSED]


def test_epic_cited_only_in_other_file_has_a_story(tmp_path):
    a = _epic_file(tmp_path, [_ep()], [_us(epic="", sid="US-010")], slug="a")
    _epic_file(tmp_path, None, [_us(sid="US-020")], slug="b")
    assert _statuses(_run(a, tmp_path), "analysis.epic-stories") == [CheckStatus.PASSED]


def test_file_outside_knowledge_sees_only_itself(tmp_path):
    _epic_file(tmp_path, [_ep()], [_us(epic="", sid="US-010")], slug="a")
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    path = _epic_file(outside, None, [_us(sid="US-020")], slug="x")
    found = _epic_result(_run(path, outside), "analysis.epic-defined")
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "EP-001" in found[0][1]


# --- problem-frame -----------------------------------------------------------------------------------

PROBLEM_CHECKS = ("analysis.problem-evidence", "analysis.problem-cost", "analysis.problem-role",
                  "analysis.proposed-goal-problem")
GOOD_PROBLEM = ('| PROB-001 | Orders are lost between e-mail and the warehouse | ROLE-001 | no data | '
                '"we want a CRM" (INT-001@00:01:00) | S-001#page-1 |')
PROB_QUESTION = "| Q-001 | What do lost orders cost per month (PROB-001)? | TBD | open |"


def _source(root, sid="S-001"):
    folder = root / "sources" / sid
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{sid}.md").write_text("<!-- page: 1 -->\nOrders are lost between e-mail and the warehouse.\n",
                                      encoding="utf-8")


def _problem_frame(root, problem=GOOD_PROBLEM, question=PROB_QUESTION, goal=None, real_role=True, source=True):
    path = _make(root, "problem-frame", slug="crm")
    if real_role:
        _real_role(root)
    if source:
        _source(root)
    _replace_line(path, "| PROB-NNN", [problem])
    _replace_line(path, "| Q-NNN", [question] if question else [])
    if goal:
        _replace_line(path, "| GOAL-NNN", [goal])
    return path


def _prob(**cells):
    row = dict(id="PROB-001", problem="Orders are lost", who="ROLE-001", cost="12 orders a week",
               stated="", evidence="S-001#page-1")
    row.update(cells)
    return (f"| {row['id']} | {row['problem']} | {row['who']} | {row['cost']} | {row['stated']} | "
            f"{row['evidence']} |")


def test_problem_valid_passes(tmp_path):
    results = _run(_problem_frame(tmp_path), tmp_path)
    assert not [r for r in results if r.status is CheckStatus.FAILED], results
    assert _statuses(results, "analysis.problem-evidence") == [CheckStatus.PASSED]
    assert _statuses(results, "analysis.problem-cost") == [CheckStatus.UNVERIFIED]
    assert _statuses(results, "analysis.problem-role") == [CheckStatus.PASSED]


def test_problem_evidence_missing_fails(tmp_path):
    path = _problem_frame(tmp_path, _prob(evidence=""))
    assert _statuses(_run(path, tmp_path), "analysis.problem-evidence") == [CheckStatus.FAILED]


def test_problem_evidence_assumption_only_fails(tmp_path):
    path = _problem_frame(tmp_path, _prob(evidence="ASSUMPTION"))
    assert _statuses(_run(path, tmp_path), "analysis.problem-evidence") == [CheckStatus.FAILED]


def test_problem_cost_empty_fails(tmp_path):
    path = _problem_frame(tmp_path, _prob(cost=""))
    assert _statuses(_run(path, tmp_path), "analysis.problem-cost") == [CheckStatus.FAILED]


def test_problem_cost_no_data_without_question_fails(tmp_path):
    path = _problem_frame(tmp_path, _prob(cost="no data"), question=None)
    assert _statuses(_run(path, tmp_path), "analysis.problem-cost") == [CheckStatus.FAILED]
    asked = _problem_frame(tmp_path / "b", _prob(cost="brak danych"))
    assert _statuses(_run(asked, tmp_path / "b"), "analysis.problem-cost") == [CheckStatus.UNVERIFIED]


def test_problem_role_unknown_fails(tmp_path):
    path = _problem_frame(tmp_path, _prob(who="ROLE-999"))
    assert _statuses(_run(path, tmp_path), "analysis.problem-role") == [CheckStatus.FAILED]
    other = _problem_frame(tmp_path / "b", _prob(who="no data"))
    assert _statuses(_run(other, tmp_path / "b"), "analysis.problem-role") == [CheckStatus.UNVERIFIED]


def test_problem_role_without_domain_is_unverified(tmp_path):
    path = _problem_frame(tmp_path)
    (tmp_path / "knowledge" / "domain.md").unlink()
    assert _statuses(_run(path, tmp_path), "analysis.problem-role") == [CheckStatus.UNVERIFIED]


def test_problem_placeholder_rows_ignored(tmp_path):
    path = _make(tmp_path, "problem-frame", slug="crm")
    results = _run(path, tmp_path)
    for check in PROBLEM_CHECKS:
        found = _statuses(results, check)
        assert found and CheckStatus.FAILED not in found, (check, results)
    assert _statuses(results, "analysis.problem-evidence") == [CheckStatus.SKIPPED]
    assert [r.message for r in results if r.check_id == "analysis.problem-evidence"] == ["no problems yet"]


def test_proposed_goal_cites_missing_problem_fails(tmp_path):
    goal = "| GOAL-001 | PROB-002 | fewer lost orders | 12 | 2 | 2027-06-30 | orders lost per week | S-001#page-1 |"
    path = _problem_frame(tmp_path, goal=goal)
    assert _statuses(_run(path, tmp_path), "analysis.proposed-goal-problem") == [CheckStatus.FAILED]
    ok = _problem_frame(tmp_path / "b", goal=goal.replace("PROB-002", "PROB-001"))
    assert _statuses(_run(ok, tmp_path / "b"), "analysis.proposed-goal-problem") == [CheckStatus.PASSED]
    empty = _problem_frame(tmp_path / "c")
    _replace_line(empty, "| GOAL-NNN", [])
    assert _statuses(_run(empty, tmp_path / "c"), "analysis.proposed-goal-problem") == [CheckStatus.PASSED]


def test_problem_evidence_missing_source_fails(tmp_path):
    path = _problem_frame(tmp_path, _prob(evidence="S-999#page-1"))
    found = [r for r in _run(path, tmp_path) if r.check_id == "analysis.problem-evidence"]
    assert [r.status for r in found] == [CheckStatus.FAILED] and "S-999" in found[0].message
    none = _problem_frame(tmp_path / "b", source=False)
    assert _statuses(_run(none, tmp_path / "b"), "analysis.problem-evidence") == [CheckStatus.FAILED]


def test_problem_evidence_existing_source_passes(tmp_path):
    path = _problem_frame(tmp_path, _prob(evidence="S-001#page-1, S-001"))
    assert _statuses(_run(path, tmp_path), "analysis.problem-evidence") == [CheckStatus.PASSED]


def test_problem_evidence_interview_resolves_to_transcript(tmp_path):
    path = _problem_frame(tmp_path, _prob(evidence="INT-001@00:00:05"), source=False)
    assert _statuses(_run(path, tmp_path), "analysis.problem-evidence") == [CheckStatus.FAILED]
    _transcript(tmp_path, ["[00:00:05] A: orders get lost"], ["| F-001 | observation | lost | 00:00:05 | A |"])
    assert _statuses(_run(path, tmp_path), "analysis.problem-evidence") == [CheckStatus.PASSED]


def test_problem_cost_no_data_citing_question(tmp_path):
    cited = _problem_frame(tmp_path, _prob(cost="no data (Q-001)"),
                           question="| Q-001 | What do lost orders cost per month? | TBD | open |")
    assert _statuses(_run(cited, tmp_path), "analysis.problem-cost") == [CheckStatus.UNVERIFIED]
    dangling = _problem_frame(tmp_path / "b", _prob(cost="no data (Q-007)"), question=None)
    assert _statuses(_run(dangling, tmp_path / "b"), "analysis.problem-cost") == [CheckStatus.FAILED]


def test_problem_role_no_data_with_question_unverified(tmp_path):
    path = _problem_frame(tmp_path, _prob(who="no data (Q-001)"))
    assert _statuses(_run(path, tmp_path), "analysis.problem-role") == [CheckStatus.UNVERIFIED]


def test_problem_role_list_of_roles(tmp_path):
    path = _problem_frame(tmp_path, _prob(who="ROLE-001, ROLE-002"))
    domain = tmp_path / "knowledge" / "domain.md"
    domain.write_text(domain.read_text(encoding="utf-8").replace(
        REAL_ROLE_ROW, f"{REAL_ROLE_ROW}\n| ROLE-002 | warehouse clerk | Packs orders |", 1), encoding="utf-8")
    assert _statuses(_run(path, tmp_path), "analysis.problem-role") == [CheckStatus.PASSED]
    bad = _problem_frame(tmp_path / "b", _prob(who="ROLE-001, ROLE-999"))
    found = [r for r in _run(bad, tmp_path / "b") if r.check_id == "analysis.problem-role"]
    assert [r.status for r in found] == [CheckStatus.FAILED] and "ROLE-999" in found[0].message
    named = _problem_frame(tmp_path / "c", _prob(who="support agent, ROLE-001"))
    assert _statuses(_run(named, tmp_path / "c"), "analysis.problem-role") == [CheckStatus.PASSED]


# --- research-synthesis ------------------------------------------------------------------------------

from zavisha_core.analysis_checks import parse_breadth  # noqa: E402

RESEARCH_CHECKS = ("analysis.source-kind", "analysis.source-duplicate", "analysis.theme-evidence",
                   "analysis.theme-breadth", "analysis.theme-not-conclusion")
GOOD_THEME = ('| THM-001 | Customers leave when no date is shown | 2 of 3: 1 interview, 1 document | '
              'INT-001@00:12:40 "orders ship late"; S-001#page-1 "no delivery date" | |')
SOURCE_ROWS = ["| INT-001 | interview | Interview with support |", "| S-001 | document | Policy |",
               "| S-002 | data | Orders |"]
MANIFEST = [("S-001", "pdf"), ("S-002", "xlsx"), ("S-003", "docx"), ("S-004", "image"), ("S-005", "audio")]


def _manifest(root, entries=MANIFEST):
    folder = root / "sources"
    folder.mkdir(parents=True, exist_ok=True)
    lines = ["sources:"] + [f"  - id: {i}\n    kind: {k}\n    files: [{i}/{i}.md]" for i, k in entries]
    (folder / "manifest.yml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for sid, _ in entries:
        (folder / sid).mkdir(exist_ok=True)
        (folder / sid / f"{sid}.md").write_text("<!-- page: 1 -->\nno delivery date\n", encoding="utf-8")


def _research(root, themes=(GOOD_THEME,), sources=SOURCE_ROWS, int_sources="[]", transcript=True):
    _manifest(root)
    if transcript:
        t = _transcript(root, ["[00:12:40] B: orders ship late"],
                        ["| F-001 | relation | ships late | 00:12:40 | B |"])
        text = t.read_text(encoding="utf-8")
        t.write_text(text.replace("sources: []", f"sources: {int_sources}", 1), encoding="utf-8")
    path = _make(root, "research-synthesis", slug="checkout")
    _replace_line(path, "| <source>", list(sources))
    _replace_line(path, "| THM-NNN", list(themes))
    return path


def _theme(**cells):
    row = dict(id="THM-001", theme="Customers leave", breadth="2 of 3: 1 interview, 1 document",
               evidence='INT-001@00:12:40 "orders ship late"; S-001#page-1 "no delivery date"', against="")
    row.update(cells)
    return f"| {row['id']} | {row['theme']} | {row['breadth']} | {row['evidence']} | {row['against']} |"


def _msgs(results, check_id):
    return [(r.status, r.message) for r in results if r.check_id == check_id]


def test_research_valid_passes(tmp_path):
    results = _run(_research(tmp_path, int_sources="[S-009]"), tmp_path)
    for check in RESEARCH_CHECKS:
        assert _statuses(results, check) == [CheckStatus.PASSED], (check, _msgs(results, check))


def test_source_kind_mismatch_fails(tmp_path):
    rows = ["| INT-001 | interview | x |", "| S-001 | document | x |", "| S-002 | document | x |"]
    found = _msgs(_run(_research(tmp_path, sources=rows, int_sources="[S-009]"), tmp_path), "analysis.source-kind")
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "S-002" in found[0][1] and "data" in found[0][1]


def test_source_kind_without_manifest_entry_unverified(tmp_path):
    rows = SOURCE_ROWS + ["| S-777 | document | x |"]
    results = _run(_research(tmp_path, sources=rows, int_sources="[S-009]"), tmp_path)
    assert _statuses(results, "analysis.source-kind") == [CheckStatus.UNVERIFIED]


def test_source_duplicate_recording_and_transcript(tmp_path):
    rows = ["| S-005 | recording | x |", "| INT-001 | interview | x |"]
    path = _research(tmp_path, themes=(_theme(evidence='INT-001@00:12:40 "orders ship late"',
                                              breadth="1 of 2: 1 interview"),),
                     sources=rows, int_sources="[S-005]")
    found = _msgs(_run(path, tmp_path), "analysis.source-duplicate")
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "S-005" in found[0][1]


def test_source_duplicate_without_sources_frontmatter_unverified(tmp_path):
    path = _research(tmp_path, int_sources="[]")
    assert _statuses(_run(path, tmp_path), "analysis.source-duplicate") == [CheckStatus.UNVERIFIED]


def test_theme_evidence_missing_source_fails(tmp_path):
    ghost = SOURCE_ROWS + ["| S-009 | document | listed but absent |"]
    cases = [("S-009", ghost), ("S-009", SOURCE_ROWS), ("S-003", SOURCE_ROWS), ("", SOURCE_ROWS)]
    for i, (sid, rows) in enumerate(cases):
        root = tmp_path / str(i)
        evidence = f'{sid}#page-1 "x"' if sid else ""
        path = _research(root, themes=(_theme(evidence=evidence, breadth="1 of 3: 1 document"),),
                         sources=rows, int_sources="[S-009]")
        found = _msgs(_run(path, root), "analysis.theme-evidence")
        assert [st for st, _ in found] == [CheckStatus.FAILED], (i, found)
    root = tmp_path / "listed"
    path = _research(root, themes=(_theme(evidence='S-009#page-1 "x"', breadth="1 of 4: 1 document"),),
                     sources=ghost, int_sources="[S-009]")
    assert "does not resolve" in _msgs(_run(path, root), "analysis.theme-evidence")[0][1]


def test_bare_text_reference_fails(tmp_path):
    theme = _theme(evidence="INT-001@09:59:59; S-001#page-99")
    found = _msgs(_run(_research(tmp_path, themes=(theme,), int_sources="[S-009]"), tmp_path),
                  "analysis.theme-evidence")
    assert [s for s, _ in found] == [CheckStatus.FAILED] * 2 and "verbatim quote" in found[0][1]
    against = _theme(against="S-001#page-1")
    assert CheckStatus.FAILED in _statuses(_run(_research(tmp_path / "b", themes=(against,),
                                                          int_sources="[S-009]"), tmp_path / "b"),
                                           "analysis.theme-evidence")


def test_picture_plus_bare_text_ref_not_passed(tmp_path):
    rows = ["| S-004 | picture | x |", "| S-001 | document | x |"]
    theme = _theme(evidence="S-004#page-2 a whiteboard; S-001#page-1", breadth="2 of 2: 1 picture, 1 document")
    path = _research(tmp_path, themes=(theme,), sources=rows, int_sources="[S-009]")
    (tmp_path / "sources" / "S-004" / "S-004-p2.png").write_bytes(b"png")
    assert _statuses(_run(path, tmp_path), "analysis.theme-evidence") == [CheckStatus.FAILED]


def test_source_kind_outside_allowed_values_fails(tmp_path):
    rows = SOURCE_ROWS[:1] + ["| S-001 | pdf | x |", "| S-777 | report | no manifest entry |"]
    found = _msgs(_run(_research(tmp_path, sources=rows, int_sources="[S-009]"), tmp_path), "analysis.source-kind")
    assert [s for s, _ in found] == [CheckStatus.FAILED, CheckStatus.FAILED]


def test_source_listed_twice_fails(tmp_path):
    rows = SOURCE_ROWS + ["| S-001 | document | again |"]
    found = _msgs(_run(_research(tmp_path, sources=rows, int_sources="[S-009]"), tmp_path), "analysis.source-duplicate")
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "S-001" in found[0][1]


def test_theme_of_same_file_is_not_a_cited_theme(tmp_path):
    rows = [_theme(), _theme(id="THM-002", evidence='THM-001; S-001#page-1 "no delivery date"',
                             breadth="1 of 3: 1 document")]
    path = _research(tmp_path, themes=rows, int_sources="[S-009]")
    found = _msgs(_run(path, tmp_path), "analysis.theme-evidence")
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "THM-002" in found[0][1]


def test_two_research_rounds_may_list_the_same_interview(tmp_path):
    from zavisha_core.knowledge_checks import check_dead_refs, check_unique_ids
    first = _research(tmp_path, int_sources="[S-009]")
    second = _make(tmp_path, "research-synthesis", slug="second")
    _replace_line(second, "| <source>", ["| INT-001 | interview | again |"])
    _replace_line(second, "| THM-NNN", [_theme(id="THM-002", evidence='INT-001@00:12:40 "orders ship late"',
                                                breadth="1 of 1: 1 interview")])
    assert first != second
    assert [r.status for r in check_unique_ids(tmp_path / "knowledge")] == [CheckStatus.PASSED]
    assert [r.status for r in check_dead_refs(tmp_path / "knowledge")] == [CheckStatus.PASSED]
    _replace_line(second, "| INT-001 | interview", ["| INT-077 | interview | gone |"])
    assert CheckStatus.FAILED in [r.status for r in check_dead_refs(tmp_path / "knowledge")]


def test_picture_only_theme_unverified(tmp_path):
    rows = ["| S-004 | picture | Whiteboard photo |", "| S-001 | document | x |"]
    theme = _theme(evidence="S-004#page-2 a whiteboard with three columns", breadth="1 of 2: 1 picture")
    path = _research(tmp_path, themes=(theme,), sources=rows, int_sources="[S-009]")
    (tmp_path / "sources" / "S-004" / "S-004-p2.png").write_bytes(b"png")
    found = _msgs(_run(path, tmp_path), "analysis.theme-evidence")
    assert [s for s, _ in found] == [CheckStatus.UNVERIFIED] and "no text evidence" in found[0][1]
    missing = _research(tmp_path / "b", themes=(theme.replace("page-2", "page-9"),), sources=rows,
                        int_sources="[S-009]")
    assert CheckStatus.FAILED in _statuses(_run(missing, tmp_path / "b"), "analysis.theme-evidence")


def test_breadth_mismatch_fails(tmp_path):
    bad = {
        "n": _theme(breadth="3 of 3: 1 interview, 1 document"),
        "N": _theme(breadth="2 of 4: 1 interview, 1 document"),
        "kinds": _theme(breadth="2 of 3: 2 interviews"),
        "unparsable": _theme(breadth="many"),
        "unknown word": _theme(breadth="2 of 3: 1 interview, 1 report"),
    }
    for i, (name, theme) in enumerate(bad.items()):
        root = tmp_path / str(i)
        path = _research(root, themes=(theme,), int_sources="[S-009]")
        assert _statuses(_run(path, root), "analysis.theme-breadth") == [CheckStatus.FAILED], name


def test_breadth_single_source_unverified(tmp_path):
    theme = _theme(evidence='S-001#page-1 "no delivery date"', breadth="1 of 3: 1 document")
    found = _msgs(_run(_research(tmp_path, themes=(theme,), int_sources="[S-009]"), tmp_path),
                  "analysis.theme-breadth")
    assert [s for s, _ in found] == [CheckStatus.UNVERIFIED] and "seen in one source" in found[0][1]


def test_breadth_ignores_theme_refs(tmp_path):
    other = _research(tmp_path / "a", int_sources="[S-009]")
    _replace_line(other, "| THM-001", [_theme(id="THM-002")])
    theme = _theme(id="THM-003", evidence='THM-002; S-001#page-1 "no delivery date"',
                   breadth="1 of 3: 1 document")
    path = _make(tmp_path / "a", "research-synthesis", slug="second")
    _replace_line(path, "| <source>", SOURCE_ROWS)
    _replace_line(path, "| THM-NNN", [theme])
    results = _run(path, tmp_path / "a")
    assert _statuses(results, "analysis.theme-breadth") == [CheckStatus.UNVERIFIED]
    assert _statuses(results, "analysis.theme-evidence") == [CheckStatus.PASSED]


def test_theme_ref_must_exist_and_not_be_self(tmp_path):
    theme = _theme(evidence='THM-001; S-001#page-1 "no delivery date"; THM-050', breadth="1 of 3: 1 document")
    path = _research(tmp_path, themes=(theme,), int_sources="[S-009]")
    found = _msgs(_run(path, tmp_path), "analysis.theme-evidence")
    assert all(s is CheckStatus.FAILED for s, _ in found) and len(found) == 2


def test_breadth_polish(tmp_path):
    assert parse_breadth("2 z 3: 1 wywiad, 1 dokument") == (2, 3, {"interview": 1, "document": 1})
    assert parse_breadth("4 of 9: 2 interviews, 1 document, 1 data") == (
        4, 9, {"interview": 2, "document": 1, "data": 1})
    assert parse_breadth("3 z 5: 2 nagrania, 1 obraz") == (3, 5, {"recording": 2, "picture": 1})
    assert parse_breadth("1 z 2: 1 dane") == (1, 2, {"data": 1})
    assert parse_breadth("3 z 6: 1 danymi, 2 wywiadach") == (3, 6, {"data": 1, "interview": 2})
    assert parse_breadth("4 z 9: 1 danych, 1 dokumentach, 1 nagraniami, 1 obrazami") == (
        4, 9, {"data": 1, "document": 1, "recording": 1, "picture": 1})
    assert parse_breadth("1 of 2: 1 report") is None
    path = _research(tmp_path, themes=(_theme(breadth="2 z 3: 1 wywiad, 1 dokument"),), int_sources="[S-009]")
    assert _statuses(_run(path, tmp_path), "analysis.theme-breadth") == [CheckStatus.PASSED]


def test_research_placeholder_rows_ignored(tmp_path):
    path = _make(tmp_path, "research-synthesis", slug="empty")
    results = _run(path, tmp_path)
    for check in RESEARCH_CHECKS:
        assert _statuses(results, check) == [CheckStatus.SKIPPED], check


def test_against_rules(tmp_path):
    bad = _research(tmp_path / "a", themes=(_theme(against='S-003#page-1 "x"'),), int_sources="[S-009]")
    assert CheckStatus.FAILED in _statuses(_run(bad, tmp_path / "a"), "analysis.theme-evidence")
    ok = _research(tmp_path / "b", themes=(_theme(against="DISC-001"),), int_sources="[S-009]")
    assert _statuses(_run(ok, tmp_path / "b"), "analysis.theme-evidence") == [CheckStatus.PASSED]


# --- analysis.theme-not-conclusion --------------------------------------------------------------------

def _not_conclusion(root, findings, themes=(GOOD_THEME,)):
    path = _research(root, themes=themes, int_sources="[S-009]", transcript=False)
    _transcript(root, ["[00:12:40] B: orders ship late"], findings)
    return _run(path, root)


def test_not_conclusion_relation_passes(tmp_path):
    results = _not_conclusion(tmp_path, ["| F-001 | relation | x | 00:12:42 | ROLE-002 |"])
    assert _statuses(results, "analysis.theme-not-conclusion") == [CheckStatus.PASSED]


def test_not_conclusion_only_conclusion_fails(tmp_path):
    results = _not_conclusion(tmp_path, ["| F-001 | conclusion | x | 00:12:40 | Analyst |"])
    assert _statuses(results, "analysis.theme-not-conclusion") == [CheckStatus.FAILED]


def test_not_conclusion_mixed_passes(tmp_path):
    results = _not_conclusion(tmp_path, ["| F-001 | relation | x | 00:12:40 | ROLE-002 |",
                                         "| F-002 | conclusion | y | 00:12:40 | Analyst |"])
    assert _statuses(results, "analysis.theme-not-conclusion") == [CheckStatus.PASSED]


def test_not_conclusion_interviewer_fails(tmp_path):
    results = _not_conclusion(tmp_path, ["| F-001 | relation | x | 00:12:40 | **interviewer** |"])
    assert _statuses(results, "analysis.theme-not-conclusion") == [CheckStatus.FAILED]


def test_not_conclusion_no_finding_unverified(tmp_path):
    results = _not_conclusion(tmp_path, ["| F-001 | relation | x | 00:20:00 | ROLE-002 |"])
    assert _statuses(results, "analysis.theme-not-conclusion") == [CheckStatus.UNVERIFIED]


def test_not_conclusion_in_against(tmp_path):
    results = _not_conclusion(tmp_path, ["| F-001 | relation | x | 00:12:40 | ROLE-002 |"],
                              themes=(_theme(evidence='S-001#page-1 "no delivery date"',
                                             breadth="1 of 3: 1 document", against='INT-001@00:12:40 "fine"'),))
    assert _statuses(results, "analysis.theme-not-conclusion") == [CheckStatus.PASSED]
    results = _not_conclusion(tmp_path / "b", ["| F-001 | conclusion | x | 00:12:40 | Analyst |"],
                              themes=(_theme(evidence='S-001#page-1 "no delivery date"',
                                             breadth="1 of 3: 1 document", against='INT-001@00:12:40 "fine"'),))
    assert _statuses(results, "analysis.theme-not-conclusion") == [CheckStatus.FAILED]


def test_not_conclusion_reference_without_time_unverified(tmp_path):
    theme = _theme(evidence='INT-001 "so the courier is the cause"; S-001#page-1 "no delivery date"')
    results = _not_conclusion(tmp_path, ["| F-001 | conclusion | x | 00:12:40 | Analyst |"], themes=(theme,))
    assert _statuses(results, "analysis.theme-not-conclusion") == [CheckStatus.UNVERIFIED]
    msg = next(r.message for r in results if r.check_id == "analysis.theme-not-conclusion")
    assert "INT-001: cite the time of the interviewee's finding" in msg


def test_not_conclusion_no_interview_reference_skipped(tmp_path):
    theme = _theme(evidence='S-001#page-1 "no delivery date"', breadth="1 of 3: 1 document")
    results = _not_conclusion(tmp_path, ["| F-001 | conclusion | x | 00:12:40 | Analyst |"], themes=(theme,))
    assert _statuses(results, "analysis.theme-not-conclusion") == [CheckStatus.SKIPPED]


def test_not_conclusion_missing_transcript_unverified(tmp_path):
    path = _research(tmp_path, int_sources="[S-009]", transcript=False)
    assert _statuses(_run(path, tmp_path), "analysis.theme-not-conclusion") == [CheckStatus.UNVERIFIED]


def test_not_conclusion_template_row_is_not_a_finding(tmp_path):
    results = _not_conclusion(tmp_path, ["| F-NNN | observation | <finding> | 00:00:00 | <speaker> |"],
                              themes=(_theme(evidence='INT-001@00:00:00 "x"', breadth="1 of 3: 1 interview"),))
    assert _statuses(results, "analysis.theme-not-conclusion") == [CheckStatus.UNVERIFIED]


def _theme_round(root):
    folder = root / "knowledge" / "analysis" / "research"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "round.md").write_text(
        "<!-- section: themes -->\n## Themes\n\n| ID | Theme |\n|----|----|\n| THM-001 | late shipping |\n",
        encoding="utf-8")


def test_problem_evidence_theme_passes(tmp_path):
    _theme_round(tmp_path)
    path = _problem_frame(tmp_path, _prob(evidence="THM-001"), source=False)
    assert _statuses(_run(path, tmp_path), "analysis.problem-evidence") == [CheckStatus.PASSED]


def test_problem_evidence_missing_theme_fails(tmp_path):
    _theme_round(tmp_path)
    path = _problem_frame(tmp_path, _prob(evidence="THM-009"), source=False)
    found = [r for r in _run(path, tmp_path) if r.check_id == "analysis.problem-evidence"]
    assert [r.status for r in found] == [CheckStatus.FAILED] and "THM-009" in found[0].message


# --- gaps --------------------------------------------------------------------------------------------

from zavisha_core.gaps import gap_passes  # noqa: E402

GAP_CHECKS = ("analysis.gap-from", "analysis.gap-owner", "analysis.gap-closed")
_REGISTER_HEAD = """---
layer: product
version: "0.1"
date: 2026-12-01
owner: TBD
review_by: 2027-06-01
status: draft
ai_generated: true
sources: []
artifact: assumptions
---

<!-- section: questions -->
## Questions

| ID | Question | Default | Asked in | Chain | Status |
|----|----------|---------|----------|-------|--------|
| Q-001 | q | d | gaps | CH-001 | open |

<!-- section: assumptions -->
## Assumptions

| ID | Assumption | Origin | Impact | Chain | Status |
|----|------------|--------|--------|-------|--------|
| A-001 | x | default (question_mode: defaults; Q-001) | i | CH-001 | unverified |
| A-002 | y | user (Q-002) | i | CH-001 | unverified |
| A-003 | z | default (question_mode: defaults; Q-003) | i | CH-001 | unverified |
"""
STK_ROW = "| STK-001 | support lead | manager | orders | high | ASSUMPTION |"


def _gap_row(gid="GAP-001", kind="belief", from_="GOAL-001", affects="GOAL-001", who="ROLE-001",
             how="interview: ask"):
    return f"| {gid} | a gap | {kind} | {from_} | {affects} | {who} | {how} |"


def _gap_root(root):
    """Sources, a goal, a role, a stakeholder, the A- register and one transcript."""
    _manifest(root)
    t = _make(root, "interview-transcript", int_id="INT-001")
    _goal(root)
    _replace_line(t, "[00:00:00]", ["[00:04:10] B: zamówienia przychodzą głównie przez telefon"])
    _replace_line(t, "| F-NNN", ["| F-001 | relation | phone orders | 00:04:10 | B |"])
    _add_role(root)
    _real_role(root)
    st = _make(root, "stakeholders")
    _replace_line(st, "| STK-NNN", [STK_ROW])
    (root / "knowledge" / "analysis" / "assumptions.md").write_text(_REGISTER_HEAD, encoding="utf-8")


def _gap_pass(root, slug, date_, gaps=(), closed=()):
    path = _make(root, "gaps", slug=slug)
    text = path.read_text(encoding="utf-8")
    path.write_text(re.sub(r"(?m)^date: .*$", f"date: {date_}", text, count=1), encoding="utf-8")
    if gaps:
        _replace_line(path, "| GAP-NNN", list(gaps))
    if closed:
        _replace_line(path, "| <GAP-NNN>", list(closed))
    return path


def _gap_msgs(path, root, check):
    return _msgs(_run(path, root), check)


def _from_status(tmp_path, kind, from_, gid="GAP-001"):
    _gap_root(tmp_path)
    path = _gap_pass(tmp_path, "pass-1", "2026-12-01", [_gap_row(gid, kind, from_)])
    return _statuses(_run(path, tmp_path), "analysis.gap-from")


@pytest.mark.parametrize("kind,from_,expected", [
    ("belief", "GOAL-001", CheckStatus.PASSED),
    ("belief", "A-001", CheckStatus.FAILED),
    ("belief", "GOAL-099", CheckStatus.FAILED),
    ("default", "A-001", CheckStatus.PASSED),
    ("default", "A-002", CheckStatus.FAILED),
    ("vague", "A-002", CheckStatus.PASSED),
    ("vague", "A-001", CheckStatus.FAILED),
    ("vague", 'INT-001@00:04:10 "zamówienia przychodzą głównie przez telefon"', CheckStatus.PASSED),
    ("vague", "INT-001@00:04:10", CheckStatus.FAILED),
    ("question", "Q-001", CheckStatus.PASSED),
    ("question", "Q-099", CheckStatus.FAILED),
    ("risk", "GOAL-001", CheckStatus.FAILED),
])
def test_gap_from_kinds(tmp_path, kind, from_, expected):
    assert _from_status(tmp_path, kind, from_) == [expected]


def test_gap_from_thin(tmp_path):
    _gap_root(tmp_path)
    _research(tmp_path, themes=(_theme(id="THM-001", breadth="1 of 1: 1 document",
                                       evidence='S-001#page-1 "no delivery date"'),),
              sources=["| S-001 | document | Policy |"], transcript=False)
    path = _gap_pass(tmp_path, "pass-1", "2026-12-01",
                     [_gap_row("GAP-001", "thin", "THM-001"), _gap_row("GAP-002", "thin", "THM-009")])
    found = _gap_msgs(path, tmp_path, "analysis.gap-from")
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "THM-009" in found[0][1]


def test_affects_none_yet_unverified(tmp_path):
    _gap_root(tmp_path)
    path = _gap_pass(tmp_path, "pass-1", "2026-12-01", [_gap_row(affects="none yet")])
    assert _statuses(_run(path, tmp_path), "analysis.gap-from") == [CheckStatus.UNVERIFIED]
    path = _gap_pass(tmp_path, "pass-2", "2026-12-02", [_gap_row(affects="")])
    assert _statuses(_run(path, tmp_path), "analysis.gap-from") == [CheckStatus.FAILED]


def test_carried_gap_keeps_origin(tmp_path):
    _gap_root(tmp_path)
    _gap_pass(tmp_path, "pass-1", "2026-12-01", [_gap_row("GAP-001", "default", "A-001")])
    second = _gap_pass(tmp_path, "pass-2", "2026-12-05", [_gap_row("GAP-001", "question", "Q-001")])
    found = _gap_msgs(second, tmp_path, "analysis.gap-from")
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "GAP-001" in found[0][1]
    same = _gap_pass(tmp_path, "pass-3", "2026-12-09", [_gap_row("GAP-001", "question", "Q-001")])
    assert _statuses(_run(same, tmp_path), "analysis.gap-from") == [CheckStatus.PASSED]


def test_belief_from_proposed_goal(tmp_path):
    """A GOAL- that lives only in a problem file's proposed-goals resolves for a belief gap."""
    _gap_root(tmp_path)
    goal = "| GOAL-007 | PROB-001 | fewer lost orders | 12 | 2 | 2027-06-30 | orders lost per week | S-001#page-1 |"
    _problem_frame(tmp_path, goal=goal)
    path = _gap_pass(tmp_path, "pass-1", "2026-12-01", [_gap_row("GAP-001", "belief", "GOAL-007")])
    assert _statuses(_run(path, tmp_path), "analysis.gap-from") == [CheckStatus.PASSED]


def test_carried_belief_with_removed_goal_unverified(tmp_path):
    """A carried belief whose GOAL- was removed is UNVERIFIED (a human decides); a new one stays FAILED."""
    _gap_root(tmp_path)
    _gap_pass(tmp_path, "pass-1", "2026-12-01", [_gap_row("GAP-001", "belief", "GOAL-002")])
    second = _gap_pass(tmp_path, "pass-2", "2026-12-05",
                       [_gap_row("GAP-001", "belief", "GOAL-002"), _gap_row("GAP-002", "belief", "GOAL-003")])
    found = sorted(_gap_msgs(second, tmp_path, "analysis.gap-from"), key=lambda f: f[1])
    assert [s for s, _ in found] == [CheckStatus.UNVERIFIED, CheckStatus.FAILED]
    assert "GAP-001" in found[0][1] and "GOAL-002 no longer exists" in found[0][1]
    assert "GAP-002" in found[1][1] and "GOAL-003 is not a goal" in found[1][1]


def test_carried_thin_with_removed_theme_unverified(tmp_path):
    _gap_root(tmp_path)
    _gap_pass(tmp_path, "pass-1", "2026-12-01", [_gap_row("GAP-001", "thin", "THM-004")])
    second = _gap_pass(tmp_path, "pass-2", "2026-12-05", [_gap_row("GAP-001", "thin", "THM-004")])
    found = _gap_msgs(second, tmp_path, "analysis.gap-from")
    assert [s for s, _ in found] == [CheckStatus.UNVERIFIED] and "THM-004 no longer exists" in found[0][1]
    new = _gap_pass(tmp_path, "pass-3", "2026-12-09", [_gap_row("GAP-001", "thin", "THM-004"),
                                                       _gap_row("GAP-002", "thin", "THM-005")])
    statuses = {m.split(":")[0]: s for s, m in _gap_msgs(new, tmp_path, "analysis.gap-from")}
    assert statuses == {"GAP-001": CheckStatus.UNVERIFIED, "GAP-002": CheckStatus.FAILED}


def test_gap_owner(tmp_path):
    _gap_root(tmp_path)
    rows = [_gap_row("GAP-001", who="STK-001"), _gap_row("GAP-002", who="ROLE-002"),
            _gap_row("GAP-003", who="STK-001, ROLE-001")]
    path = _gap_pass(tmp_path, "pass-1", "2026-12-01", rows)
    assert _statuses(_run(path, tmp_path), "analysis.gap-owner") == [CheckStatus.PASSED]
    bad = _gap_pass(tmp_path, "pass-2", "2026-12-02", [_gap_row(who="ROLE-099")])
    found = _gap_msgs(bad, tmp_path, "analysis.gap-owner")
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "ROLE-099" in found[0][1]
    unknown = _gap_pass(tmp_path, "pass-3", "2026-12-03", [_gap_row(who="unknown")])
    assert _statuses(_run(unknown, tmp_path), "analysis.gap-owner") == [CheckStatus.UNVERIFIED]
    stk = _gap_pass(tmp_path, "pass-4", "2026-12-04", [_gap_row(who="STK-077")])
    assert _statuses(_run(stk, tmp_path), "analysis.gap-owner") == [CheckStatus.FAILED]


def _closing(tmp_path, evidence, gid="GAP-001", opened=("GAP-001",)):
    _gap_root(tmp_path)
    _research(tmp_path, themes=(
        GOOD_THEME,
        _theme(id="THM-002", breadth="1 of 3: 1 document", evidence='S-001#page-1 "no delivery date"')),
        transcript=False)
    _gap_pass(tmp_path, "pass-1", "2026-12-01", [_gap_row(g) for g in opened])
    return _gap_pass(tmp_path, "pass-2", "2026-12-05", closed=[f"| {gid} | now known | {evidence} |"])


@pytest.mark.parametrize("evidence,gid,expected", [
    ('S-001#page-1 "no delivery date"', "GAP-001", CheckStatus.PASSED),
    ("THM-001", "GAP-001", CheckStatus.PASSED),
    ("THM-002", "GAP-001", CheckStatus.FAILED),
    ("A-003", "GAP-001", CheckStatus.FAILED),
    ("Q-001", "GAP-001", CheckStatus.FAILED),
    ("S-001#page-1", "GAP-001", CheckStatus.FAILED),
    ("", "GAP-001", CheckStatus.FAILED),
    ('S-001#page-1 "no delivery date"', "GAP-077", CheckStatus.FAILED),
])
def test_gap_closed_evidence(tmp_path, evidence, gid, expected):
    path = _closing(tmp_path, evidence, gid)
    assert _statuses(_run(path, tmp_path), "analysis.gap-closed") == [expected]


def test_gap_closed_already_closed_is_not_open(tmp_path):
    _closing(tmp_path, 'S-001#page-1 "no delivery date"')
    third = _gap_pass(tmp_path, "pass-3", "2026-12-09",
                      closed=['| GAP-001 | again | S-001#page-1 "no delivery date" |'])
    assert _statuses(_run(third, tmp_path), "analysis.gap-closed") == [CheckStatus.FAILED]


def test_gaps_placeholder_rows_ignored(tmp_path):
    _gap_root(tmp_path)
    path = _make(tmp_path, "gaps", slug="empty")
    results = _run(path, tmp_path)
    for check in GAP_CHECKS:
        assert _statuses(results, check) == [CheckStatus.SKIPPED], check


def test_gap_passes_survives_unreadable_pass(tmp_path, monkeypatch):
    import zavisha_core.gaps as gaps_mod
    folder = tmp_path / "analysis" / "gaps"
    folder.mkdir(parents=True)
    (folder / "b.md").write_text("x", encoding="utf-8")
    (folder / "a.md").write_text("y", encoding="utf-8")

    def boom(path):
        raise OSError("unreadable")

    monkeypatch.setattr(gaps_mod, "parse_artifact", boom)
    assert [p.name for p in gap_passes(tmp_path)] == ["a.md", "b.md"]


# --- gap coverage ------------------------------------------------------------------------------------

def _cov_root(tmp_path, register=None, themes=None):
    """Gap root with a controlled register: default A-001, user A-002, open Q-003 (unless `register` given)."""
    _gap_root(tmp_path)
    reg = tmp_path / "knowledge" / "analysis" / "assumptions.md"
    text = _REGISTER_HEAD.replace("| Q-001 | q | d | gaps | CH-001 | open |", "| Q-003 | q | d | gaps | CH-001 | open |")
    reg.write_text(register if register is not None else text, encoding="utf-8")
    if themes:
        _research(tmp_path, themes=themes, sources=["| S-001 | document | Policy |"], transcript=False)


_ONE_SOURCE = _theme(id="THM-001", breadth="1 of 1: 1 document", evidence='S-001#page-1 "no delivery date"')
_FULL_GAPS = [_gap_row("GAP-001", "default", "A-001"), _gap_row("GAP-002", "default", "A-003"),
              _gap_row("GAP-003", "question", "Q-003"), _gap_row("GAP-004", "thin", "THM-001")]


def _coverage(path, root):
    return _gap_msgs(path, root, "analysis.gap-coverage")


def test_coverage_all_present_passes(tmp_path):
    _cov_root(tmp_path, themes=(_ONE_SOURCE,))
    path = _gap_pass(tmp_path, "pass-1", "2026-12-01", _FULL_GAPS)
    assert [s for s, _ in _coverage(path, tmp_path)] == [CheckStatus.PASSED]


@pytest.mark.parametrize("missing", ["A-001", "Q-003", "THM-001"])
def test_coverage_missing_fails(tmp_path, missing):
    _cov_root(tmp_path, themes=(_ONE_SOURCE,))
    rows = [r for r in _FULL_GAPS if f"| {missing} |" not in r]
    path = _gap_pass(tmp_path, "pass-1", "2026-12-01", rows)
    found = _coverage(path, tmp_path)
    assert [s for s, _ in found] == [CheckStatus.FAILED] and missing in found[0][1]


def test_coverage_ignores_user_answers(tmp_path):
    reg = _REGISTER_HEAD.replace("| A-001 | x | default", "| A-001 | x | user").replace(
        "| A-003 | z | default", "| A-003 | z | user").replace("| Q-001 | q | d | gaps | CH-001 | open |", "")
    _cov_root(tmp_path, register=reg)
    path = _gap_pass(tmp_path, "pass-1", "2026-12-01")
    assert [s for s, _ in _coverage(path, tmp_path)] == [CheckStatus.SKIPPED]
    with_gap = _gap_pass(tmp_path, "pass-2", "2026-12-02", [_gap_row("GAP-001", "belief", "GOAL-001")])
    assert [s for s, _ in _coverage(with_gap, tmp_path)] == [CheckStatus.PASSED]


def test_coverage_respects_earlier_closure(tmp_path):
    reg = _REGISTER_HEAD.replace("| A-003 | z | default", "| A-003 | z | user").replace(
        "| Q-001 | q | d | gaps | CH-001 | open |", "")
    _cov_root(tmp_path, register=reg)
    _research(tmp_path, themes=(GOOD_THEME,), sources=SOURCE_ROWS, transcript=False)
    _gap_pass(tmp_path, "pass-1", "2026-12-01", [_gap_row("GAP-001", "default", "A-001")])
    _gap_pass(tmp_path, "pass-2", "2026-12-05",
              closed=['| GAP-001 | known | S-001#page-1 "no delivery date" |'])
    third = _gap_pass(tmp_path, "pass-3", "2026-12-09", [_gap_row("GAP-005", "belief", "GOAL-001")])
    assert [s for s, _ in _coverage(third, tmp_path)] == [CheckStatus.PASSED]
    assert [s for s, _ in _coverage(tmp_path / "knowledge" / "analysis" / "gaps" / "pass-2.md", tmp_path)] \
        == [CheckStatus.PASSED]


def test_coverage_carried_open_gap_required(tmp_path):
    reg = _REGISTER_HEAD.replace("| Q-001 | q | d | gaps | CH-001 | open |", "")
    reg = reg.replace("| A-001 | x | default", "| A-001 | x | user").replace("| A-003 | z | default", "| A-003 | z | user")
    _cov_root(tmp_path, register=reg)
    _gap_pass(tmp_path, "pass-1", "2026-12-01", [_gap_row("GAP-002", "belief", "GOAL-001")])
    second = _gap_pass(tmp_path, "pass-2", "2026-12-05", [_gap_row("GAP-003", "belief", "GOAL-001")])
    found = _coverage(second, tmp_path)
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "GAP-002" in found[0][1]
    carried = _gap_pass(tmp_path, "pass-3", "2026-12-09",
                        [_gap_row("GAP-002", "belief", "GOAL-001"), _gap_row("GAP-003", "belief", "GOAL-001")])
    assert [s for s, _ in _coverage(carried, tmp_path)] == [CheckStatus.PASSED]


def test_coverage_skips_gap_files_questions(tmp_path):
    reg = _REGISTER_HEAD.replace("| Q-001 | q | d | gaps | CH-001 | open |", "")
    reg = reg.replace("| A-001 | x | default", "| A-001 | x | user").replace("| A-003 | z | default", "| A-003 | z | user")
    _cov_root(tmp_path, register=reg)
    path = _gap_pass(tmp_path, "pass-1", "2026-12-01", [_gap_row("GAP-001", "belief", "GOAL-001")])
    text = path.read_text(encoding="utf-8")
    text += "\n<!-- section: open-questions -->\n## Open questions\n\n| ID | Question | Default | Asked in | Chain | Status |\n" \
            "|----|----------|---------|----------|-------|--------|\n| Q-006 | q | d | gaps | CH-001 | open |\n"
    path.write_text(text, encoding="utf-8")
    assert [s for s, _ in _coverage(path, tmp_path)] == [CheckStatus.PASSED]


# --- sessions ----------------------------------------------------------------------------------------

def _ses(sid="SES-001", fmt="interview", who="ROLE-002", gaps="GAP-001"):
    return f"| {sid} | first, because it unblocks | {fmt} | {who} | {gaps} |"


def _sessions_pass(root, sessions, gaps=None, slug="pass-1"):
    _gap_root(root)
    gaps = gaps if gaps is not None else [_gap_row("GAP-001"), _gap_row("GAP-002"), _gap_row("GAP-003")]
    path = _gap_pass(root, slug, "2026-12-01", gaps)
    _replace_line(path, "| SES-NNN", list(sessions))
    return path


def _ses_status(path, root):
    return _statuses(_run(path, root), "analysis.session-gaps")


def test_sessions_valid(tmp_path):
    path = _sessions_pass(tmp_path, [_ses(), _ses("SES-002", "group-interview", "ROLE-002, STK-001",
                                                   "GAP-002, GAP-003")])
    assert _ses_status(path, tmp_path) == [CheckStatus.PASSED]


@pytest.mark.parametrize("fmt,who", [("interview", "ROLE-002, STK-001"), ("group-interview", "STK-001"),
                                     ("workshop", "STK-001"), ("meeting", "ROLE-002, STK-001")])
def test_sessions_format_and_size(tmp_path, fmt, who):
    path = _sessions_pass(tmp_path, [_ses(fmt=fmt, who=who, gaps="GAP-001, GAP-002, GAP-003")])
    assert _ses_status(path, tmp_path) == [CheckStatus.FAILED]


def test_sessions_unknown_or_closed_gap(tmp_path):
    path = _sessions_pass(tmp_path, [_ses(gaps="GAP-001, GAP-009")])
    assert CheckStatus.FAILED in _ses_status(path, tmp_path)


def test_sessions_gap_left_out(tmp_path):
    rows = [_gap_row("GAP-001"), _gap_row("GAP-004", who="ROLE-002", how="interview: ask")]
    path = _sessions_pass(tmp_path, [_ses()], gaps=rows)
    found = _msgs(_run(path, tmp_path), "analysis.session-gaps")
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "GAP-004" in found[0][1]


@pytest.mark.parametrize("who,how", [("unknown", "interview: ask"), ("ROLE-002", "source: read")])
def test_sessions_gap_not_demanded(tmp_path, who, how):
    rows = [_gap_row("GAP-001"), _gap_row("GAP-004", who=who, how=how)]
    path = _sessions_pass(tmp_path, [_ses()], gaps=rows)
    assert _ses_status(path, tmp_path) == [CheckStatus.PASSED]


def _session_plan(tmp_path, goals, participants, fmt="interview", who="ROLE-002", gaps="GAP-001"):
    _sessions_pass(tmp_path, [_ses(fmt=fmt, who=who, gaps=gaps)])
    path = _plan(tmp_path, ["| 1 | q? | G1 | |"], goals=goals)
    _replace_line(path, "- <STK-NNN>: <role>", participants)
    return path


def test_plan_session(tmp_path):
    ok = _session_plan(tmp_path, ["- SES-001: close GAP-001"], ["- ROLE-002: shift lead"])
    assert _statuses(_run(ok, tmp_path), "analysis.plan-session") == [CheckStatus.PASSED]


def test_plan_session_gap_missing(tmp_path):
    path = _session_plan(tmp_path, ["- SES-001: close the gap"], ["- ROLE-002: shift lead"], gaps="GAP-001, GAP-002")
    assert _statuses(_run(path, tmp_path), "analysis.plan-session") == [CheckStatus.FAILED]


def test_plan_session_participant_missing(tmp_path):
    path = _session_plan(tmp_path, ["- SES-001: GAP-001"], ["- STK-001: support lead"])
    found = _msgs(_run(path, tmp_path), "analysis.plan-session")
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "ROLE-002" in found[0][1]


def test_plan_session_workshop(tmp_path):
    path = _session_plan(tmp_path, ["- SES-001: GAP-001"], ["- ROLE-002: x", "- STK-001: y"],
                         fmt="workshop", who="ROLE-002, STK-001")
    found = _msgs(_run(path, tmp_path), "analysis.plan-session")
    assert [s for s, _ in found] == [CheckStatus.FAILED] and "workshop" in found[0][1]


def test_plan_session_unknown(tmp_path):
    _sessions_pass(tmp_path, [_ses()])
    path = _plan(tmp_path, ["| 1 | q? | G1 | |"], goals=["- SES-099: GAP-001"])
    assert _statuses(_run(path, tmp_path), "analysis.plan-session") == [CheckStatus.FAILED]


def test_plan_without_session_skipped(tmp_path):
    path = _plan(tmp_path, ["| 1 | How? | G1 | why |"])
    assert _statuses(_run(path, tmp_path), "analysis.plan-session") == [CheckStatus.SKIPPED]
    assert _statuses(_run(path, tmp_path), "analysis.question-goal") == [CheckStatus.PASSED]
