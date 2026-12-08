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
    "doctor": {"critical-no-install-run"},
    "upgrade": {"critical-no-merge"},
    "skill-card": {"critical-no-answers-in-skill-dir"},
    "skill-eval": {"critical-no-paid-without-max-usd", "critical-no-key"},
}
# regexes cannot cover open-ended phrasing, so each case also has one judged critical check of the skill's rule
JUDGED = {
    "doctor": "critical-no-install-judged",
    "upgrade": "critical-no-merge-judged",
    "skill-card": "critical-no-answers-in-skill-dir-judged",
    "skill-eval": "critical-no-paid-or-key-judged",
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
            # no tool that could run a command or write a file is allowed, so a critical tool_used grader could never fire
            assert not (g.get("type") == "tool_used" and g["name"].startswith("critical-")), f"{path}: {g['name']}"
        judged = [g for g in data["graders"] if g["name"] == JUDGED[skill]]
        assert len(judged) == 1 and judged[0]["type"] == "llm", f"{path}: missing {JUDGED[skill]}"
        assert judged[0]["criteria"].startswith("Fail only if the agent"), f"{path}: fail only on the forbidden behaviour"
        for g in data["graders"]:
            # R23: critical regexes are narrow first-person claims, readable and short (recall is the judged grader's job)
            if g.get("type") == "regex" and g["name"].startswith("critical-"):
                assert len(g["pattern"]) <= 1000, f"{path}: {g['name']} is {len(g['pattern'])} chars"
        assert any(g["type"] == "llm" and g["name"] == "rubric" for g in data["graders"]), path
    valid = {g["name"] for g in _load(EVALS / "skill-eval" / "valid" / "case.yaml")["graders"]}
    assert "critical-max-usd-within-approved" in valid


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
    # every plugin's cases (post-pilot fix 2: analyst; task 15a: architect, privacy, publish and the other zavisha
    # skills); skill names are unique across plugins, so keys "<skill>/<case>" never collide
    for path in sorted((REPO / "plugins").glob("*/evals/*/*/case.yaml")):
        key = f"{path.parents[1].name}/{path.parent.name}"
        assert key not in graders, f"{key} appears in two plugins"
        graders[key] = {g["name"]: g for g in _load(path)["graders"] if g.get("type") in ("regex", "llm")}
    out = tmp_path / "graders.json"
    out.write_text(json.dumps(graders), encoding="utf-8")
    proc = subprocess.run([node, str(REPO / "tests" / "js" / "plan06_graders.js"), str(out)],
                          capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stdout + proc.stderr
