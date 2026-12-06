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
