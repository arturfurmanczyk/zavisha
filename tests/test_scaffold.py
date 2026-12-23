import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from zavisha_core.profiles import profile_defaults
from zavisha_core.results import CheckStatus
from zavisha_core.scaffold import (
    apply_changes,
    merge_settings,
    plan_init,
    preflight,
    render_agent,
    upsert_block,
)

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "zavisha"
TEMPLATES = PLUGIN / "templates"
SCRIPT = PLUGIN / "scripts" / "init_apply.py"
AGENTS = ["zavisha-implementer", "zavisha-task-reviewer", "zavisha-final-reviewer", "zavisha-source-analyst"]
KNOWLEDGE = ["index", "log", "product", "domain", "architecture"]


def _config():
    return profile_defaults("ai-native")


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and ".git" not in p.relative_to(root).parts
    }


def _dirs(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_dir()}


def _by_path(changes):
    return {c.path.as_posix(): c for c in changes}


def test_upsert_block_appends_and_replaces():
    user = "# My project\r\n\r\nKeep this.\r\n"
    once = upsert_block(user, "first body")
    assert once.startswith(user)
    assert once.count("<!-- zavisha:begin -->") == 1
    assert "first body" in once
    trailer = "\r\n## After\r\ntail text\r\n"
    with_tail = once + trailer
    twice = upsert_block(with_tail, "second body")
    assert "second body" in twice and "first body" not in twice
    assert twice.startswith(user) and twice.endswith(trailer)
    assert twice.count("<!-- zavisha:begin -->") == 1 and twice.count("<!-- zavisha:end -->") == 1
    assert upsert_block(twice, "second body") == twice
    # empty text: block only; custom markers for .gitignore
    gi = upsert_block("", "raw/", "# zavisha:begin", "# zavisha:end")
    assert gi == "# zavisha:begin\nraw/\n# zavisha:end\n"


def test_merge_settings_keeps_user_rules():
    existing = {"env": {"FOO": "1"}, "permissions": {"deny": ["Bash(rm -rf*)"]}}
    deny = ["Read(raw/**)", "Bash(rm -rf*)"]
    ask = ["Bash(git push*)"]
    once = merge_settings(existing, deny, ask)
    assert once["env"] == {"FOO": "1"}
    assert once["permissions"]["deny"] == ["Bash(rm -rf*)", "Read(raw/**)"]
    assert once["permissions"]["ask"] == ["Bash(git push*)"]
    assert merge_settings(once, deny, ask) == once
    assert existing == {"env": {"FOO": "1"}, "permissions": {"deny": ["Bash(rm -rf*)"]}}  # not mutated


def test_merge_settings_removes_only_retired_approval_rules():
    from zavisha_core.scaffold import DENY_RULES, RETIRED_DENY_RULES
    assert DENY_RULES == ["Read(raw/**)"]
    assert RETIRED_DENY_RULES == ["Bash(*approve.py*)", "PowerShell(*approve.py*)"]
    existing = {"permissions": {"deny": ["Bash(*approve.py*)", "Bash(rm *)", "PowerShell(*approve.py*)"]}}
    merged = merge_settings(existing, DENY_RULES, [])
    assert merged["permissions"]["deny"] == ["Bash(rm *)", "Read(raw/**)"]
    assert len(existing["permissions"]["deny"]) == 3  # not mutated


def test_new_project_has_no_approval_deny_rule(tmp_path):
    change = _by_path(plan_init(tmp_path, _config(), TEMPLATES))[".claude/settings.json"]
    deny = json.loads(change.content)["permissions"]["deny"]
    assert deny == ["Read(raw/**)"]


def test_gitignore_block_ignores_state_folder(tmp_path):
    change = _by_path(plan_init(tmp_path, _config(), TEMPLATES))[".gitignore"]
    assert ".zavisha/state/" in change.content.splitlines()
    assert {".zavisha/cache/", "exports/legal/"} <= set(change.content.splitlines())


