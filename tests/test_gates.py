import os
import shutil
import subprocess
from datetime import date
from pathlib import Path

from zavisha_core.gates import FORBIDDEN_TERMS, check_forbidden_terms, check_version_bump, run_b1
from zavisha_core.results import CheckStatus, exit_code

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "zavisha" / "templates" / "knowledge"
OPENSPEC_FIXTURE = REPO / "tests" / "fixtures" / "openspec-project"
SCRIPT = REPO / "plugins" / "zavisha" / "scripts" / "gate.py"
TODAY = date(2026, 3, 1)  # before the templates' review_by (2026-07-01)
P = Path("knowledge/domain.md")


def _status(results, check_id):
    return [r.status for r in results if r.check_id == check_id]


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True, text=True, encoding="utf-8")


def _repo(tmp_path):
    root = tmp_path / "p"
    shutil.copytree(TEMPLATES, root / "knowledge")
    _git(root, "init", "-b", "main")
    return root


def _commit(root, message="c"):
    _git(root, "add", "-A")
    _git(root, "commit", "-m", message)


def _edit(path, old, new):
    path.write_text(path.read_text(encoding="utf-8").replace(old, new, 1), encoding="utf-8")


def _approved_repo(tmp_path):
    root = _repo(tmp_path)
    f = root / "knowledge" / "domain.md"
    _edit(f, "status: draft", "status: approved")
    _edit(f, 'version: "0.1"', 'version: "0.2"')
    _edit(f, "sources: []", 'sources: ["interview"]\nverified_by: Anna')
    _commit(root)
    return root, f


# --- forbidden terms -------------------------------------------------------------------------

def test_forbidden_term_en_and_pl():
    failed = check_forbidden_terms("Checkout must be fast", "en", P)
    assert [r.status for r in failed] == [CheckStatus.FAILED]
    assert failed[0].check_id == "b1.forbidden-term" and failed[0].location.endswith("domain.md:1")
    assert check_forbidden_terms("Proces ma być intuicyjny", "pl", P)[0].status is CheckStatus.FAILED
    assert check_forbidden_terms("Odpowiedź Szybko", "pl", P)[0].status is CheckStatus.FAILED
    assert check_forbidden_terms("Use fastening clips", "en", P)[0].status is CheckStatus.PASSED
    assert "fast" in FORBIDDEN_TERMS["en"] and "szybk" in FORBIDDEN_TERMS["pl"]


def test_forbidden_term_boundaries_and_scope():
    assert check_forbidden_terms("Lists items, etc.", "en", P)[0].status is CheckStatus.FAILED
    assert check_forbidden_terms("Rules apply (etc.)", "en", P)[0].status is CheckStatus.FAILED
    assert check_forbidden_terms("an EASY win", "en", P)[0].status is CheckStatus.FAILED
    assert check_forbidden_terms("easygoing", "en", P)[0].status is CheckStatus.PASSED
    assert check_forbidden_terms("Szybkość", "en", P)[0].status is CheckStatus.PASSED   # not an en term
    assert check_forbidden_terms("łatwy dostęp", "pl", P)[0].status is CheckStatus.FAILED
    assert check_forbidden_terms("wołatwy", "pl", P)[0].status is CheckStatus.PASSED    # prefix only
    text = "ok\n```\nfast\n```\nUse `fast` and `easy` here\nline five is fast\n"
    results = check_forbidden_terms(text, "en", P)
    assert [r.location for r in results if r.status is CheckStatus.FAILED] == [f"{P}:6"]


def test_forbidden_term_unknown_language_falls_back_with_note():
    results = check_forbidden_terms("must be fast", "de", P)
    assert CheckStatus.FAILED in {r.status for r in results}
    assert CheckStatus.UNVERIFIED in {r.status for r in results}


# --- version bump ----------------------------------------------------------------------------

def test_version_bump_detects_silent_change(tmp_path):
    root, f = _approved_repo(tmp_path)
    assert check_version_bump(root, f).status is CheckStatus.PASSED       # unchanged
    _edit(f, "Example: order", "Example: purchase")
    result = check_version_bump(root, f)
    assert result.check_id == "b1.version-bump" and result.status is CheckStatus.FAILED
    _edit(f, 'version: "0.2"', 'version: "0.3"')
    _edit(f, "status: approved", "status: draft")
    assert check_version_bump(root, f).status is CheckStatus.PASSED


def test_version_bump_base_ref_and_new_file(tmp_path):
    root, f = _approved_repo(tmp_path)
    _git(root, "branch", "base")
    _edit(f, "Example: order", "Example: purchase")
    _commit(root)
    assert check_version_bump(root, f).status is CheckStatus.PASSED       # HEAD already has the change
    assert check_version_bump(root, f, base="base").status is CheckStatus.FAILED
    new = root / "knowledge" / "extra.md"
    new.write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    assert check_version_bump(root, new, base="base").status is CheckStatus.PASSED   # absent at base


