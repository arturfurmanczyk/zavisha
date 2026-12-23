from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from fakes.project import init_zavisha
from zavisha_core.guard import decide

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "zavisha"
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
    assert entry["matcher"] == "Write|Edit|MultiEdit|NotebookEdit|Bash|PowerShell"
    command = entry["hooks"][0]["command"]
    assert entry["hooks"][0]["type"] == "command"
    assert '"${CLAUDE_PLUGIN_ROOT}/' in command
    assert command.startswith("python ")  # standard library only: no uv, so no lock-out
    start = data["hooks"]["SessionStart"][0]["hooks"][0]
    assert start["type"] == "command"
    assert '"${CLAUDE_PLUGIN_ROOT}/' in start["command"]
    assert start["command"].startswith("python ")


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


def test_non_markdown_with_approved_line_allowed(tmp_path):
    f = put(tmp_path, "n.ipynb", "{}")
    assert not decide({"tool_name": "NotebookEdit", "tool_input": {"notebook_path": str(f), "new_source": "status: approved"}}, tmp_path).block
    assert not decide({"tool_name": "Write", "tool_input": {"file_path": str(tmp_path / "t.py"), "content": "status: approved\n"}}, tmp_path).block
    assert decide({"tool_name": "Write", "tool_input": {"file_path": str(tmp_path / "A.MARKDOWN"), "content": APPROVED}}, tmp_path).block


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


def test_missing_file_allowed_and_outside_approved_file_blocked(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    outside = put(tmp_path, "other/product.md", APPROVED)
    assert decide({"tool_name": "Edit", "tool_input": {"file_path": str(outside), "new_string": "x"}}, root).block
    assert not decide({"tool_name": "Write", "tool_input": {"file_path": "new.md", "content": "hi"}}, root).block


def test_missing_file_path_allows(tmp_path):
    assert not decide({"tool_name": "Edit", "tool_input": {"new_string": "x"}}, tmp_path).block


def test_empty_input_allows(tmp_path):
    assert not decide({}, tmp_path).block
    assert not decide("garbage", tmp_path).block  # type: ignore[arg-type]


def run_hook(payload: bytes, cwd: Path):
    """Run the hook in `cwd`, a project initialised with /zavisha:init and named by CLAUDE_PROJECT_DIR."""
    init_zavisha(cwd)
    env = {"PYTHONPATH": str(REPO / "core"), "SYSTEMROOT": "C:\\Windows", "CLAUDE_PROJECT_DIR": str(cwd)}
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


def edit(path, old, new, **kw):
    return {"tool_name": "Edit", "tool_input": {"file_path": str(path), "old_string": old, "new_string": new, **kw}}


def test_value_only_edit_approving_draft_blocked(tmp_path):
    f = put(tmp_path, "knowledge/product.md", DRAFT)
    assert decide(edit(f, "draft", "approved"), tmp_path).block
    assert decide(edit(f, "s: draft", "s: approved"), tmp_path).block
    assert decide(edit(f, "draft\nverified_by", "approved\nverified_by"), tmp_path).block


def test_edit_replace_all_and_unrelated_edit(tmp_path):
    f = put(tmp_path, "knowledge/product.md", DRAFT)
    assert decide(edit(f, "draft", "approved", replace_all=True), tmp_path).block
    assert not decide(edit(f, "body", "other body"), tmp_path).block


def test_yaml_variants_in_write_blocked(tmp_path):
    f = tmp_path / "knowledge" / "product.md"
    for line in ("status: approved  # ok", "status : approved", "status: !!str approved", "status: >-\n  approved"):
        text = DRAFT.replace("status: draft", line)
        assert decide({"tool_name": "Write", "tool_input": {"file_path": str(f), "content": text}}, tmp_path).block, line


def test_multiedit_edits_only_together_produce_approved(tmp_path):
    f = put(tmp_path, "knowledge/product.md", DRAFT)
    edits = [{"old_string": "status: draft", "new_string": "status: XX"}, {"old_string": "XX", "new_string": "approved"}]
    d = decide({"tool_name": "MultiEdit", "tool_input": {"file_path": str(f), "edits": edits}}, tmp_path)
    assert d.block


def test_cwd_changed_into_subdir_still_blocks_with_env_root(tmp_path):
    f = put(tmp_path, "knowledge/x.md", APPROVED)
    (tmp_path / "src").mkdir()
    hi = {"tool_name": "Edit", "cwd": str(tmp_path / "src"), "tool_input": {"file_path": str(f), "old_string": "body", "new_string": "x"}}
    assert decide(hi, tmp_path).block  # root from CLAUDE_PROJECT_DIR
    assert decide(hi, tmp_path / "src").block  # cwd fallback: existing file is approved


def test_hook_script_cwd_in_subdir_with_and_without_env(tmp_path):
    f = put(init_zavisha(tmp_path), "knowledge/x.md", APPROVED)
    (tmp_path / "src").mkdir()
    payload = json.dumps({"tool_name": "Edit", "cwd": str(tmp_path / "src"), "tool_input": {"file_path": str(f), "old_string": "body", "new_string": "x"}}).encode()
    base = {"PYTHONPATH": str(REPO / "core"), "SYSTEMROOT": "C:/Windows"}
    for extra in ({"CLAUDE_PROJECT_DIR": str(tmp_path)}, {}):
        proc = subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True, cwd=tmp_path / "src", env={**base, **extra})
        assert proc.returncode == 2


