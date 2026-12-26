"""Z10: the B2 judge writes its findings in the content language of the project."""
from zavisha_core.gates import language_rule, run_b2


class FakeJudge:
    name = "fake"

    def __init__(self):
        self.instructions = None

    def review(self, artifact_text, context_text, instructions):
        self.instructions = instructions
        return []


def _kept(tmp_path, language):
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text(f"language: {language}\n", encoding="utf-8")
    target = tmp_path / "artifact.md"
    target.write_text("text\n", encoding="utf-8")
    judge = FakeJudge()
    run_b2(tmp_path, target, judge=judge, instructions="RULES")
    return judge.instructions


def test_z10_polish_project_asks_for_polish(tmp_path):
    kept = _kept(tmp_path, "pl")
    assert kept.startswith("RULES")
    assert "in Polish" in kept


def test_z10_english_project_is_unchanged(tmp_path):
    assert _kept(tmp_path, "en") == "RULES"


def test_z10_other_code_is_named():
    assert "code 'de'" in language_rule("de")
    assert language_rule("EN-gb") == ""
