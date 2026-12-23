"""Packaging of the estimate plugin: the scripts and the READMEs name every marketplace plugin, and the
change log has an entry for the marketplace version of zavisha."""
from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MARKETPLACE = REPO / ".claude-plugin" / "marketplace.json"
SCRIPTS = [REPO / "scripts" / "install.ps1", REPO / "scripts" / "update.ps1"]
READMES = [REPO / "README.md", REPO / "README.pl.md"]


def _marketplace() -> dict:
    return json.loads(MARKETPLACE.read_text(encoding="utf-8"))


def _plugin_names() -> list[str]:
    return [entry["name"] for entry in _marketplace()["plugins"]]


def _names_every_plugin(text: str, names: list[str]) -> bool:
    return all(re.search(rf"\b{re.escape(name)}\b", text) for name in names)


# AC-24
def test_ac_24_scripts_and_readmes_name_every_marketplace_plugin():
    names = _plugin_names()
    assert names, "the marketplace lists no plugins"
    for path in [*SCRIPTS, *READMES]:
        text = path.read_text(encoding="utf-8")
        missing = [name for name in names if not re.search(rf"\b{re.escape(name)}\b", text)]
        assert not missing, f"{path.relative_to(REPO).as_posix()} does not name: {', '.join(missing)}"


# AC-24
def test_ac_24_name_check_misses_a_plugin_that_is_absent():
    names = _plugin_names()
    text = " ".join(name for name in names if name != "estimate")
    assert "estimate" not in names or not _names_every_plugin(text, names)
    assert _names_every_plugin(" ".join(names), names)


# AC-24
def test_ac_24_changelog_has_an_entry_for_the_marketplace_zavisha_version():
    versions = {entry["name"]: entry["version"] for entry in _marketplace()["plugins"]}
    assert "zavisha" in versions
    changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    assert f"## [{versions['zavisha']}]" in changelog
    assert f"## [{versions['zavisha'] + 'x'}]" not in changelog
