"""Files created from templates in a project whose content language is Polish get Polish headings and titles;
an English project (or one without a config) gets the templates as they are."""
import re
from datetime import date, timedelta
from pathlib import Path

from zavisha_core.analysis_spec import create_artifact
from zavisha_core.architecture_spec import create_arch_artifact
from zavisha_core.diagram_apply import edits_register
from zavisha_core.diagram_spec import check_diagram_artifact, create_diagram, create_sketch
from zavisha_core.artifact import parse_artifact
from zavisha_core.profiles import profile_defaults
from zavisha_core.results import CheckStatus
from zavisha_core.scaffold import plan_init

REPO = Path(__file__).resolve().parents[1]
NOW = date(2026, 12, 15)
ANALYST = REPO / "plugins" / "analyst" / "templates"
ARCHITECT = REPO / "plugins" / "architect" / "templates"
DIAGRAM = REPO / "plugins" / "diagram" / "templates" / "diagram"


def _project(tmp_path: Path, lang: str) -> Path:
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text(f"language: {lang}\n", encoding="utf-8")
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "knowledge" / "index.md").write_text("# Indeks wiedzy\n\n| File | Layer | What | Owner |\n|--|--|--|--|\n",
                                                     encoding="utf-8")
    return tmp_path


def test_init_writes_polish_knowledge_files(tmp_path):
    config = {**profile_defaults("ai-native"), "language": "pl"}
    changes = {c.path.as_posix(): c for c in plan_init(tmp_path, config, REPO / "plugins" / "zavisha" / "templates")}
    domain = changes["knowledge/domain.md"].content
    assert "# Wiedza dziedzinowa\n" in domain
    assert "<!-- section: glossary -->\n## Słownik pojęć\n" in domain
    assert "| ID | Term | Definition | Source |" in domain  # column names stay
    assert "# Dziennik wiedzy\n" in changes["knowledge/log.md"].content
    assert "| Date | Action | File | By | Commit | Note |" in changes["knowledge/log.md"].content


def test_init_english_unchanged_but_for_the_dates(tmp_path):
    config = {**profile_defaults("ai-native"), "language": "en"}
    templates = REPO / "plugins" / "zavisha" / "templates"
    changes = {c.path.as_posix(): c for c in plan_init(tmp_path, config, templates, today=NOW)}
    template = (templates / "knowledge" / "domain.md").read_text(encoding="utf-8")
    for key, value in (("date", NOW), ("review_by", NOW + timedelta(days=182))):
        template = re.sub(rf"(?m)^{key}: .*$", f"{key}: {value}", template, count=1)
    assert changes["knowledge/domain.md"].content == template


def test_analysis_artifact_and_knowledge_files_polish(tmp_path):
    root = _project(tmp_path, "pl")
    path, results = create_artifact(root, "process-card", ANALYST / "analysis", NOW,
                                    knowledge_templates=ANALYST / "knowledge")
    assert all(r.status is CheckStatus.PASSED for r in results), results
    text = path.read_text(encoding="utf-8")
    assert "# Karta procesu\n" in text
    assert "## Wyzwalacz\n" in text
    domain = (root / "knowledge" / "domain.md").read_text(encoding="utf-8")
    assert "## Diagram modelu dziedziny\n" in domain
    assert "Brak danych." in domain and "No data yet." not in domain


def test_analysis_artifact_english_project(tmp_path):
    root = _project(tmp_path, "en")
    path, _ = create_artifact(root, "process-card", ANALYST / "analysis", NOW,
                              knowledge_templates=ANALYST / "knowledge")
    assert "# Process card\n" in path.read_text(encoding="utf-8")


def test_architecture_artifact_polish(tmp_path):
    root = _project(tmp_path, "pl")
    path, results = create_arch_artifact(root, "solution-concept", ARCHITECT / "architecture", NOW, slug="crm",
                                         knowledge_templates=ARCHITECT / "knowledge")
    assert all(r.status is CheckStatus.PASSED for r in results), results
    text = path.read_text(encoding="utf-8")
    assert "# Koncepcja rozwiązania\n" in text
    assert "## Kontenery\n" in text
    assert "Wygenerowano z tabel przez skrypt kontroli;" in text
    assert "# Wiedza architektoniczna\n" in (root / "knowledge" / "architecture.md").read_text(encoding="utf-8")


def test_diagram_and_sketch_polish(tmp_path):
    root = _project(tmp_path, "pl")
    path, results = create_diagram(root, "state-machine", "order", DIAGRAM, NOW)
    assert results[0].status is CheckStatus.PASSED, results
    text = path.read_text(encoding="utf-8")
    assert "# Maszyna stanów\n" in text
    assert "## Przejścia\n" in text
    assert "Wygenerowano z tabel przez `diagram.py render`; nie edytuj ręcznie." in text
    sketch, results = create_sketch(root, "idea", "business", DIAGRAM, NOW)
    assert results[0].status is CheckStatus.PASSED, results
    assert "# Szkic diagramu\n" in sketch.read_text(encoding="utf-8")


def test_polish_diagram_from_template_passes_its_structure_checks(tmp_path):
    root = _project(tmp_path, "pl")
    path, _ = create_diagram(root, "context", "ctx", DIAGRAM, NOW)
    results = check_diagram_artifact(parse_artifact(path), root)
    assert not [r for r in results if r.check_id.startswith(("diagram.section", "artifact.section"))
                and r.status is CheckStatus.FAILED], results


def test_edits_register_polish(tmp_path):
    root = _project(tmp_path, "pl")
    text, old = edits_register(root, DIAGRAM, NOW)
    assert old is None
    assert "# Rejestr edycji diagramów\n" in text
