"""Generated diagram sections follow the project's content language: a Polish project gets Polish headings, the
generated sentence, `Brak danych.` / not-drawn text and view titles. Sections written in English by an earlier
version still count as generated and current, so an existing project keeps passing."""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from zavisha_core import diagram_host as dh
from zavisha_core import diagram_drawio
from zavisha_core import diagram_spec as ds
from zavisha_core.artifact import parse_artifact
from zavisha_core.architecture_checks import NOT_DRAWN_TEXTS
from zavisha_core.i18n import localize_template
from zavisha_core.results import CheckResult, CheckStatus
from test_diagram_host_domain import GLOSSARY, STATES, TEMPLATE, _section_rows  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
DIAGRAM = REPO / "plugins" / "diagram" / "templates" / "diagram"


@pytest.fixture(autouse=True)
def _no_pictures(monkeypatch):
    monkeypatch.setattr(dh, "_renderer", lambda root: None)


def _config(root: Path, lang: str) -> None:
    (root / ".zavisha").mkdir(parents=True, exist_ok=True)
    (root / ".zavisha" / "config.yml").write_text(f"language: {lang}\n", encoding="utf-8")


def _domain(root: Path, lang: str, states=None) -> Path:
    _config(root, lang)
    path = root / "knowledge" / "domain.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = localize_template(TEMPLATE.read_text(encoding="utf-8"), lang)
    text = _section_rows(text, "glossary", GLOSSARY)
    if states:
        text = _section_rows(text, "states", states)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _section(text: str, section: str) -> str:
    m = re.search(rf"<!-- section: {section} -->(.*?)(?=<!-- section:|\Z)", text, re.DOTALL)
    assert m, section
    return m.group(1)


def _statuses(results: list[CheckResult]) -> list[CheckStatus]:
    return [r.status for r in results]


def test_polish_template_placeholder_is_generated_and_current(tmp_path):
    path = _domain(tmp_path, "pl")
    art = parse_artifact(path)
    body = _section(path.read_text(encoding="utf-8"), "state-diagrams")
    assert dh.is_generated(art, tmp_path, "state-diagrams", body)
    assert dh.generated_current(art, tmp_path, "state-diagrams") is True
    assert _statuses(dh.section_current(art, tmp_path)) == [CheckStatus.PASSED]


def test_polish_render_writes_polish_section(tmp_path):
    path = _domain(tmp_path, "pl", STATES)
    results = dh.render_host(path, tmp_path)
    assert not [r for r in results if r.status is CheckStatus.FAILED], results
    section = _section(path.read_text(encoding="utf-8"), "state-diagrams")
    assert section.startswith("\n## Diagramy stanów\n\nWygenerowano z tabel przez skrypt kontroli (")
    assert "Generated from" not in section
    model = _section(path.read_text(encoding="utf-8"), "domain-model-diagram")
    assert model == "\n## Diagram modelu dziedziny\n\n" + (
        "Wygenerowano z tabel przez skrypt kontroli; nie edytuj ręcznie: zmień tabele i uruchom kontrolę ponownie."
        "\n\nBrak danych.\n\n")
    assert _statuses(dh.section_current(parse_artifact(path), tmp_path)) == [CheckStatus.PASSED]


def test_english_sections_of_an_older_version_stay_current(tmp_path):
    """An English project rendered, then switched to Polish: the English generated sections are still generated and
    current (no warning, nothing to redo by hand); the next render writes them in Polish."""
    path = _domain(tmp_path, "en", STATES)
    dh.render_host(path, tmp_path)
    english = path.read_text(encoding="utf-8")
    assert "## State diagrams" in english
    _config(tmp_path, "pl")
    art = parse_artifact(path)
    for section in ("state-diagrams", "domain-model-diagram"):
        assert dh.is_generated(art, tmp_path, section, _section(english, section)), section
        assert dh.generated_current(art, tmp_path, section) is True, section
    assert _statuses(dh.section_current(art, tmp_path)) == [CheckStatus.PASSED]
    dh.render_host(path, tmp_path)
    assert "## Diagramy stanów" in path.read_text(encoding="utf-8")


def test_not_drawn_texts_cover_both_languages():
    assert dh.NOT_DRAWN in NOT_DRAWN_TEXTS
    assert any(t.startswith("Nie narysowano") for t in NOT_DRAWN_TEXTS)


