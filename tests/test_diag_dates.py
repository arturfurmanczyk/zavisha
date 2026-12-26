from datetime import date
from pathlib import Path

from zavisha_core.profiles import profile_defaults
from zavisha_core.scaffold import apply_changes, plan_init

TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "templates"


def test_z7_new_files_get_current_dates(tmp_path):
    changes = plan_init(tmp_path, profile_defaults("ai-native"), TEMPLATES, today=date(2027, 3, 5))
    knowledge = [c for c in changes if c.path.parts[0] == "knowledge"]
    assert len(knowledge) == 5
    # index.md and log.md have no frontmatter, so there is no date to replace: they stay as the template is
    for change in knowledge:
        if change.path.stem in ("index", "log"):
            template = TEMPLATES / "knowledge" / change.path.name
            assert change.content.splitlines() == template.read_text(encoding="utf-8").splitlines(), change.path
            continue
        lines = change.content.splitlines()
        assert "date: 2027-03-05" in lines, change.path
        assert "review_by: 2027-09-03" in lines, change.path


def test_z7_existing_file_is_not_touched(tmp_path):
    product = tmp_path / "knowledge" / "product.md"
    product.parent.mkdir()
    mine = b"---\r\ndate: 2020-01-01\r\nreview_by: 2020-07-01\r\n---\r\nMine.\r\n"
    product.write_bytes(mine)
    apply_changes(tmp_path, plan_init(tmp_path, profile_defaults("ai-native"), TEMPLATES, today=date(2027, 3, 5)))
    assert product.read_bytes() == mine
