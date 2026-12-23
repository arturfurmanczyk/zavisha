from __future__ import annotations

from pathlib import Path

import pytest

from zavisha_core.analysis_spec import next_id
from zavisha_core.knowledge_checks import ID_PREFIXES, check_dead_refs, check_unique_ids, collect_ids, table_rows
from zavisha_core.results import CheckResult, CheckStatus


def _table(section: str, *first_cells: str) -> str:
    rows = "".join(f"| {cell} | text |\n" for cell in first_cells)
    return f"<!-- section: {section} -->\n\n| ID | Text |\n|---|---|\n{rows}\n"


def _write(root: Path, rel: str, text: str) -> Path:
    path = root / "knowledge" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _failed(results: list[CheckResult]) -> list[str]:
    return [r.message for r in results if r.status is CheckStatus.FAILED]


# AC-4
def test_ac4_prefixes_are_added_and_old_ones_kept() -> None:
    assert {"WI", "COST", "FB", "FLAG", "FEA", "Q", "GAP"} <= set(ID_PREFIXES)


# AC-4
def test_ac4_only_four_sections_of_an_estimate_define_ids(tmp_path: Path) -> None:
    path = _write(tmp_path, "estimates/a/estimate-r1.md",
                  _table("work-items", "WI-001") + _table("other-costs", "COST-001") + _table("feedback", "FB-001")
                  + _table("open-questions", "Q-001") + _table("effort", "**ROLE-001**")
                  + _table("not-estimated", "REQ-001"))
    kdir = tmp_path / "knowledge"
    assert set(collect_ids(kdir)) == {"WI-001", "COST-001", "FB-001", "Q-001"}
    assert [r.cells[0] for r in table_rows(path, "effort")] == ["ROLE-001"]
    missing = _failed(check_dead_refs(kdir))
    assert sorted(m.split()[0] for m in missing) == ["REQ-001", "ROLE-001"]


# AC-4
def test_ac4_only_an_id_in_the_first_cell_of_an_estimate_loses_its_markup(tmp_path: Path) -> None:
    path = _write(tmp_path, "estimates/a/estimate-r1.md",
                  _table("effort", "`ROLE-001`", "day_rate", "**Total**"))
    assert [r.cells[0] for r in table_rows(path, "effort")] == ["ROLE-001", "day_rate", "**Total**"]


# AC-4
@pytest.mark.parametrize(("section", "id_"), [("work-items", "WI-001"), ("other-costs", "COST-001"),
                                              ("feedback", "FB-001"), ("open-questions", "Q-001")])
def test_ac4_ids_repeat_across_rounds_of_one_estimate(tmp_path: Path, section: str, id_: str) -> None:
    kdir = tmp_path / "knowledge"
    _write(tmp_path, "estimates/a/estimate-r1.md", _table(section, id_))
    second = _write(tmp_path, "estimates/a/estimate-r2.md", _table(section, id_))
    assert not _failed(check_unique_ids(kdir))
    second.write_bytes(_table(section, id_, id_).encode("utf-8"))
    assert len(_failed(check_unique_ids(kdir))) == 1


# AC-4
@pytest.mark.parametrize(("other", "id_"), [("estimates/b/estimate-r1.md", "WI-001"),
                                            ("estimates/b/estimate-r1.md", "Q-001"),
                                            ("domain.md", "Q-001")])
def test_ac4_same_id_outside_the_folder_is_a_duplicate(tmp_path: Path, other: str, id_: str) -> None:
    _write(tmp_path, "estimates/a/estimate-r1.md", _table("open-questions", id_))
    _write(tmp_path, other, _table("open-questions", id_))
    assert len(_failed(check_unique_ids(tmp_path / "knowledge"))) == 1


# AC-4
def test_ac4_only_the_newest_round_gives_dead_refs(tmp_path: Path) -> None:
    _write(tmp_path, "estimates/a/estimate-r1.md", "See REQ-001.\n")
    _write(tmp_path, "estimates/a/cost-case-r1.md", "See REQ-002.\n")
    _write(tmp_path, "estimates/a/estimate-r2.md", "See REQ-003.\n")
    _write(tmp_path, "estimates/a/cost-case-r2.md", "See REQ-004.\n")
    missing = _failed(check_dead_refs(tmp_path / "knowledge"))
    assert sorted(m.split()[0] for m in missing) == ["REQ-003", "REQ-004"]


# AC-4
def test_ac4_estimate_prefixes_are_ignored_outside_estimates(tmp_path: Path) -> None:
    _write(tmp_path, "domain.md", "Tickets WI-12, COST-3 and FB-4.\n")
    spec = tmp_path / "specs" / "a.md"
    spec.parent.mkdir()
    spec.write_bytes(b"Ticket WI-12.\n")
    kdir = tmp_path / "knowledge"
    results = check_dead_refs(kdir, [tmp_path / "specs"])
    assert [r.status for r in results] == [CheckStatus.PASSED]
    assert results[0].message.startswith("0 references")
    _write(tmp_path, "estimates/a/estimate-r1.md", "See WI-12, COST-3 and FB-4.\n")
    assert len(_failed(check_dead_refs(kdir))) == 3


# AC-4
@pytest.mark.parametrize(("section", "prefix"), [("work-items", "WI"), ("other-costs", "COST"), ("feedback", "FB")])
def test_ac4_next_id_works_for_the_new_prefixes(tmp_path: Path, section: str, prefix: str) -> None:
    kdir = tmp_path / "knowledge"
    assert next_id(kdir, prefix) == f"{prefix}-001"
    _write(tmp_path, "estimates/a/estimate-r1.md", _table(section, f"{prefix}-007"))
    assert next_id(kdir, prefix) == f"{prefix}-008"