def test_version_bump_draft_base_may_change_freely(tmp_path):
    root = _repo(tmp_path)
    _commit(root)
    f = root / "knowledge" / "domain.md"
    _edit(f, "Example: order", "Example: purchase")
    assert check_version_bump(root, f).status is CheckStatus.PASSED


def test_version_bump_no_git_unverified(tmp_path):
    root = tmp_path / "plain"
    shutil.copytree(TEMPLATES, root / "knowledge")
    result = check_version_bump(root, root / "knowledge" / "domain.md")
    assert result.status is CheckStatus.UNVERIFIED and "git" in result.message


def test_version_bump_unknown_base_and_git_missing(tmp_path):
    root, f = _approved_repo(tmp_path)
    unknown = check_version_bump(root, f, base="no-such-ref")
    assert unknown.status is CheckStatus.UNVERIFIED and "no-such-ref" in unknown.message

    def no_git(*a, **k):
        raise FileNotFoundError("git")

    assert check_version_bump(root, f, run=no_git).status is CheckStatus.UNVERIFIED

    def slow(cmd, **k):
        raise subprocess.TimeoutExpired(cmd, 1)

    assert check_version_bump(root, f, run=slow).status is CheckStatus.UNVERIFIED


# --- run_b1 ----------------------------------------------------------------------------------

def test_b1_on_file_without_frontmatter_errors(tmp_path):
    root, f = _approved_repo(tmp_path)
    f.write_text("# Domain without frontmatter\n", encoding="utf-8")
    results = run_b1(root, [f], None)
    errors = [r for r in results if r.status is CheckStatus.ERROR]
    assert errors and all(str(f) in (r.location or "") for r in errors)
    broken = root / "knowledge" / "product.md"
    broken.write_text("---\nlayer: [unclosed\n---\n", encoding="utf-8")
    assert any(r.status is CheckStatus.ERROR for r in run_b1(root, [broken], None))
    missing = run_b1(root, [root / "knowledge" / "nope.md"], None)
    assert any(r.status is CheckStatus.ERROR for r in missing)


def test_b1_changed_from(tmp_path):
    root = _repo(tmp_path)
    _commit(root)
    _git(root, "checkout", "-b", "feature")
    _edit(root / "knowledge" / "domain.md", "Example: order", "Example: purchase")
    _commit(root)
    results = run_b1(root, None, "main")
    locations = [r.location or "" for r in results]
    assert any("domain.md" in loc for loc in locations)
    assert not any("product.md" in loc or "architecture.md" in loc for loc in locations)
    # uncommitted and untracked changes count too
    _edit(root / "knowledge" / "architecture.md", "Status: draft", "Status: draft.")
    (root / "knowledge" / "extra.md").write_text("notes\n", encoding="utf-8")
    (root / "outside.md").write_text("x\n", encoding="utf-8")
    locations = [r.location or "" for r in run_b1(root, None, "main")]
    assert any("architecture.md" in loc for loc in locations)
    assert not any("product.md" in loc or "outside.md" in loc for loc in locations)


def test_b1_changed_from_unknown_ref_is_unverified(tmp_path):
    root = _repo(tmp_path)
    _commit(root)
    results = run_b1(root, None, "no-such-ref")
    assert CheckStatus.UNVERIFIED in {r.status for r in results} and exit_code(results) == 2


def test_b1_changed_from_flags_silent_edit_of_approved(tmp_path):
    root, f = _approved_repo(tmp_path)
    _git(root, "checkout", "-b", "feature")
    _edit(f, "Example: order", "Example: purchase")
    _commit(root)
    results = run_b1(root, None, "main")
    assert CheckStatus.FAILED in _status(results, "b1.version-bump")


def test_b1_business_rule_forbidden_term(tmp_path):
    root = _repo(tmp_path)
    _commit(root)
    f = root / "knowledge" / "domain.md"
    _edit(f, "an order ships only after payment is confirmed", "checkout must be fast")
    results = run_b1(root, [f], None)
    hit = [r for r in results if r.check_id == "b1.forbidden-term" and r.status is CheckStatus.FAILED]
    assert len(hit) == 1 and ":" in (hit[0].location or "")
    # the same word in a glossary row or in the Source column is not a criterion
    _edit(f, "checkout must be fast", "an order ships only after payment is confirmed")
    _edit(f, "A confirmed purchase by one customer", "fast to buy")
    _edit(f, "| ASSUMPTION |\n\n<!-- section: business-rules", "| fast |\n\n<!-- section: business-rules")
    assert not [r for r in run_b1(root, [f], None)
                if r.check_id == "b1.forbidden-term" and r.status is CheckStatus.FAILED]


