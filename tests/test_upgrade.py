"""upgrade: diff preview of managed files against the plugin templates; apply is all or nothing."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

from zavisha_core import doctor, scaffold
from zavisha_core.profiles import profile_defaults
from zavisha_core.results import CheckStatus, exit_code
from zavisha_core.scaffold import apply_changes, plan_init
from zavisha_core.upgrade import plan_upgrade, render_diff

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "zavisha" / "templates"
SPEC = importlib.util.spec_from_file_location("upgrade_cli", REPO / "plugins/zavisha/scripts/upgrade.py")
upgrade_cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(upgrade_cli)

USER_TEXT = "# My project\n\nUser notes that must survive.\n"


def _snapshot(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and ".git" not in p.relative_to(root).parts}


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _by_path(changes):
    return {c.path.as_posix(): c for c in changes}


@pytest.fixture
def project(tmp_path):
    """An initialised project whose managed files are stale and whose CLAUDE.md has user text around the block."""
    root = tmp_path / "proj"
    root.mkdir()
    results = apply_changes(root, plan_init(root, profile_defaults("ai-native"), TEMPLATES))
    assert all(r.status is CheckStatus.PASSED for r in results), results
    md = (root / "CLAUDE.md").read_text(encoding="utf-8")
    begin, end = scaffold.MD_BEGIN, scaffold.MD_END
    stale = md[: md.index(begin)] + f"{begin}\nOLD BLOCK TEXT\n{end}" + md[md.index(end) + len(end):]
    (root / "CLAUDE.md").write_text(USER_TEXT + "\n" + stale + "\nTail by user.\n", encoding="utf-8", newline="")
    gi = (root / ".gitignore").read_text(encoding="utf-8")
    (root / ".gitignore").write_text("# zavisha:begin\nstale/\n# zavisha:end\n" + gi.split("# zavisha:end")[1],
                                     encoding="utf-8", newline="")
    return root


def _commit_on(root: Path, branch: str) -> None:
    _git(root, "init", "-q", "-b", branch)
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")


def test_preview_writes_nothing(project, capsys):
    before = _snapshot(project)
    changes, notes = plan_upgrade(project, TEMPLATES)
    assert {"CLAUDE.md", ".gitignore"} <= {c.path.as_posix() for c in changes if c.action == "update"}
    diff = render_diff(project, changes)
    assert "-OLD BLOCK TEXT" in diff and "--- a/CLAUDE.md" in diff and "+++ b/CLAUDE.md" in diff
    assert upgrade_cli.main(["--root", str(project)]) == 0
    out = capsys.readouterr().out
    assert "OLD BLOCK TEXT" in out and "No changes" not in out
    assert _snapshot(project) == before


def test_updates_managed_block_only(project):
    _commit_on(project, "work")
    assert upgrade_cli.main(["--root", str(project), "--apply"]) == 0
    md = (project / "CLAUDE.md").read_text(encoding="utf-8")
    assert "OLD BLOCK TEXT" not in md
    assert md.startswith(USER_TEXT) and md.endswith("\nTail by user.\n")
    assert md.count(scaffold.MD_BEGIN) == 1
    assert plan_upgrade(project, TEMPLATES)[0] == []  # now up to date


def test_settings_keys_are_merged_not_replaced(project):
    path = project / ".claude" / "settings.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["permissions"]["deny"] = [r for r in data["permissions"]["deny"] if not r.startswith("Read(")]
    data["env"] = {"KEEP": "1"}
    path.write_text(json.dumps(data), encoding="utf-8")
    changes, _ = plan_upgrade(project, TEMPLATES)
    new = json.loads(_by_path(changes)[".claude/settings.json"].content)
    assert any(r.startswith("Read(") for r in new["permissions"]["deny"]) and new["env"] == {"KEEP": "1"}


def test_upgrade_removes_retired_approval_rules(project):
    path = project / ".claude" / "settings.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["permissions"]["deny"] = ["Bash(*approve.py*)", "PowerShell(*approve.py*)", "Bash(rm *)", "Read(raw/**)"]
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    changes, _ = plan_upgrade(project, TEMPLATES)
    change = _by_path(changes)[".claude/settings.json"]
    assert change.action == "update"
    assert json.loads(change.content)["permissions"]["deny"] == ["Bash(rm *)", "Read(raw/**)"]
    diff = render_diff(project, changes)
    removed = [ln for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---")]
    assert any("Bash(*approve.py*)" in ln for ln in removed)
    assert any("PowerShell(*approve.py*)" in ln for ln in removed)
    assert not any("approve.py" in ln for ln in diff.splitlines() if ln.startswith("+"))


def test_user_modified_agent_skipped(project):
    agent = project / ".claude" / "agents" / "zavisha-implementer.md"
    agent.write_text("---\nname: zavisha-implementer\nmodel: haiku\n---\nMy own agent.\n", encoding="utf-8")
    managed = project / ".claude" / "agents" / "zavisha-task-reviewer.md"
    managed.write_text(managed.read_text(encoding="utf-8").replace("model: sonnet", "model: haiku"), encoding="utf-8")
    changes, _ = plan_upgrade(project, TEMPLATES)
    by = _by_path(changes)
    skipped = by[".claude/agents/zavisha-implementer.md"]
    assert skipped.action == "skip" and "zavisha-managed" in skipped.reason and skipped.content is None
    assert by[".claude/agents/zavisha-task-reviewer.md"].action == "update"
    assert "My own agent" not in render_diff(project, changes)


def test_knowledge_never_changed_section_suggested(project):
    domain = project / "knowledge" / "domain.md"
    domain.write_text(domain.read_text(encoding="utf-8").replace("<!-- section: roles -->", ""), encoding="utf-8")
    before = domain.read_bytes()
    changes, notes = plan_upgrade(project, TEMPLATES)
    assert not [c for c in changes if c.path.parts[0] == "knowledge"]
    hits = [r for r in notes if r.check_id == "upgrade.knowledge-section"]
    assert len(hits) == 1 and hits[0].status is CheckStatus.UNVERIFIED
    assert "'roles'" in hits[0].message and hits[0].location == "knowledge/domain.md"
    _commit_on(project, "work")
    upgrade_cli.main(["--root", str(project), "--apply"])
    assert domain.read_bytes() == before


def _git_out(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def test_apply_on_main_creates_branch(project):
    _commit_on(project, "main")
    main_sha = _git_out(project, "rev-parse", "main")
    assert upgrade_cli.main(["--root", str(project), "--apply"]) == 0
    assert _git_out(project, "branch", "--show-current") == "zavisha/upgrade"
    assert "OLD BLOCK TEXT" not in (project / "CLAUDE.md").read_text(encoding="utf-8")
    assert _git_out(project, "rev-parse", "main") == main_sha


def test_apply_ignores_files_it_does_not_write(project, capsys):
    _commit_on(project, "work")
    note = project / "docs" / "notes" / "a.md"
    note.parent.mkdir(parents=True)
    note.write_bytes(b"my notes\n")
    assert upgrade_cli.main(["--root", str(project), "--apply"]) == 0
    assert "left untouched: docs/notes/a.md" in capsys.readouterr().out
    assert note.read_bytes() == b"my notes\n"


def test_apply_refuses_dirty_managed_file(project, capsys):
    _commit_on(project, "work")
    with (project / "CLAUDE.md").open("a", encoding="utf-8", newline="") as f:
        f.write("one more line\n")
    before = _snapshot(project)
    assert upgrade_cli.main(["--root", str(project), "--apply"]) == 1
    out = capsys.readouterr().out
    assert "CLAUDE.md" in out and "upgrade.preflight.clean" in out
    assert _snapshot(project) == before


def test_preview_shows_before_writing(project, capsys):
    _commit_on(project, "main")
    assert upgrade_cli.main(["--root", str(project)]) == 0
    out = capsys.readouterr().out
    assert "Before writing:" in out and "branch 'zavisha/upgrade' is created before writing" in out


def test_repeat_apply_from_main_uses_next_branch_name(project, capsys):
    _commit_on(project, "main")
    stale = (project / "CLAUDE.md").read_text(encoding="utf-8")
    assert upgrade_cli.main(["--root", str(project), "--apply"]) == 0
    assert _git_out(project, "branch", "--show-current") == "zavisha/upgrade"
    _git(project, "add", "-A")
    _git(project, "commit", "-q", "-m", "upgrade")
    _git(project, "switch", "-q", "main")
    (project / "CLAUDE.md").write_text(stale.replace("OLD BLOCK TEXT", "OLDER BLOCK TEXT"), encoding="utf-8",
                                       newline="")
    _git(project, "commit", "-q", "-am", "stale again")
    capsys.readouterr()
    assert upgrade_cli.main(["--root", str(project)]) == 0
    assert "branch 'zavisha/upgrade-2' is created before writing" in capsys.readouterr().out
    assert upgrade_cli.main(["--root", str(project), "--apply"]) == 0
    assert _git_out(project, "branch", "--show-current") == "zavisha/upgrade-2"
    assert "OLDER BLOCK TEXT" not in (project / "CLAUDE.md").read_text(encoding="utf-8")


def test_apply_all_or_nothing(project, monkeypatch, capsys):
    _commit_on(project, "work")
    before = _snapshot(project)
    real, calls = os.replace, []

    def flaky(src, dst):
        calls.append(dst)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(src, dst)

    monkeypatch.setattr(scaffold.os, "replace", flaky)
    code = upgrade_cli.main(["--root", str(project), "--apply"])
    assert code == 2 and len(calls) >= 2
    out = capsys.readouterr().out
    assert "rolled back" in out and "upgrade.write" in out and "init." not in out
    assert _snapshot(project) == before
    assert not list(project.rglob("*.zavisha-tmp"))


def test_no_config_error(tmp_path, capsys):
    changes, notes = plan_upgrade(tmp_path, TEMPLATES)
    assert changes == [] and len(notes) == 1
    assert notes[0].status is CheckStatus.ERROR and "run /zavisha:init first" in notes[0].message
    assert upgrade_cli.main(["--root", str(tmp_path)]) == 2
    out = capsys.readouterr().out
    assert "run /zavisha:init first" in out and "No changes" not in out
    assert notes[0].location == ".zavisha/config.yml" and str(tmp_path) not in out


def test_invalid_config_is_an_error_not_a_crash(tmp_path):
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text("spec_engine: nonsense\n", encoding="utf-8")
    changes, notes = plan_upgrade(tmp_path, TEMPLATES)
    assert changes == [] and notes[0].status is CheckStatus.ERROR


def _boom_run(*args, **kwargs):
    raise AssertionError("no command may run")


def _drift_rows(root, monkeypatch, templates=TEMPLATES):
    """Only the config and drift checks run, so no real Ollama, Whisper or tool is touched."""
    only = tuple((i, f) for i, f in doctor.CHECKS if i in ("doctor.config", "doctor.drift"))
    monkeypatch.setattr(doctor, "CHECKS", only)
    results = doctor.run_doctor(root, which=lambda n: None, run=_boom_run, templates_dir=templates)
    return [r for r in results if r.check_id == "doctor.drift"]


def test_doctor_drift_uses_plan_upgrade(project, monkeypatch):
    seen = []
    real = doctor.plan_upgrade
    monkeypatch.setattr(doctor, "plan_upgrade", lambda r, t: seen.append((r, t)) or real(r, t))
    rows = _drift_rows(project, monkeypatch)
    assert seen and rows[0].status is CheckStatus.FAILED and "/zavisha:upgrade" in rows[0].message
    assert "CLAUDE.md" in rows[0].message
    _commit_on(project, "work")
    assert upgrade_cli.main(["--root", str(project), "--apply"]) == 0
    assert _drift_rows(project, monkeypatch)[0].status is CheckStatus.PASSED


def test_doctor_drift_without_config_is_skipped(tmp_path, monkeypatch):
    rows = _drift_rows(tmp_path, monkeypatch)
    assert len(rows) == 1 and rows[0].status is CheckStatus.SKIPPED


def test_doctor_drift_never_raises(project, monkeypatch):
    def boom(root, templates):
        raise RuntimeError("kaput")

    monkeypatch.setattr(doctor, "plan_upgrade", boom)
    rows = _drift_rows(project, monkeypatch)
    assert rows[0].status is CheckStatus.ERROR and "kaput" in rows[0].message


def _current(root: Path) -> None:
    """Bring the project's managed files up to date (core only, no git)."""
    changes, _ = plan_upgrade(root, TEMPLATES)
    assert all(r.status is CheckStatus.PASSED for r in apply_changes(root, changes))


