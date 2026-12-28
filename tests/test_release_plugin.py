import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "release"


def test_plugin_manifest_matches_marketplace():
    marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    entry = next(p for p in marketplace["plugins"] if p["name"] == "release")
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert entry["source"] == "./plugins/release"
    assert all(manifest[key] == entry[key] for key in ("name", "version", "description"))


def test_readme_names_the_four_commands():
    readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
    for command in ("setup", "prepare", "accept", "ship"):
        assert f"/release:{command}" in readme
