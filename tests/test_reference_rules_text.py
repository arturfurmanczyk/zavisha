"""Text checks for the reference-review rules in the standing rules and the B2 judge prompt."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STANDING_RULES = ROOT / "plugins" / "analyst" / "references" / "standing-rules.md"
REVIEW_PROMPT = ROOT / "plugins" / "zavisha" / "templates" / "judge" / "review-prompt.md"


def _standing_rules_collapsed() -> str:
    return " ".join(STANDING_RULES.read_text(encoding="utf-8").split())


def test_standing_rules_name_the_fea_prefix():
    assert "`SES`, `FEA`" in _standing_rules_collapsed()


def test_standing_rules_take_only_decided_features():
    text = _standing_rules_collapsed()
    assert "A reference review (`knowledge/analysis/references/`) describes somebody else's product." in text
    assert "Take from it only the features whose decision is" in text
    assert "`want`" in text
    assert "`change`" in text
    assert "cite the `FEA-`" in text
    assert "never use the review's reference sources directly" in text


def test_review_prompt_has_the_reference_review_rule():
    line = (
        "- Reference reviews: report as `major` a `seen` feature that the source does not show, "
        "a question that pushes the client towards the reference, and a decision whose source does not say it."
    )
    assert line in REVIEW_PROMPT.read_text(encoding="utf-8").splitlines()