def _junction(link: Path, target: Path) -> None:
    try:
        import _winapi
    except ImportError:
        pytest.skip("junctions exist on Windows only")
    _winapi.CreateJunction(str(target), str(link))


def _stale_reviewer(root: Path) -> None:
    path = root / ".claude" / "agents" / "zavisha-task-reviewer.md"
    path.write_text(path.read_text(encoding="utf-8").replace("model: sonnet", "model: haiku"), encoding="utf-8")


def test_junctioned_agents_dir_is_still_managed(project):
    _stale_reviewer(project)
    (project / "tools").mkdir()
    os.replace(project / ".claude" / "agents", project / "tools" / "agents")
    _junction(project / ".claude" / "agents", project / "tools" / "agents")
    changes, _ = plan_upgrade(project, TEMPLATES)
    agent = [c for c in changes if c.path.name == "zavisha-task-reviewer.md"]
    assert len(agent) == 1 and agent[0].action == "update" and agent[0].path.parts[0] == "tools"
    assert "via link" in agent[0].reason
    assert "model: sonnet" in render_diff(project, changes)
    rows = _drift_rows_plain(project)
    assert rows[0].status is CheckStatus.FAILED
    assert all(r.status is CheckStatus.PASSED for r in apply_changes(project, changes))
    assert "model: sonnet" in (project / "tools" / "agents" / "zavisha-task-reviewer.md").read_text(encoding="utf-8")
    assert (project / ".claude" / "agents").exists()  # the link survives


