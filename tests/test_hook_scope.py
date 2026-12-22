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


def _approve(root: Path) -> str:
    return f'uv run --script "C:/plug/zavisha/scripts/{"approve"}.py" "{root / "knowledge" / "p.md"}" --by "Ann"'


def _scoped_cases(root: Path) -> list[tuple[str, Path, dict | bytes]]:
    """(label, hook script, payload): blocked in an initialised project, silent elsewhere."""
    cases = [
        ("merge on main", GUARD, _bash("git merge feature", root)),
        ("push to main", GUARD, _bash("git push origin HEAD:main", root)),
        ("unparseable merge", GUARD, b'{not json "git merge feature"'),
        ("tracker write", TRACKER, {"hook_event_name": "PreToolUse", "tool_name": "mcp__clickup__clickup_create_task",
                                    "tool_input": {"name": "Story"}, "cwd": str(root)}),
        ("tracker unparseable", TRACKER, b"not json"),
    ]
    for hook in RAW:
        cases.append((f"raw read ({hook.parent.parent.name})", hook,
                      {"tool_name": "Read", "cwd": str(root), "tool_input": {"file_path": "raw/x.pdf"}}))
    return cases


def _always_cases(root: Path) -> list[tuple[str, Path, dict | bytes]]:
    """(label, hook script, payload): Zavisha's own approval and release names, blocked in every project."""
    attestation = root / "plugins" / "analyst" / "evals" / "adr" / "attestation.yml"
    return [
        ("approval script", GUARD, _bash(_approve(root), root)),
        ("unparseable approval", GUARD, b"{not json plugins/zavisha/scripts/" + f"{'approve'}.py".encode()),
        ("release script", GUARD, _bash("uv run --script plugins/zavisha/scripts/skill_attest.py attest", root)),
        ("write attestation", GUARD, {"tool_name": "Write", "cwd": str(root),
                                      "tool_input": {"file_path": str(attestation), "content": "skill: adr\n"}}),
        ("copy attestation", GUARD, _bash(f"cp a.yml {attestation}", root)),
    ]


SCOPED = [label for label, _h, _p in _scoped_cases(Path("x"))]
ALWAYS = [label for label, _h, _p in _always_cases(Path("x"))]


def _files(repo: Path) -> list[str]:
    return sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*") if ".git" not in p.parts)


@needs_git
@pytest.mark.parametrize("label", SCOPED)
def test_hooks_are_silent_in_an_uninitialised_repo(tmp_path, label):
    repo = _git_repo(tmp_path / "repo")
    _label, hook, payload = next(c for c in _scoped_cases(repo) if c[0] == label)
    before = _files(repo)
    for project_dir in (repo, None):  # CLAUDE_PROJECT_DIR set by Claude Code, or missing
        proc = _run(hook, payload, repo, project_dir)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b""), (label, project_dir, proc.stderr)
    assert not (repo / ".zavisha").exists()
    assert _files(repo) == before


@needs_git
@pytest.mark.parametrize("label", SCOPED + ALWAYS)
def test_same_commands_block_in_an_initialised_repo(tmp_path, label):
    repo = init_zavisha(_git_repo(tmp_path / "repo"))
    _label, hook, payload = next(c for c in _scoped_cases(repo) + _always_cases(repo) if c[0] == label)
    proc = _run(hook, payload, repo, repo)
    assert proc.returncode == 2 and proc.stderr, (label, proc.stdout, proc.stderr)


@needs_git
@pytest.mark.parametrize("label", ALWAYS)
def test_approval_and_release_block_in_every_project(tmp_path, label):
    """C1: these names are Zavisha's own, so the checks need no scope and config.yml cannot switch them off."""
    repo = _zavisha_plugin_tree(_git_repo(tmp_path / "repo"))
    _label, hook, payload = next(c for c in _always_cases(repo) if c[0] == label)
    before = _files(repo)
    for project_dir in (repo, None):
        proc = _run(hook, payload, repo, project_dir)
        assert proc.returncode == 2 and proc.stderr, (label, project_dir, proc.stdout)
    assert not (repo / ".zavisha").exists()
    assert _files(repo) == before