def test_b1_polish_language_from_config(tmp_path):
    root = _repo(tmp_path)
    (root / ".zavisha").mkdir()
    (root / ".zavisha" / "config.yml").write_text("language: pl\n", encoding="utf-8")
    _commit(root)
    f = root / "knowledge" / "domain.md"
    _edit(f, "an order ships only after payment is confirmed", "proces ma byc intuicyjny")
    assert any(r.check_id == "b1.forbidden-term" and r.status is CheckStatus.FAILED
               for r in run_b1(root, [f], None))


def test_b1_unsupported_language_is_unverified_note(tmp_path):
    root = _repo(tmp_path)
    (root / ".zavisha").mkdir()
    (root / ".zavisha" / "config.yml").write_text("language: xx\n", encoding="utf-8")
    _commit(root)
    results = run_b1(root, [root / "knowledge" / "domain.md"], None)
    notes = [r for r in results if r.check_id == "b1.config"]
    assert len(notes) == 1 and notes[0].status is CheckStatus.UNVERIFIED


def test_b1_full_run_on_clean_repo_and_openspec(tmp_path):
    root = _repo(tmp_path)
    shutil.copytree(OPENSPEC_FIXTURE / "openspec", root / "openspec")
    _commit(root)
    results = run_b1(root, None, None, today=TODAY)
    assert not [r for r in results if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)], results
    assert any(r.check_id.startswith("knowledge.") for r in results)
    assert any(r.check_id == "spec.normative" for r in results)
    assert "b1.version-bump" in {r.check_id for r in results}


def test_b1_spec_requirement_forbidden_term_and_unreadable_spec(tmp_path):
    root = _repo(tmp_path)
    shutil.copytree(OPENSPEC_FIXTURE / "openspec", root / "openspec")
    _commit(root)
    spec = next((root / "openspec" / "changes" / "add-task-reminders" / "specs").rglob("spec.md"))
    text = spec.read_text(encoding="utf-8")
    spec.write_text(text.replace("SHALL", "SHALL quickly", 1), encoding="utf-8")
    results = run_b1(root, [spec], None)
    hit = [r for r in results if r.check_id == "b1.forbidden-term" and r.status is CheckStatus.FAILED]
    assert len(hit) == 1 and "spec.md:" in hit[0].location
    spec.write_bytes(b"\xff\xfe\x00bad")
    assert any(r.status is CheckStatus.ERROR for r in run_b1(root, [spec], None))


def test_b1_status_file_without_frontmatter_is_skipped_unless_explicit(tmp_path):
    root = _repo(tmp_path)
    shutil.copytree(OPENSPEC_FIXTURE / "openspec", root / "openspec")
    _commit(root)
    proposal = root / "openspec" / "changes" / "add-task-reminders" / "proposal.md"
    implicit = run_b1(root, None, None, today=TODAY)
    assert not [r for r in implicit if r.check_id == "b1.version-bump" and r.status is CheckStatus.ERROR]
    explicit = run_b1(root, [proposal], None)
    assert any(r.status is CheckStatus.ERROR for r in explicit)


def test_b1_out_of_scope_target_errors(tmp_path):
    root = _repo(tmp_path)
    (root / "README.md").write_text("x\n", encoding="utf-8")
    assert any(r.status is CheckStatus.ERROR for r in run_b1(root, [root / "README.md"], None))


# --- CLI -------------------------------------------------------------------------------------

def _cli(*args, cwd):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    return subprocess.run(["uv", "run", "--script", str(SCRIPT), *args], cwd=cwd, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=180)


def test_cli_exit_codes(tmp_path):
    root, f = _approved_repo(tmp_path)
    ok = _cli("b1", "knowledge/domain.md", "--root", str(root), cwd=root)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "b1.version-bump" in ok.stdout
    _edit(f, "Example: order", "Example: purchase")
    failed = _cli("b1", str(f), "--root", str(root), cwd=tmp_path)
    assert failed.returncode == 1 and "b1.version-bump" in failed.stdout
    plain = tmp_path / "plain"
    shutil.copytree(TEMPLATES, plain / "knowledge")
    unverified = _cli("b1", "knowledge/domain.md", "--root", str(plain), cwd=plain)
    assert unverified.returncode == 2 and "unverified" in unverified.stdout


def test_cli_changed_from_and_root_fallback(tmp_path):
    root = _repo(tmp_path)
    _commit(root)
    _git(root, "checkout", "-b", "feature")
    _edit(root / "knowledge" / "domain.md", "Example: order", "Example: purchase")
    result = _cli("b1", "--changed-from", "main", cwd=root)
    assert "domain.md" in result.stdout and "product.md" not in result.stdout
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(root)}
    via_env = subprocess.run(["uv", "run", "--script", str(SCRIPT), "b1", "--changed-from", "main"], cwd=tmp_path,
                             env=env, capture_output=True, text=True, encoding="utf-8", timeout=180)
    assert "domain.md" in via_env.stdout
