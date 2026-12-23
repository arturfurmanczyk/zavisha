import os
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

from zavisha_core.gates import FORBIDDEN_TERMS, check_forbidden_terms, check_version_bump, run_b1
from zavisha_core.results import CheckStatus, exit_code
from zavisha_core.spec_engine import run_bounded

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


def _approved_change(tmp_path):
    root = _repo(tmp_path)
    shutil.copytree(OPENSPEC_FIXTURE / "openspec", root / "openspec")
    cdir = root / "openspec" / "changes" / "add-task-reminders"
    p = cdir / "proposal.md"
    head = '---\nstatus: approved\nversion: "0.2"\nverified_by: "Anna/2026-01-01"\n---\n'
    p.write_text(head + p.read_text(encoding="utf-8"), encoding="utf-8")
    _commit(root)
    return root, cdir, p


def _approved_repo(tmp_path):
    root = _repo(tmp_path)
    f = root / "knowledge" / "domain.md"
    _edit(f, "status: draft", "status: approved")
    _edit(f, 'version: "0.1"', 'version: "0.2"')
    _edit(f, "sources: []", 'sources: ["interview"]\nverified_by: Anna')
    _edit(f, "owner: TBD", "owner: Anna")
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
    product = root / "knowledge" / "product.md"           # draft at base: nothing was approved
    product.write_text("# Product without frontmatter\n", encoding="utf-8")
    results = run_b1(root, [product], None)
    errors = [r for r in results if r.status is CheckStatus.ERROR]
    assert errors and all(str(product) in (r.location or "") for r in errors)
    broken = root / "knowledge" / "architecture.md"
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


def _change_record(root):
    from datetime import datetime

    from zavisha_core.changes import new_change
    record = new_change(root, "Due-soon reminder", "team", datetime(2026, 3, 1, 9, 0)) / "change.md"
    _edit(record, "owner: TBD", "owner: Ann")
    _edit(record, "sources: []", 'sources:\n  - "synthetic request"')
    text = record.read_text(encoding="utf-8")
    text = re.sub(r"^Problem: <[^\n]*>$", "Problem: reminders come too late (ASSUMPTION)", text, flags=re.M)
    text = re.sub(r"^Goal: <[^\n]*>$", "Goal: fewer missed due dates (ASSUMPTION)", text, flags=re.M)
    record.write_text(text, encoding="utf-8")
    return record


def test_b1_change_record_is_in_scope(tmp_path):
    root = _repo(tmp_path)
    record = _change_record(root)
    _commit(root)
    results = run_b1(root, [record], None, today=TODAY)
    assert not _status(results, "b1.scope"), results
    assert not [r for r in results if r.status in (CheckStatus.ERROR, CheckStatus.FAILED,
                                                    CheckStatus.UNVERIFIED)
                and r.check_id != "flags.coverage"], results
    assert _status(results, "flags.coverage") == [CheckStatus.UNVERIFIED]
    assert _status(results, "b1.version-bump") == [CheckStatus.PASSED]
    assert _status(results, "meta.owner") == [CheckStatus.PASSED]


def _flag(root, changes=(), found_by="start: change.md", source="S-001#page-1"):
    from zavisha_core import flags
    fid, _ = flags.add(root, "law", "Form collects PESEL", source, found_by, list(changes), TODAY)
    return fid


def test_b1_named_record_with_linked_flag(tmp_path):
    root = _repo(tmp_path)
    record = _change_record(root)
    _flag(root, [record.parent.name])
    results = run_b1(root, [record], None, today=TODAY)
    assert _status(results, "flags.open") == [CheckStatus.UNVERIFIED]
    assert len(_status(results, "flags.way")) == 1
    assert len(_status(results, "flags.register")) == 1


def test_b1_full_run_flag_rows_appear_once(tmp_path):
    from datetime import datetime

    from zavisha_core.changes import new_change
    root = _repo(tmp_path)
    first = _change_record(root)
    new_change(root, "Second change", "team", datetime(2026, 3, 2, 9, 0))
    _flag(root)
    _commit(root)
    results = run_b1(root, None, None, today=TODAY)
    assert first.is_file()
    assert len(_status(results, "flags.unassigned")) == 1
    assert len(_status(results, "flags.register")) == 1
    coverage = [r.message for r in results if r.check_id == "flags.coverage"]
    assert len(coverage) == 2 and any(first.parent.name in m for m in coverage)


