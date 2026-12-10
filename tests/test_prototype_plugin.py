import json
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
PROTOTYPE = REPO / "plugins" / "prototype"
MARKETPLACE = REPO / ".claude-plugin" / "marketplace.json"


def _frontmatter(skill_md: Path) -> dict:
    text = skill_md.read_text(encoding="utf-8")
    assert text.startswith("---"), f"{skill_md} has no frontmatter"
    _, block, _ = text.split("---", 2)
    return yaml.safe_load(block) or {}


def _skill_files() -> list[Path]:
    return sorted((PROTOTYPE / "skills").glob("*/SKILL.md"))


def test_plugin_has_no_hooks():
    assert not (PROTOTYPE / "hooks").exists()


def test_only_guide_is_model_invocable():
    for skill_md in _skill_files():
        fm = _frontmatter(skill_md)
        if skill_md.parent.name == "guide":
            assert fm.get("disable-model-invocation") is not True, skill_md
        else:
            assert fm.get("disable-model-invocation") is True, skill_md


def test_guide_cannot_write():
    guide = PROTOTYPE / "skills" / "guide" / "SKILL.md"
    if not guide.is_file():
        return
    tools = _frontmatter(guide).get("allowed-tools", [])
    if isinstance(tools, str):
        tools = [t.strip() for t in tools.split(",") if t.strip()]
    assert set(tools) <= {"Read", "Glob", "Grep"}


def test_marketplace_lists_prototype():
    entries = {p["name"]: p for p in json.loads(MARKETPLACE.read_text(encoding="utf-8"))["plugins"]}
    assert entries["prototype"]["version"] == "0.1.0"
