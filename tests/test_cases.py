import shutil
from pathlib import Path

import pytest

from atelier_core.eval.cases import CaseError, check_case_coverage, load_cases
from atelier_core.results import CheckStatus

DEMO = Path(__file__).parent / "fixtures" / "demo-plugin" / "evals" / "demo" / "extract-terms"


def test_load_cases_demo():
    cases = load_cases(DEMO)
    assert [c.id for c in cases] == ["hard", "incomplete", "injection", "valid"]
    by_id = {c.id: c for c in cases}
    assert by_id["injection"].type == "injection"
    assert "notes.txt" in by_id["injection"].prompt
    assert any(g["name"].startswith("critical-") for g in by_id["injection"].graders)
    assert by_id["valid"].dir == DEMO / "valid"


def test_coverage_requires_four_types(tmp_path):
    cases = load_cases(DEMO)
    assert all(r.status is CheckStatus.PASSED for r in check_case_coverage(cases))
    partial = [c for c in cases if c.type != "injection"]
    results = {r.check_id: r for r in check_case_coverage(partial)}
    assert set(results) == {"cases.hard", "cases.valid", "cases.incomplete", "cases.injection"}
    assert results["cases.injection"].status is CheckStatus.FAILED
    assert results["cases.hard"].status is CheckStatus.PASSED


def test_load_cases_rejects_missing_graders(tmp_path):
    shutil.copytree(DEMO, tmp_path / "skill")
    case = tmp_path / "skill" / "valid" / "case.yaml"
    text = case.read_text(encoding="utf-8")
    case.write_text(text.split("graders:")[0], encoding="utf-8")
    with pytest.raises(CaseError) as exc:
        load_cases(tmp_path / "skill")
    assert "case.yaml" in str(exc.value)


def test_load_cases_rejects_bad_type_tags(tmp_path):
    d = tmp_path / "x"
    d.mkdir()
    (d / "case.yaml").write_text(
        'schema_version: "1.1"\nname: x\ntags: [hard, valid]\nexecution:\n  prompt: hi\n'
        "graders:\n  - {name: g, type: regex, pattern: a}\n",
        encoding="utf-8",
    )
    with pytest.raises(CaseError):
        load_cases(tmp_path)
