"""Tracker write guard: tracker writes go only through the publish plan. No tracker is ever called."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from zavisha_core.publish_apply import arguments_sha
from zavisha_core.tracker_guard import decide

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "publish" / "scripts" / "tracker_guard.py"
HOOKS = REPO / "plugins" / "publish" / "hooks" / "hooks.json"
CLICKUP = "mcp__clickup__clickup_create_task"
JIRA = "mcp__atlassian__createJiraIssue"
ARGS = {"name": "Story", "description": "Text"}
NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def _project(tmp_path: Path, op: dict | str | None = None) -> Path:
    (tmp_path / ".zavisha").mkdir(exist_ok=True)
    (tmp_path / ".zavisha" / "config.yml").write_text("profile: ai-native\n", encoding="utf-8")
    if op is not None:
        runs = tmp_path / ".zavisha" / "publish" / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        text = op if isinstance(op, str) else json.dumps(op)
        (runs / "current-op.json").write_text(text, encoding="utf-8")
    return tmp_path


def _op(tool="clickup_create_task", arguments=ARGS, created=None) -> dict:
    created = created or datetime.now(timezone.utc)
    return {"operation_id": "op-1", "plan_id": "pl-1", "unit_id": "U-1", "tool": tool,
            "arguments_sha": arguments_sha(arguments), "created_at": created.isoformat()}


def _payload(name=CLICKUP, args=ARGS, cwd=None) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": name, "tool_input": args, "cwd": cwd or ""}


def test_write_without_current_op_blocked(tmp_path):
    verdict, reason = decide(_payload(), _project(tmp_path))
    assert verdict == "block" and "run /publish:publish apply; tracker writes go through the plan" in reason


def test_write_with_other_arguments_blocked(tmp_path):
    root = _project(tmp_path, _op())
    verdict, reason = decide(_payload(args={"name": "Other"}), root)
    assert verdict == "block" and "tracker writes go through the plan" in reason


def test_write_with_other_tool_blocked(tmp_path):
    root = _project(tmp_path, _op(tool="clickup_update_task"))
    assert decide(_payload(), root)[0] == "block"


def test_unreadable_current_op_blocks(tmp_path):
    assert decide(_payload(), _project(tmp_path, "{not json"))[0] == "block"
    other = tmp_path / "b"
    other.mkdir()
    assert decide(_payload(), _project(other, "[]"))[0] == "block"


def test_matching_write_asks(tmp_path):
    root = _project(tmp_path, _op())
    verdict, reason = decide(_payload(), root)
    assert verdict == "ask" and reason == "Zavisha publish: op-1 U-1"
    jira_root = tmp_path / "j"
    jira_root.mkdir()
    jira = _project(jira_root, _op(tool="createJiraIssue"))
    assert decide(_payload(JIRA), jira)[0] == "ask"


def test_stale_current_op_blocks(tmp_path):
    old = _project(tmp_path, _op(created=datetime.now(timezone.utc) - timedelta(minutes=31)))
    assert decide(_payload(), old)[0] == "block"
    for i, bad in enumerate(["2026-12-06T12:00:00", "yesterday", None]):  # naive, unparsable, missing
        op = _op()
        if bad is None:
            del op["created_at"]
        else:
            op["created_at"] = bad
        sub = tmp_path / f"s{i}"
        sub.mkdir()
        assert decide(_payload(), _project(sub, op))[0] == "block"


@pytest.mark.parametrize("name", ["mcp__clickup__clickup_delete_task", "mcp__atlassian__deleteJiraIssue",
                                  "mcp__x__clickup_delete_comment"])
def test_delete_always_blocked(tmp_path, name):
    for sub, op in (("a", None), ("b", _op())):
        root = tmp_path / sub
        root.mkdir()
        verdict, reason = decide(_payload(name), _project(root, op))
        assert verdict == "block" and reason == "Zavisha never deletes tracker items"


def test_read_tools_allowed(tmp_path):
    root = _project(tmp_path)
    for name in ("mcp__clickup__clickup_get_task", "mcp__atlassian__getJiraIssue", "mcp__s__clickup_filter_tasks"):
        assert decide(_payload(name, {}), root)[0] == "allow"
    active = tmp_path / "act"
    active.mkdir()
    root = _project(active, _op())
    for name in ("mcp__clickup__clickup_get_task", "mcp__atlassian__searchJiraIssuesUsingJql",
                 "mcp__atlassian__getAccessibleAtlassianResources", "mcp__atlassian__getContentFormatGuide"):
        assert decide(_payload(name, {}), root)[0] == "allow"


def test_non_tracker_tool_allowed(tmp_path):
    assert decide(_payload("Bash", {"command": "ls"}), _project(tmp_path, _op()))[0] == "allow"
    assert decide(_payload("mcp__other__send_message", {}), _project(tmp_path))[0] == "allow"


def test_other_tracker_tool_blocked_during_apply(tmp_path):
    root = _project(tmp_path, _op())
    for name in ("mcp__clickup__clickup_move_task", "mcp__atlassian__transitionJiraIssue",
                 "mcp__atlassian__addCommentToJiraIssue"):
        assert decide(_payload(name, {}), root)[0] == "block"


def test_other_tracker_tool_allowed_outside_apply(tmp_path):
    root = _project(tmp_path)
    for name in ("mcp__clickup__clickup_move_task", "mcp__atlassian__transitionJiraIssue"):
        assert decide(_payload(name, {}), root)[0] == "allow"


def test_non_zavisha_project_allows_everything(tmp_path):
    assert decide(_payload(), tmp_path)[0] == "allow"
    assert decide(_payload("mcp__clickup__clickup_delete_task", {}), tmp_path)[0] == "allow"
    assert decide({"garbage": 1}, tmp_path)[0] == "allow"


def test_malformed_payload_in_zavisha_project_blocks(tmp_path):
    root = _project(tmp_path)
    assert decide({}, root)[0] == "block"
    assert decide({"tool_name": 5}, root)[0] == "block"
    assert decide(_payload(args="x"), root)[0] == "block"


def test_hook_json_matcher_covers_both_trackers():
    data = json.loads(HOOKS.read_text(encoding="utf-8"))
    entry = data["hooks"]["PreToolUse"][0]
    matcher = entry["matcher"]
    for name in (CLICKUP, JIRA, "mcp__x__searchConfluenceUsingCql", "mcp__c__createCompassComponent",
                 "mcp__claude_ai_Atlassian__getAccessibleAtlassianResources"):
        assert re.search(matcher, name), name
    assert not re.search(matcher, "Bash") and not re.search(matcher, "mcp__memory__read")
    hook = entry["hooks"][0]
    assert hook["type"] == "command" and "tracker_guard.py" in hook["command"]
    assert isinstance(hook.get("timeout"), int) and hook.get("onFailure") == "block"


def _run(stdin: str, project: Path):
    env = {"PATH": __import__("os").environ["PATH"], "CLAUDE_PROJECT_DIR": str(project),
           "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")}
    return subprocess.run([sys.executable, str(SCRIPT)], input=stdin.encode("utf-8"), capture_output=True,
                          env=env, timeout=60)


def test_hook_script_end_to_end(tmp_path):
    root = _project(tmp_path, _op())
    ask = _run(json.dumps(_payload()), root)
    assert ask.returncode == 0, ask.stderr
    out = json.loads(ask.stdout)["hookSpecificOutput"]
    assert out == {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                   "permissionDecisionReason": "Zavisha publish: op-1 U-1"}
    blocked = _run(json.dumps(_payload("mcp__clickup__clickup_delete_task", {})), root)
    assert blocked.returncode == 2 and b"never deletes" in blocked.stderr and blocked.stdout == b""
    allowed = _run(json.dumps(_payload("mcp__clickup__clickup_get_task", {})), root)
    assert allowed.returncode == 0 and allowed.stdout == b""
    assert _run("not json", root).returncode == 2
    plain = tmp_path / "plain"
    plain.mkdir()
    free = _run("not json", plain)
    assert free.returncode == 0 and free.stdout == b"" and free.stderr == b""