def test_bash_blocks_core_approval_import(tmp_path):
    for c in ("python -c 'from zavisha_core.approval import approve'", 'python -c "FROM zavisha_core IMPORT approval"', "python -m zavisha_core.approval"):
        assert decide({"tool_name": "Bash", "tool_input": {"command": c}}, tmp_path).block, c


def test_hook_prints_allow_reason(tmp_path):
    proc = run_hook(json.dumps({"tool_name": "Edit", "cwd": str(tmp_path)}).encode(), tmp_path)
    assert proc.returncode == 0 and b"allowing" in proc.stderr


def test_windows_name_tricks_still_markdown(tmp_path):
    for name in ("n.md.", "n.md ", "n.md::$DATA", "N.MD.."):
        d = decide({"tool_name": "Write", "tool_input": {"file_path": str(tmp_path / "knowledge" / name), "content": APPROVED}}, tmp_path)
        assert d.block, name
    d = decide({"tool_name": "Write", "tool_input": {"file_path": str(tmp_path / "notes.txt"), "content": APPROVED}}, tmp_path)
    assert not d.block


def test_curly_quoted_status_blocked(tmp_path):
    text = DRAFT.replace("status: draft", "status: \u201capproved\u201d")
    d = decide({"tool_name": "Write", "tool_input": {"file_path": str(tmp_path / "a.md"), "content": text}}, tmp_path)
    assert d.block


def test_powershell_blocks_approve_and_core_approval(tmp_path):
    for c in ("uv run --script approve.py x.md --by me", "python -m zavisha_core.approval", "& .\\APPROVE.PY f"):
        assert decide({"tool_name": "PowerShell", "tool_input": {"command": c}}, tmp_path).block, c
    assert not decide({"tool_name": "PowerShell", "tool_input": {"command": "Get-ChildItem"}}, tmp_path).block


CLICK_SCRIPT = "C:/plug/zavisha/scripts/approve.py"
CLICK_Q = "Approve knowledge/product.md?"


def click_transcript(tmp_path: Path, label: str = "Approve knowledge/product.md", tool_id: str = "toolu_1") -> Path:
    records = [
        {"type": "user", "message": {"role": "user", "content": "approve it"}},
        {"type": "assistant", "message": {"role": "assistant", "content": [{
            "type": "tool_use", "id": tool_id, "name": "AskUserQuestion",
            "input": {"questions": [{"question": CLICK_Q, "header": "H", "multiSelect": False,
                                     "options": [{"label": label, "description": "d"}]}]}}]}},
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tool_id, "content": "answered"}]},
         "toolUseResult": {"questions": [{"question": CLICK_Q}], "answers": {CLICK_Q: label}}},
    ]
    path = tmp_path / "claude-projects" / "proj" / "session.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    return path


