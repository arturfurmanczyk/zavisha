"""Every planned workshop skill has a SKILL.md and an eval card; zavisha descriptions share one prefix."""
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGINS = REPO / "plugins"
PREFIX = "Zavisha workshop (the user may write Zawisza)."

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
    "zavisha:flags",
    "zavisha:skill-card",
    "zavisha:skill-eval",
    "zavisha:skill-release",
    "analyst:source-import",
    "analyst:interview-plan",
    "analyst:interview-transcript",
    "analyst:stakeholders",
    "analyst:research-synthesis",
    "analyst:gaps",
    "analyst:reference-review",
    "analyst:problem-frame",
    "analyst:domain-glossary",
    "analyst:business-rules",
    "analyst:process-model",
    "analyst:process-card",
    "analyst:user-stories",
    "analyst:requirements-spec",
    "analyst:artifact-review",
    "privacy:anonymize",
    "publish:publish",
    "publish:tracker-import",
    "prototype:mockup",
    "prototype:build",
    "prototype:share",
    "prototype:debrief",
    "prototype:guide",
    "estimate:effort",
    "estimate:cost-case",
    "estimate:revise",
    "estimate:past-work",
    "estimate:hours",
    "estimate:work-report",
    "estimate:market-rates",
    "estimate:rfp",
    "estimate:compare-offers",
    "estimate:offer",
    "legal:review",
    "legal:brief",
    "legal:answer",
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


def _command_only(skill_md: Path) -> bool:
    try:
        return _field(skill_md, "disable-model-invocation").lower() == "true"
    except AssertionError:
        return False


def test_command_only_skill_cases_start_with_the_slash_command():
    """A skill with disable-model-invocation cannot be loaded with the Skill tool, and the eval executor injects
    SKILL.md only for a prompt that starts with /<plugin>:<skill> (series v0140-prototype ran 36 with-arm runs
    without the skill because the prompts said "Use the `prototype:<x>` skill")."""
    import yaml

    checked = 0
    for skill_md in sorted(PLUGINS.glob("*/skills/*/SKILL.md")):
        if not _command_only(skill_md):
            continue
        plugin, skill = skill_md.parents[2].name, skill_md.parent.name
        for case_yaml in sorted((PLUGINS / plugin / "evals" / skill).glob("*/case.yaml")):
            prompt = yaml.safe_load(case_yaml.read_text(encoding="utf-8"))["execution"]["prompt"]
            assert prompt.lstrip().startswith(f"/{plugin}:{skill}"), (
                f"{case_yaml.relative_to(REPO).as_posix()}: a command-only skill's case prompt must start with "
                f"/{plugin}:{skill}")
            checked += 1
    assert checked
