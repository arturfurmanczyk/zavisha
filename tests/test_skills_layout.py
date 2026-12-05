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
    "zavisha:feedback",
    "zavisha:approve",
    "zavisha:skill-card",
    "analyst:source-import",
    "analyst:interview-plan",
    "analyst:interview-transcript",
    pytest.param("analyst:stakeholders", marks=pytest.mark.xfail(reason="Task 8", strict=True)),
    pytest.param("analyst:domain-glossary", marks=pytest.mark.xfail(reason="Task 8", strict=True)),
    pytest.param("analyst:business-rules", marks=pytest.mark.xfail(reason="Task 8", strict=True)),
    pytest.param("analyst:process-model", marks=pytest.mark.xfail(reason="Task 9", strict=True)),
    pytest.param("analyst:process-card", marks=pytest.mark.xfail(reason="Task 9", strict=True)),
    pytest.param("analyst:user-stories", marks=pytest.mark.xfail(reason="Task 10", strict=True)),
    pytest.param("analyst:requirements-spec", marks=pytest.mark.xfail(reason="Task 11", strict=True)),
    pytest.param("analyst:artifact-review", marks=pytest.mark.xfail(reason="Task 11", strict=True)),
    "privacy:anonymize",
]


def _split(skill):
    plugin, name = skill.split(":")
    return PLUGINS / plugin, name


def _field(skill_md: Path, key: str) -> str:
    lines = skill_md.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---"
    for line in lines[1:]:
        if line == "---":
            break
        if line.startswith(key + ":"):
            return line[len(key) + 1:].strip().strip('"')
    raise AssertionError(f"no {key} in {skill_md}")


def _description(skill_md: Path) -> str:
    return _field(skill_md, "description")


@pytest.mark.parametrize("skill", SKILLS)
def test_skill_has_file_and_card(skill):
    plugin_dir, name = _split(skill)
    assert (plugin_dir / "skills" / name / "SKILL.md").is_file()
    assert (plugin_dir / "evals" / name / "card.md").is_file()
    skill_md = plugin_dir / "skills" / name / "SKILL.md"
    assert _field(skill_md, "name") == name
    assert "Do not use" in _description(skill_md)


def test_zavisha_descriptions_use_prefix():
    skills = sorted((PLUGINS / "zavisha" / "skills").glob("*/SKILL.md"))
    assert skills
    for skill_md in skills:
        assert _description(skill_md).startswith(PREFIX), skill_md
