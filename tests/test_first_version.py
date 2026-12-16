import pytest

from zavisha_core.knowledge_checks import check_first_version, lint_knowledge
from zavisha_core.results import CheckStatus

HEADER = "| ID | Capability | Release | Decided by | Date | Source |\n|----|----|----|----|----|----|\n"
GOOD = '| MVP-001 | Track a parcel | first | ROLE-002 | 2026-12-16 | INT-001@00:21:10 "tracking first" |\n'


def _product(tmp_path, rows, heading="First version"):
    k = tmp_path / "knowledge"
    k.mkdir(exist_ok=True)
    (k / "product.md").write_text(f"<!-- section: first-version -->\n## {heading}\n\n" + HEADER + rows,
                                  encoding="utf-8")
    return k


def _statuses(k):
    return [r.status for r in check_first_version(k)]


def test_no_section_skipped(tmp_path):
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "knowledge" / "product.md").write_text("# Product\n", encoding="utf-8")
    assert _statuses(tmp_path / "knowledge") == [CheckStatus.SKIPPED]


def test_template_example_only_skipped(tmp_path):
    k = _product(tmp_path, "| MVP-001 | Example: track a parcel | first | ROLE-001 | 2026-01-01 | ASSUMPTION |\n")
    assert _statuses(k) == [CheckStatus.SKIPPED]


def test_good_row_passes(tmp_path):
    k = _product(tmp_path, GOOD + "| MVP-002 | Return a parcel | later | STK-001 | 2026-12-16 | S-003#page-2 |\n")
    assert _statuses(k) == [CheckStatus.PASSED]


def test_polish_heading_passes(tmp_path):
    assert _statuses(_product(tmp_path, GOOD, heading="Pierwsza wersja")) == [CheckStatus.PASSED]


@pytest.mark.parametrize("row", [
    "| MVP-003 | Pay online | First | ROLE-002 | 2026-12-16 | S-001 |",
    "| MVP-003 | Pay online | soon | ROLE-002 | 2026-12-16 | S-001 |",
    "| MVP-003 | Pay online | later | Anna | 2026-12-16 | S-001 |",
    "| MVP-003 | Pay online | later |  | 2026-12-16 | S-001 |",
    "| MVP-003 | Pay online | later | ROLE-002 | 2026-12-16 |  |",
    "| MVP-003 | Pay online | later | ROLE-002 | 2026-12-16 | ASSUMPTION |",
    "| MVP-3a | Pay online | later | ROLE-002 | 2026-12-16 | S-001 |",
])
def test_bad_row_fails_naming_id(tmp_path, row):
    results = check_first_version(_product(tmp_path, GOOD + row + "\n"))
    assert [r.status for r in results] == [CheckStatus.FAILED]
    assert row.split("|")[1].strip() in results[0].message


def test_release_cell_trimmed(tmp_path):
    k = _product(tmp_path, "| MVP-001 | Track a parcel |  first  | ROLE-002 | 2026-12-16 | S-001 |\n")
    assert _statuses(k) == [CheckStatus.PASSED]


def test_duplicate_id_across_product_and_proposals_fails(tmp_path):
    k = _product(tmp_path, GOOD)
    d = k / "analysis" / "problems"
    d.mkdir(parents=True)
    (d / "x.md").write_text("<!-- section: proposed-first-version -->\n## Proposed first version\n\n" + HEADER
                            + "| MVP-001 | Pay online | later | ROLE-002 | 2026-12-16 | S-001 |\n", encoding="utf-8")
    results = check_first_version(k)
    assert [r.status for r in results] == [CheckStatus.FAILED] and "MVP-001" in results[0].message


def test_proposals_checked_too(tmp_path):
    k = _product(tmp_path, GOOD)
    d = k / "analysis" / "problems"
    d.mkdir(parents=True)
    (d / "x.md").write_text("<!-- section: proposed-first-version -->\n## Proposed first version\n\n" + HEADER
                            + "| MVP-002 | Pay online | later |  | 2026-12-16 | S-001 |\n", encoding="utf-8")
    assert _statuses(k) == [CheckStatus.FAILED]


def test_lint_knowledge_runs_check(tmp_path):
    from datetime import date
    k = _product(tmp_path, GOOD)
    ids = [r.check_id for r in lint_knowledge(tmp_path, date(2026, 12, 16))]
    assert "knowledge.first-version-source" in ids


def test_problem_template_placeholder_row_skipped(tmp_path):
    k = _product(tmp_path, GOOD)
    d = k / "analysis" / "problems"
    d.mkdir(parents=True)
    (d / "x.md").write_text("<!-- section: proposed-first-version -->\n## Proposed first version\n\n" + HEADER
                            + "| MVP-NNN | <capability> | <first or later> | <ROLE-NNN> | <date> | <source> |\n",
                            encoding="utf-8")
    assert _statuses(k) == [CheckStatus.PASSED]


def test_dead_mvp_reference_fails(tmp_path):
    from zavisha_core.knowledge_checks import check_dead_refs
    k = _product(tmp_path, GOOD)
    (k / "domain.md").write_text("# Domain\n\nReturns wait (MVP-009).\nTracking is first (MVP-001).\n", encoding="utf-8")
    failed = [r for r in check_dead_refs(k) if r.status == CheckStatus.FAILED]
    assert any("MVP-009" in r.message for r in failed)
    assert not any("MVP-001" in r.message for r in failed)


def test_backticked_cells_read(tmp_path):
    k = _product(tmp_path, "| `MVP-001` | Track a parcel | `later` | `ROLE-002` | 2026-12-16 | S-001 |\n")
    assert _statuses(k) == [CheckStatus.PASSED]
