from datetime import date
from pathlib import Path

from zavisha_core.analysis_spec import create_artifact, next_id
from zavisha_core.artifact import parse_artifact, required_sections
from zavisha_core.knowledge_checks import check_dead_refs, check_unique_ids
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "analyst" / "templates" / "analysis"
NOW = date(2026, 3, 1)
SECTIONS = ["context", "sources", "flow", "features", "decisions", "missing", "open-questions"]


def _failed(results):
    return [r for r in results if r.status is CheckStatus.FAILED]


def _write_review(path, features=(), decisions=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "<!-- section: features -->",
        "## Features",
        "",
        "| ID | Feature | Certainty | Source |",
        "|----|---------|-----------|--------|",
    ]
    lines += [f"| {fea} | <feature> | seen | ASSUMPTION |" for fea in features]
    lines += [
        "",
        "<!-- section: decisions -->",
        "## Decisions",
        "",
        "| Feature | Question | Decision | Why | Source |",
        "|---------|----------|----------|-----|--------|",
    ]
    lines += [f"| {fea} | <question> | want | <why> | ASSUMPTION |" for fea in decisions]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_reference_review_is_created_under_references(tmp_path):
    path, results = create_artifact(tmp_path, "reference-review", TEMPLATES, NOW, slug="booking")
    assert not _failed(results)
    assert path == tmp_path / "knowledge" / "analysis" / "references" / "booking.md"
    assert path.is_file()
    assert "analysis/references/booking.md" in (tmp_path / "knowledge" / "index.md").read_text(encoding="utf-8")
    art = parse_artifact(path)
    assert not _failed(required_sections(art, SECTIONS))


def test_reference_review_polish_project_has_polish_headings(tmp_path):
    config = tmp_path / ".zavisha" / "config.yml"
    config.parent.mkdir(parents=True)
    config.write_text("language: pl\n", encoding="utf-8")
    path, results = create_artifact(tmp_path, "reference-review", TEMPLATES, NOW, slug="booking")
    assert not _failed(results)
    text = path.read_text(encoding="utf-8")
    assert "# Przegląd wzorca" in text
    assert "## Funkcje" in text
    assert "## Braki" in text
    assert "| ID | Feature | Certainty | Source |" in text
    assert "| Feature | Question | Decision | Why | Source |" in text


def test_fea_ids_are_allocated_by_next_id(tmp_path):
    kdir = tmp_path / "knowledge"
    _write_review(kdir / "analysis" / "references" / "booking.md", features=("FEA-002",))
    assert next_id(kdir, "FEA") == "FEA-003"


def test_same_fea_in_two_review_files_is_not_a_duplicate(tmp_path):
    kdir = tmp_path / "knowledge"
    folder = kdir / "analysis" / "references"
    _write_review(folder / "booking.md", features=("FEA-001",))
    _write_review(folder / "checkout.md", features=("FEA-001",))
    assert not _failed(check_unique_ids(kdir))


def test_fea_twice_in_one_review_file_is_a_duplicate(tmp_path):
    kdir = tmp_path / "knowledge"
    _write_review(kdir / "analysis" / "references" / "booking.md", features=("FEA-001", "FEA-001"))
    results = check_unique_ids(kdir)
    assert any(r.status is CheckStatus.FAILED and "FEA-001" in r.message for r in results)


def _write_ids(path, ids):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["| ID | Name |", "|----|------|"]
    lines += [f"| {id_} | <name> |" for id_ in ids]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _assert_duplicate(kdir, id_):
    results = check_unique_ids(kdir)
    assert any(r.status is CheckStatus.FAILED and id_ in r.message for r in results), results


def test_fea_in_references_and_elsewhere_is_a_duplicate(tmp_path):
    # The FEA- relaxation needs both the prefix and the references folder:
    # one definition outside references/ makes the cross-file repeat a duplicate.
    kdir = tmp_path / "knowledge"
    _write_review(kdir / "analysis" / "references" / "booking.md", features=("FEA-001",))
    _write_ids(kdir / "analysis" / "other.md", ("FEA-001",))
    _assert_duplicate(kdir, "FEA-001")


def test_fea_in_two_non_reference_files_is_a_duplicate(tmp_path):
    kdir = tmp_path / "knowledge"
    _write_ids(kdir / "analysis" / "gaps" / "a.md", ("FEA-001",))
    _write_ids(kdir / "analysis" / "gaps" / "b.md", ("FEA-001",))
    _assert_duplicate(kdir, "FEA-001")


def test_gap_in_gaps_and_elsewhere_is_a_duplicate(tmp_path):
    # Symmetrically for GAP-: both the prefix and the gaps folder are required.
    kdir = tmp_path / "knowledge"
    _write_ids(kdir / "analysis" / "gaps" / "pass-1.md", ("GAP-001",))
    _write_ids(kdir / "analysis" / "other.md", ("GAP-001",))
    _assert_duplicate(kdir, "GAP-001")


def test_gap_in_references_is_a_duplicate(tmp_path):
    # GAP- in the references folder does not match either (prefix, folder) pair.
    kdir = tmp_path / "knowledge"
    _write_ids(kdir / "analysis" / "references" / "a.md", ("GAP-001",))
    _write_ids(kdir / "analysis" / "references" / "b.md", ("GAP-001",))
    _assert_duplicate(kdir, "GAP-001")


def test_other_prefix_in_gaps_folder_is_a_duplicate(tmp_path):
    # Being in gaps/ alone (without the GAP- prefix) grants no relaxation.
    kdir = tmp_path / "knowledge"
    _write_ids(kdir / "analysis" / "gaps" / "a.md", ("TERM-001",))
    _write_ids(kdir / "analysis" / "gaps" / "b.md", ("TERM-001",))
    _assert_duplicate(kdir, "TERM-001")


def test_other_prefix_in_references_folder_is_a_duplicate(tmp_path):
    # Being in references/ alone (without the FEA- prefix) grants no relaxation.
    kdir = tmp_path / "knowledge"
    _write_ids(kdir / "analysis" / "references" / "a.md", ("TERM-001",))
    _write_ids(kdir / "analysis" / "references" / "b.md", ("TERM-001",))
    _assert_duplicate(kdir, "TERM-001")


def test_decisions_first_column_is_a_reference_not_a_definition(tmp_path):
    kdir = tmp_path / "knowledge"
    _write_review(kdir / "analysis" / "references" / "booking.md",
                  features=("FEA-001",), decisions=("FEA-001",))
    assert not _failed(check_unique_ids(kdir))
    assert not _failed(check_dead_refs(kdir))


def test_decision_on_unknown_fea_is_a_dead_reference(tmp_path):
    kdir = tmp_path / "knowledge"
    _write_review(kdir / "analysis" / "references" / "booking.md",
                  features=("FEA-001",), decisions=("FEA-009",))
    results = check_dead_refs(kdir)
    assert any(r.status is CheckStatus.FAILED and "FEA-009" in r.message for r in results)