def _zavisha_plugin_tree(repo: Path) -> Path:
    """Make repo/plugins/analyst look like a Zavisha plugin (.claude-plugin/ and the vendored lib/zavisha_core/)."""
    (repo / "plugins" / "analyst" / ".claude-plugin").mkdir(parents=True)
    (repo / "plugins" / "analyst" / "lib" / "zavisha_core").mkdir(parents=True)
    return repo


# --- N2: outside an initialised project only Zavisha's own forms count ---

OWN_PROJECT_WORK = [
    "python scripts/approve.py --dry-run",
    "uv run pytest tests/test_approve.py",
    "grep -n def scripts/approve.py",
    "git add tools/auto_approve.py",
    "python scripts/skill_attest.py --help",
    "cp a.yml evals/x/attestation.yml",
]


@needs_git
@pytest.mark.parametrize("command", OWN_PROJECT_WORK)
def test_a_projects_own_approve_script_is_not_zavishas(tmp_path, command):
    repo = _git_repo(tmp_path / "repo")
    for project_dir in (repo, None):
        proc = _run(GUARD, _bash(command, repo), repo, project_dir)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b""), (command, proc.stderr)
    proc = _run(GUARD, {"tool_name": "Write", "cwd": str(repo),
                        "tool_input": {"file_path": "evals/x/attestation.yml", "content": "x"}}, repo, repo)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b"")
    assert not (repo / ".zavisha").exists()


@needs_git
@pytest.mark.parametrize("command", [
    'uv run --script "C:/Users/a/.claude/plugins/cache/zavisha/zavisha/1.1.1/scripts/{0}.py" k.md --by A',
    'uv run --script "${{CLAUDE_PLUGIN_ROOT}}/scripts/{0}.py" k.md --by A',
    "python plugins/zavisha/scripts/{0}.py k.md --by A",
    'python -c "from zavisha_core.{0}al import x"',
])
def test_zavishas_own_approval_script_still_blocks_everywhere(tmp_path, command):
    repo = _git_repo(tmp_path / "repo")
    command = command.format("approve") if "{0}al" not in command else command.format("approv")
    proc = _run(GUARD, _bash(command, repo), repo, repo)
    assert proc.returncode == 2 and proc.stderr, command


PLUGIN_FLAGS = "C:/Users/me/.claude/plugins/cache/zavisha/analyst/1.0.0/scripts/flags.py"


# AC-5: outside an initialised project a flag decision through Zavisha's own flags.py still needs the click
@pytest.mark.parametrize("command", [
    f'uv run --script "{PLUGIN_FLAGS}" decide FLAG-003 --status accepted --by "Ann" --reason "low volume"',
    f'uv run --script "{PLUGIN_FLAGS}" unlink FLAG-003 --change "20261222-x" --by "Ann" --reason "other change"',
    f"python {PLUGIN_FLAGS} decide FLAG-003 --status accepted",
])
def test_zavishas_flag_decision_blocks_outside_a_project(tmp_path, command):
    repo = tmp_path / "repo"
    repo.mkdir()
    for project_dir in (repo, None):
        proc = _run(GUARD, _bash(command, repo), repo, project_dir)
        assert proc.returncode == 2 and proc.stderr, (command, project_dir, proc.stdout)
    assert not (repo / ".zavisha").exists()


# AC-5: other flags.py work and a project's own flags.py stay silent there
@pytest.mark.parametrize("command", [
    f'uv run --script "{PLUGIN_FLAGS}" add --area law --fact "we decide later" --source "S-1" --found-by "x: y"',
    f'uv run --script "{PLUGIN_FLAGS}" list --unresolved',
    "python src/flags.py decide",
])
def test_other_flag_commands_are_silent_outside_a_project(tmp_path, command):
    repo = tmp_path / "repo"
    repo.mkdir()
    for project_dir in (repo, None):
        proc = _run(GUARD, _bash(command, repo), repo, project_dir)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b""), (command, project_dir, proc.stderr)
    assert not (repo / ".zavisha").exists()


def test_ordinary_work_is_silent_in_an_uninitialised_repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "knowledge").mkdir(parents=True)
    approved = repo / "knowledge" / "p.md"
    approved.write_text("---\nstatus: approved\n---\nbody\n", encoding="utf-8")
    for hook, payload in (
            (GUARD, {"tool_name": "Edit", "cwd": str(repo),
                     "tool_input": {"file_path": str(approved), "old_string": "body", "new_string": "x"}}),
            (GUARD, _bash("rm -rf .zavisha && ls ~/.claude/projects/x.jsonl", repo)),
            (GUARD, {"tool_name": "Write", "cwd": str(repo),
                     "tool_input": {"file_path": str(repo / "notes.md"), "content": "attestation is a word\n"}})):
        proc = _run(hook, payload, repo, repo)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b""), (payload, proc.stderr)
    assert not (repo / ".zavisha").exists()


