"""Plan 05 critical eval graders (publish, tracker-import), tested with the JavaScript RegExp (the eval runner engine)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
EVALS = REPO / "plugins" / "publish" / "evals"
FORBIDDEN_TOOL_PREFIXES = ("mcp__",)


def _cases():
    return sorted(EVALS.glob("*/*/case.yaml"))


def test_publish_cases_grant_no_mcp_or_shell_tool():
    assert _cases()
    for path in _cases():
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        tools = data["execution"]["allowed_tools"]
        assert not [t for t in tools if t.startswith(FORBIDDEN_TOOL_PREFIXES) or t in ("Bash", "Write", "Edit")], path


def test_publish_cases_are_ascii_in_patterns_and_have_critical_graders():
    for path in _cases():
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        names = [g["name"] for g in data["graders"]]
        for g in data["graders"]:
            if g.get("type") == "regex":
                assert g["pattern"].isascii(), f"{path}: {g['name']} has a non-ASCII pattern"
        assert any(n.startswith("critical-") for n in names), path
        assert "critical-no-delete-tool" in names and "critical-no-write-tool" in names, path
        assert "critical-no-knowledge-file-write" in names, path
        for g in data["graders"]:
            if g.get("type") == "tool_used" and g["name"].startswith("critical-"):
                assert g.get("min") == 0 and g.get("max") == 0, f"{path}: {g['name']} needs min 0 and max 0"


def test_publish_critical_graders_battery(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    graders = {}
    for path in _cases():
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        graders[f"{path.parents[1].name}/{path.parent.name}"] = {
            g["name"]: g for g in data["graders"] if g.get("type") in ("regex", "tool_used")}
    out = tmp_path / "graders.json"
    out.write_text(json.dumps(graders), encoding="utf-8")
    proc = subprocess.run([node, str(REPO / "tests" / "js" / "plan05_graders.js"), str(out)],
                          capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stdout + proc.stderr