def _drift_rows_plain(root):
    return [r for r in (doctor.check_drift(_ctx(root)))]


def _ctx(root):
    ctx = doctor._Context(Path(root), lambda n: None, _boom_run, None, None, TEMPLATES)
    doctor.check_config(ctx)
    return ctx


def test_symlinked_claude_md_is_still_managed(project):
    (project / "docs").mkdir()
    os.replace(project / "CLAUDE.md", project / "docs" / "CLAUDE.md")
    try:
        (project / "CLAUDE.md").symlink_to(Path("docs") / "CLAUDE.md")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not allowed here")
    changes, _ = plan_upgrade(project, TEMPLATES)
    by = _by_path(changes)
    assert by["docs/CLAUDE.md"].action == "update" and "via link 'CLAUDE.md'" in by["docs/CLAUDE.md"].reason
    assert _drift_rows_plain(project)[0].status is CheckStatus.FAILED
    assert all(r.status is CheckStatus.PASSED for r in apply_changes(project, changes))
    assert (project / "CLAUDE.md").is_symlink()
    assert "OLD BLOCK TEXT" not in (project / "docs" / "CLAUDE.md").read_text(encoding="utf-8")


def test_link_outside_project_is_an_error_and_not_written(project, tmp_path, capsys):
    outside = tmp_path / "outside"
    shutil_target = project / ".claude" / "agents"
    os.replace(shutil_target, outside)
    _junction(project / ".claude" / "agents", outside)
    outside_before = _snapshot(outside)
    changes, _ = plan_upgrade(project, TEMPLATES)
    errors = [c for c in changes if c.action == "error"]
    assert errors and all(c.path.as_posix().startswith(".claude/agents/") for c in errors)
    assert "outside the project" in errors[0].reason
    assert upgrade_cli.main(["--root", str(project)]) == 2
    out = capsys.readouterr().out
    assert "No changes" not in out and str(project) not in out
    assert upgrade_cli.main(["--root", str(project), "--apply"]) == 2
    assert _snapshot(outside) == outside_before
    assert _drift_rows_plain(project)[0].status is CheckStatus.ERROR


