import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "legal"
DESCRIPTION = ("Legal questions for a lawyer: flags become questions with quoted provisions from official sources, "
               "a brief in Word and the answer back into the project.")


def _marketplace_entry():
    marketplace = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    return next(p for p in marketplace["plugins"] if p["name"] == "legal")


def test_plugin_manifest_matches_marketplace():
    entry = _marketplace_entry()
    assert entry["source"] == "./plugins/legal"
    assert entry["description"] == DESCRIPTION
    assert entry["version"] == "0.1.11"
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == entry["name"]
    assert manifest["version"] == entry["version"]
    assert manifest["description"] == entry["description"]


def test_legal_scripts_and_template_exist():
    assert (PLUGIN / "scripts" / "law.py").is_file()
    assert (PLUGIN / "scripts" / "legal.py").is_file()
    assert (PLUGIN / "templates" / "analysis" / "legal-case.md").is_file()


def test_readme_names_the_three_commands():
    readme = (PLUGIN / "README.md").read_text(encoding="utf-8")
    for command in ("/legal:review", "/legal:brief", "/legal:answer"):
        assert command in readme