def test_b1_identical_rows_of_other_checks_are_kept(tmp_path, monkeypatch):
    from zavisha_core import gates
    from zavisha_core.results import CheckResult
    root = _repo(tmp_path)
    row = CheckResult("bpmn.start", CheckStatus.PASSED, "one start")
    monkeypatch.setattr(gates, "_analysis_checks", lambda *_: [row])
    targets = [root / "knowledge" / "domain.md", root / "knowledge" / "product.md"]
    assert all(t.is_file() for t in targets)
    assert run_b1(root, targets, None, today=TODAY).count(row) == 2


def test_b1_named_proposal_checks_its_change_record(tmp_path):
    from datetime import datetime

    from zavisha_core.changes import new_change
    root = _repo(tmp_path)
    shutil.copytree(OPENSPEC_FIXTURE / "openspec", root / "openspec")
    new_change(root, "add task reminders", "team", datetime(2026, 3, 1, 9, 0))
    proposal = root / "openspec" / "changes" / "add-task-reminders" / "proposal.md"
    results = run_b1(root, [proposal], None, today=TODAY)
    assert "flags.coverage" in {r.check_id for r in results}


def test_b1_knowledge_file_named_in_found_by(tmp_path):
    root = _repo(tmp_path)
    _flag(root, found_by="start: knowledge/domain.md")
    results = run_b1(root, [root / "knowledge" / "domain.md"], None, today=TODAY)
    assert "flags.open" in {r.check_id for r in results}


def test_b1_full_run_without_register_has_no_flag_rows(tmp_path):
    root = _repo(tmp_path)
    _commit(root)
    results = run_b1(root, None, None, today=TODAY)
    assert not [r for r in results if r.check_id.startswith("flags.")]


def test_b1_record_without_flags_section_skipped_only_when_named(tmp_path):
    root = _repo(tmp_path)
    record = _change_record(root)
    _commit(root)
    _edit(record, "<!-- section: flags -->\n", "")
    named = run_b1(root, [record], None, today=TODAY)
    assert _status(named, "flags.open") == [CheckStatus.SKIPPED]
    implicit = run_b1(root, None, "HEAD", today=TODAY)
    assert any(r.check_id == "b1.version-bump" for r in implicit)
    assert not [r for r in implicit if r.check_id.startswith("flags.") and r.status is CheckStatus.SKIPPED]


def test_b1_change_record_metadata_and_silent_edit(tmp_path):
    root = _repo(tmp_path)
    record = _change_record(root)
    _edit(record, "owner: Ann", "owner: ''")
    assert _status(run_b1(root, [record], None, today=TODAY), "meta.owner") == [CheckStatus.FAILED]
    _edit(record, "owner: ''", "owner: Ann")
    _edit(record, "status: draft", "status: approved\nverified_by: Ann/2026-03-01")
    _commit(root)
    _edit(record, "# Change record", "# Change record\n\nSilently widened scope.")
    assert CheckStatus.FAILED in _status(run_b1(root, [record], None, today=TODAY), "b1.version-bump")


def test_b1_other_files_in_change_dir_stay_out_of_scope(tmp_path):
    root = _repo(tmp_path)
    progress = _change_record(root).parent / "progress.md"
    assert CheckStatus.ERROR in _status(run_b1(root, [progress], None, today=TODAY), "b1.scope")


# --- fix round 1 -----------------------------------------------------------------------------

def _bump(results):
    return [r for r in results if r.check_id == "b1.version-bump"]


def _has(results, status, text=""):
    return any(r.check_id == "b1.version-bump" and r.status is status and text in r.message for r in _bump(results))