def test_crlf_files_keep_their_line_endings(project):
    for name in ("CLAUDE.md", ".gitignore"):
        path = project / name
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\n", "\r\n")
        path.write_bytes(text.encode("utf-8"))
    changes, _ = plan_upgrade(project, TEMPLATES)
    assert {"CLAUDE.md", ".gitignore"} <= {c.path.as_posix() for c in changes if c.action == "update"}
    assert all(r.status is CheckStatus.PASSED for r in apply_changes(project, changes))
    for name in ("CLAUDE.md", ".gitignore"):
        raw = (project / name).read_bytes()
        assert raw.count(b"\r\n") == raw.count(b"\n") > 0, name
    assert (project / "CLAUDE.md").read_bytes().startswith(USER_TEXT.replace("\n", "\r\n").encode())
    assert plan_upgrade(project, TEMPLATES)[0] == []


def test_settings_with_other_formatting_keeps_user_keys(project):
    path = project / ".claude" / "settings.json"
    path.write_text('{\n    "zeta": 1,\n    "permissions": {"deny": ["Bash(rm -rf*)"], "allow": ["Bash(ls)"]},\n'
                    '    "env": {"KEEP": "1"}\n}\n', encoding="utf-8")
    changes, _ = plan_upgrade(project, TEMPLATES)
    change = _by_path(changes)[".claude/settings.json"]
    new = json.loads(change.content)
    assert new["zeta"] == 1 and new["env"] == {"KEEP": "1"} and new["permissions"]["allow"] == ["Bash(ls)"]
    assert new["permissions"]["deny"][0] == "Bash(rm -rf*)" and len(new["permissions"]["deny"]) > 1
    assert list(new)[:3] == ["zeta", "permissions", "env"]  # key order is kept
    assert change.content.startswith('{\n  "zeta"')  # the file is re-indented to 2 spaces
    assert "Bash(rm -rf*)" in render_diff(project, changes)
    assert all(r.status is CheckStatus.PASSED for r in apply_changes(project, changes))
    assert json.loads(path.read_text(encoding="utf-8")) == new


