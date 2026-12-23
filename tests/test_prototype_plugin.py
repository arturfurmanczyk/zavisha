import json
import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
PROTOTYPE = REPO / "plugins" / "prototype"
MARKETPLACE = REPO / ".claude-plugin" / "marketplace.json"


def _frontmatter(skill_md: Path) -> dict:
    """The YAML between the first two lines that are exactly `---` (a `---` inside a value does not end it)."""
    lines = skill_md.read_text(encoding="utf-8-sig").splitlines()
    assert lines and lines[0] == "---", f"{skill_md} has no frontmatter"
    end = next((i for i in range(1, len(lines)) if lines[i] == "---"), None)
    assert end is not None, f"{skill_md} frontmatter is not closed"
    return yaml.safe_load("\n".join(lines[1:end])) or {}


def _tools(value) -> list[str]:
    """allowed-tools as a list: a YAML list, or a string separated by commas and/or whitespace."""
    if value is None:
        return []
    if isinstance(value, str):
        return [t for t in re.split(r"[\s,]+", value) if t]
    return [str(t) for t in value]


def _skill_files() -> list[Path]:
    return sorted((PROTOTYPE / "skills").glob("*/SKILL.md"))


def test_plugin_has_no_hooks():
    assert not (PROTOTYPE / "hooks").exists()


def test_skills_folder_has_guide():
    assert (PROTOTYPE / "skills").is_dir()
    assert (PROTOTYPE / "skills" / "guide" / "SKILL.md").is_file()


def test_only_guide_is_model_invocable():
    assert "guide" in {p.parent.name for p in _skill_files()}
    for skill_md in _skill_files():
        fm = _frontmatter(skill_md)
        if skill_md.parent.name == "guide":
            assert fm.get("disable-model-invocation") is not True, skill_md
        else:
            assert fm.get("disable-model-invocation") is True, skill_md


def test_guide_cannot_write():
    guide = PROTOTYPE / "skills" / "guide" / "SKILL.md"
    assert guide.is_file(), "the guide skill is missing"
    tools = _tools(_frontmatter(guide).get("allowed-tools"))
    assert tools, "guide must declare allowed-tools"
    assert set(tools) <= {"Read", "Glob", "Grep"}, tools


def test_allowed_tools_forms():
    assert _tools("Read, Glob, Grep") == ["Read", "Glob", "Grep"]
    assert _tools("Read Glob  Grep") == ["Read", "Glob", "Grep"]
    assert _tools(["Read", "Grep"]) == ["Read", "Grep"]
    assert _tools(None) == []


def test_frontmatter_ends_only_on_a_dash_line(tmp_path):
    md = tmp_path / "SKILL.md"
    md.write_text("---\nname: x\ndescription: a --- b\n---\n\nbody\n---\n", encoding="utf-8")
    assert _frontmatter(md) == {"name": "x", "description": "a --- b"}


def test_marketplace_lists_prototype():
    entries = {p["name"]: p for p in json.loads(MARKETPLACE.read_text(encoding="utf-8"))["plugins"]}
    assert entries["prototype"]["version"] == "0.1.21"