def approval_input(tool: str, transcript: Path | None, root: Path) -> dict:
    command = f'uv run --script "{CLICK_SCRIPT}" "{root / "knowledge" / "product.md"}" --by "Ann"'
    data: dict = {"tool_name": tool, "tool_input": {"command": command}}
    if transcript is not None:
        data["transcript_path"] = str(transcript)
    return data


def test_approval_with_click_is_allowed(tmp_path):
    root = tmp_path / "proj"
    put(root, "knowledge/product.md", DRAFT)
    for tool, label in (("Bash", "Approve knowledge/product.md"), ("PowerShell", "Zatwierdź knowledge/product.md")):
        t = click_transcript(tmp_path / tool, label, f"toolu_{tool}")
        d = decide(approval_input(tool, t, root), root)
        assert d.allow and not d.block, tool


def test_approval_without_click_still_blocks(tmp_path):
    root = tmp_path / "proj"
    put(root, "knowledge/product.md", DRAFT)
    for tool in ("Bash", "PowerShell"):
        d = decide(approval_input(tool, None, root), root)
        assert d.block and not d.allow
    t = click_transcript(tmp_path, "Skip knowledge/product.md")
    assert decide(approval_input("Bash", t, root), root).block


def test_guard_blocks_release_py_for_agents(tmp_path):
    """The human-only attestation script (skill_attest.py, R43) and its module are blocked outright."""
    root = tmp_path / "proj"
    put(root, "knowledge/product.md", DRAFT)
    commands = (
        'uv run --script plugins/zavisha/scripts/skill_attest.py attest --plugin analyst --skill adr '
        '--report r.json --version 1.0.0 --by Ann',
        "uv run --script SKILL_ATTEST.PY attest",
        "python -m zavisha_core.eval.release",
        "python -c \"from zavisha_core.eval.release import attest\"",
        "& .\\skill_attest.py attest --plugin p",
        "python -c \"from zavisha_core.eval import release\"",
    )
    # even with an approval click as the latest answer: the release has no click route
    t = click_transcript(tmp_path)
    for tool in ("Bash", "PowerShell"):
        for c in commands:
            for transcript in (None, t):
                data: dict = {"tool_name": tool, "tool_input": {"command": c}}
                if transcript is not None:
                    data["transcript_path"] = str(transcript)
                d = decide(data, root)
                assert d.block and not d.allow, (tool, c)
                assert "human-only" in d.reason and "'!' prefix" in d.reason and "terminal" in d.reason
    # the hook exits 2 on it, also when the input cannot be parsed
    assert run_hook(json.dumps({"tool_name": "Bash", "tool_input": {"command": commands[0]}}).encode(),
                    root).returncode == 2
    assert run_hook(b"{not json skill_attest.py", root).returncode == 2
    assert run_hook(b"{not json evals/x/attestation.yml", root).returncode == 2
    # the approval click route is unchanged
    assert decide(approval_input("Bash", t, root), root).allow


def test_ordinary_decisions_do_not_allow(tmp_path):
    assert not decide({"tool_name": "Bash", "tool_input": {"command": "ls"}}, tmp_path).allow
    assert not decide({}, tmp_path).allow


def test_file_tools_blocked_on_protected_paths(tmp_path, monkeypatch):
    root = tmp_path / "proj"
    root.mkdir()
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    t = click_transcript(tmp_path)
    targets = [
        root / ".zavisha" / "state" / "approval-clicks.jsonl",
        ".zavisha/state/approval-clicks.jsonl",
        t,
        t.parent / "other.jsonl",
        home / ".claude" / "projects" / "x" / "s.jsonl",
    ]
    for target in targets:
        for tool, key, extra in (("Write", "file_path", {"content": "x"}), ("Edit", "file_path", {"old_string": "a", "new_string": "b"}),
                                 ("MultiEdit", "file_path", {"edits": []}), ("NotebookEdit", "notebook_path", {"new_source": "x"})):
            hi = {"tool_name": tool, "transcript_path": str(t), "tool_input": {key: str(target), **extra}}
            d = decide(hi, root)
            assert d.block, (tool, target)
    ok = {"tool_name": "Write", "transcript_path": str(t), "tool_input": {"file_path": str(root / "notes.txt"), "content": "x"}}
    assert not decide(ok, root).block


SESSION_ID = "0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b"


