import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARKETPLACE = ROOT / ".claude-plugin" / "marketplace.json"


def _marketplace():
    return json.loads(MARKETPLACE.read_text(encoding="utf-8"))


def test_marketplace_lists_ten_plugins():
    names = {p["name"] for p in _marketplace()["plugins"]}
    assert names == {"zavisha", "analyst", "architect", "publish", "privacy", "diagram", "prototype", "estimate", "legal",
                     "release"}


def test_plugin_manifest_matches_marketplace():
    for entry in _marketplace()["plugins"]:
        plugin_dir = ROOT / entry["source"]
        manifest_path = plugin_dir / ".claude-plugin" / "plugin.json"
        assert manifest_path.is_file(), manifest_path
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["name"] == entry["name"]
        assert manifest["version"] == entry["version"]
        assert re.match(r"^\d+\.\d+\.\d+$", manifest["version"])
