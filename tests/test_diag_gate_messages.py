"""Z1, Z4: the gate says why drafts were not used and what a note in a change record folder is."""
import shutil
from datetime import date
from pathlib import Path

from zavisha_core.gates import run_b1, run_b2
from zavisha_core.results import CheckStatus

TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "templates" / "knowledge"


class FakeJudge:
    name = "fake"

    def review(self, artifact_text, context_text, instructions):
        return []


def _context_messages(root):
    target = root / "artifact.md"
    target.write_text("text\n", encoding="utf-8")
    return [r.message for r in run_b2(root, target, judge=FakeJudge()) if r.check_id == "b2.context"]


def test_z1_drafts_are_counted(tmp_path):
    (tmp_path / "knowledge").mkdir()
    shutil.copy(TEMPLATES / "product.md", tmp_path / "knowledge" / "product.md")
    (tmp_path / "knowledge" / "log.md").write_text("# Log\n", encoding="utf-8")  # no frontmatter: not a draft
    assert _context_messages(tmp_path) == [
        "no approved knowledge to judge against: 1 draft file(s) under knowledge/ are not used "
        "until approved with /zavisha:approve"]


def test_z1_no_knowledge_keeps_the_short_message(tmp_path):
    assert _context_messages(tmp_path) == ["no approved knowledge to judge against"]


def _scope_result(root, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("note\n", encoding="utf-8")
    (result,) = [r for r in run_b1(root, [path], None, today=date(2026, 3, 1)) if r.check_id == "b1.scope"]
    assert result.status is CheckStatus.ERROR
    return result.message


def test_z4_note_in_record_folder_says_it_is_a_note(tmp_path):
    message = _scope_result(tmp_path, tmp_path / ".zavisha" / "changes" / "001-x" / "plan.md")
    assert message == "only change.md of a change record is checked, this file is a note"


def test_z4_other_file_keeps_the_general_message(tmp_path):
    message = _scope_result(tmp_path, tmp_path / "notes.md")
    assert message == "not under knowledge/, a spec change directory or a change record"