def test_approved_file_losing_frontmatter_fails(tmp_path):
    root, f = _approved_repo(tmp_path)
    f.write_text("# Domain without frontmatter\n", encoding="utf-8")
    result = check_version_bump(root, f)
    assert result.status is CheckStatus.FAILED and "frontmatter" in result.message
    assert _has(run_b1(root, [f], None), CheckStatus.FAILED, "frontmatter")
    assert _has(run_b1(root, None, None, today=TODAY), CheckStatus.FAILED, "frontmatter")
    assert _has(run_b1(root, None, "HEAD"), CheckStatus.FAILED, "frontmatter")
    f.write_text("---\nlayer: [unclosed\n---\n", encoding="utf-8")
    assert check_version_bump(root, f).status is CheckStatus.FAILED


def test_approved_proposal_losing_frontmatter_fails(tmp_path):
    root, cdir, p = _approved_change(tmp_path)
    p.write_text("# Proposal\n", encoding="utf-8")
    assert _has(run_b1(root, None, None, today=TODAY), CheckStatus.FAILED, "frontmatter")


def test_unparsable_baseline_is_unverified(tmp_path):
    root = _repo(tmp_path)
    f = root / "knowledge" / "domain.md"
    good = f.read_text(encoding="utf-8")
    f.write_text("---\nlayer: [unclosed\n---\nbody\n", encoding="utf-8")
    _commit(root)
    f.write_text(good, encoding="utf-8")
    assert check_version_bump(root, f).status is CheckStatus.UNVERIFIED


def test_deleted_approved_artifact_is_unverified(tmp_path):
    root, f = _approved_repo(tmp_path)
    f.unlink()
    assert _has(run_b1(root, None, None, today=TODAY), CheckStatus.UNVERIFIED, "deleted")
    assert _has(run_b1(root, None, "HEAD"), CheckStatus.UNVERIFIED, "deleted")
    assert _has(run_b1(root, [f], None), CheckStatus.UNVERIFIED, "deleted")
    _git(root, "checkout", "-b", "feature")
    _commit(root)
    assert _has(run_b1(root, None, "main"), CheckStatus.UNVERIFIED, "deleted")


def test_deleted_approved_change_is_unverified(tmp_path):
    root, cdir, p = _approved_change(tmp_path)
    shutil.rmtree(cdir)
    assert _has(run_b1(root, None, None, today=TODAY), CheckStatus.UNVERIFIED, "deleted")
    assert _has(run_b1(root, None, "HEAD"), CheckStatus.UNVERIFIED, "deleted")


def test_deleted_draft_is_not_reported(tmp_path):
    root = _repo(tmp_path)
    _commit(root)
    (root / "knowledge" / "domain.md").unlink()
    assert not _has(run_b1(root, None, "HEAD"), CheckStatus.UNVERIFIED, "deleted")


def test_renamed_approved_file_is_compared_with_old_path(tmp_path):
    root, f = _approved_repo(tmp_path)
    new = root / "knowledge" / "domain-renamed.md"
    _git(root, "mv", "knowledge/domain.md", "knowledge/domain-renamed.md")
    assert check_version_bump(root, new).status is CheckStatus.PASSED
    assert not _has(run_b1(root, None, "HEAD"), CheckStatus.UNVERIFIED, "deleted")
    _edit(new, "Example: order", "Example: purchase")
    assert check_version_bump(root, new).status is CheckStatus.FAILED
    assert _has(run_b1(root, None, "HEAD"), CheckStatus.FAILED)


def test_untracked_move_of_approved_file_is_not_a_pass(tmp_path):
    root, f = _approved_repo(tmp_path)
    new = root / "knowledge" / "moved.md"
    new.write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    f.unlink()
    assert _has(run_b1(root, None, "HEAD"), CheckStatus.UNVERIFIED, "deleted")


