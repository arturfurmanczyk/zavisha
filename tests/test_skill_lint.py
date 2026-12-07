import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from zavisha_core.results import CheckStatus
from zavisha_core.skill_lint import _next_steps_section, lint_next_steps, lint_skill, lint_user_commands, repo_commands

REPO = Path(__file__).resolve().parents[1]
DEMO = Path(__file__).parent / "fixtures" / "demo-plugin"


def _lint(skill_dir, evals_root):
    return {r.check_id: r for r in lint_skill(skill_dir, evals_root)}


def _copy_demo(tmp_path):
    root = tmp_path / "demo-plugin"
    shutil.copytree(DEMO, root)
    return root


def test_lint_passes_demo_skill():
    results = _lint(DEMO / "plugins" / "demo" / "skills" / "extract-terms", None)
    assert set(results) == {"skill.file", "skill.name", "skill.description", "skill.no-answers", "skill.card"}
    assert all(r.status is CheckStatus.PASSED for r in results.values()), results


def test_lint_fails_name_mismatch(tmp_path):
    root = _copy_demo(tmp_path)
    skill = root / "plugins" / "demo" / "skills" / "extract-terms"
    md = skill / "SKILL.md"
    md.write_text(md.read_text(encoding="utf-8").replace("name: extract-terms", "name: other-name"), encoding="utf-8")
    assert _lint(skill, None)["skill.name"].status is CheckStatus.FAILED


def test_lint_fails_missing_do_not_use(tmp_path):
    root = _copy_demo(tmp_path)
    skill = root / "plugins" / "demo" / "skills" / "extract-terms"
    md = skill / "SKILL.md"
    md.write_text(md.read_text(encoding="utf-8").replace("Do not use", "Avoid"), encoding="utf-8")
    assert _lint(skill, None)["skill.description"].status is CheckStatus.FAILED


def test_lint_fails_answer_file_inside_skill(tmp_path):
    root = _copy_demo(tmp_path)
    skill = root / "plugins" / "demo" / "skills" / "extract-terms"
    (skill / "refs").mkdir()
    (skill / "refs" / "expected-output.md").write_text("answer", encoding="utf-8")
    assert _lint(skill, None)["skill.no-answers"].status is CheckStatus.FAILED
    (skill / "refs" / "expected-output.md").unlink()
    (skill / "case.yaml").write_text("x", encoding="utf-8")
    assert _lint(skill, None)["skill.no-answers"].status is CheckStatus.FAILED


def test_lint_fails_missing_card(tmp_path):
    root = _copy_demo(tmp_path)
    (root / "plugins" / "demo" / "evals" / "extract-terms" / "card.md").unlink()
    skill = root / "plugins" / "demo" / "skills" / "extract-terms"
    assert _lint(skill, None)["skill.card"].status is CheckStatus.FAILED


def test_lint_missing_skill_file(tmp_path):
    skill = tmp_path / "plugins" / "p" / "skills" / "s"
    skill.mkdir(parents=True)
    results = _lint(skill, tmp_path / "evals")
    assert results["skill.file"].status is CheckStatus.FAILED


def test_real_skills_pass_lint():
    for skill in ("approve", "skill-card"):
        results = lint_skill(REPO / "plugins" / "zavisha" / "skills" / skill)
        failed = [r for r in results if r.status is not CheckStatus.PASSED]
        assert not failed, (skill, failed)


def _cli(skill, evals_root):
    env = {**os.environ, "PYTHONPATH": str(REPO / "core")}
    return subprocess.run(
        [sys.executable, str(REPO / "plugins" / "zavisha" / "scripts" / "skill_lint.py"),
         str(skill), *(["--evals-root", str(evals_root)] if evals_root else [])],
        capture_output=True, text=True, encoding="utf-8", env=env,
    )


def test_cli_exit_codes(tmp_path):
    ok = _cli(DEMO / "plugins" / "demo" / "skills" / "extract-terms", None)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    root = _copy_demo(tmp_path)
    skill = root / "plugins" / "demo" / "skills" / "extract-terms"
    (skill / "case.yaml").write_text("x", encoding="utf-8")
    bad = _cli(skill, None)
    assert bad.returncode == 1
    assert "skill.no-answers" in bad.stdout


def test_explicit_evals_root_overrides_default(tmp_path):
    skill = DEMO / "plugins" / "demo" / "skills" / "extract-terms"
    assert _lint(skill, tmp_path)["skill.card"].status is CheckStatus.FAILED
    assert _lint(skill, DEMO / "plugins" / "demo" / "evals")["skill.card"].status is CheckStatus.PASSED


def _skill_with_body(tmp_path, body):
    skill = tmp_path / "plugins" / "p" / "skills" / "s"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: s\ndescription: d. Do not use x.\n---\n# S\n\n" + body, encoding="utf-8")
    return skill


