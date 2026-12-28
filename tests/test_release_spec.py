import json
from datetime import date, datetime, timezone
from pathlib import Path

import jsonschema
import pytest
import yaml

from zavisha_core import release_spec as spec
from zavisha_core.analysis_spec import ARTIFACTS, create_artifact
from zavisha_core.artifact import parse_artifact
from zavisha_core.knowledge_checks import lint_knowledge
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "release" / "templates" / "analysis"
KNOWLEDGE = REPO / "plugins" / "zavisha" / "templates" / "knowledge"
FIXTURE = REPO / "tests" / "fixtures" / "release" / "release.yml"
COMMIT = "a" * 40
RUN = spec.RunResult("secrets", spec.PASSED, COMMIT, "2026-01-05T07:10:00+01:00", "scanned the files")


def _schema_errors(data):
    schema = json.loads(spec.SCHEMA_PATH.read_text(encoding="utf-8"))
    return list(jsonschema.Draft202012Validator(schema).iter_errors(data))


def _profile():
    return yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))


def _new(root):
    return create_artifact(root, spec.ARTIFACT, TEMPLATES, date(2026, 1, 5), knowledge_templates=KNOWLEDGE)


def test_the_fixture_profile_matches_the_schema():
    assert _schema_errors(_profile()) == []


@pytest.mark.parametrize("change", [
    {"extra": 1}, {"version": 2}, {"tests": []}, {"steps": []}, {"scan": {"secrets": "yes"}},
    {"window": {"days": ["monday"], "from": "07:00", "to": "09:00", "zone": "Europe/Warsaw"}},
    {"window": {"days": ["mon"], "from": "7:00", "to": "09:00", "zone": "Europe/Warsaw"}},
    {"health": [{"id": "api", "url": "ftp://shop.example.com"}]},
])
def test_the_schema_refuses(change):
    assert _schema_errors({**_profile(), **change})


def test_template_tables_have_the_columns_of_the_contract():
    text = (TEMPLATES / "release-plan.md").read_text(encoding="utf-8")
    for section, columns in spec.COLUMNS.items():
        part = text.split(f"<!-- section: {section} -->")[1].split("<!-- section:")[0]
        header = next(line for line in part.splitlines() if line.startswith("|"))
        assert tuple(c.strip() for c in header.strip("|").split("|")) == columns, section
    assert set(spec.COLUMNS) <= set(ARTIFACTS[spec.ARTIFACT].sections)


def test_a_plan_is_created_numbered_and_listed_in_the_index(tmp_path):
    first, results = _new(tmp_path)
    assert first == spec.plan_path(tmp_path, "REL-001") and first.is_file(), results
    assert parse_artifact(first).meta["id"] == "REL-001"
    assert "releases/REL-001.md" in (tmp_path / "knowledge" / "index.md").read_text(encoding="utf-8")
    assert spec.next_release_id(tmp_path) == "REL-002"
    assert _new(tmp_path)[0] == spec.plan_path(tmp_path, "REL-002")


def test_a_requirement_cited_in_the_trace_is_not_a_second_definition(tmp_path):
    plan, _ = _new(tmp_path)
    (tmp_path / "knowledge" / "analysis").mkdir()
    (tmp_path / "knowledge" / "analysis" / "requirements.md").write_text(
        "<!-- section: functional -->\n## Functional\n\n| ID | R |\n|---|---|\n| REQ-001 | x |\n", encoding="utf-8")
    text = plan.read_text(encoding="utf-8")
    row = "|-------------------------|--------|-------|-------|\n"
    assert row in text
    plan.write_text(text.replace(row, row + "| REQ-001 | a.md:1 | t.py:2 | tested |\n"), encoding="utf-8")
    bad = [r for r in lint_knowledge(tmp_path, date(2026, 1, 6))
           if r.status is CheckStatus.FAILED and "REQ-001" in r.message]
    assert bad == []


def test_release_ids_sort_by_number_and_leave_out_logs(tmp_path):
    folder = tmp_path / spec.RELEASES_DIR
    folder.mkdir(parents=True)
    for name in ("REL-1000.md", "REL-002.md", "REL-002-log.yml", "REL-old.md"):
        (folder / name).write_text("", encoding="utf-8")
    assert spec.release_ids(tmp_path) == ["REL-002", "REL-1000"]
    assert spec.next_release_id(tmp_path) == "REL-1001"


@pytest.mark.parametrize("bad", ["../REL-001", "REL-1", "rel-001", "REL-001\n", ""])
def test_a_release_id_never_leaves_its_folder(tmp_path, bad):
    for build in (spec.plan_path, spec.log_path, spec.state_dir):
        with pytest.raises(spec.ReleaseError):
            build(tmp_path, bad)


def test_results_survive_a_round_trip(tmp_path):
    scan = spec.ScanResult(RUN, (spec.ScanFinding("rule:a.py:1:abc", "generic key", "a.py:1", "critical"),), 3)
    spec.save_scan(tmp_path, "REL-001", scan)
    assert spec.load_scan(tmp_path, "REL-001", "secrets") == scan
    spec.save_tests(tmp_path, "REL-001", [RUN], ())
    assert spec.load_tests(tmp_path, "REL-001") == [RUN]
    assert spec.load_scan(tmp_path, "REL-001", "dependencies") is None
    assert spec.load_tests(tmp_path, "REL-002") is None


@pytest.mark.parametrize("text", ["{", "[]", '{"run": {}}', '{"results": [{"id": "x"}]}'])
def test_a_damaged_result_is_an_error_not_a_missing_one(tmp_path, text):
    folder = spec.state_dir(tmp_path, "REL-001")
    folder.mkdir(parents=True)
    for name in ("secrets", "tests"):
        (folder / f"{name}.json").write_text(text, encoding="utf-8")
    with pytest.raises(spec.ReleaseError):
        spec.load_scan(tmp_path, "REL-001", "secrets")
    with pytest.raises(spec.ReleaseError):
        spec.load_tests(tmp_path, "REL-001")


def test_one_line_cannot_break_a_table_or_a_section():
    assert spec.one_line("a | b\n<!-- section: checks -->\\| c") == "a \\| b section: checks \\| c"


def test_now_text_needs_a_zone():
    with pytest.raises(ValueError):
        spec.now_text(datetime(2026, 1, 5))
    assert spec.now_text(datetime(2026, 1, 5, tzinfo=timezone.utc)) == "2026-01-05T00:00:00+00:00"
