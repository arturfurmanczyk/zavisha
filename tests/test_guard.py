from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from atelier_core.guard import decide

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "atelier"
HOOK = PLUGIN / "scripts" / "guard_hook.py"

APPROVED = """---
layer: product
version: "0.2"
date: 2026-01-01
owner: Ann
review_by: 2026-07-01
status: approved
verified_by: Ann/2026-02-01
ai_generated: false
sources: [a]
---
body
"""
DRAFT = APPROVED.replace("status: approved", "status: draft")


def put(root: Path, name: str, text: str) -> Path:
    p = root / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def test_hooks_json_quotes_plugin_root():
    data = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    entry = data["hooks"]["PreToolUse"][0]
    assert entry["matcher"] == "Write|Edit|MultiEdit|NotebookEdit|Bash"
    command = entry["hooks"][0]["command"]
    assert entry["hooks"][0]["type"] == "command"
    assert '"${CLAUDE_PLUGIN_ROOT}/' in command
    assert command.startswith("uv run --script ")


def test_blocks_edit_of_approved_file(tmp_path):
    f = put(tmp_path, "knowledge/product.md", APPROVED)
    d = decide({"tool_name": "Edit", "tool_input": {"file_path": str(f), "new_string": "x"}}, tmp_path)
    assert d.block
    assert "new draft" in d.reason


def test_blocks_relative_path_edit_of_approved_file(tmp_path):
    put(tmp_path, "knowledge/product.md", APPROVED)
    d = decide({"tool_name": "Edit", "tool_input": {"file_path": "knowledge/product.md", "new_string": "x"}}, tmp_path)
    assert d.block


def test_blocks_write_setting_status_approved(tmp_path):
    f = put(tmp_path, "knowledge/product.md", DRAFT)
    d = decide({"tool_name": "Write", "tool_input": {"file_path": str(f), "content": APPROVED}}, tmp_path)
    assert d.block


def test_blocks_edit_new_string_setting_approved(tmp_path):
    f = put(tmp_path, "knowledge/product.md", DRAFT)
    d = decide({"tool_name": "Edit", "tool_input": {"file_path": str(f), "new_string": "status: 'approved'"}}, tmp_path)
    assert d.block


def test_blocks_notebook_edit_with_approved(tmp_path):
    f = put(tmp_path, "n.ipynb", "{}")
    d = decide({"tool_name": "NotebookEdit", "tool_input": {"notebook_path": str(f), "new_source": "status: approved"}}, tmp_path)
    assert d.block


def test_blocks_multiedit_with_approved_in_any_edit(tmp_path):
    f = put(tmp_path, "knowledge/product.md", DRAFT)
    edits = [{"old_string": "a", "new_string": "b"}, {"old_string": "c", "new_string": "  status: approved  "}]
    d = decide({"tool_name": "MultiEdit", "tool_input": {"file_path": str(f), "edits": edits}}, tmp_path)
    assert d.block


def test_blocks_bash_calling_approve_script(tmp_path):
    d = decide({"tool_name": "Bash", "tool_input": {"command": "uv run --script x/APPROVE.PY f --by me"}}, tmp_path)
    assert d.block
    d = decide({"tool_name": "Bash", "tool_input": {"command": "ls"}}, tmp_path)
    assert not d.block


def test_allows_read_tool(tmp_path):
    f = put(tmp_path, "knowledge/product.md", APPROVED)
    assert not decide({"tool_name": "Read", "tool_input": {"file_path": str(f)}}, tmp_path).block


def test_allows_edit_of_draft(tmp_path):
    f = put(tmp_path, "knowledge/product.md", DRAFT)
    assert not decide({"tool_name": "Edit", "tool_input": {"file_path": str(f), "new_string": "hello"}}, tmp_path).block


def test_allows_edit_of_unparseable_file(tmp_path):
    f = put(tmp_path, "notes.md", "no frontmatter\nstatus: approved\n")
    assert not decide({"tool_name": "Edit", "tool_input": {"file_path": str(f), "new_string": "hello"}}, tmp_path).block


def test_allows_file_outside_project_and_missing_file(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    outside = put(tmp_path, "other/product.md", APPROVED)
    assert not decide({"tool_name": "Edit", "tool_input": {"file_path": str(outside), "new_string": "x"}}, root).block
    assert not decide({"tool_name": "Write", "tool_input": {"file_path": "new.md", "content": "hi"}}, root).block


def test_missing_file_path_allows(tmp_path):
    assert not decide({"tool_name": "Edit", "tool_input": {"new_string": "x"}}, tmp_path).block


def test_empty_input_allows(tmp_path):
    assert not decide({}, tmp_path).block
    assert not decide("garbage", tmp_path).block  # type: ignore[arg-type]


def run_hook(payload: bytes, cwd: Path):
    env = {"PYTHONPATH": str(REPO / "core"), "SYSTEMROOT": "C:\\Windows"}
    return subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True, cwd=cwd, env=env)


def test_hook_script_exit_code_2_on_block(tmp_path):
    f = put(tmp_path, "knowledge/product.md", APPROVED)
    payload = json.dumps({"tool_name": "Edit", "cwd": str(tmp_path), "tool_input": {"file_path": str(f), "new_string": "x"}})
    proc = run_hook(payload.encode("utf-8"), tmp_path)
    assert proc.returncode == 2
    assert b"new draft" in proc.stderr


def test_hook_script_allows_with_exit_0(tmp_path):
    payload = json.dumps({"tool_name": "Read", "cwd": str(tmp_path), "tool_input": {"file_path": "x"}})
    assert run_hook(payload.encode("utf-8"), tmp_path).returncode == 0


def test_hook_script_bad_input_exits_0_with_reason(tmp_path):
    for payload in (b"", b"not json", b"[1]"):
        proc = run_hook(payload, tmp_path)
        assert proc.returncode == 0
        assert proc.stderr


def test_hook_works_with_spaces_and_polish_characters(tmp_path):
    root = tmp_path / "Pulpit ąę" / "proj"
    f = put(root, "knowledge/produkt żółć.md", APPROVED)
    payload = json.dumps({"tool_name": "Write", "cwd": str(root), "tool_input": {"file_path": str(f), "content": "x"}}, ensure_ascii=False)
    proc = run_hook(payload.encode("utf-8"), tmp_path)
    assert proc.returncode == 2
    payload = json.dumps({"tool_name": "Edit", "cwd": str(root), "tool_input": {"file_path": "knowledge/produkt żółć.md", "new_string": "x"}}, ensure_ascii=True)
    assert run_hook(payload.encode("utf-8"), tmp_path).returncode == 2
