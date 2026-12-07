"""Publish units: only approved artifacts, self-contained canonical Markdown, stable content hash."""
import re
import shutil
from pathlib import Path

import pytest

from zavisha_core import publish_units as pu
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
I18N = REPO / "core" / "zavisha_core" / "i18n"
FIXTURE = REPO / "tests" / "fixtures" / "publish" / "project"


@pytest.fixture()
def project(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    return root


def by_id(units):
    return {u.id: u for u in units}


def test_only_approved_units_loaded(project):
    units, results = pu.load_units(project, "en", I18N)
    ids = {u.id for u in units}
    assert ids == {"US-001", "US-002", "REQ-001", "NFR-001"}
    drafts = [r for r in results if r.check_id == "publish.unit.draft"]
    assert [r.status for r in drafts] == [CheckStatus.SKIPPED]
    assert "returns.md" in (drafts[0].location or "")
    # everything draft: zero units, one skipped row per draft file
    for p in project.rglob("*.md"):
        text = p.read_text(encoding="utf-8")
        p.write_text(text.replace("status: approved", "status: draft"), encoding="utf-8", newline="\n")
    units, results = pu.load_units(project, "en", I18N)
    drafts = [r for r in results if r.check_id == "publish.unit.draft"]
    assert units == []
    assert len(drafts) == 3 and all(r.status == CheckStatus.SKIPPED for r in drafts)


def test_story_body_is_self_contained(project):
    units, _ = pu.load_units(project, "en", I18N)
    story = by_id(units)["US-001"]
    assert story.kind == "story"
    assert story.source == "knowledge/analysis/user-stories/orders.md"
    assert story.body == (
        "**As a** shift manager, **I want** to see open orders on one screen, "
        "**so that** I can assign them before the shift starts.\n\n"
        "**Priority:** must\n\n"
        "## Acceptance criteria\n\n"
        "- **AC-001** **Given** three orders are open **When** the manager opens the board "
        "**Then** all three orders are listed\n"
        "- **AC-002** **Given** no order is open **When** the manager opens the board "
        "**Then** an empty-board message is shown\n\n"
        "**Source:** orders.md (US-001, S-001#page-2)\n")
    assert "AC-003" not in story.body
    assert not re.search(r"\]\([^)]*knowledge/", story.body)
    assert "knowledge/" not in story.body and "C:" not in story.body
    # a story without a source id gets only the file name and its id
    assert by_id(units)["US-002"].body.rstrip().endswith("**Source:** orders.md (US-002)")


def test_identity_never_in_title(project):
    units, _ = pu.load_units(project, "en", I18N)
    for u in units:
        assert u.id not in u.title
        assert not re.search(r"\b(US|REQ|NFR|AC)-\d+", u.title)
    assert by_id(units)["US-001"].title == "to see open orders on one screen"


def test_title_is_cut_at_a_word_boundary():
    title = pu.short_title("word " * 60)
    assert len(title) <= 120 and title == title.strip() and not title.endswith("wor")
    assert pu.short_title("x" * 300) == "x" * 120


def test_canonical_sha_ignores_line_endings():
    a = pu.Unit("US-1", "story", "Title", "line one  \nline two\t\n", "x.md")
    b = pu.Unit("US-1", "story", "Title", "line one\r\nline two\r\n", "x.md")
    c = pu.Unit("US-1", "story", "Title", "line one\nline TWO\n", "x.md")
    assert pu.canonical_sha(a) == pu.canonical_sha(b) != pu.canonical_sha(c)
    assert re.fullmatch(r"[0-9a-f]{64}", pu.canonical_sha(a))


def test_requirement_units(project):
    units, _ = pu.load_units(project, "en", I18N)
    req, nfr = by_id(units)["REQ-001"], by_id(units)["NFR-001"]
    assert req.kind == nfr.kind == "requirement"
    assert req.title == "The system lists every open order on one board"
    assert req.source == "knowledge/analysis/requirements.md"
    assert "**Priority:** must" in req.body
    assert "**Linked stories:** US-001" in req.body
    assert "**Verification:** test" in req.body
    assert req.body.rstrip().endswith("**Source:** requirements.md (REQ-001, S-001#page-2)")
    assert nfr.title == "The board loads quickly"
    assert "**Category:** performance" in nfr.body and "**Measure:** no data" in nfr.body
    assert "**Applies to:** REQ-001" in nfr.body
    assert "knowledge/" not in req.body + nfr.body


def test_publish_language_labels(project):
    units, results = pu.load_units(project, "en", I18N, content_lang="pl")
    assert units[0].body.startswith("**As a**")
    lang_rows = [r for r in results if r.check_id == "publish.language"]
    assert len(lang_rows) == 1 and lang_rows[0].status == CheckStatus.UNVERIFIED
    # same language: no row; labels follow the publish language
    units, results = pu.load_units(project, "pl", I18N, content_lang="pl")
    assert not [r for r in results if r.check_id == "publish.language"]
    assert units[0].body.startswith("**Jako** shift manager, **chcę**")
    assert "**Źródło:** orders.md" in units[0].body
    story = by_id(units)["US-001"]
    assert "**Priorytet:** must" in story.body and "## Kryteria akceptacji" in story.body
    assert "**Zakładając, że**" in story.body
    _, results = pu.load_units(project, "en", I18N)
    assert not [r for r in results if r.check_id == "publish.language"]


def test_unreadable_artifact_is_an_error(project):
    (project / "knowledge/analysis/user-stories/bad.md").write_text("no frontmatter\n", encoding="utf-8")
    units, results = pu.load_units(project, "en", I18N)
    assert any(r.status == CheckStatus.ERROR for r in results)
    assert "US-001" in {u.id for u in units}


def test_requirement_body_has_blank_lines_between_fields(project):
    units, _ = pu.load_units(project, "en", I18N)
    assert by_id(units)["REQ-001"].body == (
        "The system lists every open order on one board\n\n"
        "**Priority:** must\n\n"
        "**Linked stories:** US-001\n\n"
        "**Verification:** test\n\n"
        "**Source:** requirements.md (REQ-001, S-001#page-2)\n")
    assert by_id(units)["NFR-001"].body == (
        "The board loads quickly\n\n"
        "**Category:** performance\n\n"
        "**Measure:** no data\n\n"
        "**Applies to:** REQ-001\n\n"
        "**Verification:** measurement\n\n"
        "**Source:** requirements.md (NFR-001)\n")


def _edit(project, rel, old, new):
    path = project / rel
    path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8", newline="\n")


def test_unresolved_role_is_a_problem(project):
    _edit(project, "knowledge/analysis/user-stories/orders.md", "| US-002 | ROLE-001 |", "| US-002 | ROLE-009 |")
    units, results = pu.load_units(project, "en", I18N)
    u = by_id(units)
    assert u["US-002"].problems == ("unresolved role ROLE-009",)
    assert u["US-001"].problems == () and u["REQ-001"].problems == ()
    assert any(r.check_id == "stories.role" and r.status == CheckStatus.FAILED for r in results)


def test_placeholder_rows_are_problems(project):
    _edit(project, "knowledge/analysis/requirements.md", "| NFR-001 | performance | The board loads quickly",
          "| NFR-001 | performance | <requirement>")
    _edit(project, "knowledge/analysis/requirements.md", "| REQ-001 | The system lists every open order on one board",
          "| REQ-001 | Example: a requirement")
    units, results = pu.load_units(project, "en", I18N)
    u = by_id(units)
    assert u["REQ-001"].problems == ("placeholder row",) and u["NFR-001"].problems == ("placeholder row",)
    rows = [r for r in results if r.check_id == "publish.unit.placeholder"]
    assert len(rows) == 2 and all(r.status == CheckStatus.FAILED for r in rows)


def test_content_is_never_rewritten(project):
    from zavisha_core import publish_markdown
    _edit(project, "knowledge/analysis/user-stories/orders.md", "to export the order list",
          "to export [a](b) the order list.")
    _edit(project, "knowledge/analysis/user-stories/orders.md", "a file with every order is produced",
          "a file<br>with every order")
    _edit(project, "knowledge/analysis/requirements.md", "must | US-001", "**must** | US-001")
    units, _ = pu.load_units(project, "en", I18N)
    story = by_id(units)["US-002"]
    assert "to export [a](b) the order list, **so that**" in story.body
    assert "a file<br>with every order" in story.body
    reasons = " ".join(publish_markdown.unsupported(story.body))
    assert "link" in reasons and "html" in reasons
    assert "**Priority:** **must**" in by_id(units)["REQ-001"].body


def test_duplicate_unit_id_across_files_blocks_every_copy(project):
    stories_dir = project / "knowledge" / "analysis" / "user-stories"
    shutil.copy(stories_dir / "orders.md", stories_dir / "orders-copy.md")
    units, _ = pu.load_units(project, "en", I18N)
    dupes = [u for u in units if u.id == "US-001"]
    assert len(dupes) == 2
    expected = "duplicate unit id (knowledge/analysis/user-stories/orders-copy.md, knowledge/analysis/user-stories/orders.md)"
    assert all(expected in u.problems for u in dupes)
    assert not any(p.startswith("duplicate") for u in units if u.id in ("REQ-001", "NFR-001") for p in u.problems)


_EPIC_TABLE = ("<!-- section: epics -->\n## Epics\n\n| ID | Epic | Outcome | Goal | Priority | Source |\n"
               "|----|------|---------|------|----------|--------|\n"
               "| EP-001 | Order board | Orders are assigned in time | | must | ASSUMPTION |\n\n")
_ORDERS = "knowledge/analysis/user-stories/orders.md"


def _with_epic(project, rel=_ORDERS, name="Order board", cell="EP-001"):
    """Add the epics table and an Epic column (value `cell`) to US-001 in the given user-stories file."""
    path = project / rel
    text = path.read_text(encoding="utf-8")
    text = text.replace("<!-- section: stories -->", _EPIC_TABLE.replace("Order board", name)
                        + "<!-- section: stories -->", 1)
    text = text.replace("| Goal | Priority | Source |\n|----|------|--------|---------|------|----------|--------|",
                        "| Goal | Epic | Priority | Source |\n|----|------|--------|---------|------|------|----------|--------|")
    text = text.replace("| | must | S-001#page-2 |", f"| | {cell} | must | S-001#page-2 |")
    text = text.replace("| | could | ASSUMPTION |", "| | | could | ASSUMPTION |")
    path.write_text(text, encoding="utf-8", newline="\n")


def test_story_body_has_epic_line(project):
    _with_epic(project)
    units, _ = pu.load_units(project, "en", I18N)
    story = by_id(units)["US-001"]
    assert story.problems == ()
    assert "**Priority:** must\n\n**Epic:** EP-001 Order board\n\n## Acceptance criteria" in story.body
    units_pl, _ = pu.load_units(project, "pl", I18N)
    assert "**Epik:** EP-001 Order board\n\n" in by_id(units_pl)["US-001"].body


def test_story_without_epic_body_unchanged(project):
    before, _ = pu.load_units(project, "en", I18N)
    _with_epic(project)
    after, _ = pu.load_units(project, "en", I18N)
    b, a = by_id(before)["US-002"], by_id(after)["US-002"]
    assert a.body == b.body and "Epic" not in a.body
    assert pu.canonical_sha(a) == pu.canonical_sha(b)


def test_epic_in_unapproved_file_blocks(project):
    drafts = project / "knowledge" / "analysis" / "user-stories" / "returns.md"
    _with_epic(project, "knowledge/analysis/user-stories/returns.md")
    # the approved orders.md cites an epic that only the draft file defines
    _edit(project, _ORDERS, "| | must | S-001#page-2 |", "| | EP-001 | must | S-001#page-2 |")
    _edit(project, _ORDERS, "| Goal | Priority | Source |\n|----|------|--------|---------|------|----------|--------|",
          "| Goal | Epic | Priority | Source |\n|----|------|--------|---------|------|------|----------|--------|")
    _edit(project, _ORDERS, "| | could | ASSUMPTION |", "| | | could | ASSUMPTION |")
    assert drafts.is_file()
    units, results = pu.load_units(project, "en", I18N)
    u = by_id(units)["US-001"]
    assert u.problems == ("epic EP-001 is not approved",)
    assert "**Epic:**" not in u.body
    # still exactly one skipped row for the draft file
    assert len([r for r in results if r.check_id == "publish.unit.draft"]) == 1


def test_epic_name_plain_in_body(project):
    _with_epic(project, name=r"**Order** \| board")
    units, _ = pu.load_units(project, "en", I18N)
    assert "**Epic:** EP-001 Order | board\n" in by_id(units)["US-001"].body


def test_epic_defined_nowhere_is_not_defined(project):
    _with_epic(project, cell="EP-009")
    u = by_id(pu.load_units(project, "en", I18N)[0])["US-001"]
    assert u.problems == ("epic EP-009 is not defined",)