def test_apply_with_nothing_to_do_needs_no_git(project, capsys):
    _current(project)  # not a git repository
    before = _snapshot(project)
    assert upgrade_cli.main(["--root", str(project), "--apply"]) == 0
    assert "Nothing to apply" in capsys.readouterr().out
    assert upgrade_cli.main(["--root", str(project)]) == 0
    assert "No changes" in capsys.readouterr().out
    assert _snapshot(project) == before


def test_doctor_drift_skipped_when_templates_are_missing(project, monkeypatch, tmp_path):
    rows = _drift_rows(project, monkeypatch, templates=tmp_path / "missing")
    assert rows[0].status is CheckStatus.SKIPPED and "templates" in rows[0].message
    monkeypatch.setattr(doctor, "_templates_dir", lambda: None)
    assert _drift_rows(project, monkeypatch, templates=None)[0].status is CheckStatus.SKIPPED


def test_missing_knowledge_section_does_not_gate_doctor(project, monkeypatch):
    _current(project)
    domain = project / "knowledge" / "domain.md"
    domain.write_text(domain.read_text(encoding="utf-8").replace("<!-- section: roles -->", ""), encoding="utf-8")
    rows = _drift_rows(project, monkeypatch)
    assert len(rows) == 1 and rows[0].status is CheckStatus.PASSED
    assert "1 suggested knowledge section" in rows[0].message
    assert exit_code(rows) == 0


def test_plan_upgrade_never_raises(project, monkeypatch):
    import zavisha_core.upgrade as up

    def boom(*a, **k):
        raise RuntimeError("kaput")

    monkeypatch.setattr(up, "plan_init", boom)
    changes, notes = plan_upgrade(project, TEMPLATES)
    assert changes == [] and notes[0].status is CheckStatus.ERROR and "kaput" in notes[0].message


def _to_crlf(path: Path) -> None:
    text = path.read_bytes().decode("utf-8").replace("\r\n", "\n").replace("\n", "\r\n")
    path.write_bytes(text.encode("utf-8"))


def test_agent_differing_only_in_line_endings_is_up_to_date(project):
    agents = sorted((project / ".claude" / "agents").glob("zavisha-*.md"))
    assert agents
    for agent in agents:
        _to_crlf(agent)
    before = _snapshot(project)
    changes, _ = plan_upgrade(project, TEMPLATES)
    assert not [c for c in changes if c.action in ("create", "update") and c.path.as_posix().startswith(".claude/agents/")]
    assert ".claude/agents/" not in render_diff(project, changes)
    apply_changes(project, changes)
    for agent in agents:
        assert b"\r\n" in agent.read_bytes()
    assert {k: v for k, v in _snapshot(project).items() if k.startswith(".claude/agents/")} == \
        {k: v for k, v in before.items() if k.startswith(".claude/agents/")}


def test_crlf_agent_with_real_change_shows_only_changed_lines_and_keeps_crlf(project):
    agent = project / ".claude" / "agents" / "zavisha-task-reviewer.md"
    agent.write_text(agent.read_text(encoding="utf-8").replace("model: sonnet", "model: haiku"), encoding="utf-8")
    _to_crlf(agent)
    changes, _ = plan_upgrade(project, TEMPLATES)
    assert _by_path(changes)[".claude/agents/zavisha-task-reviewer.md"].action == "update"
    only = [c for c in changes if c.path.name == "zavisha-task-reviewer.md"]
    diff = render_diff(project, only)
    changed = [ln for ln in diff.splitlines() if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]
    assert len(changed) == 2, diff
    assert all(r.status is CheckStatus.PASSED for r in apply_changes(project, only))
    raw = agent.read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n") > 0
    assert b"model: sonnet" in raw
