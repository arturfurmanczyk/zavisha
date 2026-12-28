import shutil
from datetime import date
from pathlib import Path

import pytest

from zavisha_core.analysis_spec import ARTIFACTS, artifact_type, create_artifact, next_id
from zavisha_core.artifact import parse_artifact, required_sections, validate_metadata
from zavisha_core.knowledge_checks import ID_RE, collect_ids, lint_knowledge
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
KNOWLEDGE = REPO / "plugins" / "analyst" / "templates" / "knowledge"
TEMPLATES = REPO / "plugins" / "analyst" / "templates" / "analysis"
NOW = date(2026, 3, 1)


def _template(name):
    plugin = {"legal-case": "legal", "legal-brief": "legal", "release-plan": "release"}.get(name, "analyst")
    folder = REPO / "plugins" / plugin / "templates" / "analysis"
    return folder / f"{name}.md"


def _failed(results):
    return [r for r in results if r.status is CheckStatus.FAILED]


def _make(tmp_path, type_name, **kw):
    return create_artifact(tmp_path, type_name, TEMPLATES, NOW, **kw)


@pytest.mark.parametrize("name", sorted(ARTIFACTS))
def test_every_template_has_required_sections(name):
    art = parse_artifact(_template(name))
    assert not isinstance(art, type(None)) and hasattr(art, "meta"), art
    assert not _failed(required_sections(art, list(ARTIFACTS[name].sections)))
    assert artifact_type(art) is ARTIFACTS[name]


@pytest.mark.parametrize("name", sorted(ARTIFACTS))
def test_every_template_metadata_valid(name):
    art = parse_artifact(_template(name))
    assert art.meta["status"] == "draft"
    assert not _failed(validate_metadata(art))


def test_registry_types():
    assert set(ARTIFACTS) == {"interview-plan", "interview-transcript", "stakeholders", "process-model",
                              "process-card", "user-stories", "requirements-spec", "assumptions",
                              "problem-frame", "research-synthesis", "gaps", "reference-review",
                              "flags", "legal-case", "legal-brief", "release-plan"}


def test_templates_define_no_ids():
    for name in ARTIFACTS:
        text = _template(name).read_text(encoding="utf-8")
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


@pytest.mark.parametrize("type_name,kw", [
    ("interview-plan", {"int_id": "../x"}), ("interview-plan", {"int_id": "INT-1"}),
    ("interview-plan", {"int_id": "PROC-001"}), ("process-model", {"proc_id": "PROC-1"}),
    ("process-card", {"proc_id": "PROC-001/../x"}), ("process-model", {"proc_id": "INT-001"}),
    ("stakeholders", {"int_id": "INT-001"}),
])
def test_invalid_ids_fail_and_write_nothing(tmp_path, type_name, kw):
    _, results = _make(tmp_path, type_name, **kw)
    assert _failed(results)
    assert not (tmp_path / "knowledge").exists()


def test_template_without_inputs_line_is_an_error(tmp_path):
    tpl = tmp_path / "tpl" / "analysis"
    tpl.mkdir(parents=True)
    text = (TEMPLATES / "process-model.md").read_text(encoding="utf-8").replace("inputs: []\n", "")
    (tpl / "process-model.md").write_text(text, encoding="utf-8")
    proj = tmp_path / "proj"
    _, results = create_artifact(proj, "process-model", tpl, NOW, proc_id="PROC-001")
    assert any(r.status is CheckStatus.ERROR and "process-model.md" in r.message for r in results)
    assert not (proj / "knowledge").exists()


def test_cli_creates_artifact_and_prints_path(tmp_path, capsys):
    import importlib.util
    spec = importlib.util.spec_from_file_location("analysis_new", REPO / "plugins" / "analyst" / "scripts" / "analysis_new.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main(["user-stories", "--slug", "Zamówienia hurtowe", "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    expected = tmp_path / "knowledge" / "analysis" / "user-stories" / "zamowienia-hurtowe.md"
    assert expected.is_file() and str(expected) in out.splitlines()[0]
    assert mod.main(["user-stories", "--slug", "Zamówienia hurtowe", "--root", str(tmp_path)]) == 1


def test_problem_frame_created_under_problems(tmp_path):
    path, results = create_artifact(tmp_path, "problem-frame", TEMPLATES, NOW, slug="crm",
                                    knowledge_templates=KNOWLEDGE)
    assert not _failed(results)
    assert path == tmp_path / "knowledge" / "analysis" / "problems" / "crm.md"
    art = parse_artifact(path)
    assert art.meta["artifact"] == "problem-frame"
    assert not _failed(required_sections(art, ["context", "problems", "proposed-goals", "open-questions"]))


def test_problem_frame_creates_product_md(tmp_path):
    create_artifact(tmp_path, "problem-frame", TEMPLATES, NOW, slug="crm", knowledge_templates=KNOWLEDGE)
    product = tmp_path / "knowledge" / "product.md"
    assert product.is_file()
    product.write_text(product.read_text(encoding="utf-8") + "\nkept\n", encoding="utf-8")
    create_artifact(tmp_path, "problem-frame", TEMPLATES, NOW, slug="other", knowledge_templates=KNOWLEDGE)
    assert product.read_text(encoding="utf-8").endswith("kept\n")


def test_next_id_counts_prob(tmp_path):
    kdir = tmp_path / "knowledge"
    kdir.mkdir()
    (kdir / "x.md").write_text("| ID | Problem |\n|----|---------|\n| PROB-004 | something |\n", encoding="utf-8")
    assert next_id(kdir, "PROB") == "PROB-005"


def test_research_synthesis_created_under_research(tmp_path):
    path, results = _make(tmp_path, "research-synthesis", slug="checkout")
    assert not _failed(results)
    assert path == tmp_path / "knowledge" / "analysis" / "research" / "checkout.md"
    art = parse_artifact(path)
    assert art.meta["artifact"] == "research-synthesis"
    assert not _failed(required_sections(art, ["context", "sources", "themes", "open-questions"]))
    kdir = tmp_path / "knowledge"
    (kdir / "x.md").write_text("| ID | Theme |\n|----|-------|\n| THM-004 | something |\n", encoding="utf-8")
    assert next_id(kdir, "THM") == "THM-005"


def test_gaps_created_under_gaps(tmp_path):
    path, results = _make(tmp_path, "gaps", slug="pass-1")
    assert not _failed(results)
    assert path == tmp_path / "knowledge" / "analysis" / "gaps" / "pass-1.md"
    art = parse_artifact(path)
    assert art.meta["artifact"] == "gaps"
    assert not _failed(required_sections(art, ["context", "gaps", "closed", "sessions", "open-questions"]))
    kdir = tmp_path / "knowledge"
    (kdir / "x.md").write_text("| ID | Gap |\n|----|-----|\n| GAP-004 | something |\n", encoding="utf-8")
    assert next_id(kdir, "GAP") == "GAP-005"
