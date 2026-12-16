"""Headings and fixed texts of the files Zavisha writes follow the project's content language."""
import re
from pathlib import Path

import yaml

from zavisha_core.config import project_language
from zavisha_core.i18n import EN_TERMS, lint_i18n, localize_template, template_paragraphs, term
from zavisha_core.paths import DEFAULT_I18N_DIR
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
from test_i18n import ALL_TEMPLATES as ALL_TEMPLATE_DIRS  # noqa: E402

TEMPLATE = """---
layer: domain
---

# Domain knowledge

Status: draft.

<!-- section: glossary -->
## Glossary

| ID | Term | Definition | Source |
|----|------|------------|--------|

<!-- section: state-diagrams -->
## State diagrams

Generated from the tables by the check script; do not edit by hand: change the tables and run the check again.

No data yet.

## Not a section heading
"""


def test_localize_template_english_is_unchanged():
    assert localize_template(TEMPLATE, "en") == TEMPLATE


def test_localize_template_basic_language_is_unchanged():
    assert localize_template(TEMPLATE, "de") == TEMPLATE


def test_localize_template_polish_headings_title_and_generated_texts():
    out = localize_template(TEMPLATE, "pl")
    assert "# Wiedza dziedzinowa\n" in out
    assert "<!-- section: glossary -->\n## Słownik pojęć\n" in out
    assert "<!-- section: state-diagrams -->\n## Diagramy stanów\n" in out
    assert term("diagram.generated_host", "pl", DEFAULT_I18N_DIR).format(files="") in out
    assert term("diagram.no_data", "pl", DEFAULT_I18N_DIR) in out
    assert "Generated from the tables" not in out
    assert "No data yet." not in out
    # column names, ids and a heading without a section marker stay as they are
    assert "| ID | Term | Definition | Source |" in out
    assert "## Not a section heading" in out
    assert "layer: domain" in out


def test_localize_template_keeps_crlf():
    out = localize_template(TEMPLATE.replace("\n", "\r\n"), "pl")
    assert "## Słownik pojęć\r\n" in out
    assert "\n" not in out.replace("\r\n", "")


def test_localize_template_unknown_section_keeps_english():
    text = "<!-- section: brand-new -->\n## Brand new\n"
    assert localize_template(text, "pl") == text


def test_every_shipped_template_is_fully_polish():
    for directory in ALL_TEMPLATE_DIRS:
        for path in sorted(directory.glob("*.md")):
            out = localize_template(path.read_text(encoding="utf-8"), "pl")
            lines = out.splitlines()
            sections = yaml.safe_load((DEFAULT_I18N_DIR / "pl.yml").read_text(encoding="utf-8"))["sections"]
            for i, line in enumerate(lines):
                m = re.match(r"<!--\s*section:\s*([\w-]+)\s*-->", line)
                nxt = next((x for x in lines[i + 1:] if x.strip()), "")
                if m and nxt.startswith("## "):
                    assert nxt == f"## {sections[m.group(1)]}", (path, nxt)
            assert "Generated from the tables" not in out, path
            assert "No data yet." not in out, path
            assert "Not rendered yet" not in out, path
            english = set(template_paragraphs(path.read_text(encoding="utf-8")))
            left = [p for p in template_paragraphs(out) if p in english and not p.startswith("<")]
            assert not left, (path, left)


def test_lint_covers_titles_and_texts():
    results = lint_i18n(ALL_TEMPLATE_DIRS, DEFAULT_I18N_DIR)
    bad = [r for r in results if r.status is not CheckStatus.PASSED]
    assert not bad, bad
    ids = {r.check_id for r in results}
    assert "i18n.pl.title.Domain knowledge" in ids
    assert "i18n.pl.term.diagram.not_drawn" in ids
    assert "i18n.pl.transitions" in ids


def test_lint_detects_missing_title(tmp_path):
    i18n = tmp_path / "i18n"
    i18n.mkdir()
    full = "sections:\n  purpose: Cel\ntitles: {}\nterms:\n" + "".join(f"  {k}: x\n" for k in EN_TERMS)
    (i18n / "pl.yml").write_text(full, encoding="utf-8")
    tpl = tmp_path / "tpl"
    tpl.mkdir()
    (tpl / "t.md").write_text("# New file\n\n<!-- section: purpose -->\n## Purpose\n", encoding="utf-8")
    results = {r.check_id: r for r in lint_i18n(tpl, i18n)}
    assert results["i18n.pl.title.New file"].status is CheckStatus.FAILED


def test_project_language(tmp_path):
    assert project_language(tmp_path) == "en"
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text("language: pl\n", encoding="utf-8")
    deep = tmp_path / "knowledge" / "diagrams"
    deep.mkdir(parents=True)
    assert project_language(tmp_path) == "pl"
    assert project_language(deep / "x.md") == "pl"


def test_project_language_bad_config_is_english(tmp_path):
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text("language: [\n", encoding="utf-8")
    assert project_language(tmp_path) == "en"
