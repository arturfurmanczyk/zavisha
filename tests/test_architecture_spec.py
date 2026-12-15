import importlib.util
from datetime import date
from pathlib import Path

import pytest

from zavisha_core.architecture_spec import ARCH_ARTIFACTS, architecture_type, create_arch_artifact
from zavisha_core.artifact import parse_artifact, required_sections, validate_metadata
from zavisha_core.knowledge_checks import ID_RE, collect_ids, lint_knowledge
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "architect" / "templates" / "architecture"
NOW = date(2026, 3, 1)
SLUG_TYPES = ("solution-concept", "adr", "interface-spec", "impact-analysis")


def _failed(results):
    return [r for r in results if r.status is CheckStatus.FAILED]


def _make(tmp_path, type_name, **kw):
    if type_name in SLUG_TYPES:
        kw.setdefault("slug", "sample")
    return create_arch_artifact(tmp_path, type_name, TEMPLATES, NOW, **kw)


@pytest.mark.parametrize("name", sorted(ARCH_ARTIFACTS))
def test_every_template_has_required_sections(name):
    art = parse_artifact(TEMPLATES / f"{name}.md")
    assert not _failed(required_sections(art, list(ARCH_ARTIFACTS[name].sections)))
    assert architecture_type(art) is ARCH_ARTIFACTS[name]


@pytest.mark.parametrize("name", sorted(ARCH_ARTIFACTS))
def test_every_template_metadata_valid(name):
    art = parse_artifact(TEMPLATES / f"{name}.md")
    assert art.meta["status"] == "draft" and art.meta["layer"] == "architecture" and art.meta["inputs"] == []
    assert not _failed(validate_metadata(art))
    assert ("decision_status" in art.meta) == (name == "adr")


def test_registry_has_six_types():
    assert set(ARCH_ARTIFACTS) == {"solution-concept", "adr", "interface-spec", "impact-analysis",
                                   "as-is-architecture", "tech-debt"}


def test_templates_define_no_ids():
    for name in ARCH_ARTIFACTS:
        text = (TEMPLATES / f"{name}.md").read_text(encoding="utf-8")
        assert not ID_RE.search(text.split("---", 2)[2]), name


def test_template_tables_and_blocks():
    def text(n):
        return (TEMPLATES / f"{n}.md").read_text(encoding="utf-8")
    assert "| ID | Container | Technology | Responsibility | System | Source |" in text("solution-concept")
    assert "| ID | Component | Container | Responsibility | Source |" in text("solution-concept")
    assert "| ID | Attribute | Scenario | Measure | Source |" in text("solution-concept")
    assert "| Id | Kind | Name | Source |" in text("solution-concept")
    assert "| From | To | Label | Data | Personal | Technology | Source |" in text("solution-concept")
    assert text("solution-concept").count("```mermaid") == 0  # the diagram section is generated: no data yet
    assert "| Option | Summary | Pros | Cons | Source |" in text("adr")
    assert "decision_status: proposed" in text("adr")
    assert "| ID | System | Impact | Kind | Source |" in text("impact-analysis")
    assert "| ID | Module | Path | Kind | Depends on | Source |" in text("as-is-architecture")
    assert "| ID | Item | Location | Impact | Effort | Evidence | Priority |" in text("tech-debt")
    assert text("interface-spec").count("```yaml") == 1
    assert "| Id | Kind | Name | Source |" in text("interface-spec")
    assert "| # | From | To | Message | Data | Source |" in text("interface-spec")
    assert text("interface-spec").count("```mermaid") == 0  # the diagram section is generated: no data yet


def test_id_re_new_prefixes():
    for ok in ("CNT-001", "CMP-002", "IF-003", "IMP-004", "TD-010", "MOD-123"):
        assert ID_RE.fullmatch(ok), ok
    assert not ID_RE.search("TDX-1")