def test_next_steps_missing_heading_fails(tmp_path):
    skill = _skill_with_body(tmp_path, "## Steps\n\nNothing here.\n")
    results = {r.check_id: r for r in lint_next_steps(skill, {"/zavisha:init"})}
    assert results["skill.next-steps"].status is CheckStatus.FAILED


def test_next_steps_unknown_command_fails(tmp_path):
    skill = _skill_with_body(tmp_path, "## Next steps\n\n- `/zavisha:aprove` to approve\n")
    results = {r.check_id: r for r in lint_next_steps(skill, {"/zavisha:approve"})}
    assert results["skill.next-steps"].status is CheckStatus.PASSED
    assert results["skill.next-steps.refs"].status is CheckStatus.FAILED
    assert "aprove" in results["skill.next-steps.refs"].message


def test_next_steps_known_commands_pass(tmp_path):
    skill = _skill_with_body(
        tmp_path, "## Next steps\n\n- `/zavisha:init` first\n- `/analyst:user-stories`\n\n## Other\n\n`/bad:cmd` outside\n"
    )
    results = lint_next_steps(skill, {"/zavisha:init", "/analyst:user-stories"})
    assert {r.check_id for r in results} == {"skill.next-steps", "skill.next-steps.refs"}
    assert all(r.status is CheckStatus.PASSED for r in results), results


def test_repo_commands_lists_real_skills():
    commands = repo_commands(REPO / "plugins")
    assert "/zavisha:init" in commands
    assert "/analyst:user-stories" in commands


def test_next_steps_urls_and_paths_are_not_commands(tmp_path):
    skill = _skill_with_body(
        tmp_path,
        "## Next steps\n\n- open http://localhost:8080 or https://example.com/a:b\n- see docs/x:y and `/zavisha:init`\n",
    )
    results = {r.check_id: r for r in lint_next_steps(skill, {"/zavisha:init"})}
    assert results["skill.next-steps.refs"].status is CheckStatus.PASSED, results["skill.next-steps.refs"].message


def _shared_next_steps_line():
    block = (REPO / "plugins" / "zavisha" / "templates" / "project" / "claude-md-block.md").read_text(encoding="utf-8")
    bullets = [ln[2:] for ln in block.splitlines() if ln.startswith('- End with "What next"')]
    assert len(bullets) == 1, bullets
    return bullets[0]


def test_every_skill_next_steps_starts_with_shared_line():
    shared = _shared_next_steps_line()
    skills = sorted((REPO / "plugins").glob("*/skills/*/SKILL.md"))
    assert skills
    drifted = []
    for md in skills:
        section = _next_steps_section(md.read_text(encoding="utf-8")) or ""
        first = next((ln for ln in section.splitlines() if ln.strip()), "")
        if first != shared:
            drifted.append(str(md.relative_to(REPO)))
    assert not drifted, drifted


def test_user_commands_flags_phrase(tmp_path):
    skill = _skill_with_body(tmp_path, "## Steps\n\nrelay the command for the user to run\n")
    (result,) = lint_user_commands(skill)
    assert result.check_id == "skill.user-commands"
    assert result.status is CheckStatus.FAILED
    assert "line" in result.message


@pytest.mark.parametrize("line", [
    "Local tools missing: a human installs it.",
    "Never install anything; print the command for the user.",
    "stop and tell the user to install it",
])
def test_user_commands_flags_install_phrases(tmp_path, line):
    skill = _skill_with_body(tmp_path, f"## Steps\n\n{line}\n")
    (result,) = lint_user_commands(skill)
    assert result.status is CheckStatus.FAILED, line


def test_user_commands_allows_approve_lines(tmp_path):
    skill = _skill_with_body(tmp_path, "## Steps\n\nthen a human runs it: /zavisha:approve\n")
    (result,) = lint_user_commands(skill)
    assert result.status is CheckStatus.PASSED, result.message


def test_user_commands_word_approved_is_not_exempt(tmp_path):
    skill = _skill_with_body(tmp_path, "## Steps\n\nonce the file is approved, a human runs it\n")
    (result,) = lint_user_commands(skill)
    assert result.status is CheckStatus.FAILED, result.message


def test_cli_runs_user_commands_check(tmp_path):
    skill = _skill_with_body(tmp_path, "## Steps\n\nrelay the command for the user to run\n")
    out = _cli(skill, tmp_path / "evals")
    assert out.returncode == 1
    assert "skill.user-commands" in out.stdout


def test_user_commands_clean_passes(tmp_path):
    skill = _skill_with_body(tmp_path, "## Steps\n\nRun the check yourself after the click.\n")
    (result,) = lint_user_commands(skill)
    assert result.status is CheckStatus.PASSED, result.message
