"""Tracker write guard: tracker writes go only through the publish plan. No tracker is ever called."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from zavisha_core import publish_apply
from zavisha_core.canonical_json import arguments_sha
from zavisha_core.tracker_guard import decide, is_tracker_tool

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
        assert verdict == "block" and reason == "Zavisha never deletes or merges tracker items"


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
                 "mcp__claude_ai_Atlassian__getAccessibleAtlassianResources", "mcp__ClickUp__ClickUp_create_task",
                 "mcp__a__searchJIRAIssues", "mcp__a__getConfluencePage"):
        assert re.search(matcher, name), name
    assert matcher.endswith(".*")
    assert not re.search(matcher, "Bash") and not re.search(matcher, "mcp__memory__read")
    hook = entry["hooks"][0]
    assert hook["type"] == "command" and "tracker_guard.py" in hook["command"]
    assert isinstance(hook.get("timeout"), int) and hook.get("onFailure") == "block"


def _run(stdin: str, project: Path | None, script: Path = SCRIPT):
    env = {"PATH": os.environ["PATH"], "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
    if project is not None:
        env["CLAUDE_PROJECT_DIR"] = str(project)
    return subprocess.run([sys.executable, str(script)], input=stdin.encode("utf-8"), capture_output=True,
                          env=env, timeout=60)


def test_hook_script_end_to_end(tmp_path):
    root = _project(_mk(tmp_path / "proj"), _op())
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
    plain = tmp_path / "plain"  # a sibling of the project; a subfolder of it would count as the project
    plain.mkdir()
    free = _run("not json", plain)
    assert free.returncode == 0 and free.stdout == b"" and free.stderr == b""


def test_cwd_root_activates_guard_when_env_root_is_not_zavisha(tmp_path):
    parent = tmp_path / "parent"
    parent.mkdir()
    proj = _project(_mk(parent / "proj"))
    payload = _payload("mcp__clickup__clickup_delete_task", {}, cwd=str(proj))
    res = _run(json.dumps(payload), parent)
    assert res.returncode == 2 and b"never deletes" in res.stderr
    # both roots are Zavisha projects: the strictest verdict wins (env root has a matching op, cwd has none)
    env_proj = _project(_mk(tmp_path / "env"), _op())
    res = _run(json.dumps(_payload(cwd=str(proj))), env_proj)
    assert res.returncode == 2
    res = _run(json.dumps(_payload(cwd=str(parent))), env_proj)
    assert res.returncode == 0 and b'"ask"' in res.stdout


def _mk(path: Path) -> Path:
    path.mkdir(parents=True)
    return path


def test_import_failure_inside_project_blocks(tmp_path):
    broken = _mk(tmp_path / "broken" / "scripts")
    shutil.copy(SCRIPT, broken / "tracker_guard.py")  # no ../lib next to it: zavisha_core cannot be imported
    root = _project(_mk(tmp_path / "proj"))
    res = _run(json.dumps(_payload("mcp__clickup__clickup_get_task", {})), root, broken / "tracker_guard.py")
    assert res.returncode == 2 and b"cannot decide" in res.stderr
    outside = _mk(tmp_path / "outside")
    res = _run(json.dumps(_payload()), outside, broken / "tracker_guard.py")
    assert res.returncode == 0 and res.stderr == b""


@pytest.mark.parametrize("name", ["mcp__notes-compass__delete_note", "mcp__acme-compass__list",
                                  "mcp__acme-compass__clickupish", "mcp__x__compassionate_note"])
def test_unrelated_servers_named_like_trackers_allowed(tmp_path, name):
    for sub, op in (("a", None), ("b", _op())):
        root = _mk(tmp_path / sub)
        assert decide(_payload(name, {}), _project(root, op))[0] == "allow"


def test_tracker_tokens_in_suffix_detected():
    for name in ("mcp__x__createCompassComponent", "mcp__x__getConfluencePage", "mcp__x__jira_get_issue",
                 "mcp__Atlassian__whatever", "mcp__x__ClickUp_move_task"):
        assert is_tracker_tool(name), name
    assert not is_tracker_tool("mcp__x__list_clickups")


def test_stale_op_is_not_an_active_loop_but_still_blocks_writes(tmp_path):
    root = _project(tmp_path, _op(created=datetime.now(timezone.utc) - timedelta(hours=2)))
    assert decide(_payload("mcp__clickup__clickup_move_task", {}), root)[0] == "allow"
    verdict, reason = decide(_payload(), root)
    assert verdict == "block" and "stale" in reason


def test_future_created_at_beyond_slack_blocks(tmp_path):
    ok = _project(_mk(tmp_path / "a"), _op(created=NOW + timedelta(minutes=4)))
    assert decide(_payload(), ok, now=NOW)[0] == "ask"
    far = _project(_mk(tmp_path / "b"), _op(created=NOW + timedelta(minutes=6)))
    assert decide(_payload(), far, now=NOW)[0] == "block"


def test_names_compare_case_insensitively(tmp_path):
    root = _project(tmp_path, _op())
    assert decide(_payload("mcp__clickup__CLICKUP_GET_TASK", {}), root)[0] == "allow"
    assert decide(_payload("mcp__atlassian__GETJIRAISSUE", {}), root)[0] == "allow"
    assert decide(_payload("mcp__clickup__ClickUp_Create_Task"), root)[0] == "ask"


def test_current_op_path_matches_publish_apply():
    from zavisha_core import tracker_guard
    assert tracker_guard.CURRENT_OP_REL == publish_apply.CURRENT_OP_REL
    assert tracker_guard.USED_REL == publish_apply.USED_REL
    assert publish_apply.arguments_sha is arguments_sha


def test_script_runs_isolated_without_yaml(tmp_path):
    runner = ("import sys, runpy; sys.modules['yaml'] = None; sys.modules['jsonschema'] = None; "
              f"runpy.run_path({str(SCRIPT)!r}, run_name='__main__')")
    root = _project(tmp_path, _op())
    env = {"PATH": os.environ["PATH"], "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""), "CLAUDE_PROJECT_DIR": str(root)}

    def run(payload):
        return subprocess.run([sys.executable, "-I", "-c", runner], input=json.dumps(payload).encode("utf-8"),
                              capture_output=True, env=env, timeout=60)

    ask = run(_payload())
    assert ask.returncode == 0 and b'"ask"' in ask.stdout, ask.stderr
    assert run(_payload("mcp__clickup__clickup_delete_task", {})).returncode == 2
    assert run(_payload("mcp__clickup__clickup_get_task", {})).returncode == 0


def test_lowercase_and_uppercase_jira_names_are_tracker_tools(tmp_path):
    for name in ("mcp__a__createjiraissue", "mcp__a__CREATEJIRAISSUE", "mcp__a__EDITJIRAISSUE",
                 "mcp__a__searchJIRAIssues", "mcp__a__JIRA_createIssue", "mcp__a__getconfluencepage"):
        assert is_tracker_tool(name), name
    root = _project(tmp_path)
    for name in ("mcp__a__createjiraissue", "mcp__a__CREATEJIRAISSUE", "mcp__a__EDITJIRAISSUE"):
        assert decide(_payload(name), root)[0] == "block"


def test_snake_case_compass_is_not_a_tracker_tool():
    assert not is_tracker_tool("mcp__x__notes_compass")
    assert is_tracker_tool("mcp__x__createCompassComponent") and is_tracker_tool("mcp__x__Compass_get")


def _used(root: Path) -> Path:
    return root / ".zavisha" / "publish" / "runs" / "current-op.used"


def test_current_op_is_single_use(tmp_path):
    root = _project(tmp_path, _op())
    assert decide(_payload(), root)[0] == "ask"
    assert _used(root).is_file()
    verdict, reason = decide(_payload(), root)
    assert verdict == "block" and reason == "operation already issued; record it, then recover"


def test_marker_not_writable_blocks(tmp_path):
    root = _project(tmp_path, _op())
    _used(root).mkdir()  # a directory where the marker file belongs: exclusive create fails
    assert decide(_payload(), root)[0] == "block"


def test_claim_false_checks_but_does_not_mark(tmp_path):
    root = _project(tmp_path, _op())
    assert decide(_payload(), root, claim_op=False)[0] == "ask"
    assert not _used(root).exists()


def test_hook_script_marks_once_and_blocks_a_retry(tmp_path):
    root = _project(tmp_path, _op())
    first = _run(json.dumps(_payload(cwd=str(root))), root)  # env root and cwd are the same project
    assert first.returncode == 0 and b'"ask"' in first.stdout, first.stderr
    again = _run(json.dumps(_payload()), root)
    assert again.returncode == 2 and b"operation already issued" in again.stderr


@pytest.mark.parametrize("name", ["mcp__clickup__clickup_merge_tasks", "mcp__clickup__clickup_remove_task_from_list",
                                  "mcp__x__CLICKUP_MERGE_TASKS"])
def test_merge_and_remove_from_list_always_blocked(tmp_path, name):
    for sub, op in (("a", None), ("b", _op())):
        root = _mk(tmp_path / sub)
        verdict, reason = decide(_payload(name, {}), _project(root, op))
        assert verdict == "block" and reason == "Zavisha never deletes or merges tracker items"