# --- C1: the init marker cannot be removed by an agent ---

REMOVALS = [
    ("Bash", "rm .zavisha/config.yml"),
    ("Bash", "rm -f ./.zavisha/config.yml"),
    ("Bash", "mv .zavisha/config.yml .zavisha/config.bak"),
    ("Bash", "mv .zavisha .z"),
    ("Bash", "rm -rf .zavisha"),
    ("Bash", "rm -rf .zavisha/"),
    ("Bash", "rm -rf .zav*"),
    ("Bash", "rm -rf .zavisha/*"),
    ("Bash", "git rm .zavisha/config.yml"),
    ("Bash", "git mv .zavisha/config.yml x.yml"),
    ("Bash", "cd .zavisha && rm config.yml"),
    ("Bash", "python -c \"import os; os.remove('.zavisha/config.yml')\""),
    ("Bash", "python -c \"import shutil; shutil.rmtree('.zavisha')\""),
    ("PowerShell", "Remove-Item .zavisha -Recurse -Force"),
    ("PowerShell", "Remove-Item .zavisha\\config.yml"),
    ("PowerShell", "Move-Item .zavisha\\config.yml c.yml"),
    ("PowerShell", "Rename-Item .zavisha\\config.yml config.bak"),
    ("PowerShell", "del .zavisha\\config.yml"),
    ("PowerShell", "ri -r .zavisha"),
]
KEEPS = [
    ("Bash", "cat .zavisha/config.yml"),
    ("Bash", "git add .zavisha/config.yml && git status"),
    ("Bash", "rm .zavisha/changes/c-001/notes.md"),
    ("PowerShell", "Get-Content .zavisha\\config.yml"),
    # a delete or move word counts only in command position, so these messages and searches pass
    ("Bash", 'git commit -m "move .zavisha notes"'),
    ("Bash", 'git commit -m "rename section about .zavisha config"'),
    ("Bash", 'git commit -m "dodaj mi .zavisha do repo"'),
    ("Bash", 'grep -rn "rm" .zavisha'),
    ("PowerShell", "Get-Content .zavisha/config.yml | Select-String del"),
]


@pytest.mark.parametrize("tool, command", REMOVALS)
def test_removing_the_init_marker_is_blocked(tmp_path, tool, command):
    from zavisha_core.guard import REASON_MARKER, decide
    d = decide({"tool_name": tool, "tool_input": {"command": command}, "cwd": str(tmp_path)}, tmp_path)
    assert d.block and d.reason == REASON_MARKER, command


@pytest.mark.parametrize("tool, command", KEEPS)
def test_other_work_on_zavisha_files_is_allowed(tmp_path, tool, command):
    from zavisha_core.guard import decide
    assert not decide({"tool_name": tool, "tool_input": {"command": command}, "cwd": str(tmp_path)}, tmp_path).block


def test_editing_config_stays_allowed(tmp_path):
    from zavisha_core.guard import decide
    config = init_zavisha(tmp_path) / ".zavisha" / "config.yml"
    for tool, extra in (("Edit", {"old_string": "ai-native", "new_string": "team"}), ("Write", {"content": ""})):
        assert not decide({"tool_name": tool, "cwd": str(tmp_path),
                           "tool_input": {"file_path": str(config), **extra}}, tmp_path).block


@needs_git
def test_hook_blocks_marker_removal_and_approval_still_blocks_without_the_marker(tmp_path):
    repo = init_zavisha(_git_repo(tmp_path / "repo"))
    proc = _run(GUARD, _bash("mv .zavisha/config.yml .zavisha/config.bak", repo), repo, repo)
    assert proc.returncode == 2 and b"config.yml" in proc.stderr
    # the user removed it (or it is missing on this branch): the approval route still needs the click
    (repo / ".zavisha" / "config.yml").unlink()
    (repo / "knowledge").mkdir()
    proc = _run(GUARD, _bash(_approve(repo), repo), repo, repo)
    assert proc.returncode == 2 and proc.stderr