def test_approved_change_covers_whole_directory(tmp_path):
    root, cdir, p = _approved_change(tmp_path)
    assert check_version_bump(root, p).status is CheckStatus.PASSED
    assert _has(run_b1(root, None, None, today=TODAY), CheckStatus.PASSED)
    tasks = cdir / "tasks.md"
    tasks.write_text(tasks.read_text(encoding="utf-8") + "\n- [ ] extra\n", encoding="utf-8")
    failed = [r for r in run_b1(root, None, None, today=TODAY) if r.status is CheckStatus.FAILED
              and r.check_id == "b1.version-bump"]
    assert failed and "tasks.md" in failed[0].message
    assert any("tasks.md" in r.message for r in run_b1(root, [tasks], None) if r.status is CheckStatus.FAILED)
    tasks.write_text(tasks.read_text(encoding="utf-8").replace("\n- [ ] extra\n", ""), encoding="utf-8")
    (cdir / "design.md").write_text("# Design\n", encoding="utf-8")
    assert any("design.md" in r.message for r in run_b1(root, None, None, today=TODAY)
               if r.status is CheckStatus.FAILED)
    (cdir / "design.md").unlink()
    tasks.unlink()
    assert any("tasks.md" in r.message for r in run_b1(root, None, None, today=TODAY)
               if r.status is CheckStatus.FAILED)
    _git(root, "checkout", "--", "openspec")
    _edit(p, 'version: "0.2"', 'version: "0.3"')
    _edit(p, "status: approved", "status: draft")
    tasks.write_text("changed\n", encoding="utf-8")
    assert check_version_bump(root, p).status is CheckStatus.PASSED


def test_changed_from_checks_proposal_when_other_change_file_changed(tmp_path):
    root, cdir, p = _approved_change(tmp_path)
    _git(root, "checkout", "-b", "feature")
    (cdir / "tasks.md").write_text("changed\n", encoding="utf-8")
    _commit(root)
    assert _has(run_b1(root, None, "main"), CheckStatus.FAILED, "tasks.md")


def test_changed_from_uses_merge_base(tmp_path):
    root, f = _approved_repo(tmp_path)
    _git(root, "checkout", "-b", "feature")
    _edit(f, "Example: order", "Example: purchase")           # silent edit, version stays 0.2
    _commit(root)
    _git(root, "checkout", "main")
    _edit(f, 'version: "0.2"', 'version: "0.3"')               # main moved on with a new approved version
    _edit(f, "Example: order", "Example: shipment")
    _commit(root)
    _git(root, "checkout", "feature")
    assert _has(run_b1(root, None, "main"), CheckStatus.FAILED)


def test_changed_from_without_merge_base_is_one_unverified_result(tmp_path):
    root, f = _approved_repo(tmp_path)
    _git(root, "checkout", "--orphan", "other")
    _commit(root, "unrelated")
    results = run_b1(root, None, "main")
    assert [r.status for r in results] == [CheckStatus.UNVERIFIED] and "merge" in results[0].message


def test_frontmatter_only_edit_fails_but_approval_fields_do_not(tmp_path):
    root, f = _approved_repo(tmp_path)
    _edit(f, 'sources: ["interview"]', 'sources: ["interview", "workshop"]')
    result = check_version_bump(root, f)
    assert result.status is CheckStatus.FAILED and "sources" in result.message
    _git(root, "checkout", "--", "knowledge")
    _edit(f, "verified_by: Anna", "verified_by: Boris")
    assert check_version_bump(root, f).status is CheckStatus.PASSED


def test_fences_track_marker_and_length():
    text = "````\n```\nfast\n````\nfast here\n~~~\nfast\n~~~\n"
    failed = [r.location for r in check_forbidden_terms(text, "en", P) if r.status is CheckStatus.FAILED]
    assert failed == [f"{P}:5"]


def test_unclosed_fence_ends_at_eof_with_unverified_note():
    results = check_forbidden_terms("fast one\n```\nfast two\n", "en", P)
    assert [r.location for r in results if r.status is CheckStatus.FAILED] == [f"{P}:1"]
    assert any(r.status is CheckStatus.UNVERIFIED and "fence" in r.message for r in results)


def test_requirement_heading_is_scanned(tmp_path):
    root = _repo(tmp_path)
    shutil.copytree(OPENSPEC_FIXTURE / "openspec", root / "openspec")
    _commit(root)
    spec = next((root / "openspec" / "changes" / "add-task-reminders" / "specs").rglob("spec.md"))
    text = spec.read_text(encoding="utf-8")
    first = next(ln for ln in text.splitlines() if ln.startswith("### Requirement:"))
    spec.write_text(text.replace(first, first + " is fast", 1), encoding="utf-8")
    hit = [r for r in run_b1(root, [spec], None) if r.check_id == "b1.forbidden-term" and r.status is CheckStatus.FAILED]
    assert len(hit) == 1


