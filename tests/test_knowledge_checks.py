import os
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from zavisha_core.knowledge_checks import (
    ID_RE,
    check_dead_refs,
    check_goal_use,
    check_duplicate_terms,
    check_goal_problem,
    check_orphans,
    check_review_due,
    check_sources,
    check_unique_ids,
    collect_ids,
    lint_knowledge,
    is_placeholder,
    problem_ids,
    theme_ids,
    table_rows,
)
from zavisha_core.results import CheckStatus, exit_code

TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "templates" / "knowledge"
SCRIPT = Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "scripts" / "knowledge_lint.py"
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


def _passed(results):
    return bool(results) and all(r.status is CheckStatus.PASSED for r in results)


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
    assert _passed(check_unique_ids(k))
    _add_row(k / "domain.md", "| TERM-002 | Customer | Buyer | ASSUMPTION |\n")
    _add_row(k / "domain.md", "| TERM-002 | Client | Buyer | ASSUMPTION |\n")
    failed = _failed(check_unique_ids(k))
    assert [r.check_id for r in failed] == ["knowledge.id-unique"]
    assert "TERM-002" in failed[0].message


def test_dead_refs_pass_and_fail(tmp_path):
    root, k = _project(tmp_path)
    assert _passed(check_dead_refs(k, [root / "specs"]))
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
    assert _passed(check_dead_refs(k, []))


def test_duplicate_terms_pass_and_fail(tmp_path):
    _, k = _project(tmp_path)
    assert _passed(check_duplicate_terms(k))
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
    assert _passed(check_sources(k))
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
    assert _passed(check_review_due(k, TODAY))
    failed = _failed(check_review_due(k, date(2026, 7, 2)))
    assert failed and {r.check_id for r in failed} == {"knowledge.review-due"}
    assert _passed(check_review_due(k, date(2026, 7, 1)))  # due today is not overdue


def test_orphans_pass_and_fail(tmp_path):
    _, k = _project(tmp_path)
    assert _passed(check_orphans(k))
    (k / "extra.md").write_text("# Extra\n", encoding="utf-8")
    failed = _failed(check_orphans(k))
    assert [r.check_id for r in failed] == ["knowledge.orphan"]
    assert "extra.md" in failed[0].message
    _append(k / "index.md", "| extra.md | domain | Extras | TBD |\n")
    assert _passed(check_orphans(k))


def test_orphans_match_whole_tokens_not_substrings(tmp_path):
    _, k = _project(tmp_path)
    (k / "a.md").write_text("# A\n", encoding="utf-8")
    _append(k / "index.md", "| data.md | domain | Data | TBD |\n")
    failed = _failed(check_orphans(k))
    assert [Path(r.location).name for r in failed] == ["a.md"]
    _add_row(k / "index.md", "| [a](a.md) | domain | A | TBD |\n", after="| domain.md")
    assert _passed(check_orphans(k))


def test_log_must_be_listed_in_index(tmp_path):
    _, k = _project(tmp_path)
    _replace(k / "index.md", "| log.md | - | Append-only record of knowledge changes | TBD |\n", "")
    failed = _failed(check_orphans(k))
    assert [Path(r.location).name for r in failed] == ["log.md"]


def test_lint_template_project_passes(tmp_path):
    root, _ = _project(tmp_path)
    results = lint_knowledge(root, TODAY)
    assert results
    assert not _failed(results), _failed(results)
    assert CheckStatus.ERROR not in _statuses(results)
    assert exit_code(results) == 0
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


def test_unique_ids_across_files_fail(tmp_path):
    _, k = _project(tmp_path)
    _add_row(k / "architecture.md", "| RULE-001 | Duplicate of the domain rule | all | ASSUMPTION |\n", after="| RULE-101 ")
    failed = _failed(check_unique_ids(k))
    assert failed and "RULE-001" in failed[0].message


