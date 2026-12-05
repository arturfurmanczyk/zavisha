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
from zavisha_core.results import CheckStatus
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
    assert "OLD BLOCK TEXT" in capsys.readouterr().out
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


def test_apply_refuses_on_main(project, capsys):
    _commit_on(project, "main")
    before = _snapshot(project)
    assert upgrade_cli.main(["--root", str(project), "--apply"]) == 1
    assert "main" in capsys.readouterr().out
    assert _snapshot(project) == before


def test_apply_refuses_dirty_tree(project):
    _commit_on(project, "work")
    (project / "stray.txt").write_text("x", encoding="utf-8")
    before = _snapshot(project)
    assert upgrade_cli.main(["--root", str(project), "--apply"]) == 1
    assert _snapshot(project) == before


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
    assert "rolled back" in capsys.readouterr().out
    assert _snapshot(project) == before
    assert not list(project.rglob("*.zavisha-tmp"))


def test_no_config_error(tmp_path, capsys):
    changes, notes = plan_upgrade(tmp_path, TEMPLATES)
    assert changes == [] and len(notes) == 1
    assert notes[0].status is CheckStatus.ERROR and "run /zavisha:init first" in notes[0].message
    assert upgrade_cli.main(["--root", str(tmp_path)]) == 2
    assert "run /zavisha:init first" in capsys.readouterr().out


def test_invalid_config_is_an_error_not_a_crash(tmp_path):
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text("spec_engine: nonsense\n", encoding="utf-8")
    changes, notes = plan_upgrade(tmp_path, TEMPLATES)
    assert changes == [] and notes[0].status is CheckStatus.ERROR


def _boom_run(*args, **kwargs):
    raise AssertionError("no command may run")


def _drift_rows(root, monkeypatch):
    for name in ("check_tools", "check_ollama", "check_code_review", "check_whisper"):
        monkeypatch.setattr(doctor, name, lambda ctx: [])
    results = doctor.run_doctor(root, which=lambda n: None, run=_boom_run, templates_dir=TEMPLATES)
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