def test_business_rule_rows_without_id_are_scanned(tmp_path):
    root = _repo(tmp_path)
    _commit(root)
    f = root / "knowledge" / "domain.md"
    _edit(f, "| RULE-001 ", "| fast checkout rule | - | ASSUMPTION |\n| RULE-001 ")
    hit = [r for r in run_b1(root, [f], None) if r.check_id == "b1.forbidden-term" and r.status is CheckStatus.FAILED]
    assert len(hit) == 1


def test_full_run_version_checks_every_knowledge_markdown(tmp_path):
    root, f = _approved_repo(tmp_path)
    extra = root / "knowledge" / "extra.md"
    extra.write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    _commit(root)
    _edit(extra, "Example: order", "Example: purchase")
    failed = [r for r in run_b1(root, None, None, today=TODAY)
              if r.check_id == "b1.version-bump" and r.status is CheckStatus.FAILED]
    assert len(failed) == 1 and "extra.md" in failed[0].location


def test_changed_from_delete_only_commit_in_approved_change_fails(tmp_path):
    root, cdir, p = _approved_change(tmp_path)
    _git(root, "checkout", "-b", "feature")
    _git(root, "rm", "-q", "openspec/changes/add-task-reminders/tasks.md")
    _commit(root)
    assert _has(run_b1(root, None, "main"), CheckStatus.FAILED, "tasks.md")


def test_changed_from_move_out_of_approved_change_fails(tmp_path):
    root, cdir, p = _approved_change(tmp_path)
    _git(root, "checkout", "-b", "feature")
    _git(root, "mv", "openspec/changes/add-task-reminders/tasks.md", "moved-tasks.md")
    _commit(root)
    assert _has(run_b1(root, None, "main"), CheckStatus.FAILED, "tasks.md")


def test_listing_baseline_failure_is_unverified_not_silent(tmp_path):
    root, f = _approved_repo(tmp_path)

    def failing(cmd, **kw):
        if "ls-tree" in cmd and "-r" in cmd:
            return subprocess.CompletedProcess(cmd, 128, "", "fatal: boom")
        return run_bounded(cmd, **kw)

    def slow(cmd, **kw):
        if "ls-tree" in cmd and "-r" in cmd:
            raise subprocess.TimeoutExpired(cmd, 1)
        return run_bounded(cmd, **kw)

    for runner in (failing, slow):
        results = run_b1(root, None, "HEAD", run=runner)
        assert _has(results, CheckStatus.UNVERIFIED, "approved artifacts"), results
        assert exit_code(results) == 2


def test_changed_from_messages_name_the_merge_base(tmp_path):
    root, f = _approved_repo(tmp_path)
    _git(root, "checkout", "-b", "feature")
    new = root / "knowledge" / "extra.md"
    new.write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    messages = [r.message for r in run_b1(root, None, "main") if r.check_id == "b1.version-bump"]
    assert messages and all("merge-base of main" in m for m in messages), messages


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


def test_cli_notes_restricted_run(tmp_path):
    root, f = _approved_repo(tmp_path)
    restricted = _cli("b1", "knowledge/domain.md", "--root", str(root), cwd=root)
    assert "cross-file" in restricted.stdout
    full = _cli("b1", "--root", str(root), cwd=root)
    assert "cross-file" not in full.stdout


# --- analysis artifacts in B1 --------------------------------------------------------------------------

ANALYST_TEMPLATES = REPO / "plugins" / "analyst" / "templates" / "analysis"


def _stories_file(root, story_rows, criteria_rows):
    from zavisha_core.analysis_spec import create_artifact
    path, _ = create_artifact(root, "user-stories", ANALYST_TEMPLATES, TODAY, slug="s")
    text = path.read_text(encoding="utf-8")
    import re
    text = re.sub(r"(?m)^\| US-NNN.*$", "\n".join(story_rows), text)
    text = re.sub(r"(?m)^\| AC-NNN.*$", "\n".join(criteria_rows), text)
    path.write_text(text, encoding="utf-8")
    return path


