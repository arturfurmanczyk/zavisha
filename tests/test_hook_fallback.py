"""The PreToolUse guard hooks run on plain `python`, standard library only, and never lock the session out.

uv exits 2 when it cannot start its interpreter (e.g. Windows Smart App Control blocking uv's unsigned managed
Python), and Claude Code reads exit 2 from a PreToolUse hook as a block, so a uv-launched guard locked every tool.
These tests pin: the hooks start with `python`, work without PyYAML, and with no usable library fall back to a
narrow block (approval/release/merge for the zavisha guard, raw/ for the raw guard) and allow everything else.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from fakes.project import init_zavisha
from zavisha_core.guard import FAIL_CLOSED_MARKERS, frontmatter_status

REPO = Path(__file__).resolve().parents[1]
GUARD_HOOK = REPO / "plugins" / "zavisha" / "scripts" / "guard_hook.py"
RAW_HOOKS = [REPO / "plugins" / p / "scripts" / "raw_guard_hook.py" for p in ("analyst", "privacy")]
HOOK_FILES = [REPO / "plugins" / p / "hooks" / "hooks.json" for p in ("zavisha", "analyst", "privacy", "publish")]

APPROVED = """---
layer: product
version: 1
date: 2026-01-01
owner: Ann
review_by: 2026-06-01
status: approved
ai_generated: false
sources: [a]
---
body
"""


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _env(tmp_path: Path, **extra: str) -> dict:
    """An environment whose PYTHONPATH shadows PyYAML with a module that refuses to import."""
    blocker = tmp_path / "_no_yaml"
    blocker.mkdir(exist_ok=True)
    (blocker / "yaml.py").write_text("raise ImportError('PyYAML is not available to hooks')\n", encoding="utf-8")
    return {"PYTHONPATH": str(blocker), "SYSTEMROOT": "C:\\Windows", **extra}


def _run(hook: Path, payload: dict | bytes, cwd: Path, env: dict) -> subprocess.CompletedProcess:
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    return subprocess.run([sys.executable, str(hook)], input=data, capture_output=True, cwd=cwd, env=env,
                          timeout=60)


# --- launch: plain python, no uv ---

@pytest.mark.parametrize("hooks_json", HOOK_FILES, ids=lambda p: p.parent.parent.name)
def test_every_hook_starts_with_plain_python(hooks_json):
    data = json.loads(hooks_json.read_text(encoding="utf-8"))
    commands = [h["command"] for entries in data["hooks"].values() for e in entries for h in e["hooks"]]
    assert commands and all(c.startswith('python "${CLAUDE_PLUGIN_ROOT}/scripts/') for c in commands), commands


@pytest.mark.parametrize("hook", [GUARD_HOOK, *RAW_HOOKS], ids=lambda p: f"{p.parents[1].name}-{p.stem}")
def test_hook_scripts_carry_no_uv_dependencies(hook):
    assert "# /// script" not in hook.read_text(encoding="utf-8")


def test_fallback_markers_match_the_library():
    module = _load(GUARD_HOOK, "guard_hook_under_test")
    assert set(module.FALLBACK_MARKERS) == set(FAIL_CLOSED_MARKERS)


# --- full behaviour without PyYAML ---

def test_guard_hook_blocks_and_allows_without_pyyaml(tmp_path):
    init_zavisha(tmp_path)
    (tmp_path / "knowledge").mkdir()
    approved = tmp_path / "knowledge" / "product.md"
    approved.write_text(APPROVED, encoding="utf-8")
    draft = tmp_path / "knowledge" / "draft.md"
    draft.write_text(APPROVED.replace("status: approved", "status: draft"), encoding="utf-8")
    env = _env(tmp_path, CLAUDE_PROJECT_DIR=str(tmp_path))
    edit = {"tool_name": "Edit", "cwd": str(tmp_path), "tool_input": {"file_path": str(approved), "old_string": "body", "new_string": "x"}}
    proc = _run(GUARD_HOOK, edit, tmp_path, env)
    assert proc.returncode == 2, proc.stderr
    assert b"cannot load" not in proc.stderr
    edit["tool_input"]["file_path"] = str(draft)
    assert _run(GUARD_HOOK, edit, tmp_path, env).returncode == 0
    approve = {"tool_name": "Bash", "cwd": str(tmp_path), "tool_input": {"command": f'python approve.py "{draft}" --by me'}}
    assert _run(GUARD_HOOK, approve, tmp_path, env).returncode == 2


@pytest.mark.parametrize("hook", RAW_HOOKS, ids=lambda p: p.parents[1].name)
def test_raw_guard_hook_blocks_and_allows_without_pyyaml(tmp_path, hook):
    init_zavisha(tmp_path)
    env = _env(tmp_path, CLAUDE_PROJECT_DIR=str(tmp_path))
    read_raw = {"tool_name": "Read", "cwd": str(tmp_path), "tool_input": {"file_path": str(tmp_path / "raw" / "a.txt")}}
    proc = _run(hook, read_raw, tmp_path, env)
    assert proc.returncode == 2 and b"cannot load" not in proc.stderr
    read_src = {"tool_name": "Read", "cwd": str(tmp_path), "tool_input": {"file_path": str(tmp_path / "sources" / "a.md")}}
    assert _run(hook, read_src, tmp_path, env).returncode == 0


# --- no usable library: narrow fail-closed, otherwise allow with the fix on stderr ---

def _without_lib(tmp_path: Path, hook: Path) -> Path:
    copy = tmp_path / "plugin" / "scripts" / hook.name
    copy.parent.mkdir(parents=True)
    shutil.copy(hook, copy)  # no ../lib next to it: the library import fails
    return copy


@pytest.mark.parametrize("tool, tool_input, code", [
    ("Write", {"file_path": "notes.md", "content": "we merge into main tomorrow"}, 0),
    ("Edit", {"file_path": "knowledge/product.md", "old_string": "draft", "new_string": "approved"}, 0),
    ("Bash", {"command": "ls -la"}, 0),
    ("PowerShell", {"command": "Get-ChildItem"}, 0),
    ("Bash", {"command": "uv run --script x/approve.py knowledge/a.md --by me"}, 2),
    ("Bash", {"command": "uv run --script x/skill_attest.py attest"}, 2),
    ("Write", {"file_path": "evals/adr/attestation.yml", "content": "x"}, 2),
    ("Bash", {"command": "git push origin main"}, 2),
    ("Bash", {"command": "gh pr merge 12 --merge --base master"}, 2),
    # AC-5: a flag decision fails closed too
    ("Bash", {"command": 'uv run --script "x/flags.py" decide FLAG-001 --status accepted'}, 2),
    ("Bash", {"command": "python x/flags.py unlink FLAG-001"}, 2),
    ("Bash", {"command": "python 'x/flags.py' decide FLAG-001 --status accepted"}, 2),
    ("Edit", {"file_path": "src/flags.py", "old_string": "a", "new_string": "b"}, 0),
])
def test_guard_hook_fallback(tmp_path, tool, tool_input, code):
    hook = _without_lib(tmp_path, GUARD_HOOK)
    proc = _run(hook, {"tool_name": tool, "cwd": str(tmp_path), "tool_input": tool_input}, tmp_path, _env(tmp_path))
    assert proc.returncode == code, proc.stderr
    err = proc.stderr.decode("utf-8")
    assert "cannot load the vendored library" in err and "Troubleshooting" in err
    assert ("blocking" in err) == (code == 2)


@pytest.mark.parametrize("tool, tool_input, code", [
    ("Read", {"file_path": "C:\\proj\\raw\\a.txt"}, 2),
    ("Read", {"file_path": "/proj/raw/a.txt"}, 2),
    ("Glob", {"pattern": "raw/**"}, 2),
    ("Bash", {"command": "cat raw/a.txt"}, 2),
    ("Read", {"file_path": "/proj/sources/a.md"}, 0),
    ("Read", {"file_path": "/proj/drawings/raw_notes.md"}, 0),
    ("Bash", {"command": "git status"}, 0),
    ("Grep", {"pattern": "TODO", "path": "src"}, 0),
])
def test_raw_guard_hook_fallback(tmp_path, tool, tool_input, code):
    hook = _without_lib(tmp_path, RAW_HOOKS[1])
    proc = _run(hook, {"tool_name": tool, "cwd": str(tmp_path), "tool_input": tool_input}, tmp_path, _env(tmp_path))
    assert proc.returncode == code, proc.stderr
    assert "Troubleshooting" in proc.stderr.decode("utf-8")


@pytest.mark.parametrize("hook", [GUARD_HOOK, RAW_HOOKS[1]], ids=["guard", "raw"])
def test_fallback_on_unparseable_input_allows_plain_text(tmp_path, hook):
    proc = _run(_without_lib(tmp_path, hook), b"not json at all", tmp_path, _env(tmp_path))
    assert proc.returncode == 0


# --- frontmatter_status: the standard-library reader the guard uses instead of PyYAML ---

@pytest.mark.parametrize("line, expected", [
    ("status: approved", "approved"),
    ("status: approved  # ok", "approved"),
    ("status : approved", "approved"),
    ("status: !!str approved", "approved"),
    ('status: "approved"', "approved"),
    ("status: 'approved'", "approved"),
    ("status: >-\n  approved", "approved"),
    ("status: |\n  approved", "approved"),
    ("status:\n  approved", "approved"),
    ("status: draft", "draft"),
    ("status: draft\nstatus: approved", "approved"),
    ("  status: approved", None),
    ("note: status: approved", None),
])
def test_frontmatter_status(line, expected):
    assert frontmatter_status(f"---\nlayer: product\n{line}\nowner: Ann\n---\nbody\n") == expected


@pytest.mark.parametrize("text", ["no frontmatter\nstatus: approved\n", "---\nstatus: approved\n", "", "\ufeff"])
def test_frontmatter_status_without_frontmatter(text):
    assert frontmatter_status(text) is None


def test_frontmatter_status_with_bom():
    assert frontmatter_status("\ufeff---\nstatus: approved\n---\n") == "approved"
