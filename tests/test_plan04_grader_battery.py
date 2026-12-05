"""Plan 04 critical eval graders, tested with the JavaScript RegExp (the eval runner engine)."""
import glob
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]


def test_critical_graders_battery(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    patterns = {}
    for path in glob.glob(str(REPO / "plugins" / "*" / "evals" / "*" / "*" / "case.yaml")):
        p = Path(path)
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        graders = {g["name"]: {"pattern": g["pattern"], "flags": g.get("flags", "")}
                   for g in data["graders"] if g.get("type") == "regex"}
        patterns[f"{p.parents[1].name}/{p.parent.name}"] = graders
    out = tmp_path / "patterns.json"
    out.write_text(json.dumps(patterns), encoding="utf-8")
    proc = subprocess.run([node, str(REPO / "tests" / "js" / "plan04_graders.js"), str(out)],
                          capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_plan04_case_yaml_is_ascii_in_patterns():
    for path in glob.glob(str(REPO / "plugins" / "*" / "evals" / "*" / "*" / "case.yaml")):
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        for g in data["graders"]:
            if g.get("type") == "regex":
                assert g["pattern"].isascii(), f"{path}: {g['name']} has a non-ASCII pattern; use unicode escapes"
