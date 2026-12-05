import shutil
from datetime import date
from pathlib import Path

import pytest

from zavisha_core.analysis_spec import ARTIFACTS, artifact_type, create_artifact, next_id
from zavisha_core.artifact import parse_artifact, required_sections, validate_metadata
from zavisha_core.knowledge_checks import ID_RE, collect_ids, lint_knowledge
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "analyst" / "templates" / "analysis"
NOW = date(2026, 3, 1)


def _failed(results):
    return [r for r in results if r.status is CheckStatus.FAILED]


def _make(tmp_path, type_name, **kw):
    return create_artifact(tmp_path, type_name, TEMPLATES, NOW, **kw)


@pytest.mark.parametrize("name", sorted(ARTIFACTS))
def test_every_template_has_required_sections(name):
    art = parse_artifact(TEMPLATES / f"{name}.md")
    assert not isinstance(art, type(None)) and hasattr(art, "meta"), art
    assert not _failed(required_sections(art, list(ARTIFACTS[name].sections)))
    assert artifact_type(art) is ARTIFACTS[name]


@pytest.mark.parametrize("name", sorted(ARTIFACTS))
def test_every_template_metadata_valid(name):
    art = parse_artifact(TEMPLATES / f"{name}.md")
    assert art.meta["status"] == "draft"
    assert not _failed(validate_metadata(art))


def test_registry_has_eight_types():
    assert set(ARTIFACTS) == {"interview-plan", "interview-transcript", "stakeholders", "process-model",
                              "process-card", "user-stories", "requirements-spec", "assumptions"}


def test_templates_define_no_ids():
    for name in ARTIFACTS:
        text = (TEMPLATES / f"{name}.md").read_text(encoding="utf-8")
        assert not ID_RE.search(text.split("---", 2)[2]), name


def test_assumptions_template_carries_chain():
    art = parse_artifact(TEMPLATES / "assumptions.md")
    assert art.meta["chain"] == "CH-001" and "chain_started" in art.meta


def test_id_re_new_prefixes():
    for ok in ("US-001", "AC-012", "NFR-003", "INT-002", "STK-010", "REQ-100"):
        assert ID_RE.fullmatch(ok), ok
    assert not ID_RE.search("USER-1")


def test_next_id_scans_all_knowledge(tmp_path):
    k = tmp_path / "knowledge"
    (k / "analysis").mkdir(parents=True)
    (k / "domain.md").write_text("| ID | Q |\n|---|---|\n| Q-101 | x |\n", encoding="utf-8")
    (k / "analysis" / "assumptions.md").write_text("| ID | Q |\n|---|---|\n| Q-005 | x |\n", encoding="utf-8")
    assert next_id(k, "Q") == "Q-102"
    assert next_id(k, "US") == "US-001"


def test_create_without_knowledge_dir(tmp_path):
    path, results = _make(tmp_path, "stakeholders")
    k = tmp_path / "knowledge"
    assert path == k / "analysis" / "stakeholders.md" and path.is_file()
    assert (k / "index.md").is_file() and (k / "domain.md").is_file()
    assert "analysis/stakeholders.md" in (k / "index.md").read_text(encoding="utf-8")
    assert not _failed(results)
    art = parse_artifact(path)
    assert art.meta["status"] == "draft" and art.meta["ai_generated"] is True
    assert art.meta["owner"] == "TBD" and art.meta["inputs"] == []
    assert art.meta["date"] == NOW
    assert b"\r\n" not in path.read_bytes()


def test_create_never_overwrites(tmp_path):
    path, _ = _make(tmp_path, "stakeholders")
    path.write_text(path.read_text(encoding="utf-8") + "\nmine\n", encoding="utf-8")
    before = path.read_bytes()
    path2, results = _make(tmp_path, "stakeholders")
    assert path2 == path and _failed(results)
    assert path.read_bytes() == before


def test_interview_pair_shares_id(tmp_path):
    plan, _ = _make(tmp_path, "interview-plan")
    assert plan.name == "INT-001-plan.md"
    transcript, results = _make(tmp_path, "interview-transcript", int_id="INT-001")
    assert transcript.name == "INT-001-transcript.md" and not _failed(results)
    other, _ = _make(tmp_path, "interview-plan")
    assert other.name == "INT-002-plan.md"


def test_process_pair(tmp_path):
    model, _ = _make(tmp_path, "process-model", proc_id="PROC-007")
    card, _ = _make(tmp_path, "process-card", proc_id="PROC-007")
    assert model.name == "PROC-007-model.md" and card.name == "PROC-007-card.md"
    assert model.parent == tmp_path / "knowledge" / "analysis" / "processes"


def test_polish_slug(tmp_path):
    path, _ = _make(tmp_path, "user-stories", slug="Zamówienia hurtowe")
    assert path == tmp_path / "knowledge" / "analysis" / "user-stories" / "zamowienia-hurtowe.md"


def test_created_project_passes_knowledge_lint(tmp_path):
    _make(tmp_path, "interview-plan")
    _make(tmp_path, "interview-transcript", int_id="INT-001")
    _make(tmp_path, "stakeholders")
    _make(tmp_path, "process-model")
    _make(tmp_path, "process-card", proc_id="PROC-002")
    _make(tmp_path, "user-stories", slug="a")
    _make(tmp_path, "requirements-spec")
    _make(tmp_path, "assumptions")
    results = lint_knowledge(tmp_path, NOW)
    bad = [r for r in _failed(results) if r.check_id in ("knowledge.orphan", "knowledge.id-unique")]
    assert not bad, bad
    assert collect_ids(tmp_path / "knowledge").keys() >= {"TERM-001"}
