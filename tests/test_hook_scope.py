"""The plugins' hooks act only in projects initialised with /zavisha:init (.zavisha/config.yml).

The plugins are installed at user scope, so every hook runs in every project. Outside an initialised project each
hook exits 0, prints nothing and writes nothing; inside one the same commands still block.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from fakes.project import init_zavisha
from zavisha_core import project

REPO = Path(__file__).resolve().parents[1]
CORE = REPO / "core" / "zavisha_core" / "project.py"
GUARD = REPO / "plugins" / "zavisha" / "scripts" / "guard_hook.py"
SESSION = REPO / "plugins" / "zavisha" / "scripts" / "session_check.py"
TRACKER = REPO / "plugins" / "publish" / "scripts" / "tracker_guard.py"
RAW = [REPO / "plugins" / p / "scripts" / "raw_guard_hook.py" for p in ("analyst", "privacy")]
INLINE_COPIES = (SESSION, TRACKER)  # run with plain python: they keep their own copy of zavisha_active
GIT = shutil.which("git")
needs_git = pytest.mark.skipif(GIT is None, reason="git is not installed")


def _function_source(path: Path, name: str = "zavisha_active") -> str:
    text = path.read_text(encoding="utf-8")
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(text, node)
    raise AssertionError(f"{path.name} has no top-level {name}()")


def _load(path: Path):
    spec = importlib.util.spec_from_file_location(f"scope_{path.parent.parent.name}_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- the helper and its inline copies ---

@pytest.mark.parametrize("path", INLINE_COPIES, ids=lambda p: p.name)
def test_inline_copies_match_core(path):
    assert _function_source(path) == _function_source(CORE)


IMPLEMENTATIONS = [project.zavisha_active] + [_load(p).zavisha_active for p in INLINE_COPIES]


@pytest.fixture(params=IMPLEMENTATIONS, ids=["core", "session_check", "tracker_guard"])
def active(request, monkeypatch):
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    return request.param


def test_not_active_without_config(tmp_path, active):
    assert not active({"cwd": str(tmp_path)})
    (tmp_path / ".zavisha").mkdir()  # a folder alone is not an initialised project
    assert not active({"cwd": str(tmp_path)})


def test_not_active_without_input_or_env(tmp_path, active):
    for data in (None, "garbage", [], {}, {"cwd": 3}, {"cwd": ""}):
        assert not active(data), data


def test_active_in_project_and_its_subfolders(tmp_path, active):
    init_zavisha(tmp_path)
    sub = tmp_path / "a" / "b"
    sub.mkdir(parents=True)
    assert active({"cwd": str(tmp_path)})
    assert active({"cwd": str(sub)})


def test_env_project_counts_with_cwd_outside(tmp_path, active, monkeypatch):
    proj = init_zavisha(tmp_path / "proj")
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj / "src"))  # a subfolder (even a missing one) counts too
    assert active({"cwd": str(outside)})
    assert active(None)  # unreadable input: the env var alone decides


def test_cwd_project_counts_with_env_outside(tmp_path, active, monkeypatch):
    proj = init_zavisha(tmp_path / "proj")
    outside = tmp_path / "outside"
    outside.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(outside))
    assert active({"cwd": str(proj)})
    assert not active({"cwd": str(outside)})
    assert not active(None)


# --- the hooks, run as Claude Code runs them ---

def _git_repo(path: Path) -> Path:
    """A real repository with `main` checked out and a branch `feature`."""
    path.mkdir(parents=True)
    subprocess.run([GIT, "init", "-q", "-b", "main", str(path)], check=True)
    for args in (("commit", "-q", "--allow-empty", "-m", "x"), ("branch", "feature")):
        subprocess.run([GIT, "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                       capture_output=True)
    return path


def _env(project_dir: Path | None) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    if project_dir is not None:
        env["CLAUDE_PROJECT_DIR"] = str(project_dir)
    return env


def _run(script: Path, payload: dict | bytes, cwd: Path, project_dir: Path | None):
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    return subprocess.run([sys.executable, str(script)], input=data, capture_output=True, cwd=cwd,
                          env=_env(project_dir), timeout=120)


def _bash(command: str, cwd: Path) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
            "cwd": str(cwd)}


def _cases(root: Path) -> list[tuple[str, Path, dict | bytes]]:
    """(label, hook script, payload) for commands each hook blocks in an initialised project."""
    attestation = root / "plugins" / "analyst" / "evals" / "adr" / "attestation.yml"
    approve = f'uv run --script "C:/plug/zavisha/scripts/{"approve"}.py" "{root / "knowledge" / "p.md"}" --by "Ann"'
    cases = [
        ("merge on main", GUARD, _bash("git merge feature", root)),
        ("push to main", GUARD, _bash("git push origin HEAD:main", root)),
        ("approval script", GUARD, _bash(approve, root)),
        ("unparseable approval", GUARD, b"{not json " + f"{'approve'}.py".encode()),
        ("write attestation", GUARD, {"tool_name": "Write", "cwd": str(root),
                                      "tool_input": {"file_path": str(attestation), "content": "skill: adr\n"}}),
        ("tracker write", TRACKER, {"hook_event_name": "PreToolUse", "tool_name": "mcp__clickup__clickup_create_task",
                                    "tool_input": {"name": "Story"}, "cwd": str(root)}),
        ("tracker unparseable", TRACKER, b"not json"),
    ]
    for hook in RAW:
        cases.append((f"raw read ({hook.parent.parent.name})", hook,
                      {"tool_name": "Read", "cwd": str(root), "tool_input": {"file_path": "raw/x.pdf"}}))
    return cases


CASE_LABELS = [label for label, _hook, _payload in _cases(Path("x"))]


@needs_git
@pytest.mark.parametrize("label", CASE_LABELS)
def test_hooks_are_silent_in_an_uninitialised_repo(tmp_path, label):
    repo = _git_repo(tmp_path / "repo")
    _label, hook, payload = next(c for c in _cases(repo) if c[0] == label)
    before = sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*") if ".git" not in p.parts)
    for project_dir in (repo, None):  # CLAUDE_PROJECT_DIR set by Claude Code, or missing
        proc = _run(hook, payload, repo, project_dir)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b""), (label, project_dir, proc.stderr)
    assert not (repo / ".zavisha").exists()
    after = sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*") if ".git" not in p.parts)
    assert after == before


@needs_git
@pytest.mark.parametrize("label", CASE_LABELS)
def test_same_commands_block_in_an_initialised_repo(tmp_path, label):
    repo = init_zavisha(_git_repo(tmp_path / "repo"))
    _label, hook, payload = next(c for c in _cases(repo) if c[0] == label)
    proc = _run(hook, payload, repo, repo)
    assert proc.returncode == 2 and proc.stderr, (label, proc.stdout, proc.stderr)


@needs_git
def test_cwd_in_a_subfolder_of_an_initialised_repo_is_active(tmp_path):
    repo = init_zavisha(_git_repo(tmp_path / "repo"))
    sub = repo / "docs" / "notes"
    sub.mkdir(parents=True)
    for hook, payload in ((GUARD, _bash("git merge feature", sub)),
                          (TRACKER, {"tool_name": "mcp__clickup__clickup_create_task", "tool_input": {},
                                     "cwd": str(sub)})):
        proc = _run(hook, payload, sub, None)
        assert proc.returncode == 2 and proc.stderr, (hook.name, proc.stderr)


@needs_git
def test_initialised_project_dir_with_cwd_outside_is_active(tmp_path):
    repo = init_zavisha(_git_repo(tmp_path / "repo"))
    outside = tmp_path / "outside"
    outside.mkdir()
    for hook, payload in ((GUARD, _bash("git merge feature", outside)),
                          (TRACKER, {"tool_name": "mcp__clickup__clickup_create_task", "tool_input": {},
                                     "cwd": str(outside)})):
        proc = _run(hook, payload, outside, repo)
        assert proc.returncode == 2 and proc.stderr, (hook.name, proc.stderr)


@needs_git
def test_session_check_is_silent_in_an_uninitialised_repo(tmp_path):
    repo = _git_repo(tmp_path / "repo")
    for project_dir in (repo, None):
        proc = _run(SESSION, {"hook_event_name": "SessionStart", "cwd": str(repo)}, repo, project_dir)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b"")
    assert not (repo / ".zavisha").exists()
