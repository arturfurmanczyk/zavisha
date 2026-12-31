"""Packaging of the estimate plugin: the scripts and the READMEs name every marketplace plugin, and the
change log has an entry for the marketplace version of zavisha."""
from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MARKETPLACE = REPO / ".claude-plugin" / "marketplace.json"
SCRIPTS = [REPO / "scripts" / "install.ps1", REPO / "scripts" / "update.ps1"]
ON_REQUEST = {"legal", "release"}  # named everywhere, but not part of the quick install
READMES = [REPO / "README.md", REPO / "README.pl.md"]


def _marketplace() -> dict:
    return json.loads(MARKETPLACE.read_text(encoding="utf-8"))


def _plugin_names() -> list[str]:
    return [entry["name"] for entry in _marketplace()["plugins"]]


def _install_list(path: Path) -> set[str]:
    """The quoted names of the `$Plugins` list of a script, or of the install loop of a README."""
    found = re.search(r"\$Plugins = @\(([^)]*)\)|foreach \(\$p in ([^)]*)\)", path.read_text(encoding="utf-8"))
    assert found, f"{path.name} has no install list"
    return set(re.findall(r"'([a-z-]+)'", found.group(1) or found.group(2)))


# AC-24
def test_ac_24_install_lists_hold_every_marketplace_plugin():
    names = set(_plugin_names())
    install, update = SCRIPTS
    assert _install_list(install) == names - ON_REQUEST
    assert _install_list(update) == names
    for path in READMES:  # diagrams are optional there and have a line of their own
        assert _install_list(path) == names - {"diagram"} - ON_REQUEST, path.name
        assert "claude plugin install legal@zavisha" in path.read_text(encoding="utf-8"), path.name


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


def _entry(name: str) -> dict:
    return next(entry for entry in _marketplace()["plugins"] if entry["name"] == name)


# AC-39
def test_ac_39_estimate_is_0_3_2_and_zavisha_1_28_2_in_marketplace():
    assert _entry("estimate")["version"] == "0.4.5"
    assert _entry("zavisha")["version"] == "1.31.5"
    assert _entry("estimate")["version"] != "0.2.0"  # the release before: a stale number must fail
    manifest_path = REPO / "plugins" / "estimate" / ".claude-plugin" / "plugin.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["version"] == _entry("estimate")["version"]


# AC-39
def test_ac_39_changelog_has_a_1_27_0_heading_on_its_own_line():
    changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(r"^## \[1\.27\.0\]$", changelog, re.MULTILINE)
    assert not re.search(r"^## \[1\.27\.0\]$", "## [1.27.0-rc]\n## [1.27.00]\n", re.MULTILINE)  # wrong input


# AC-39
def test_ac_39_both_readmes_and_the_plugin_readme_name_past_work():
    for path in [*READMES, REPO / "plugins" / "estimate" / "README.md"]:
        assert "/estimate:past-work" in path.read_text(encoding="utf-8"), path.relative_to(REPO).as_posix()


# AC-55
def test_ac_55_changelog_has_a_1_28_0_heading_on_its_own_line():
    changelog = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(r"^## \[1\.28\.0\]$", changelog, re.MULTILINE)
    assert not re.search(r"^## \[1\.28\.0\]$", "## [1.28.0-rc]\n## [1.28.00]\n", re.MULTILINE)  # wrong input


# AC-55
def test_ac_55_both_readmes_and_the_plugin_readme_name_both_work_log_commands():
    for path in [*READMES, REPO / "plugins" / "estimate" / "README.md"]:
        text = path.read_text(encoding="utf-8")
        for command in ("/estimate:hours", "/estimate:work-report"):
            assert command in text, f"{path.relative_to(REPO).as_posix()} does not name {command}"
    assert "/estimate:hours" not in "/estimate:past-work"  # wrong input: a name of another command is not a match


def _changelog_entry(text: str, version: str) -> str:
    """The text of one `## [version]` entry, up to the next entry."""
    return text.split(f"## [{version}]", 1)[1].split("\n## [", 1)[0]


# AC-71
def test_ac_71_changelog_1_28_0_names_the_native_mode_and_scenarios():
    entry = _changelog_entry((REPO / "CHANGELOG.md").read_text(encoding="utf-8"), "1.28.0")
    assert "+native" in entry
    assert "scenario" in entry
    # wrong input: a later entry that names them does not count for 1.28.0
    assert "scenario" not in _changelog_entry("## [1.28.0]\nx\n## [1.27.0]\nscenario", "1.28.0")


# AC-71
def test_ac_71_plugin_readme_names_developer_native_and_not_the_removed_code():
    text = (REPO / "plugins" / "estimate" / "README.md").read_text(encoding="utf-8")
    assert "SPEC-developer+native" in text
    assert "SPEC-developer-ai" not in text
    assert "SPEC-developer-ai" in "| `SPEC-developer-ai` | developer working with Claude Code |"  # wrong input: found


# MR-AC-11
def test_both_readmes_the_plugin_readme_and_the_developer_docs_name_market_rates():
    for path in [*READMES, REPO / "plugins" / "estimate" / "README.md", REPO / "docs" / "development.md"]:
        assert "/estimate:market-rates" in path.read_text(encoding="utf-8"), path.relative_to(REPO).as_posix()


# MR-AC-11
def test_changelog_1_28_0_names_market_rates_the_corrections_and_that_it_is_attested():
    entry = _changelog_entry((REPO / "CHANGELOG.md").read_text(encoding="utf-8"), "1.28.0")
    for words in ("/estimate:market-rates", "`market-rates` is evaluated and attested for 0.3.0", "asked once", "own words", "two columns",
                  "current file", "`folder: ", "a concrete name and code"):
        assert words in entry, words