def test_b1_runs_analysis_checks_for_artifacts(tmp_path):
    root = _repo(tmp_path)
    path = _stories_file(root, ["| US-001 | ROLE-001 | x | y | must | ASSUMPTION |"],
                         ["| AC-001 | US-009 | a | b | c | ASSUMPTION |"])
    for targets in (None, [path]):
        results = run_b1(root, targets, None, today=TODAY)
        assert CheckStatus.FAILED in _status(results, "analysis.story-criteria"), targets
        assert any(r.check_id == "analysis.story-criteria" and "US-001" in r.message for r in results)


def test_b1_analysis_checks_pass_for_good_artifact(tmp_path):
    root = _repo(tmp_path)
    path = _stories_file(root, ["| US-001 | ROLE-001 | x | y | GOAL-001 |  | should | ASSUMPTION |"],
                         ["| AC-001 | US-001 | happy | a | b | c | ASSUMPTION |"])
    domain = root / "knowledge" / "domain.md"  # the template's `Example:` role is a placeholder, not a role
    domain.write_text(domain.read_text(encoding="utf-8").replace("| ROLE-001 | Example: support agent |",
                                                                 "| ROLE-001 | support agent |", 1), encoding="utf-8")
    product = root / "knowledge" / "product.md"  # likewise the `Example:` goal is not a goal
    product.write_text(product.read_text(encoding="utf-8").replace("| GOAL-001 | PROB-NNN | Example: ", "| GOAL-001 | no data | ", 1),
                       encoding="utf-8")
    results = run_b1(root, [path], None, today=TODAY)
    epic_checks = {"analysis.epic-defined", "analysis.epic-stories", "analysis.epic-goal", "analysis.epic-consistency"}
    assert not [r for r in results if r.check_id.startswith("analysis.") and r.status is not CheckStatus.PASSED
                and r.check_id not in epic_checks]
    assert {r.status for r in results if r.check_id in epic_checks} == {CheckStatus.SKIPPED}


def test_b1_plain_knowledge_unchanged(tmp_path):
    root = _repo(tmp_path)
    results = run_b1(root, [root / "knowledge" / "domain.md"], None, today=TODAY)
    assert not [r for r in results if r.check_id.startswith("analysis.")]
    assert not [r for r in run_b1(root, None, None, today=TODAY) if r.check_id.startswith("analysis.")]


# --- architect artifacts in B1 -------------------------------------------------------------------------

ARCHITECT_TEMPLATES = REPO / "plugins" / "architect" / "templates" / "architecture"


def test_gate_runs_arch_checks(tmp_path):
    from zavisha_core.architecture_spec import create_arch_artifact
    root = _repo(tmp_path)
    path, _ = create_arch_artifact(root, "adr", ARCHITECT_TEMPLATES, TODAY, slug="queue")
    import re
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^\| <option> .*$", "| Queue | async | decoupled | harder to debug | ASSUMPTION A-001 |", text)
    path.write_text(text, encoding="utf-8")
    for targets in (None, [path]):
        results = run_b1(root, targets, None, today=TODAY)
        assert CheckStatus.FAILED in _status(results, "arch.adr-options"), targets
    assert exit_code(run_b1(root, [path], None, today=TODAY)) == 1
    text = path.read_text(encoding="utf-8").replace(
        "| Queue | async | decoupled | harder to debug | ASSUMPTION A-001 |",
        "| Queue | async | decoupled | harder to debug | ASSUMPTION A-001 |\n"
        "| Cron | polling | cheap | latency | ASSUMPTION A-001 |")
    path.write_text(text, encoding="utf-8")
    results = run_b1(root, [path], None, today=TODAY)
    assert _status(results, "arch.adr-options") == [CheckStatus.PASSED]


# --- diagram artifacts in B1 ---------------------------------------------------------------------------


