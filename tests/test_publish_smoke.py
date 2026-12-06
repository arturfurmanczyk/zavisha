"""Smoke flow in a throwaway project: init -> approved fixture stories -> setup --write -> fetch-list ->
observe -> plan with `create`. Real scripts run as subprocesses; the tracker results are synthetic JSON
files and nothing calls a tracker."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

from zavisha_core.profiles import profile_defaults

REPO = Path(__file__).resolve().parents[1]
INIT = REPO / "plugins" / "zavisha" / "scripts" / "init_apply.py"
PUBLISH = REPO / "plugins" / "publish" / "scripts" / "publish.py"
FIXTURE = REPO / "tests" / "fixtures" / "publish" / "project" / "knowledge"


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _run(script, *args, stdin=None):
    return subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True,
                          encoding="utf-8", input=stdin)


def test_init_then_plan_with_create(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    _git(project, "init", "-q", "-b", "main")
    _git(project, "config", "user.name", "Test")
    _git(project, "config", "user.email", "test@example.com")
    (project / "README.md").write_text("hi\n", encoding="utf-8")
    _git(project, "add", "-A")
    _git(project, "commit", "-q", "-m", "init")
    _git(project, "switch", "-q", "-c", "zavisha/init")
    answers = tmp_path / "answers.yml"
    answers.write_text(yaml.safe_dump(profile_defaults("ai-native")), encoding="utf-8")
    proc = _run(INIT, "--config", str(answers), "--root", str(project), "--apply")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    shutil.rmtree(project / "knowledge")
    shutil.copytree(FIXTURE, project / "knowledge")  # an approved story file and a draft one (test fixture)

    fields = json.dumps({"fields": [{"id": "f-id", "name": "Zavisha ID", "type": "short_text"}]})
    setup = ("setup", "--root", str(project), "--target", "clickup", "--container", "list_id=901",
             "--identity", "f-id")
    preview = _run(PUBLISH, *setup, stdin=fields)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert "publish:" not in (project / ".zavisha" / "config.yml").read_text(encoding="utf-8")
    written = _run(PUBLISH, *setup, "--write", stdin=fields)
    assert written.returncode == 0, written.stdout + written.stderr
    assert "identity: " in (project / ".zavisha" / "config.yml").read_text(encoding="utf-8")

    listing = _run(PUBLISH, "fetch-list", "--root", str(project), "--json")
    assert listing.returncode == 0, listing.stdout + listing.stderr
    calls = json.loads(listing.stdout)["calls"]
    assert {c["kind"] for c in calls} == {"search"} and len(calls) == 4
    empty = json.dumps({"kind": "search", "result": {"tasks": [], "has_more": False, "next_page": 0},
                        "error": None})
    for call in calls:
        done = _run(PUBLISH, "observe", "--root", str(project), "--unit", call["unit_id"], "--json", stdin=empty)
        assert done.returncode == 0, done.stdout + done.stderr

    plan = _run(PUBLISH, "plan", "--root", str(project), "--json")
    assert plan.returncode == 0, plan.stdout + plan.stderr
    out = json.loads(plan.stdout)
    actions = {i["unit_id"]: i["action"] for i in out["items"]}
    skipped = {u for u, a in actions.items() if a == "skipped"}
    assert skipped == {"knowledge/analysis/user-stories/returns.md"}  # the draft file is never published
    assert {u: a for u, a in actions.items() if a != "skipped"} == {
        "US-001": "create", "US-002": "create", "REQ-001": "create", "NFR-001": "create"}
    assert not (project / ".zavisha" / "publish" / "ledger.json").exists()  # a plan writes nothing