def _diagram_project(tmp_path: Path, lang: str) -> Path:
    _config(tmp_path, lang)
    (tmp_path / "knowledge").mkdir()
    (tmp_path / "knowledge" / "index.md").write_text("# Index\n\n| File | Layer | What | Owner |\n|--|--|--|--|\n",
                                                     encoding="utf-8")
    path, _ = ds.create_diagram(tmp_path, "context", "ctx", DIAGRAM, date(2026, 12, 15))
    text = path.read_text(encoding="utf-8")
    text = _fill(text, "nodes", ["| shop | system | Shop |  |  | SRC-001 |", "| buyer | person | Buyer |  |  | SRC-001 |"])
    text = _fill(text, "edges", ["| buyer | shop | orders | order | none |  | SRC-001 |"])
    text = _fill(text, "groups", [])
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def _fill(text: str, section: str, rows: list[str]) -> str:
    lines = text.split("\n")
    start = next(i for i, line in enumerate(lines) if f"<!-- section: {section} -->" in line)
    header = next(n for n in range(start, len(lines)) if lines[n].startswith("|"))
    end = header + 2
    while end < len(lines) and lines[end].startswith("|"):
        end += 1
    lines[header + 2:end] = rows
    return "\n".join(lines)


def test_diagram_render_polish_section(tmp_path):
    path = _diagram_project(tmp_path, "pl")
    results = ds.render(path, tmp_path, None)
    assert not [r for r in results if r.status is CheckStatus.FAILED], results
    section = _section(path.read_text(encoding="utf-8"), "diagram")
    assert section.startswith("\n## Diagram\n\nWygenerowano z tabel przez `diagram.py render` (")
    assert "### Widok biznesowy\n" in section and "### Widok techniczny\n" in section
    rendered = [r for r in ds.check_diagram_artifact(parse_artifact(path), tmp_path) if r.check_id == "diagram.rendered"]
    assert _statuses(rendered) == [CheckStatus.PASSED], rendered


def test_diagram_rendered_in_english_stays_current_in_polish_project(tmp_path):
    path = _diagram_project(tmp_path, "en")
    ds.render(path, tmp_path, None)
    assert "### Business view" in path.read_text(encoding="utf-8")
    _config(tmp_path, "pl")
    rendered = [r for r in ds.check_diagram_artifact(parse_artifact(path), tmp_path) if r.check_id == "diagram.rendered"]
    assert _statuses(rendered) == [CheckStatus.PASSED], rendered
    # the English view block is still found as the last render, so render does not refuse over unimported edits
    results = ds.render(path, tmp_path, None)
    assert not [r for r in results if r.status is CheckStatus.FAILED], results
    assert "### Widok biznesowy" in path.read_text(encoding="utf-8")


def _page_names(path: Path) -> list[str]:
    import xml.etree.ElementTree as ET
    return [d.get("name") for d in ET.fromstring(path.read_bytes()).iter("diagram")]


def test_drawio_page_names_polish(tmp_path):
    path = _diagram_project(tmp_path, "pl")
    ds.render(path, tmp_path, None)
    business = path.with_name(f"{path.stem}.business.drawio")
    tech = path.with_name(f"{path.stem}.tech.drawio")
    assert _page_names(business) == ["Widok biznesowy (wygenerowano z tabel: przesunięte pozycje zostają; inne zmiany "
                                     "wprowadź z powrotem przez /diagram:import)"]
    assert _page_names(tech)[0].startswith("Widok techniczny (wygenerowano z tabel")
    rendered = [r for r in ds.check_diagram_artifact(parse_artifact(path), tmp_path) if r.check_id == "diagram.rendered"]
    assert _statuses(rendered) == [CheckStatus.PASSED], rendered


def test_drawio_page_names_english_unchanged(tmp_path):
    path = _diagram_project(tmp_path, "en")
    ds.render(path, tmp_path, None)
    assert _page_names(path.with_name(f"{path.stem}.business.drawio")) == [f"business {diagram_drawio.PAGE_NOTE}"]


def test_host_drawio_page_names_polish(tmp_path):
    path = _domain(tmp_path, "pl", STATES)
    dh.render_host(path, tmp_path)
    drawio = tmp_path / "knowledge" / "domain-diagrams" / "TERM-001.states.drawio"
    assert _page_names(drawio)[0].startswith("Widok biznesowy (wygenerowano z tabel")
    assert _statuses(dh.section_current(parse_artifact(path), tmp_path)) == [CheckStatus.PASSED]