def test_adr_number_and_index_row(tmp_path):
    first, results = _make(tmp_path, "adr", slug="use-queue")
    assert first.name == "ADR-001-use-queue.md" and not _failed(results)
    second, results = _make(tmp_path, "adr", slug="Use cache")
    k = tmp_path / "knowledge"
    assert second == k / "architecture" / "decisions" / "ADR-002-use-cache.md" and not _failed(results)
    arch = (k / "architecture.md").read_text(encoding="utf-8")
    assert "| ADR-002 | Use cache | 2026-03-01 | proposed |" in arch
    assert "| ADR-001 | Use queue | 2026-03-01 | proposed |" in arch
    assert arch.index("| ADR-002") < arch.index("<!-- section: open-questions -->")
    art = parse_artifact(second)
    assert art.meta["id"] == "ADR-002" and art.meta["decision_status"] == "proposed"
    index = (k / "index.md").read_text(encoding="utf-8")
    assert "architecture/decisions/ADR-002-use-cache.md" in index


def test_slug_required(tmp_path):
    for name in SLUG_TYPES:
        _, results = create_arch_artifact(tmp_path, name, TEMPLATES, NOW)
        assert _failed(results) and "--slug" in results[0].message
    assert not (tmp_path / "knowledge").exists()


def test_fixed_paths_and_slug_paths(tmp_path):
    k = tmp_path / "knowledge" / "architecture"
    assert _make(tmp_path, "as-is-architecture")[0] == k / "as-is.md"
    assert _make(tmp_path, "tech-debt")[0] == k / "tech-debt.md"
    assert _make(tmp_path, "solution-concept", slug="Sklep hurtowy")[0] == k / "concepts" / "sklep-hurtowy.md"
    assert _make(tmp_path, "interface-spec")[0] == k / "interfaces" / "sample.md"
    assert _make(tmp_path, "impact-analysis")[0] == k / "impact" / "sample.md"


def test_create_without_knowledge_dir(tmp_path):
    path, results = _make(tmp_path, "as-is-architecture")
    k = tmp_path / "knowledge"
    assert path.is_file() and (k / "index.md").is_file() and (k / "architecture.md").is_file()
    assert "architecture/as-is.md" in (k / "index.md").read_text(encoding="utf-8")
    assert not _failed(results)
    art = parse_artifact(path)
    assert art.meta["status"] == "draft" and art.meta["ai_generated"] is True
    assert art.meta["owner"] == "TBD" and art.meta["inputs"] == [] and art.meta["date"] == NOW
    assert b"\r\n" not in path.read_bytes()


def test_create_never_overwrites(tmp_path):
    path, _ = _make(tmp_path, "tech-debt")
    path.write_text(path.read_text(encoding="utf-8") + "\nmine\n", encoding="utf-8")
    before = path.read_bytes()
    path2, results = _make(tmp_path, "tech-debt")
    assert path2 == path and _failed(results) and path.read_bytes() == before


def test_unknown_type_fails(tmp_path):
    _, results = create_arch_artifact(tmp_path, "nope", TEMPLATES, NOW)
    assert _failed(results) and not (tmp_path / "knowledge").exists()


def test_analysis_create_unchanged():
    import test_analysis_spec  # noqa: F401  (the analyst suite runs against the untouched analysis_spec)


def test_created_project_passes_knowledge_lint(tmp_path):
    for name in sorted(ARCH_ARTIFACTS):
        _make(tmp_path, name)
    _make(tmp_path, "adr", slug="second")
    results = lint_knowledge(tmp_path, NOW)
    bad = [r for r in _failed(results) if r.check_id in ("knowledge.orphan", "knowledge.id-unique")]
    assert not bad, bad
    assert {"ADR-001", "ADR-002"} <= collect_ids(tmp_path / "knowledge").keys()


def test_cli_creates_and_requires_slug(tmp_path, capsys):
    spec = importlib.util.spec_from_file_location(
        "architecture_new", REPO / "plugins" / "architect" / "scripts" / "architecture_new.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main(["adr", "--slug", "Use queue", "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert (tmp_path / "knowledge" / "architecture" / "decisions" / "ADR-001-use-queue.md").is_file()
    assert "ADR-001-use-queue.md" in out.splitlines()[0]
    assert mod.main(["adr", "--root", str(tmp_path)]) == 1
    assert mod.main(["tech-debt", "--root", str(tmp_path)]) == 0
    assert mod.main(["tech-debt", "--root", str(tmp_path)]) == 1