def test_template_example_ids_are_distinct_across_files(tmp_path):
    _, k = _project(tmp_path)
    assert all(len(places) == 1 for places in collect_ids(k).values())


def test_sources_table_without_source_column_fails(tmp_path):
    _, k = _project(tmp_path)
    _replace(k / "domain.md", "| ID | Term | Definition | Source |", "| ID | Term | Definition |")
    failed = _failed(check_sources(k))
    assert failed and "no Source column" in failed[0].message


def test_sources_processes_row_without_source_fails(tmp_path):
    _, k = _project(tmp_path)
    _add_row(k / "domain.md", "| PROC-002 | Ship | Pack, send | ROLE-001 |  |\n", after="| PROC-001 ")
    failed = _failed(check_sources(k))
    assert [r.message.split()[0] for r in failed] == ["PROC-002"]


def test_first_cell_markup_is_stripped(tmp_path):
    _, k = _project(tmp_path)
    _add_row(k / "domain.md", "| **TERM-002** | Customer | Buyer | ASSUMPTION |\n")
    _add_row(k / "domain.md", "| [TERM-003](x.md) | Client | Buyer | ASSUMPTION |\n")
    _add_row(k / "domain.md", "| `TERM-004` | Shopper | Buyer | ASSUMPTION |\n")
    ids = collect_ids(k)
    assert {"TERM-002", "TERM-003", "TERM-004"} <= set(ids)
    _add_row(k / "domain.md", "| **TERM-002** | Again | Buyer | ASSUMPTION |\n")
    assert _failed(check_unique_ids(k))


def _cli(*args, cwd, env_root=None):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    if env_root is not None:
        env["CLAUDE_PROJECT_DIR"] = str(env_root)
    return subprocess.run(["uv", "run", "--script", str(SCRIPT), *args], cwd=cwd, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=120)


def _late_project(tmp_path):
    root, k = _project(tmp_path)
    # keep the CLI result independent of the run date
    for name in ("product", "domain", "architecture"):
        _replace(k / f"{name}.md", "review_by: 2026-07-01", "review_by: 2999-01-01")
    return root, k


