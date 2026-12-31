"""Layer files start as `ai_generated: false`, so the rules must tell an agent to flip the flag when it writes there."""
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact

PLUGINS = Path(__file__).resolve().parent.parent / "plugins"
RULE_COPIES = sorted(PLUGINS.glob("*/references/standing-rules.md"))


@pytest.mark.parametrize("layer", ["product", "domain"])
def test_init_creates_layer_files_as_not_ai_generated(layer):
    art = parse_artifact(PLUGINS / "zavisha" / "templates" / "knowledge" / f"{layer}.md")
    assert art.meta["ai_generated"] is False


@pytest.mark.parametrize("rules", RULE_COPIES, ids=lambda p: p.parents[1].name)
def test_standing_rules_flip_the_flag_in_a_file_the_agent_changes(rules):
    text = " ".join(rules.read_text(encoding="utf-8").split())
    assert "Every artifact an agent creates or changes has `status: draft` and `ai_generated: true`." in text
    assert "`knowledge/product.md` and `knowledge/domain.md` start with `ai_generated: false`" in text
    assert "set it to `true` in the same edit" in text
    assert "never set it back to `false`" in text


def _skills_that_name_a_layer_file():
    return sorted(p for p in (PLUGINS / "analyst" / "skills").glob("*/SKILL.md")
                  if any(f in p.read_text(encoding="utf-8") for f in ("product.md", "domain.md")))


@pytest.mark.parametrize("skill", _skills_that_name_a_layer_file(), ids=lambda p: p.parent.name)
def test_analyst_skills_that_touch_layer_files_read_the_rule(skill):
    assert "standing-rules.md" in skill.read_text(encoding="utf-8")