def test_render_agent_substitutes_model_in_frontmatter():
    tpl = "---\nname: x\nmodel: {{model}}\n---\nBody mentions {{model}} literally.\n"
    out = render_agent(tpl, "opus")
    assert "model: opus\n" in out
    assert out.endswith("Body mentions {{model}} literally.\n")


def test_plan_init_fresh_repo(tmp_path):
    changes = plan_init(tmp_path, _config(), TEMPLATES)
    by = _by_path(changes)
    expected = {".zavisha/config.yml", "CLAUDE.md", ".claude/settings.json", ".gitignore"}
    expected |= {f"knowledge/{k}.md" for k in KNOWLEDGE}
    expected |= {f".claude/agents/{a}.md" for a in AGENTS}
    assert set(by) == expected
    assert all(c.action == "create" for c in changes)
    assert all(c.content for c in changes)
    impl = by[".claude/agents/zavisha-implementer.md"].content
    assert "model: sonnet" in impl and "zavisha-managed: true" in impl
    assert "model: opus" in by[".claude/agents/zavisha-final-reviewer.md"].content
    settings = json.loads(by[".claude/settings.json"].content)
    assert "Read(raw/**)" in settings["permissions"]["deny"]
    assert "Bash(git push*)" in settings["permissions"]["ask"]
    assert "raw/" in by[".gitignore"].content
    assert yaml.safe_load(by[".zavisha/config.yml"].content) == _config()
    assert _snapshot(tmp_path) == {}  # pure: nothing written


def test_plan_init_uses_configured_tiers(tmp_path):
    cfg = _config()
    cfg["models"]["tiers"] = {"build": "opus"}
    by = _by_path(plan_init(tmp_path, cfg, TEMPLATES))
    assert "model: opus" in by[".claude/agents/zavisha-implementer.md"].content
    assert "model: sonnet" in by[".claude/agents/zavisha-source-analyst.md"].content


def test_plan_init_is_idempotent(tmp_path):
    results = apply_changes(tmp_path, plan_init(tmp_path, _config(), TEMPLATES))
    assert all(r.status == CheckStatus.PASSED for r in results), results
    again = plan_init(tmp_path, _config(), TEMPLATES)
    assert all(c.action == "skip" for c in again), [(c.path, c.action) for c in again]
    before = _snapshot(tmp_path)
    apply_changes(tmp_path, again)
    assert _snapshot(tmp_path) == before


def test_existing_claude_md_preserved(tmp_path):
    user = "# Team rules\n\nAlways write tests.\n"
    (tmp_path / "CLAUDE.md").write_bytes(user.encode("utf-8"))
    by = _by_path(plan_init(tmp_path, _config(), TEMPLATES))
    assert by["CLAUDE.md"].action == "update"
    apply_changes(tmp_path, list(by.values()))
    text = (tmp_path / "CLAUDE.md").read_bytes().decode("utf-8")
    assert text.startswith(user)
    assert "<!-- zavisha:begin -->" in text and "status: approved" in text


def test_user_agent_not_overwritten(tmp_path):
    agent = tmp_path / ".claude" / "agents" / "zavisha-implementer.md"
    agent.parent.mkdir(parents=True)
    mine = "---\nname: zavisha-implementer\nmodel: haiku\n---\nMy own agent.\n"
    agent.write_bytes(mine.encode("utf-8"))
    by = _by_path(plan_init(tmp_path, _config(), TEMPLATES))
    assert by[".claude/agents/zavisha-implementer.md"].action == "skip"
    apply_changes(tmp_path, list(by.values()))
    assert agent.read_bytes() == mine.encode("utf-8")


def test_managed_agent_is_updated(tmp_path):
    apply_changes(tmp_path, plan_init(tmp_path, _config(), TEMPLATES))
    cfg = _config()
    cfg["models"]["tiers"] = {"build": "opus"}
    by = _by_path(plan_init(tmp_path, cfg, TEMPLATES))
    assert by[".claude/agents/zavisha-implementer.md"].action == "update"
    assert by[".claude/agents/zavisha-task-reviewer.md"].action == "skip"