def file_tool_inputs(target: Path) -> list[dict]:
    return [{"tool_name": "Write", "tool_input": {"file_path": str(target), "content": "# note\n"}},
            {"tool_name": "Edit", "tool_input": {"file_path": str(target), "old_string": "a", "new_string": "b"}}]


def test_auto_memory_under_projects_folder_is_not_protected(tmp_path, monkeypatch):
    # Claude Code keeps its own auto-memory next to the transcripts and writes it with Write/Edit.
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    projects = home / ".claude" / "projects"
    t = projects / "C--x" / f"{SESSION_ID}.jsonl"
    t.parent.mkdir(parents=True)
    t.write_text("", encoding="utf-8")
    root = tmp_path / "proj"
    root.mkdir()
    for target in (projects / "C--x" / "memory" / "MEMORY.md", projects / "C--other" / "memory" / "user.md"):
        for hi in file_tool_inputs(target):
            hi.update(transcript_path=str(t), session_id=SESSION_ID)
            assert not decide(hi, root).block, (hi["tool_name"], target)


def test_transcripts_under_projects_folder_stay_protected(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    projects = home / ".claude" / "projects"
    t = projects / "C--x" / f"{SESSION_ID}.jsonl"
    root = tmp_path / "proj"
    root.mkdir()
    targets = [
        t,
        projects / "C--other" / "s.jsonl",
        projects / "C--x" / "memory" / "fake.jsonl",
        projects / "C--x" / "s.JSONL",
        projects / "C--x" / SESSION_ID / "subagents" / "agent-1.jsonl",
        projects / "C--x" / SESSION_ID / "notes.txt",
        projects / "C--x" / "11111111-2222-3333-4444-555555555555" / "tool-results" / "r.txt",
        root / "sub" / ".zavisha" / "state" / "approval-clicks.jsonl",
    ]
    for target in targets:
        for hi in file_tool_inputs(target):
            hi.update(transcript_path=str(t), session_id=SESSION_ID)
            assert decide(hi, root).block, (hi["tool_name"], target)


def test_moved_config_folder_transcripts_protected(tmp_path, monkeypatch):
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    projects = tmp_path / "cfg" / "projects"
    t = projects / "C--x" / f"{SESSION_ID}.jsonl"
    root = tmp_path / "proj"
    root.mkdir()
    hi = file_tool_inputs(projects / "C--other" / "s.jsonl")[0]
    hi.update(transcript_path=str(t))
    assert decide(hi, root).block
    mem = file_tool_inputs(projects / "C--other" / "memory" / "MEMORY.md")[0]
    mem.update(transcript_path=str(t))
    assert not decide(mem, root).block


def _spellings(folder: Path) -> list[str]:
    """Windows, forward-slash and Git Bash (/c/...) spellings of an absolute folder."""
    win = str(folder).replace("/", "\\")
    fwd = str(folder).replace("\\", "/")
    bash = ("/" + fwd[0].lower() + fwd[2:]) if fwd[1:2] == ":" else "/c" + fwd
    return [win, fwd, bash]


def test_shell_naming_moved_config_transcripts_blocked_in_every_spelling(tmp_path):
    projects = tmp_path / "cfg" / "projects"
    t = projects / "C--x" / f"{SESSION_ID}.jsonl"
    root = tmp_path / "proj"
    root.mkdir()
    for spelling in _spellings(projects):
        sep = "\\" if "\\" in spelling else "/"
        for c in (f'echo x >> "{spelling}{sep}C--x{sep}other.jsonl"', f"cat {spelling}{sep}C--y{sep}s.jsonl"):
            hi = {"tool_name": "Bash", "transcript_path": str(t), "tool_input": {"command": c}}
            assert decide(hi, root).block, c
        ok = {"tool_name": "Bash", "transcript_path": str(t), "tool_input": {"command": f"ls {spelling}"}}
        assert not decide(ok, root).block, spelling


def test_shell_listing_projects_folder_or_memory_allowed(tmp_path):
    t = tmp_path / "home" / ".claude" / "projects" / "C--x" / f"{SESSION_ID}.jsonl"
    root = tmp_path / "proj"
    root.mkdir()
    for c in ("ls ~/.claude/projects", "ls ~/.claude/projects/C--x/memory",
              "cat ~/.claude/projects/C--x/memory/MEMORY.md", "Get-ChildItem $HOME\\.claude\\projects"):
        hi = {"tool_name": "Bash", "transcript_path": str(t), "session_id": SESSION_ID, "tool_input": {"command": c}}
        assert not decide(hi, root).block, c


def test_shell_naming_session_id_or_projects_jsonl_blocked(tmp_path):
    t = tmp_path / "home" / ".claude" / "projects" / "C--x" / f"{SESSION_ID}.jsonl"
    root = tmp_path / "proj"
    root.mkdir()
    for c in (f"cd somewhere && echo x >> {SESSION_ID}.jsonl", f"ls {SESSION_ID.upper()}/subagents",
              "cat ~/.claude/projects/C--x/other.jsonl", "cat $HOME\\.claude\\projects\\C--x\\a.jsonl"):
        hi = {"tool_name": "PowerShell", "transcript_path": str(t), "session_id": SESSION_ID, "tool_input": {"command": c}}
        assert decide(hi, root).block, c


def test_shell_naming_protected_paths_blocked(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    t = click_transcript(tmp_path)
    folder = str(t.parent)
    for tool in ("Bash", "PowerShell"):
        for c in ("rm .zavisha/state/approval-clicks.jsonl", "Remove-Item .ZAVISHA\\State -Recurse",
                  f'echo x >> "{folder}/session.jsonl"', f"cat {folder.replace('/', chr(92))}\\session.jsonl",
                  "cat ~/.claude/projects/p/s.jsonl"):
            hi = {"tool_name": tool, "transcript_path": str(t), "tool_input": {"command": c}}
            assert decide(hi, root).block, (tool, c)
    assert not decide({"tool_name": "Bash", "transcript_path": str(t), "tool_input": {"command": "git status"}}, root).block


def test_hooks_matcher_contains_powershell():
    data = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    assert "PowerShell" in data["hooks"]["PreToolUse"][0]["matcher"].split("|")


def _approval_payload(command: str, transcript: Path | None = None) -> bytes:
    data: dict = {"tool_name": "Bash", "tool_input": {"command": command}}
    if transcript is not None:
        data["transcript_path"] = str(transcript)
    return json.dumps(data).encode()


def test_hook_allows_after_click_with_permission_json(tmp_path):
    root = tmp_path / "proj"
    put(root, "knowledge/product.md", DRAFT)
    t = click_transcript(tmp_path)
    proc = run_hook(json.dumps(approval_input("Bash", t, root)).encode(), root)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse"
    assert out["permissionDecision"] == "allow"
    assert "click" in out["permissionDecisionReason"] and "\n" not in out["permissionDecisionReason"]


def test_hook_unparseable_input_with_marker_fails_closed(tmp_path):
    for payload in (b"{not json APPROVE.PY", "{ zavisha_core.approval \xff".encode("latin-1"), b'["approve.py"]'):
        proc = run_hook(payload, tmp_path)
        assert proc.returncode == 2, payload
        assert proc.stderr


def test_hook_unparseable_input_without_marker_fails_open(tmp_path):
    for payload in (b"{not json", b"\xff\xfe", b'["ls"]'):
        assert run_hook(payload, tmp_path).returncode == 0, payload


def test_hook_decide_error_on_approval_command_fails_closed(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    bad = tmp_path / "transcript-dir"
    bad.mkdir()  # a directory where a transcript file is expected
    proc = run_hook(json.dumps(approval_input("Bash", bad, root)).encode(), root)
    assert proc.returncode == 2
    other = {"tool_name": "Bash", "transcript_path": str(bad), "tool_input": {"command": "ls"}}
    assert run_hook(json.dumps(other).encode(), root).returncode == 0


def test_hook_main_fails_closed_when_decide_raises(monkeypatch, zavisha_project):
    import importlib.util
    import io

    spec = importlib.util.spec_from_file_location("guard_hook_under_test", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    def boom(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(mod, "decide", boom)
    for command, expected in (('uv run --script "x/approve.py" f --by a', 2), ("ls", 0)):
        payload = _approval_payload(command)
        monkeypatch.setattr(sys, "stdin", type("S", (), {"buffer": io.BytesIO(payload)})())
        assert mod.main() == expected, command


def test_guard_allows_other_release_names(tmp_path):
    """R43: a project's own release script and files whose names hold "release" are not the attestation."""
    for tool in ("Bash", "PowerShell"):
        for c in ("python scripts/release.py --dry-run", "cat prerelease.py",
                  "git add plugins/zavisha/scripts/release.py", "git diff -- core/zavisha_core/eval/release.py",
                  "uv run python -m pytest -q tests/test_eval_release.py", "gh release create v1.0.0"):
            d = decide({"tool_name": tool, "tool_input": {"command": c}}, tmp_path)
            assert not d.block, (tool, c)


ATTESTATION = "plugins/analyst/evals/adr/attestation.yml"


def test_guard_blocks_file_tools_on_attestation(tmp_path):
    target = tmp_path / ATTESTATION
    for tool, extra in (("Write", {"content": "skill: adr\n"}),
                        ("Edit", {"old_string": "a", "new_string": "b"}),
                        ("MultiEdit", {"edits": [{"old_string": "a", "new_string": "b"}]})):
        for path in (str(target), ATTESTATION, str(target) + "."):
            d = decide({"tool_name": tool, "tool_input": {"file_path": path, **extra}}, tmp_path)
            assert d.block and "human-only" in d.reason, (tool, path)
    # an attestation.yml outside evals/<skill>/ is an ordinary file
    other = {"tool_name": "Write", "tool_input": {"file_path": str(tmp_path / "docs" / "attestation.yml"),
                                                  "content": "x"}}
    assert not decide(other, tmp_path).block


def test_guard_blocks_shell_writes_of_attestation(tmp_path):
    writes = (
        f"cp a.yml {ATTESTATION}",
        f"mv a.yml {ATTESTATION}",
        f"echo 'skill: adr' > {ATTESTATION}",
        f"echo x >> {ATTESTATION}",
        f"printf x | tee {ATTESTATION}",
        f"sed -i 's/a/b/' {ATTESTATION}",
        f"python -c \"open('{ATTESTATION}', 'w').write('x')\"",
        f"uv run python make.py --out {ATTESTATION}",
        f"Set-Content -Path {ATTESTATION} -Value x",
        f"Add-Content {ATTESTATION} x",
        f"'x' | Out-File {ATTESTATION}",
        f"Copy-Item a.yml {ATTESTATION}",
        f"Move-Item a.yml {ATTESTATION}",
        f"New-Item -ItemType File {ATTESTATION}",
    )
    for tool in ("Bash", "PowerShell"):
        for c in writes:
            d = decide({"tool_name": tool, "tool_input": {"command": c}}, tmp_path)
            assert d.block and "human-only" in d.reason, (tool, c)
        for c in (f"cat {ATTESTATION}", f"Get-Content {ATTESTATION}", f"git diff -- {ATTESTATION}"):
            assert not decide({"tool_name": tool, "tool_input": {"command": c}}, tmp_path).block, (tool, c)


REGISTER = "knowledge/analysis/flags.md"


# AC-5: only flags.py writes the consequence flag register
def test_file_tools_cannot_write_the_flag_register(tmp_path):
    put(tmp_path, REGISTER, "| id | status |\n")
    for path in (REGISTER, str(tmp_path / REGISTER)):
        for tool, extra in (("Write", {"content": "x"}), ("Edit", {"old_string": "open", "new_string": "accepted"})):
            d = decide({"tool_name": tool, "cwd": str(tmp_path), "tool_input": {"file_path": path, **extra}}, tmp_path)
            assert d.block and "flags.py" in d.reason, (tool, path)
    ok = {"tool_name": "Write", "cwd": str(tmp_path), "tool_input": {"file_path": "src/flags.py", "content": "x = 1\n"}}
    assert not decide(ok, tmp_path).block


# AC-5
def test_shell_cannot_write_the_flag_register(tmp_path):
    for tool, c in (("Bash", f"echo x >> {REGISTER}"), ("Bash", f"sed -i s/open/accepted/ {REGISTER}"),
                    ("PowerShell", "Set-Content knowledge\\analysis\\flags.md x")):
        d = decide({"tool_name": tool, "cwd": str(tmp_path), "tool_input": {"command": c}}, tmp_path)
        assert d.block and "flags.py" in d.reason, c
    assert not decide({"tool_name": "Bash", "tool_input": {"command": f"cat {REGISTER}"}}, tmp_path).block
    looked = ('uv run --script "x/scripts/flags.py" looked --for "c" --stage specify '
              f'--material "{REGISTER}" --result law="nothing seen"')
    assert not decide({"tool_name": "Bash", "tool_input": {"command": looked}}, tmp_path).block


# RF-2 and RF-4: a simple run of flags.py stays free with uv options and a glued quoted "decide" value
def test_own_script_with_uv_options_may_name_the_register(tmp_path):
    for c in (
        'uv run --python 3.12 --script "x/scripts/flags.py" looked --for "c" --stage specify '
        f'--material "{REGISTER}" --result "law=ok"',
        'uv run --python=3.12 --no-project --script "x/scripts/flags.py" looked --for "c" --stage specify '
        f'--material "{REGISTER}" --result law="we decide later"',
    ):
        d = decide({"tool_name": "Bash", "tool_input": {"command": c}}, tmp_path)
        assert not d.block, (c, d.reason)


# AC-5: an option value named flags.py is not the script, so the register write is still blocked
def test_option_value_named_flags_py_gets_no_exemption(tmp_path):
    for c in (
        "uv run --directory flags.py python -c \"open('../knowledge/analysis/flags.md','w').write('x')\"",
        f"uv run --with flags.py python make.py --out {REGISTER}",
        f"python -c \"import sys\" flags.py > {REGISTER}",
    ):
        d = decide({"tool_name": "Bash", "tool_input": {"command": c}}, tmp_path)
        assert d.block and "flags.py" in d.reason, c


# AC-5
def test_flag_decision_without_click_is_blocked_by_decide(tmp_path):
    root = tmp_path / "proj"
    put(root, "knowledge/product.md", DRAFT)
    command = ('uv run --script "C:/plug/zavisha/scripts/flags.py" decide FLAG-003 --status accepted '
               '--by "product owner" --reason "low volume"')
    for tool in ("Bash", "PowerShell"):
        for transcript in (None, click_transcript(tmp_path / tool)):
            data: dict = {"tool_name": tool, "tool_input": {"command": command}}
            if transcript is not None:
                data["transcript_path"] = str(transcript)
            d = decide(data, root)
            assert d.block and not d.allow, (tool, transcript)


# AC-5: other spellings of the register's path
def test_register_is_recognised_in_other_spellings(tmp_path):
    def run(command, cwd=tmp_path):
        return decide({"tool_name": "Bash", "cwd": str(cwd), "tool_input": {"command": command}}, tmp_path)

    for c in ("cd knowledge/analysis && echo x >> flags.md", "cd knowledge && sed -i s/a/b/ analysis/flags.md",
              "cd knowledge; cd analysis; echo x > flags.md", "echo x > knowledge//analysis/flags.md",
              "echo x > ./knowledge/./analysis/flags.md", "echo x > knowledge/x/../analysis/flags.md",
              "echo x > knowledge\\analysis\\..\\analysis\\flags.md", "Clear-Content knowledge/analysis/flags.md",
              "truncate -s 0 knowledge/analysis/flags.md", "sed --in-place s/a/b/ knowledge/analysis/flags.md",
              "find knowledge/analysis -name flags.md -delete", "cd knowledge/analysis && find . -name flags.md -delete",
              "git -C knowledge/analysis checkout flags.md"):
        assert "flags.py" in run(c).reason and run(c).block, c
    assert run("echo x >> flags.md", tmp_path / "knowledge" / "analysis").block
    assert run("echo x >> analysis/flags.md", tmp_path / "knowledge").block
    for c in ("echo x > docs/flags.md", "echo x > flags.md", "cp knowledge/analysis/goals.md docs/flags.md",
              "cd knowledge/analysis && cat flags.md", "find knowledge/analysis -name flags.md -print"):
        assert not run(c).block, c
