"""Optional epics: reading the epics table and the Epic cell of stories."""
from pathlib import Path

from zavisha_core import epics as ep
from zavisha_core import knowledge_checks as kc
from zavisha_core import stories as st

REPO = Path(__file__).resolve().parents[1]
TEMPLATE = REPO / "plugins" / "analyst" / "templates" / "analysis" / "user-stories.md"

HEAD = "---\nlayer: product\nstatus: draft\nartifact: user-stories\n---\n\n# User stories\n\n"
EPICS = """<!-- section: epics -->
## Epics

| ID | Epic | Outcome | Goal | Priority | Source |
|----|------|---------|------|----------|--------|
| EP-NNN | <capability name> | <outcome> | <GOAL-NNN> | <must> | ASSUMPTION |
| EP-001 | Order handling | Orders are assigned in time | GOAL-001 | should | S-001#page-2 |
"""
STORIES = """
<!-- section: stories -->
## Stories

| ID | As a | I want | So that | Goal | Epic | Priority | Source |
|----|------|--------|---------|------|------|----------|--------|
| US-001 | shift manager | to see orders | I can assign them | GOAL-001 | EP-001 | must | S-001 |
"""


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_load_epics_skips_placeholder(tmp_path):
    epics = ep.load_epics(_write(tmp_path / "a.md", HEAD + EPICS))
    assert [e.id for e in epics] == ["EP-001"]
    assert epics[0].priority == "should"
    assert epics[0].name == "Order handling"


def test_uses_epics_false_for_template(tmp_path):
    path = _write(tmp_path / "t.md", TEMPLATE.read_text(encoding="utf-8"))
    assert ep.uses_epics(path) is False


def test_uses_epics_true_with_cell_only(tmp_path):
    text = HEAD + STORIES.replace("EP-001", "EP-004")
    assert ep.uses_epics(_write(tmp_path / "a.md", text)) is True


def test_knowledge_epics_across_files(tmp_path):
    folder = tmp_path / "knowledge" / "analysis" / "user-stories"
    _write(folder / "a.md", HEAD + EPICS)
    _write(folder / "b.md", HEAD + EPICS.replace("EP-001", "EP-002"))
    assert set(ep.knowledge_epics(tmp_path)) == {"EP-001", "EP-002"}


def test_story_epic_loaded(tmp_path):
    stories, _ = st.load_stories(_write(tmp_path / "a.md", HEAD + EPICS + STORIES))
    assert stories[0].epic == "EP-001"
    plain = STORIES.replace(" Epic |", "").replace("|------|", "|", 1).replace("| EP-001 ", "")
    stories, _ = st.load_stories(_write(tmp_path / "b.md", HEAD + plain))
    assert stories[0].epic == ""


def test_ep_is_known_prefix():
    assert kc.ID_RE.search("see EP-012")


def test_ep_id_has_word_boundaries(tmp_path):
    for cell in ("REP-12", "EP-001a"):
        row = kc.table_rows(_write(tmp_path / "w.md", HEAD + STORIES.replace("EP-001", cell)), "stories")[0]
        assert ep.story_epic_ids(row) == [], cell
        assert ep.bad_epic_cell(row), cell