def test_b1_runs_diagram_checks(tmp_path):
    from zavisha_core.diagram_spec import create_diagram
    root = _repo(tmp_path)
    path, _ = create_diagram(root, "data-flow", "flow", REPO / "plugins" / "diagram" / "templates" / "diagram", TODAY)
    _edit(path, "| <id> | process | <name> |  |  | ASSUMPTION |", "| a | process | A |  |  | ASSUMPTION |")
    _edit(path, "| <from> | <to> |", "| a | ghost |")
    for targets in (None, [path]):
        results = run_b1(root, targets, None, today=TODAY)
        assert CheckStatus.FAILED in _status(results, "diagram.edge-endpoints"), targets


# --- change.problem-goal -------------------------------------------------------------------------

def _pg_record(tmp_path, way, lines):
    from datetime import datetime

    from zavisha_core.artifact import parse_artifact
    from zavisha_core.changes import new_change
    record = new_change(tmp_path, "Courier app", way, datetime(2026, 3, 1, 9, 0)) / "change.md"
    text = record.read_text(encoding="utf-8")
    if lines is None:
        start = text.index("<!-- section: problem-and-goal -->")
        text = text[:start] + text[text.index("<!-- section: way-and-why -->"):]
    else:
        for label, value in lines.items():
            text = re.sub(rf"^{re.escape(label)} <[^\n]*>$", lambda _m: f"{label} {value}", text, flags=re.M)
    record.write_text(text, encoding="utf-8")
    return parse_artifact(record)


def _pg(art):
    from zavisha_core.changes import check_problem_goal
    found = check_problem_goal(art)
    assert [r.check_id for r in found] == ["change.problem-goal"], found
    return found[0]


def test_problem_goal_missing_section_skipped(tmp_path):
    assert _pg(_pg_record(tmp_path, "team", None)).status is CheckStatus.SKIPPED


def test_problem_goal_placeholder_failed(tmp_path):
    assert _pg(_pg_record(tmp_path, "team", {})).status is CheckStatus.FAILED


def test_problem_goal_team_assumption_passed(tmp_path):
    art = _pg_record(tmp_path, "team", {"Problem:": "couriers report late (ASSUMPTION)",
                                       "Goal:": "fewer calls (ASSUMPTION)"})
    assert _pg(art).status is CheckStatus.PASSED


def test_problem_goal_explore_without_ids_unverified(tmp_path):
    lines = {"Problem:": "couriers report late (ASSUMPTION)", "Goal:": "fewer calls (ASSUMPTION)"}
    assert _pg(_pg_record(tmp_path, "explore", lines)).status is CheckStatus.UNVERIFIED
    lines["Stated solution:"] = "mobile app\n\nGo on without analysis: ROLE-001, 2026-12-16"
    found = _pg(_pg_record(tmp_path / "b", "explore", lines))
    assert found.status is CheckStatus.UNVERIFIED and "Go on without analysis" in found.message


def test_problem_goal_full_with_goal_id_passed(tmp_path):
    art = _pg_record(tmp_path, "full", {"Problem:": "PROB-003 couriers report late",
                                       "Goal:": "GOAL-002 fewer calls about failed deliveries"})
    assert _pg(art).status is CheckStatus.PASSED


def test_problem_goal_reads_marked_labels(tmp_path):
    art = _pg_record(tmp_path, "team", {})
    body = art.path.read_text(encoding="utf-8")
    body = re.sub(r"^Problem: <[^\n]*>$", "- **Problem:** late reports (ASSUMPTION)", body, flags=re.M)
    body = re.sub(r"^Goal: <[^\n]*>$", "- **Goal:** fewer calls (ASSUMPTION)", body, flags=re.M)
    art.path.write_text(body, encoding="utf-8")
    from zavisha_core.artifact import parse_artifact
    assert _pg(parse_artifact(art.path)).status is CheckStatus.PASSED


def test_b1_reports_problem_goal_on_change_record(tmp_path):
    root = _repo(tmp_path)
    record = _change_record(root)
    _edit(record, "Goal: fewer missed due dates (ASSUMPTION)", "Goal: <x>")
    assert _status(run_b1(root, [record], None, today=TODAY), "change.problem-goal") == [CheckStatus.FAILED]