def test_cli_root_option_exit_zero(tmp_path):
    root, _ = _late_project(tmp_path / "p")
    result = _cli("--root", str(root), cwd=tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "knowledge.orphan" in result.stdout


def test_cli_env_fallback_and_cwd_fallback(tmp_path):
    root, _ = _late_project(tmp_path / "p")
    assert _cli(cwd=tmp_path, env_root=root).returncode == 0
    assert _cli(cwd=root).returncode == 0


def test_cli_exit_codes(tmp_path):
    root, k = _late_project(tmp_path / "p")
    _add_row(k / "domain.md", "| TERM-002 | Customer | Buyer |  |\n")
    result = _cli("--root", str(root), cwd=tmp_path)
    assert result.returncode == 1 and "knowledge.source" in result.stdout
    missing = _cli("--root", str(tmp_path / "none"), cwd=tmp_path)
    assert missing.returncode == 2 and "knowledge.dir" in missing.stdout


def test_file_named_by_id_defines_it_for_dead_refs(tmp_path):
    _, k = _project(tmp_path)
    (k / "interviews").mkdir()
    (k / "interviews" / "INT-001-plan.md").write_text("# plan\n", encoding="utf-8")
    _append(k / "domain.md", "\nHeard in INT-001@00:01:02 and INT-002@00:00:01.\n")
    failed = _failed(check_dead_refs(k, []))
    assert [r for r in failed if "INT-001" in r.message] == []
    assert [r for r in failed if "INT-002" in r.message]


def test_file_named_exactly_by_id_defines_it(tmp_path):
    _, k = _project(tmp_path)
    (k / "PROC-009.md").write_text("# p\n", encoding="utf-8")
    _append(k / "domain.md", "\nSee PROC-009.\n")
    assert _passed(check_dead_refs(k, []))


def test_plan_and_transcript_of_one_interview_do_not_collide(tmp_path):
    _, k = _project(tmp_path)
    (k / "INT-001-plan.md").write_text("# a\n", encoding="utf-8")
    (k / "INT-001-transcript.md").write_text("# b\n", encoding="utf-8")
    assert _passed(check_unique_ids(k))


_PROBLEM_FILE = """---
status: draft
---
<!-- section: problems -->
## Problems

| ID | Problem | Who | Cost | Stated as | Evidence |
|----|---------|-----|------|-----------|----------|
| PROB-001 | Orders are abandoned at payment | Buyers | 38% of carts | solution | S-001#page-2 |
| PROB-002 | Example: placeholder | x | x | x | x |
"""


def _goal_project(tmp_path, problem_cell, with_problems=True, header=True):
    _, k = _project(tmp_path)
    if with_problems:
        d = k / "analysis" / "problems"
        d.mkdir(parents=True)
        (d / "crm.md").write_text(_PROBLEM_FILE, encoding="utf-8")
    product = k / "product.md"
    text = product.read_text(encoding="utf-8")
    old = "| GOAL-001 | PROB-NNN | Example: fewer abandoned orders |"
    assert old in text
    row = f"| GOAL-001 | {problem_cell} | Fewer abandoned orders |"
    text = text.replace(old, row)
    if not header:
        text = text.replace("| ID | Problem | Change |", "| ID | Change |").replace(
            "|----|---------|--------|", "|----|--------|").replace(row, "| GOAL-001 | Fewer abandoned orders |")
        text = text.replace("| Fewer abandoned orders | Fewer abandoned orders |", "| Fewer abandoned orders |")
    product.write_text(text, encoding="utf-8")
    return k


def test_problem_ids_skips_placeholders_and_sorts(tmp_path):
    k = _goal_project(tmp_path, "PROB-001")
    assert problem_ids(k) == ["PROB-001"]


def test_goal_problem_passes(tmp_path):
    k = _goal_project(tmp_path, "PROB-001")
    res = check_goal_problem(k)
    assert [r.status for r in res] == [CheckStatus.PASSED]


def test_goal_problem_missing_fails(tmp_path):
    k = _goal_project(tmp_path, "PROB-009")
    res = check_goal_problem(k)
    assert [r.status for r in res] == [CheckStatus.FAILED]
    assert "PROB-009" in res[0].message


def test_goal_problem_two_ids_one_missing(tmp_path):
    k = _goal_project(tmp_path, "PROB-001, PROB-009")
    res = check_goal_problem(k)
    assert [r.status for r in res] == [CheckStatus.FAILED]
    assert "PROB-009" in res[0].message and "PROB-001" not in res[0].message


def test_goal_problem_empty_unverified(tmp_path):
    for cell in ("", "no data", "brak danych"):
        k = _goal_project(tmp_path / (cell or "empty").replace(" ", "_"), cell)
        assert [r.status for r in check_goal_problem(k)] == [CheckStatus.UNVERIFIED]


def test_goal_problem_old_table_skipped(tmp_path):
    k = _goal_project(tmp_path, "PROB-001", header=False)
    res = check_goal_problem(k)
    assert [r.status for r in res] == [CheckStatus.SKIPPED]
    assert "1.3.0" in res[0].message


def test_goal_problem_proposed_not_defined(tmp_path):
    k = _goal_project(tmp_path, "PROB-001", with_problems=False)
    d = k / "analysis" / "problems"
    d.mkdir(parents=True)
    lines = ["<!-- section: proposed-goals -->", "## Proposed goals", "", "| ID | Change |",
             "|----|--------|", "| PG-1 | PROB-001 text only |", ""]
    (d / "crm.md").write_text(chr(10).join(lines), encoding="utf-8")
    res = check_goal_problem(k)
    assert [r.status for r in res] == [CheckStatus.FAILED]
    assert "PROB-001" in res[0].message


def test_template_goal_row_is_placeholder(tmp_path):
    _, k = _project(tmp_path)
    rows = table_rows(k / "product.md", "goals")
    assert rows and all(is_placeholder(r) for r in rows)
    res = check_goal_use(k)
    assert [r.status for r in res] == [CheckStatus.SKIPPED]
    assert "defines no goals" in res[0].message


def test_goal_problem_no_data_citing_question_unverified(tmp_path):
    for cell in ("no data (Q-007)", "brak danych, zob. Q-007"):
        k = _goal_project(tmp_path / cell[:5].replace(" ", "_"), cell)
        assert [r.status for r in check_goal_problem(k)] == [CheckStatus.UNVERIFIED], cell


_THEME_FILE = """---
status: draft
---
<!-- section: themes -->
## Themes

| ID | Theme | Breadth | Evidence | Against |
|----|-------|---------|----------|---------|
{rows}
"""


def test_theme_ids(tmp_path):
    k = tmp_path / "knowledge"
    assert theme_ids(k) == []
    d = k / "analysis" / "research"
    d.mkdir(parents=True)
    tpl = "| THM-NNN | <theme> | <n> of <N> | <ev> | <ref> |"
    (d / "a.md").write_text(_THEME_FILE.format(rows="| THM-002 | B | 1 of 3 | e | r |\n" + tpl), encoding="utf-8")
    (d / "b.md").write_text(_THEME_FILE.format(rows="| THM-001 | A | 2 of 3 | e | r |\n| THM-002 | B | 1 of 3 | e | r |"),
                            encoding="utf-8")
    assert theme_ids(k) == ["THM-001", "THM-002"]


_GAP_FILE = """---
layer: product
version: "0.1"
date: {date}
owner: TBD
review_by: 2027-01-01
status: draft
ai_generated: true
sources: []
artifact: gaps
---

<!-- section: gaps -->
## Gaps

| ID | Gap | Kind | From | Affects | Who can close | How to close |
|----|-----|------|------|---------|---------------|--------------|
{gaps}

<!-- section: closed -->
## Closed

| Gap | Closed by | Evidence |
|-----|-----------|----------|
{closed}
"""


def _gap_project(tmp_path, first, second_gaps="", second_closed=""):
    k = tmp_path / "knowledge"
    d = k / "analysis" / "gaps"
    d.mkdir(parents=True)
    row = "| {id} | g | belief | GOAL-001 | GOAL-001 | unknown | interview: q |"
    (d / "pass-1.md").write_text(_GAP_FILE.format(date="2026-12-01", gaps=first, closed=""), encoding="utf-8")
    (d / "pass-2.md").write_text(_GAP_FILE.format(date="2026-12-05", gaps=second_gaps, closed=second_closed),
                                 encoding="utf-8")
    return k, row


def test_gap_id_across_passes(tmp_path):
    k, row = _gap_project(tmp_path, "| GAP-001 | g | belief | GOAL-001 | GOAL-001 | unknown | interview: q |",
                          "| GAP-001 | g | belief | GOAL-001 | GOAL-001 | unknown | interview: q |")
    assert _passed(check_unique_ids(k))
    # twice in one file is still a duplicate
    k2 = tmp_path / "two"
    k2.mkdir()
    k2, _ = _gap_project(k2, "| GAP-001 | g | belief | GOAL-001 | GOAL-001 | unknown | interview: q |\n"
                             "| GAP-001 | g | belief | GOAL-001 | GOAL-001 | unknown | interview: q |")
    assert _failed(check_unique_ids(k2))
    # a `closed` row is a reference, not a definition
    k3 = tmp_path / "three"
    k3.mkdir()
    k3, _ = _gap_project(k3, "", second_closed="| GAP-009 | now known | S-001 \"q\" |")
    assert any("GAP-009" in r.message for r in _failed(check_dead_refs(k3)))