def test_existing_settings_merged(tmp_path):
    s = tmp_path / ".claude" / "settings.json"
    s.parent.mkdir()
    s.write_text(json.dumps({"env": {"A": "b"}, "permissions": {"allow": ["Bash(ls)"]}}), encoding="utf-8")
    apply_changes(tmp_path, plan_init(tmp_path, _config(), TEMPLATES))
    data = json.loads(s.read_text(encoding="utf-8"))
    assert data["env"] == {"A": "b"} and data["permissions"]["allow"] == ["Bash(ls)"]
    assert "Read(raw/**)" in data["permissions"]["deny"]


def test_invalid_settings_json_aborts_everything(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# mine\n", encoding="utf-8")
    s = tmp_path / ".claude" / "settings.json"
    s.parent.mkdir()
    s.write_text('{"permissions": {"deny": [', encoding="utf-8")
    before, dirs_before = _snapshot(tmp_path), _dirs(tmp_path)
    changes = plan_init(tmp_path, _config(), TEMPLATES)
    assert _by_path(changes)[".claude/settings.json"].action == "error"
    results = apply_changes(tmp_path, changes)
    assert any(r.status == CheckStatus.ERROR for r in results)
    assert not any(r.status == CheckStatus.PASSED for r in results)
    assert _snapshot(tmp_path) == before
    assert _dirs(tmp_path) == dirs_before


def test_apply_rolls_back_on_write_failure(tmp_path):
    (tmp_path / "CLAUDE.md").write_text("# mine\n", encoding="utf-8")
    changes = plan_init(tmp_path, _config(), TEMPLATES)
    # a file sits where a directory must be created -> the run must fail without leftovers
    (tmp_path / "knowledge").write_text("not a dir", encoding="utf-8")
    before, dirs_before = _snapshot(tmp_path), _dirs(tmp_path)
    results = apply_changes(tmp_path, changes)
    assert any(r.status == CheckStatus.ERROR for r in results)
    assert _snapshot(tmp_path) == before
    assert _dirs(tmp_path) == dirs_before


def _symlink(link: Path, target):
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlinks not permitted here: {exc}")


def test_symlinked_claude_md_keeps_link_and_updates_target(tmp_path):
    original = "# Agents\r\n\r\nShared rules for every agent.\r\n"
    (tmp_path / "AGENTS.md").write_bytes(original.encode("utf-8"))
    link = tmp_path / "CLAUDE.md"
    _symlink(link, "AGENTS.md")
    by = _by_path(plan_init(tmp_path, _config(), TEMPLATES))
    assert "CLAUDE.md" not in by and by["AGENTS.md"].action == "update"
    assert "via link 'CLAUDE.md'" in by["AGENTS.md"].reason
    results = apply_changes(tmp_path, list(by.values()))
    assert all(r.status != CheckStatus.ERROR for r in results), results
    assert link.is_symlink()
    text = (tmp_path / "AGENTS.md").read_bytes().decode("utf-8")
    assert text.startswith(original) and "<!-- zavisha:begin -->" in text
    assert all(c.action == "skip" for c in plan_init(tmp_path, _config(), TEMPLATES))


def _junction(link: Path, target: Path):
    if sys.platform != "win32":
        pytest.skip("directory junctions are Windows-only; symlink tests cover other platforms")
    proc = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
    if proc.returncode != 0:
        pytest.skip("cannot create a junction here")


def test_linked_directory_inside_project_keeps_link(tmp_path):
    shared = tmp_path / "shared-claude"
    shared.mkdir()
    (shared / "settings.json").write_text(json.dumps({"env": {"A": "b"}}), encoding="utf-8")
    _junction(tmp_path / ".claude", shared)
    by = _by_path(plan_init(tmp_path, _config(), TEMPLATES))
    assert by["shared-claude/settings.json"].action == "update"
    assert by["shared-claude/agents/zavisha-implementer.md"].action == "create"
    results = apply_changes(tmp_path, list(by.values()))
    assert all(r.status != CheckStatus.ERROR for r in results), results
    assert (tmp_path / ".claude").is_junction()
    data = json.loads((shared / "settings.json").read_text(encoding="utf-8"))
    assert data["env"] == {"A": "b"} and "Read(raw/**)" in data["permissions"]["deny"]
    assert (shared / "agents" / "zavisha-implementer.md").is_file()


def test_linked_directory_outside_project_is_error(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    _junction(project / ".claude", outside)
    by = _by_path(plan_init(project, _config(), TEMPLATES))
    assert by[".claude/settings.json"].action == "error"
    assert "outside the project" in by[".claude/settings.json"].reason
    assert [r.status for r in apply_changes(project, list(by.values()))] == [CheckStatus.ERROR] * 5
    assert list(outside.iterdir()) == [] and list(p.name for p in project.iterdir()) == [".claude"]


def test_symlink_outside_project_is_error(tmp_path):
    outside = tmp_path / "elsewhere.gitignore"
    outside.write_text("node_modules/\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    _symlink(project / ".gitignore", outside)
    by = _by_path(plan_init(project, _config(), TEMPLATES))
    assert by[".gitignore"].action == "error" and "outside the project" in by[".gitignore"].reason
    results = apply_changes(project, list(by.values()))
    assert [r.status for r in results] == [CheckStatus.ERROR]
    assert outside.read_text(encoding="utf-8") == "node_modules/\n"
    assert (project / ".gitignore").is_symlink()


def test_settings_json_with_bom_is_merged(tmp_path):
    s = tmp_path / ".claude" / "settings.json"
    s.parent.mkdir()
    s.write_bytes(b"\xef\xbb\xbf" + json.dumps({"permissions": {"deny": ["Bash(rm -rf*)"]}}).encode("utf-8"))
    by = _by_path(plan_init(tmp_path, _config(), TEMPLATES))
    assert by[".claude/settings.json"].action == "update"
    apply_changes(tmp_path, list(by.values()))
    raw = s.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and not raw.startswith(b"\xef\xbb\xbf\xef\xbb\xbf")
    deny = json.loads(raw[3:].decode("utf-8"))["permissions"]["deny"]
    assert deny[0] == "Bash(rm -rf*)" and "Read(raw/**)" in deny
    assert _by_path(plan_init(tmp_path, _config(), TEMPLATES))[".claude/settings.json"].action == "skip"


def test_apply_restores_files_when_replace_fails(tmp_path, monkeypatch):
    (tmp_path / "CLAUDE.md").write_text("# mine\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    changes = plan_init(tmp_path, _config(), TEMPLATES)
    before, dirs_before = _snapshot(tmp_path), _dirs(tmp_path)
    import zavisha_core.scaffold as scaffold

    real, calls = scaffold.os.replace, []

    def flaky(src, dst):
        calls.append(dst)
        if len(calls) == 9:  # after config, knowledge and CLAUDE.md were already moved into place
            raise OSError("disk full")
        real(src, dst)

    monkeypatch.setattr(scaffold.os, "replace", flaky)
    results = apply_changes(tmp_path, changes)
    assert [r.status for r in results] == [CheckStatus.ERROR]
    assert _snapshot(tmp_path) == before
    assert _dirs(tmp_path) == dirs_before


def test_apply_reports_files_that_failed_to_restore(tmp_path, monkeypatch):
    (tmp_path / "CLAUDE.md").write_text("# mine\n", encoding="utf-8")
    changes = plan_init(tmp_path, _config(), TEMPLATES)
    import zavisha_core.scaffold as scaffold

    real_replace, calls = scaffold.os.replace, []

    def flaky(src, dst):
        calls.append(dst)
        if len(calls) == 9:
            raise OSError("disk full")
        real_replace(src, dst)

    real_write = Path.write_bytes

    def stuck(self, data):
        if self.name == "CLAUDE.md":
            raise OSError("locked")
        return real_write(self, data)

    monkeypatch.setattr(scaffold.os, "replace", flaky)
    monkeypatch.setattr(Path, "write_bytes", stuck)
    results = apply_changes(tmp_path, changes)
    assert all(r.status == CheckStatus.ERROR for r in results)
    assert "all changes were rolled back" not in " ".join(r.message for r in results)
    restore = [r for r in results if r.check_id == "init.restore"]
    assert [r.location for r in restore] == ["CLAUDE.md"]
    assert "could not be restored" in restore[0].message


@pytest.mark.parametrize("text", ['{"permissions": {"deny": []}, "permissions": {"ask": []}}',
                                  '{"env": {"A": "1", "A": "2"}}'])
def test_settings_with_duplicate_keys_is_error(tmp_path, text):
    s = tmp_path / ".claude" / "settings.json"
    s.parent.mkdir()
    s.write_text(text, encoding="utf-8")
    change = _by_path(plan_init(tmp_path, _config(), TEMPLATES))[".claude/settings.json"]
    assert change.action == "error" and "duplicate key" in change.reason


def test_plan_init_accepts_any_language_code(tmp_path):
    cfg = {**_config(), "language": "de", "publish_language": "es", "conversation_language": "fr"}
    assert plan_init(tmp_path, cfg, TEMPLATES)


def test_plan_init_rejects_malformed_language_before_writing(tmp_path):
    from zavisha_core.config import ConfigError
    for key in ("language", "publish_language", "conversation_language"):
        cfg = {**_config(), key: "German"}
        with pytest.raises(ConfigError, match=key):
            plan_init(tmp_path, cfg, TEMPLATES)
    assert list(tmp_path.iterdir()) == []


def test_polish_gender_of_zavisha_is_stated():
    block = (TEMPLATES / "project" / "claude-md-block.md").read_text(encoding="utf-8")
    init = (TEMPLATES.parent / "skills" / "init" / "SKILL.md").read_text(encoding="utf-8")
    for text in (block, init):
        assert "masculine" in text and "Zavisha jest gotowy" in text


def test_claude_md_block_names_conversation_language():
    block = (TEMPLATES / "project" / "claude-md-block.md").read_text(encoding="utf-8")
    assert "conversation_language" in block and "English when that is unclear" in block


def test_claude_md_block_has_next_steps_rule():
    block = (TEMPLATES / "project" / "claude-md-block.md").read_text(encoding="utf-8")
    assert "What next" in block and 'never "approve"' in block


def test_block_has_guided_steps_rule():
    block = (TEMPLATES / "project" / "claude-md-block.md").read_text(encoding="utf-8")
    assert "Never ask the user to type or run a command, except a merge the guard blocked" in block
    assert 'offer the merge as a click: an option "Merge into main"' in block
    assert "except approval" not in block
    assert 'Run an approval only right after the user\'s click on "Approve <file>" for that file, never on your own.' in block
    assert "never stash, move or delete" in block


def test_shared_next_steps_line_updated():
    files = [TEMPLATES / "project" / "claude-md-block.md", *sorted((REPO / "plugins").glob("*/skills/*/SKILL.md"))]
    assert len(files) > 30
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert "Approval is a click too: offer `/zavisha:approve` as an option" in text, f
        assert "offered as text to type" not in text, f
        assert "given as one ready line with a Run button" not in text, f


APPROVE_SKILL = REPO / "plugins" / "zavisha" / "skills" / "approve" / "SKILL.md"


def test_approve_skill_is_click_based():
    text = APPROVE_SKILL.read_text(encoding="utf-8")
    assert "disable-model-invocation" not in text
    assert "User-invoked only" not in text
    for label in ("Approve <path>", "Zatwierdź <path>", "Skip <path>", "Pomiń <path>", "`Stop`", "`Zakończ`"):
        assert label in text, label
    assert "Update Zavisha in this project (Recommended)" in text
    assert "Approve with the Run button this time" in text
    assert "Bash(*approve.py*)" in text


def test_gate_skill_offers_approval_click():
    text = (REPO / "plugins" / "zavisha" / "skills" / "gate" / "SKILL.md").read_text(encoding="utf-8")
    assert "Approve the checked files (Recommended)" in text
    assert "Never run the approval script except inside `/zavisha:approve`, right after the user's click on that file" in text


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    (root / "README.md").write_text("hi\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    return root


def _failed_text(results):
    failed = [r for r in results if r.status == CheckStatus.FAILED]
    assert failed, results
    return " ".join(r.message for r in failed)


def test_preflight_refuses_main_dirty_nongit(tmp_path):
    nongit = tmp_path / "plain"
    nongit.mkdir()
    assert "git switch -c zavisha/init" in _failed_text(preflight(nongit))

    on_main = _repo(tmp_path / "onmain")
    assert "git switch -c zavisha/init" in _failed_text(preflight(on_main))

    dirty = _repo(tmp_path / "dirty")
    _git(dirty, "switch", "-q", "-c", "zavisha/init")
    (dirty / "README.md").write_text("changed\n", encoding="utf-8")
    assert "commit" in _failed_text(preflight(dirty))

    clean = _repo(tmp_path / "clean")
    _git(clean, "switch", "-q", "-c", "zavisha/init")
    assert all(r.status == CheckStatus.PASSED for r in preflight(clean))


def _answers(tmp_path: Path, data) -> Path:
    p = tmp_path / "answers.yml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    return p


def _run(*args, cwd):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8")


def test_cli_preview_writes_nothing(tmp_path):
    answers = _answers(tmp_path, _config())
    project = tmp_path / "project"
    project.mkdir()
    proc = _run("--config", str(answers), "--root", str(project), cwd=tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert "CLAUDE.md" in proc.stdout and "create" in proc.stdout
    assert "conversation_language: auto" in proc.stdout
    assert _snapshot(project) == {} and _dirs(project) == set()


def test_cli_preview_reports_language_support(tmp_path):
    answers = _answers(tmp_path, {**_config(), "language": "de", "conversation_language": "de"})
    project = tmp_path / "project"
    project.mkdir()
    proc = _run("--config", str(answers), "--root", str(project), cwd=tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert "language: de (basic support" in proc.stdout
    assert "conversation_language: de" in proc.stdout


def test_cli_invalid_answers_is_error(tmp_path):
    answers = _answers(tmp_path, {"work_model": "nonsense"})
    project = tmp_path / "project"
    project.mkdir()
    proc = _run("--config", str(answers), "--root", str(project), "--apply", cwd=tmp_path)
    assert proc.returncode == 2
    assert "error" in proc.stdout and "work_model" in proc.stdout
    assert _snapshot(project) == {}


def _current_branch(root):
    return subprocess.run(["git", "-C", str(root), "symbolic-ref", "--short", "HEAD"],
                          capture_output=True, text=True).stdout.strip()


def test_cli_apply_on_main_creates_branch(tmp_path):
    answers = _answers(tmp_path, _config())
    project = _repo(tmp_path / "project")
    proc = _run("--config", str(answers), "--root", str(project), "--apply", cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "created branch 'zavisha/init'" in proc.stdout
    assert _current_branch(project) == "zavisha/init"
    assert (project / ".zavisha" / "config.yml").is_file()


def test_cli_apply_leaves_unrelated_untracked_files(tmp_path):
    answers = _answers(tmp_path, _config())
    project = _repo(tmp_path / "project")
    (project / "docs").mkdir()
    (project / "docs" / "notes.md").write_text("mine\n", encoding="utf-8")
    preview = _run("--config", str(answers), "--root", str(project), cwd=tmp_path)
    assert "left untouched: docs/notes.md" in preview.stdout
    assert "the branch is created before writing" in preview.stdout
    proc = _run("--config", str(answers), "--root", str(project), "--apply", cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout
    assert (project / "docs" / "notes.md").read_text(encoding="utf-8") == "mine\n"


def test_cli_apply_refuses_uncommitted_file_it_writes(tmp_path):
    answers = _answers(tmp_path, _config())
    project = _repo(tmp_path / "project")
    (project / "CLAUDE.md").write_text("my edits\n", encoding="utf-8")
    before = _snapshot(project)
    proc = _run("--config", str(answers), "--root", str(project), "--apply", cwd=tmp_path)
    assert proc.returncode == 1
    assert "uncommitted changes in files init writes: CLAUDE.md" in proc.stdout
    assert _snapshot(project) == before and _current_branch(project) == "main"


def test_cli_apply_refuses_non_git(tmp_path):
    answers = _answers(tmp_path, _config())
    project = tmp_path / "project"
    project.mkdir()
    proc = _run("--config", str(answers), "--root", str(project), "--apply", cwd=tmp_path)
    assert proc.returncode == 1 and "not a git repository" in proc.stdout
    assert _snapshot(project) == {}


def test_preflight_paths_and_branch_options(tmp_path):
    repo = _repo(tmp_path / "r")
    (repo / "README.md").write_text("changed\n", encoding="utf-8")
    assert "README.md" in _failed_text(preflight(repo, paths=["README.md"], allow_branch=True))
    ok = preflight(repo, paths=["CLAUDE.md"], allow_branch=True)
    assert all(r.status == CheckStatus.PASSED for r in ok)
    assert "left untouched: README.md" in ok[-1].message


def test_dirty_paths_reads_renames():
    from zavisha_core.scaffold import _dirty_paths
    out = "R  new.md\0old.md\0?? docs/\0 M CLAUDE.md\0"
    assert _dirty_paths(out) == ["new.md", "old.md", "docs/", "CLAUDE.md"]


def test_team_plugins_in_settings(tmp_path):
    s = tmp_path / ".claude" / "settings.json"
    s.parent.mkdir()
    s.write_text('{"enabledPlugins": {"analyst@zavisha": false}}', encoding="utf-8")
    change = _by_path(plan_init(tmp_path, _config(), TEMPLATES, ["zavisha", "analyst"]))[".claude/settings.json"]
    data = json.loads(change.content)
    assert data["extraKnownMarketplaces"]["zavisha"]["source"] == {"source": "github",
                                                                   "repo": "arturfurmanczyk/zavisha"}
    assert data["enabledPlugins"] == {"analyst@zavisha": False, "zavisha@zavisha": True}
    assert "team plugins" in change.reason


def test_no_team_plugins_by_default(tmp_path):
    change = _by_path(plan_init(tmp_path, _config(), TEMPLATES))[".claude/settings.json"]
    assert "enabledPlugins" not in json.loads(change.content)


def test_unknown_team_plugin_is_config_error(tmp_path):
    from zavisha_core.config import ConfigError
    with pytest.raises(ConfigError, match="unknown team plugin 'nope'"):
        plan_init(tmp_path, _config(), TEMPLATES, ["nope"])


def test_cli_apply_on_feature_branch(tmp_path):
    answers = _answers(tmp_path, _config())
    project = _repo(tmp_path / "project")
    _git(project, "switch", "-q", "-c", "zavisha/init")
    proc = _run("--config", str(answers), "--root", str(project), "--apply", cwd=tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert (project / ".claude" / "agents" / "zavisha-implementer.md").is_file()
    assert (project / ".zavisha" / "config.yml").is_file()


def test_gitignore_template_excludes_runs_keeps_ledger(tmp_path):
    by = _by_path(plan_init(tmp_path, _config(), TEMPLATES))
    lines = by[".gitignore"].content.splitlines()
    assert ".zavisha/publish/runs/" in lines
    assert not any("ledger" in line for line in lines)


def test_init_skill_ends_with_ready_and_branch_choice():
    path = Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "skills" / "init" / "SKILL.md"
    text = path.read_text(encoding="utf-8")
    for needle in ("Zavisha is ready", "/zavisha:start", "/zavisha:ingest", "/zavisha:approve",
                   "/zavisha:doctor", '"Merge into main (Recommended)"', "## Next steps"):
        assert needle in text, needle
    assert "with a remote" in text and "pull request" in text
    assert "without one" in text.lower() and "git merge zavisha/init" in text
    assert "Never merge to `main`, and" not in text
    recovery = text.split("**Optional knowledge recovery.**")[1].split("\n7. **")[0]
    assert "commit the drafts" in recovery and "/zavisha:approve" in recovery
