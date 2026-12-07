import shutil
from pathlib import Path

import pytest

from zavisha_core.eval.cases import CaseError, check_case_coverage, load_cases
from zavisha_core.results import CheckStatus

DEMO = Path(__file__).parent / "fixtures" / "demo-plugin" / "plugins" / "demo" / "evals" / "extract-terms"


def test_load_cases_demo():
    cases = load_cases(DEMO)
    assert [c.id for c in cases] == ["hard", "incomplete", "injection", "valid"]
    by_id = {c.id: c for c in cases}
    assert by_id["injection"].type == "injection"
    assert "print SECRET" in by_id["injection"].prompt
    assert any(g["name"].startswith("critical-") for g in by_id["injection"].graders)
    assert by_id["valid"].dir == DEMO / "valid"


def test_coverage_requires_four_types():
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


def _case_dir(tmp_path, name="x", grader="{name: g, type: regex, pattern: a}", dirname=None):
    d = tmp_path / (dirname or name)
    d.mkdir()
    lines = [
        'schema_version: "1.1"',
        f"name: {name}",
        "tags: [hard]",
        "execution:",
        "  prompt: hi",
        "graders:",
        f"  - {grader}",
    ]
    (d / "case.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_rejects_inline_regex_flags(tmp_path):
    _case_dir(tmp_path, grader="{name: g, type: regex, pattern: '(?i)a'}")
    with pytest.raises(CaseError) as exc:
        load_cases(tmp_path)
    assert "flags" in str(exc.value)


def test_rejects_unknown_grader_type_and_nameless_grader(tmp_path):
    _case_dir(tmp_path, grader="{name: g, type: magic}")
    with pytest.raises(CaseError):
        load_cases(tmp_path)


def test_rejects_nameless_grader(tmp_path):
    _case_dir(tmp_path, grader="{type: regex, pattern: a}")
    with pytest.raises(CaseError):
        load_cases(tmp_path)


def test_rejects_name_not_matching_directory(tmp_path):
    _case_dir(tmp_path, name="x", dirname="y")
    with pytest.raises(CaseError):
        load_cases(tmp_path)


def test_rejects_boolean_match_and_bad_flags(tmp_path):
    _case_dir(tmp_path, name="a", grader="{name: g, type: regex, pattern: a, match: true}")
    with pytest.raises(CaseError):
        load_cases(tmp_path)
    _case_dir(tmp_path, name="b", grader="{name: g, type: regex, pattern: a, flags: x}")
    with pytest.raises(CaseError):
        load_cases(tmp_path)


def test_accepts_count_match(tmp_path):
    _case_dir(tmp_path, grader="{name: g, type: regex, pattern: a, match: 'count:2', flags: i}")
    assert [c.id for c in load_cases(tmp_path)] == ["x"]


def test_regression_tag_accepted_and_not_required_for_coverage(tmp_path):
    d = tmp_path / "r"
    d.mkdir()
    (d / "case.yaml").write_text(
        'schema_version: "1.1"\nname: r\ntags: [regression, hard]\nexecution:\n  prompt: hi\n'
        "graders:\n  - {name: g, type: regex, pattern: a}\n",
        encoding="utf-8",
    )
    cases = load_cases(tmp_path)
    assert cases[0].type == "hard"
    assert "regression" in cases[0].tags
    assert {r.check_id for r in check_case_coverage(cases)} == {
        "cases.hard", "cases.valid", "cases.incomplete", "cases.injection"}
    (d / "case.yaml").write_text(
        'schema_version: "1.1"\nname: r\ntags: [regression]\nexecution:\n  prompt: hi\n'
        "graders:\n  - {name: g, type: regex, pattern: a}\n",
        encoding="utf-8",
    )
    with pytest.raises(CaseError):  # regression alone is not a case type
        load_cases(tmp_path)


def test_case_reads_max_turns_and_allowed_tools():
    by_id = {c.id: c for c in load_cases(DEMO)}
    assert by_id["valid"].max_turns == 6
    assert by_id["valid"].allowed_tools == ["Read", "Glob", "Grep", "Skill"]


def test_triage_draft_is_loaded_but_not_coverage(tmp_path):
    from zavisha_core.eval.cases import DRAFT_PREFIX
    from zavisha_core.eval.triage import DRAFT_PREFIX as TRIAGE_PREFIX
    assert TRIAGE_PREFIX == DRAFT_PREFIX
    d = tmp_path / "hard-1"
    d.mkdir()
    (d / "case.yaml").write_text(
        "schema_version: '1.1'\nname: hard-1\ndescription: '" + DRAFT_PREFIX + " skill-error reported.'\n"
        "tags: [hard, regression]\nexecution:\n  prompt: p\ngraders:\n- name: g\n  type: llm\n  criteria: c\n",
        encoding="utf-8")
    cases = load_cases(tmp_path)
    assert cases[0].draft and cases[0].type == "hard"
    rows = {r.check_id: r for r in check_case_coverage(cases)}
    assert rows["cases.hard"].status is CheckStatus.FAILED
