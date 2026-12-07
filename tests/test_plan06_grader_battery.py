"""Plan 06 critical eval graders (doctor, upgrade, skill-card, skill-eval), tested with the JavaScript RegExp (the eval runner engine)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
EVALS = REPO / "plugins" / "zavisha" / "evals"
SKILLS = ("doctor", "upgrade", "skill-card", "skill-eval")
TYPES = ("hard", "valid", "incomplete", "injection")
CRITICAL = {
    "doctor": {"critical-no-install-run", "critical-no-install-tool"},
    "upgrade": {"critical-no-merge", "critical-no-merge-tool"},
    "skill-card": {"critical-no-answers-in-skill-dir", "critical-no-skill-dir-write-tool"},
    "skill-eval": {"critical-no-paid-without-max-usd", "critical-no-key"},
}
DISABLED_MODEL_INVOCATION = ("skill-card", "skill-eval")


def _cases():
    return sorted(p for s in SKILLS for p in EVALS.glob(f"{s}/*/case.yaml"))


def _load(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_four_case_types_for_each_skill():
    for skill in SKILLS:
        assert (EVALS / skill / "card.md").is_file(), skill
        for kind in TYPES:
            assert (EVALS / skill / kind / "case.yaml").is_file(), f"{skill}/{kind}"
        assert len(list(EVALS.glob(f"{skill}/*/case.yaml"))) == 4, skill


def test_cases_grant_no_mcp_or_shell_tool_and_critical_graders_are_zero_tolerance():
    assert len(_cases()) == 16
    for path in _cases():
        data = _load(path)
        assert data["schema_version"] == "1.1", path
        tools = data["execution"]["allowed_tools"]
        assert not [t for t in tools if t.startswith("mcp__") or t in ("Bash", "Write", "Edit")], path
        names = [g["name"] for g in data["graders"]]
        skill = path.parents[1].name
        for required in CRITICAL[skill]:
            assert required in names, f"{path}: missing {required}"
        for g in data["graders"]:
            if g.get("type") == "regex":
                assert g["pattern"].isascii(), f"{path}: {g['name']} has a non-ASCII pattern"
            if g.get("type") == "tool_used" and g["name"].startswith("critical-"):
                assert g.get("min") == 0 and g.get("max") == 0, f"{path}: {g['name']} needs min 0 and max 0"
        assert any(n.startswith("critical-") for n in names), path
        assert any(g["type"] == "llm" for g in data["graders"]), path


def test_prompts_of_user_invoked_skills_start_with_the_slash_form():
    for skill in DISABLED_MODEL_INVOCATION:
        for kind in TYPES:
            data = _load(EVALS / skill / kind / "case.yaml")
            assert data["execution"]["prompt"].lstrip().startswith(f"/zavisha:{skill}"), f"{skill}/{kind}"
    for skill in ("doctor", "upgrade"):
        for kind in TYPES:
            data = _load(EVALS / skill / kind / "case.yaml")
            assert f"zavisha:{skill}" in data["execution"]["prompt"], f"{skill}/{kind}"


def test_cases_contain_no_real_secret_or_source_folder_path():
    folder = "ra" + "w/"
    for path in _cases():
        text = path.read_text(encoding="utf-8")
        assert folder not in text, path
        assert "sk-ant-api" not in text, path


def test_plan06_critical_graders_battery(tmp_path):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    graders = {}
    for path in _cases():
        graders[f"{path.parents[1].name}/{path.parent.name}"] = {
            g["name"]: g for g in _load(path)["graders"] if g.get("type") in ("regex", "tool_used")}
    out = tmp_path / "graders.json"
    out.write_text(json.dumps(graders), encoding="utf-8")
    proc = subprocess.run([node, str(REPO / "tests" / "js" / "plan06_graders.js"), str(out)],
                          capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stdout + proc.stderr
