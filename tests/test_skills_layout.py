"""Every planned workshop skill has a SKILL.md and an eval card; zavisha descriptions share one prefix."""
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGINS = REPO / "plugins"
PREFIX = "Zavisha (Zawisza) workshop."

SKILLS = [
    "zavisha:init",
    "zavisha:start",
    "zavisha:prototype",
    "zavisha:gate",
    "zavisha:trace",
    "zavisha:ingest",
    "zavisha:knowledge-lint",
    pytest.param(
        "zavisha:feedback",
        marks=pytest.mark.xfail(strict=True, reason="skill arrives in Task 16"),
    ),
    "zavisha:approve",
    "zavisha:skill-card",
    "analyst:source-import",
    "privacy:anonymize",
]


def _split(skill):
    plugin, name = skill.split(":")
    return PLUGINS / plugin, name


def _description(skill_md: Path) -> str:
    lines = skill_md.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---"
    for line in lines[1:]:
        if line == "---":
            break
        if line.startswith("description:"):
            return line[len("description:"):].strip().strip('"')
    raise AssertionError(f"no description in {skill_md}")


@pytest.mark.parametrize("skill", SKILLS)
def test_skill_has_file_and_card(skill):
    plugin_dir, name = _split(skill)
    assert (plugin_dir / "skills" / name / "SKILL.md").is_file()
    assert (plugin_dir / "evals" / name / "card.md").is_file()


def test_zavisha_descriptions_use_prefix():
    skills = sorted((PLUGINS / "zavisha" / "skills").glob("*/SKILL.md"))
    assert skills
    for skill_md in skills:
        assert _description(skill_md).startswith(PREFIX), skill_md
