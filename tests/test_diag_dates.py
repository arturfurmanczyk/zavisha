import shutil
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


def test_z7_only_the_first_line_of_each_date_key_changes(tmp_path):
    templates = tmp_path / "templates"
    shutil.copytree(TEMPLATES, templates)
    product = templates / "knowledge" / "product.md"
    text = product.read_text(encoding="utf-8")
    second = "date: 2001-02-03\nreview_by: 2001-08-04\n"
    product.write_text(text.replace("\n---", "\n" + second + "---", 1), encoding="utf-8")
    changes = plan_init(tmp_path / "project", profile_defaults("ai-native"), templates, today=date(2027, 3, 5))
    lines = next(c for c in changes if c.path.as_posix() == "knowledge/product.md").content.splitlines()
    assert [line for line in lines if line.startswith("date: ")] == ["date: 2027-03-05", "date: 2001-02-03"]
    assert [line for line in lines if line.startswith("review_by: ")] == [
        "review_by: 2027-09-03", "review_by: 2001-08-04"]


def test_z7_existing_file_is_not_touched(tmp_path):
    product = tmp_path / "knowledge" / "product.md"
    product.parent.mkdir()
    mine = b"---\r\ndate: 2020-01-01\r\nreview_by: 2020-07-01\r\n---\r\nMine.\r\n"
    product.write_bytes(mine)
    apply_changes(tmp_path, plan_init(tmp_path, profile_defaults("ai-native"), TEMPLATES, today=date(2027, 3, 5)))
    assert product.read_bytes() == mine