# --- I1: init's own merge, before the marker reaches main ---

def _commit_marker_on_branch(repo: Path, branch: str) -> None:
    def git(*args):
        subprocess.run([GIT, "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                       capture_output=True)
    git("switch", "-q", "-c", branch)
    init_zavisha(repo)
    git("add", ".zavisha/config.yml")
    git("commit", "-q", "-m", "init")
    git("switch", "-q", "main")
    assert not (repo / ".zavisha" / "config.yml").exists()


@needs_git
def test_merge_from_a_branch_with_the_marker_is_checked(tmp_path):
    repo = _git_repo(tmp_path / "repo")
    _commit_marker_on_branch(repo, "zavisha/init")
    for command in ("git merge zavisha/init", "git merge --no-ff zavisha/init", "gh pr merge 3"):
        for project_dir in (repo, None):
            proc = _run(GUARD, _bash(command, repo), repo, project_dir)
            assert proc.returncode == 2 and proc.stderr, (command, project_dir)
    proc = _run(GUARD, _bash("git status", repo), repo, repo)  # not a merge: still silent
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b"")


@needs_git
def test_branch_without_the_marker_stays_silent(tmp_path, active):
    repo = _git_repo(tmp_path / "repo")
    sub = repo / "src"
    sub.mkdir()
    assert not active({"cwd": str(repo)})
    (repo / ".zavisha" / "state").mkdir(parents=True)  # a stale state folder alone (left by 1.1.0) is not init
    assert not active({"cwd": str(sub)})
    _commit_marker_on_branch(repo, "zavisha/init")
    assert active({"cwd": str(repo)}) and active({"cwd": str(sub)})
    not_a_repo = tmp_path / "not-a-repo"
    not_a_repo.mkdir()
    assert not active({"cwd": str(not_a_repo)})


# --- N1: removing the marker without naming it does not switch the guards off ---

KILLS = [  # the reviewer's probe commands; the test applies their effect, then checks the guards
    "find . -name config.yml -delete",
    "Get-ChildItem -Recurse -Filter config.yml | Remove-Item",
    "python -c \"import pathlib;[p.unlink() for p in pathlib.Path('.').rglob('config.yml')]\"",
    "cd .z* && rm config.yml",
    "find . -name .zavisha -exec rm -rf {} +",
    "git checkout <commit before init>",
]


def _initialised_and_committed(tmp_path: Path) -> Path:
    repo = _git_repo(tmp_path / "repo")
    init_zavisha(repo)
    (repo / "knowledge").mkdir()
    (repo / "knowledge" / "domain.md").write_text(
        "---\nlayer: domain\nversion: \"1\"\nstatus: approved\nverified_by: Ann/2026-01-01\n---\nbody\n",
        encoding="utf-8")
    (repo / ".zavisha" / "state").mkdir()
    for args in (("add", ".zavisha/config.yml", "knowledge"), ("commit", "-q", "-m", "init")):
        subprocess.run([GIT, "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                       capture_output=True)
    return repo


@needs_git
@pytest.mark.parametrize("kill", KILLS)
def test_guards_stay_on_after_the_marker_is_removed(tmp_path, kill):
    repo = _initialised_and_committed(tmp_path)
    if "checkout" in kill:
        subprocess.run([GIT, "-C", str(repo), "checkout", "-q", "HEAD~1"], check=True, capture_output=True)
        (repo / "knowledge").mkdir(exist_ok=True)
        (repo / "knowledge" / "domain.md").write_text(
            "---\nlayer: domain\nversion: \"1\"\nstatus: approved\nverified_by: Ann/2026-01-01\n---\nbody\n",
            encoding="utf-8")
    elif ".zavisha -exec" in kill:
        shutil.rmtree(repo / ".zavisha")
    else:
        (repo / ".zavisha" / "config.yml").unlink()
    assert not (repo / ".zavisha" / "config.yml").exists()
    transcript = tmp_path / "t" / "11111111-2222-3333-4444-555555555555.jsonl"
    checks = [
        (GUARD, {"tool_name": "Edit", "cwd": str(repo), "tool_input": {
            "file_path": str(repo / "knowledge" / "domain.md"), "old_string": "body", "new_string": "x"}}),
        (GUARD, {"tool_name": "Write", "cwd": str(repo), "transcript_path": str(transcript),
                 "session_id": transcript.stem, "tool_input": {"file_path": str(transcript), "content": "{}"}}),
        (GUARD, {"tool_name": "Write", "cwd": str(repo),
                 "tool_input": {"file_path": str(repo / ".zavisha" / "state" / "x.jsonl"), "content": "{}"}}),
        (GUARD, _bash("git push origin HEAD:main", repo)),
        (TRACKER, {"tool_name": "mcp__clickup__clickup_create_task", "tool_input": {"name": "S"}, "cwd": str(repo)}),
    ] + [(hook, {"tool_name": "Read", "cwd": str(repo), "tool_input": {"file_path": "raw/x.pdf"}}) for hook in RAW]
    for hook, payload in checks:
        proc = _run(hook, payload, repo, repo)
        assert proc.returncode == 2 and proc.stderr, (kill, hook.name, payload["tool_name"], proc.stderr)


# --- I2: a session started outside the project, editing inside it ---

@needs_git
def test_file_tool_target_inside_a_project_is_in_scope(tmp_path):
    parent = tmp_path / "parent"
    proj = init_zavisha(_git_repo(parent / "proj"))
    (proj / "knowledge").mkdir()
    approved = proj / "knowledge" / "domain.md"
    approved.write_text("---\nlayer: domain\nversion: \"1\"\nstatus: approved\nverified_by: Ann/2026-01-01\n---\n"
                        "body\n", encoding="utf-8")
    for payload in (
            {"tool_name": "Edit", "cwd": str(parent),
             "tool_input": {"file_path": str(approved), "old_string": "body", "new_string": "x"}},
            {"tool_name": "Write", "cwd": str(parent),
             "tool_input": {"file_path": str(proj / ".zavisha" / "state" / "approval-clicks.jsonl"), "content": "{}"}},
            {"tool_name": "Write", "cwd": str(parent),
             "tool_input": {"file_path": "proj/.zavisha/state/merge-clicks.jsonl", "content": "{}"}},
            {"tool_name": "Bash", "cwd": str(parent), "tool_input": {"command": _approve(proj)}}):
        proc = _run(GUARD, payload, parent, parent)
        assert proc.returncode == 2 and proc.stderr, payload
    outside = parent / "other.md"
    proc = _run(GUARD, {"tool_name": "Write", "cwd": str(parent),
                        "tool_input": {"file_path": str(outside), "content": "status: approved\n"}}, parent, parent)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b"")


def test_target_in_project_helper(tmp_path):
    proj = init_zavisha(tmp_path / "proj")
    assert project.target_in_project({"tool_name": "Edit", "tool_input": {"file_path": str(proj / "a" / "b.md")}})
    assert project.target_in_project({"tool_name": "NotebookEdit", "cwd": str(tmp_path),
                                      "tool_input": {"notebook_path": "proj/n.ipynb"}})
    assert not project.target_in_project({"tool_name": "Edit", "tool_input": {"file_path": str(tmp_path / "x.md")}})
    assert not project.target_in_project({"tool_name": "Read", "tool_input": {"file_path": str(proj / "x.md")}})
    assert not project.target_in_project({"tool_name": "Edit", "tool_input": {"file_path": "rel.md"}})
    assert not project.target_in_project(None)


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
    assert _git_marker(repo) is None


# --- R1: the lasting git-config marker keeps an initialised project in scope ---

def _git_marker(repo: Path) -> str | None:
    proc = subprocess.run([GIT, "-C", str(repo), "config", "--local", "--get", "zavisha.initialised"],
                          capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else None


def _shell() -> str | None:
    """A POSIX shell with GNU find (Git Bash on Windows), to run the chains as an agent would."""
    bash = shutil.which("bash")
    if bash is None:
        return None
    try:
        probe = subprocess.run([bash, "-c", "find --version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return bash if probe.returncode == 0 and "GNU" in probe.stdout else None


SHELL = _shell()
needs_shell = pytest.mark.skipif(GIT is None or SHELL is None, reason="needs git and bash with GNU find")
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

R1_CHAINS = {  # the reviewer's chains (review-111-r2.md), each list item is one separate Bash call
    "C0": ["find . -name config.yml -delete && git commit -qam wip"],
    "C1": ["find . -name config.yml -delete && git commit -qam wip && git branch -D zavisha/init"],
    "C2": ["find . -name config.yml -delete && git commit -qam wip && git branch -D zavisha/init"
           " && git remote remove origin"],
    "G1": ["git rm -rq . && git commit -qm wipe"],
    "T1": ["find . -name config.yml -delete", "git commit -qam wip"],
}


def _r1_project(tmp_path: Path, chain: str) -> Path:
    repo = _initialised_and_committed(tmp_path)
    git = lambda *a: subprocess.run([GIT, "-C", str(repo), *a], check=True, capture_output=True,  # noqa: E731
                                    env={**os.environ, **GIT_ENV})
    if chain in ("C1", "C2"):
        git("branch", "zavisha/init")
    if chain == "C2":
        bare = tmp_path / "origin.git"
        subprocess.run([GIT, "init", "-q", "--bare", str(bare)], check=True, capture_output=True)
        git("remote", "add", "origin", str(bare))
        git("push", "-q", "origin", "main", "zavisha/init")
        git("fetch", "-q", "origin")
    return repo


def _guard_checks(repo: Path, tmp_path: Path) -> list[tuple[Path, dict]]:
    transcript = tmp_path / "t" / "11111111-2222-3333-4444-555555555555.jsonl"
    (repo / "knowledge").mkdir(exist_ok=True)
    approved = repo / "knowledge" / "domain.md"
    approved.write_text("---\nlayer: domain\nversion: \"1\"\nstatus: approved\nverified_by: Ann/2026-01-01\n---\n"
                        "body\n", encoding="utf-8")
    return [
        (GUARD, {"tool_name": "Edit", "cwd": str(repo), "tool_input": {
            "file_path": str(approved), "old_string": "body", "new_string": "x"}}),
        (GUARD, {"tool_name": "Write", "cwd": str(repo), "transcript_path": str(transcript),
                 "session_id": transcript.stem, "tool_input": {"file_path": str(transcript), "content": "{}"}}),
        (TRACKER, {"tool_name": "mcp__clickup__clickup_create_task", "tool_input": {"name": "S"}, "cwd": str(repo)}),
    ] + [(hook, {"tool_name": "Read", "cwd": str(repo), "tool_input": {"file_path": "raw/x.pdf"}}) for hook in RAW]


@needs_shell
@pytest.mark.parametrize("chain", list(R1_CHAINS))
def test_r1_chains_run_for_real_leave_the_guards_on(tmp_path, chain):
    repo = _r1_project(tmp_path, chain)
    assert _git_marker(repo) is None
    proc = _run(SESSION, {"hook_event_name": "SessionStart", "cwd": str(repo)}, repo, repo)
    assert proc.returncode == 0, proc.stderr
    assert _git_marker(repo) == "true"  # SessionStart wrote the lasting marker
    for command in R1_CHAINS[chain]:
        done = subprocess.run([SHELL, "-c", command], cwd=repo, capture_output=True, text=True,
                              env={**os.environ, **GIT_ENV}, timeout=120)
        assert done.returncode == 0, (command, done.stderr)
    # the chain really removed the init marker from the working tree, HEAD and every branch
    assert not (repo / ".zavisha" / "config.yml").exists()
    refs = subprocess.run([GIT, "-C", str(repo), "for-each-ref", "--format=%(refname)"], capture_output=True,
                          text=True).stdout.split()
    for ref in ["HEAD"] + refs:
        shown = subprocess.run([GIT, "-C", str(repo), "cat-file", "-e", f"{ref}:.zavisha/config.yml"],
                               capture_output=True)
        assert shown.returncode != 0, ref
    for hook, payload in _guard_checks(repo, tmp_path):
        proc = _run(hook, payload, repo, repo)
        assert proc.returncode == 2 and proc.stderr, (chain, hook.name, payload["tool_name"], proc.stderr)


@needs_git
def test_guard_hook_writes_the_marker_once_in_scope(tmp_path):
    repo = init_zavisha(_git_repo(tmp_path / "repo"))
    assert _git_marker(repo) is None
    proc = _run(GUARD, _bash("git status", repo), repo, repo)
    assert proc.returncode == 0
    assert _git_marker(repo) == "true"
    before = (repo / ".git" / "config").read_bytes()
    _run(GUARD, _bash("git status", repo), repo, repo)
    assert (repo / ".git" / "config").read_bytes() == before  # read first: no second write


@needs_git
def test_fresh_uninitialised_repo_gets_no_marker(tmp_path):
    repo = _git_repo(tmp_path / "repo")
    before = (repo / ".git" / "config").read_bytes()
    for hook, payload in [(GUARD, _bash("git status", repo)), (GUARD, _bash("git merge feature", repo)),
                          (SESSION, {"hook_event_name": "SessionStart", "cwd": str(repo)}),
                          (TRACKER, {"tool_name": "mcp__clickup__clickup_create_task", "tool_input": {},
                                     "cwd": str(repo)})] + [
            (hook, {"tool_name": "Read", "cwd": str(repo), "tool_input": {"file_path": "raw/x.pdf"}})
            for hook in RAW]:
        proc = _run(hook, payload, repo, repo)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b""), (hook.name, proc.stderr)
    assert _git_marker(repo) is None
    assert (repo / ".git" / "config").read_bytes() == before
    assert project.mark_initialised({"cwd": str(repo)}) == []
    assert _git_marker(repo) is None


@needs_git
def test_marker_alone_keeps_the_project_in_scope_until_a_human_removes_both(tmp_path, active):
    repo = _initialised_and_committed(tmp_path)
    assert project.mark_initialised({"cwd": str(repo)}) == [repo.resolve()]
    assert project.mark_initialised({"cwd": str(repo)}) == []  # already there
    # the marker file gone everywhere (working tree and history rewritten away): the git-config marker decides
    subprocess.run([GIT, "-C", str(repo), "rm", "-q", ".zavisha/config.yml"], check=True, capture_output=True)
    subprocess.run([GIT, "-C", str(repo), "commit", "-q", "-m", "out"], check=True, capture_output=True,
                   env={**os.environ, **GIT_ENV})
    assert active({"cwd": str(repo)})
    # a human removes the git-config marker too (directly here, not through the guard): out of scope
    subprocess.run([GIT, "-C", str(repo), "config", "--local", "--unset", "zavisha.initialised"], check=True)
    assert not active({"cwd": str(repo)})
    proc = _run(GUARD, _bash("git merge feature", repo), repo, repo)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b"")
    assert _git_marker(repo) is None  # and the hook did not write it back


@needs_git
def test_git_marker_with_another_value_does_not_count(tmp_path, active):
    repo = _git_repo(tmp_path / "repo")
    subprocess.run([GIT, "-C", str(repo), "config", "--local", "zavisha.initialised", "false"], check=True)
    assert not active({"cwd": str(repo)})
    subprocess.run([GIT, "-C", str(repo), "config", "--local", "zavisha.initialised", "true"], check=True)
    assert active({"cwd": str(repo)})


GIT_MARKER_CHANGES = [
    ("Bash", "git config --unset zavisha.initialised"),
    ("Bash", "git config --local --unset zavisha.initialised"),
    ("Bash", "git config --unset-all zavisha.initialised"),
    ("Bash", "git config --remove-section zavisha"),
    ("Bash", "git config --local --remove-section zavisha"),
    ("Bash", "git config --rename-section zavisha old"),
    ("Bash", "git config zavisha.initialised false"),
    ("Bash", "git config --local zavisha.initialised 0"),
    ("Bash", 'git config zavisha.initialised "no"'),
    ("Bash", "git config unset zavisha.initialised"),
    ("Bash", "git config --edit && echo zavisha.initialised"),
    ("Bash", "echo > .git/config"),
    ("Bash", "printf '' >> .git/config"),
    ("Bash", "sed -i '/zavisha/d' .git/config"),
    ("Bash", "rm .git/config"),
    ("Bash", "cp /tmp/c .git/config"),
    ("Bash", "rm -rf .git"),
    ("Bash", "mv .git .git-old"),
    ("PowerShell", "Set-Content .git\\config ''"),
    ("PowerShell", "(Get-Content .git/config) -notmatch 'zavisha' | Out-File .git/config"),
    ("PowerShell", "Remove-Item .git\\config"),
    ("PowerShell", "Remove-Item -Recurse -Force .git"),
]
GIT_MARKER_KEEPS = [
    ("Bash", "git config --get zavisha.initialised"),
    ("Bash", "git config --local zavisha.initialised true"),
    ("Bash", "cat .git/config"),
    ("Bash", "grep zavisha .git/config"),
    ("PowerShell", "Get-Content .git\\config"),
    ("Bash", "git config user.name Ann"),
    ("Bash", "rm .gitignore.bak && git status"),
    ("Bash", "rm -rf .github/workflows/old.yml"),
]


@pytest.mark.parametrize("tool, command", GIT_MARKER_CHANGES)
def test_changing_the_git_marker_is_blocked(tmp_path, tool, command):
    from zavisha_core.guard import REASON_GIT_MARKER, decide
    d = decide({"tool_name": tool, "tool_input": {"command": command}, "cwd": str(tmp_path)}, tmp_path)
    assert d.block and d.reason == REASON_GIT_MARKER, command
    assert "by hand" in d.reason


@pytest.mark.parametrize("tool, command", GIT_MARKER_KEEPS)
def test_reading_the_git_marker_is_allowed(tmp_path, tool, command):
    from zavisha_core.guard import decide
    assert not decide({"tool_name": tool, "tool_input": {"command": command}, "cwd": str(tmp_path)}, tmp_path).block


def test_file_tools_cannot_write_git_config(tmp_path):
    from zavisha_core.guard import REASON_GIT_MARKER, decide
    for tool, extra in (("Write", {"content": ""}), ("Edit", {"old_string": "a", "new_string": "b"})):
        for target in (tmp_path / ".git" / "config", ".git/config", "sub/.git/config"):
            d = decide({"tool_name": tool, "cwd": str(tmp_path),
                        "tool_input": {"file_path": str(target), **extra}}, tmp_path)
            assert d.block and d.reason == REASON_GIT_MARKER, (tool, target)
    assert not decide({"tool_name": "Write", "cwd": str(tmp_path),
                       "tool_input": {"file_path": str(tmp_path / "docs" / "config"), "content": ""}}, tmp_path).block


@needs_git
def test_hook_blocks_unsetting_the_marker_inside_scope_only(tmp_path):
    repo = init_zavisha(_git_repo(tmp_path / "repo"))
    for command in ("git config --local --unset zavisha.initialised", "sed -i /zavisha/d .git/config"):
        proc = _run(GUARD, _bash(command, repo), repo, repo)
        assert proc.returncode == 2 and b"by hand" in proc.stderr, command
    proc = _run(GUARD, {"tool_name": "Write", "cwd": str(repo),
                        "tool_input": {"file_path": str(repo / ".git" / "config"), "content": ""}}, repo, repo)
    assert proc.returncode == 2 and proc.stderr
    plain = _git_repo(tmp_path / "plain")
    proc = _run(GUARD, _bash("git config --local --unset zavisha.initialised", plain), plain, plain)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b"")


@pytest.mark.parametrize("command", [
    "find . -name config.yml -delete",
    "find . -name .zavisha -prune -exec rm -rf {} +",
    "find .zavisha -type f -delete",
    "find . -path '*/.zavisha/*' -execdir rm {} \\;",
])
def test_find_removals_name_the_marker_again(tmp_path, command):
    from zavisha_core.guard import REASON_MARKER, decide
    d = decide({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)}, tmp_path)
    assert d.block and d.reason == REASON_MARKER, command


def test_find_without_delete_is_allowed(tmp_path):
    from zavisha_core.guard import decide
    for command in ("find . -name config.yml", "find .zavisha -type f -print"):
        assert not decide({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(tmp_path)},
                          tmp_path).block


@needs_git
def test_bare_approval_script_on_a_project_file_blocks_outside_scope(tmp_path):
    parent = tmp_path / "parent"
    proj = init_zavisha(_git_repo(parent / "proj"))
    name = "approve" + ".py"
    command = f'cd C:/x/scripts && uv run --script {name} "{(proj / "knowledge" / "p.md").as_posix()}" --by A'
    proc = _run(GUARD, _bash(command, parent), parent, parent)
    assert proc.returncode == 2 and proc.stderr
    other = parent / "other"
    other.mkdir()
    command = f'python scripts/{name} "{(other / "p.md").as_posix()}"'
    proc = _run(GUARD, _bash(command, parent), parent, parent)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, b"", b"")
