import shutil
from datetime import date
from pathlib import Path

from zavisha_core.knowledge_checks import (
    ID_RE,
    check_dead_refs,
    check_duplicate_terms,
    check_orphans,
    check_review_due,
    check_sources,
    check_unique_ids,
    collect_ids,
    lint_knowledge,
)
from zavisha_core.results import CheckStatus

TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "templates" / "knowledge"
TODAY = date(2026, 3, 1)  # before the templates' review_by (2026-07-01)


def _project(tmp_path):
    shutil.copytree(TEMPLATES, tmp_path / "knowledge")
    return tmp_path, tmp_path / "knowledge"


def _append(path, text):
    path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")


def _add_row(path, row, after="| TERM-001 "):
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    at = next(i for i, ln in enumerate(lines) if ln.startswith(after))
    lines.insert(at + 1, row)
    path.write_text("".join(lines), encoding="utf-8")


def _replace(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def _statuses(results):
    return {r.status for r in results}


def _failed(results):
    return [r for r in results if r.status is CheckStatus.FAILED]


def test_id_re_matches_known_prefixes():
    assert ID_RE.search("see TERM-12 and Q-3")
    assert not ID_RE.search("ADR1 or XTERM-1")


def test_collect_ids_only_first_column_definitions(tmp_path):
    _, k = _project(tmp_path)
    ids = collect_ids(k)
    assert {"TERM-001", "RULE-001", "PROC-001", "ROLE-001", "DISC-001", "Q-1", "A-1", "PRI-001"} <= set(ids)
    # RULE-001 is mentioned as a reference inside other rows only by TERM-001 etc.; definition has a path and line
    path, line = ids["TERM-001"][0]
    assert path.name == "domain.md" and line > 0


def test_collect_ids_ignores_fenced_code(tmp_path):
    _, k = _project(tmp_path)
    _append(k / "domain.md", "\n```\n| TERM-999 | in code | x | y |\n```\n")
    assert "TERM-999" not in collect_ids(k)


def test_unique_ids_pass_and_fail(tmp_path):
    _, k = _project(tmp_path)
    assert _statuses(check_unique_ids(k)) == {CheckStatus.PASSED}
    _add_row(k / "domain.md", "| TERM-002 | Customer | Buyer | ASSUMPTION |\n")
    _add_row(k / "domain.md", "| TERM-002 | Client | Buyer | ASSUMPTION |\n")
    failed = _failed(check_unique_ids(k))
    assert [r.check_id for r in failed] == ["knowledge.id-unique"]
    assert "TERM-002" in failed[0].message


def test_dead_refs_pass_and_fail(tmp_path):
    root, k = _project(tmp_path)
    assert _statuses(check_dead_refs(k, [root / "specs"])) == {CheckStatus.PASSED}
    _append(k / "domain.md", "\nSee RULE-777 for details.\n")
    failed = _failed(check_dead_refs(k, []))
    assert failed and failed[0].check_id == "knowledge.dead-ref" and "RULE-777" in failed[0].message


def test_dead_refs_scans_specs_and_openspec(tmp_path):
    root, k = _project(tmp_path)
    (root / "specs").mkdir()
    (root / "specs" / "a.md").write_text("Implements TERM-001 and PROC-404.\n", encoding="utf-8")
    (root / "openspec" / "changes").mkdir(parents=True)
    (root / "openspec" / "changes" / "b.md").write_text("Uses ROLE-505.\n", encoding="utf-8")
    failed = _failed(check_dead_refs(k, [root / "specs", root / "openspec"]))
    messages = " ".join(r.message for r in failed)
    assert "PROC-404" in messages and "ROLE-505" in messages and "TERM-001" not in messages


def test_dead_refs_ignore_fenced_code(tmp_path):
    _, k = _project(tmp_path)
    _append(k / "domain.md", "\n```\nRULE-888\n```\n")
    assert _statuses(check_dead_refs(k, [])) == {CheckStatus.PASSED}


def test_duplicate_terms_pass_and_fail(tmp_path):
    _, k = _project(tmp_path)
    assert _statuses(check_duplicate_terms(k)) == {CheckStatus.PASSED}
    _add_row(k / "domain.md", "| TERM-002 | Order! | Same word again | ASSUMPTION |\n")
    _add_row(k / "domain.md", "| TERM-003 | ORDER | Same word again | ASSUMPTION |\n")
    failed = _failed(check_duplicate_terms(k))
    assert failed and failed[0].check_id == "knowledge.term-duplicate"


def test_diacritics_duplicate(tmp_path):
    _, k = _project(tmp_path)
    _add_row(k / "domain.md", "| TERM-002 | Zamówienie | Def | ASSUMPTION |\n")
    _add_row(k / "domain.md", "| TERM-003 | zamowienie | Def | ASSUMPTION |\n")
    _add_row(k / "domain.md", "| TERM-004 | Łódź | Def | ASSUMPTION |\n")
    _add_row(k / "domain.md", "| TERM-005 | lodz | Def | ASSUMPTION |\n")
    failed = _failed(check_duplicate_terms(k))
    text = " ".join(r.message for r in failed)
    assert "TERM-002" in text and "TERM-003" in text and "TERM-004" in text and "TERM-005" in text


def test_sources_pass_and_fail(tmp_path):
    _, k = _project(tmp_path)
    assert not _failed(check_sources(k))
    _add_row(k / "domain.md", "| TERM-002 | Customer | Buyer |  |\n")
    failed = _failed(check_sources(k))
    assert [r.check_id for r in failed] == ["knowledge.source"]
    assert "TERM-002" in failed[0].message


def test_sources_row_without_source_cell_fails(tmp_path):
    _, k = _project(tmp_path)
    _add_row(k / "domain.md", "| TERM-002 | Customer | Buyer |\n")
    assert _failed(check_sources(k))


def test_review_due_pass_and_fail(tmp_path):
    _, k = _project(tmp_path)
    assert not _failed(check_review_due(k, TODAY))
    failed = _failed(check_review_due(k, date(2026, 7, 2)))
    assert failed and {r.check_id for r in failed} == {"knowledge.review-due"}
    assert not _failed(check_review_due(k, date(2026, 7, 1)))  # due today is not overdue


def test_orphans_pass_and_fail(tmp_path):
    _, k = _project(tmp_path)
    assert not _failed(check_orphans(k))
    (k / "extra.md").write_text("# Extra\n", encoding="utf-8")
    failed = _failed(check_orphans(k))
    assert [r.check_id for r in failed] == ["knowledge.orphan"]
    assert "extra.md" in failed[0].message
    _append(k / "index.md", "| extra.md | domain | Extras | TBD |\n")
    assert not _failed(check_orphans(k))


def test_lint_template_project_passes(tmp_path):
    root, _ = _project(tmp_path)
    results = lint_knowledge(root, TODAY)
    assert results
    assert not _failed(results), _failed(results)
    late = _failed(lint_knowledge(root, date(2026, 8, 1)))
    assert late and {r.check_id for r in late} == {"knowledge.review-due"}


def test_lint_reports_metadata_and_sections(tmp_path):
    root, k = _project(tmp_path)
    _replace(k / "product.md", "owner: TBD\n", "")
    _replace(k / "domain.md", "<!-- section: roles -->\n", "")
    ids = {r.check_id for r in _failed(lint_knowledge(root, TODAY))}
    assert "meta.owner" in ids and "section.roles" in ids


def test_lint_missing_knowledge_dir_is_error(tmp_path):
    results = lint_knowledge(tmp_path, TODAY)
    assert [r.status for r in results] == [CheckStatus.ERROR]
