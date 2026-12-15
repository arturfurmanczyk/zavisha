"""Hint paragraphs of templates follow the content language (`paragraphs` of a dictionary)."""
from pathlib import Path

from zavisha_core.i18n import EN_TERMS, lint_i18n, localize_template, template_paragraphs
from zavisha_core.results import CheckStatus

TEMPLATE = """---
layer: domain
---

# Title

Status: draft. Agents write drafts only.

<!-- section: glossary -->
## Glossary

One row per term. Use the ID
in specs instead of redefining the word.

- Write drafts only; never set `status: approved`.
- [ ] Every acceptance criterion is met.
  Mark it with the evidence.
1. First step.

| ID | Term |
|----|------|
| TERM-001 | Example: order |

```mermaid
flowchart LR
  a --> b
```

<!-- way:explore -->
No data yet.
"""

DICTIONARY = """sections:
  glossary: Słownik pojęć
titles:
  Title: Tytuł
terms: {}
paragraphs:
  "Status: draft. Agents write drafts only.": "Status: szkic. Agenci piszą tylko szkice."
  "One row per term. Use the ID in specs instead of redefining the word.": "Jeden wiersz na pojęcie. W specyfikacjach używaj ID."
  "Write drafts only; never set `status: approved`.": "Pisz tylko szkice; nigdy nie ustawiaj `status: approved`."
  "Every acceptance criterion is met. Mark it with the evidence.": "Każde kryterium akceptacji jest spełnione. Oznacz je dowodem."
  "First step.": "Pierwszy krok."
"""


def _dict(tmp_path: Path, text: str = DICTIONARY) -> Path:
    d = tmp_path / "i18n"
    d.mkdir()
    (d / "pl.yml").write_text(text, encoding="utf-8")
    return d


def test_template_paragraphs_join_lines_and_strip_list_markers():
    assert template_paragraphs(TEMPLATE) == [
        "Status: draft. Agents write drafts only.",
        "One row per term. Use the ID in specs instead of redefining the word.",
        "Write drafts only; never set `status: approved`.",
        "Every acceptance criterion is met. Mark it with the evidence.",
        "First step.",
        "No data yet.",
    ]


def test_paragraphs_translated_and_structure_kept(tmp_path):
    out = localize_template(TEMPLATE, "pl", _dict(tmp_path))
    assert "Status: szkic. Agenci piszą tylko szkice.\n" in out
    assert "\nJeden wiersz na pojęcie. W specyfikacjach używaj ID.\n\n" in out
    assert "- Pisz tylko szkice; nigdy nie ustawiaj `status: approved`.\n" in out
    assert "- [ ] Każde kryterium akceptacji jest spełnione. Oznacz je dowodem.\n1. Pierwszy krok.\n" in out
    assert "| TERM-001 | Example: order |" in out
    assert "flowchart LR\n  a --> b\n" in out
    assert "<!-- way:explore -->" in out
    assert "No data yet." in out  # a term, not a paragraph: this dictionary has no translation for it
    assert out.startswith("---\nlayer: domain\n---\n")


def test_untranslated_paragraph_stays_english(tmp_path):
    out = localize_template(TEMPLATE, "pl", _dict(tmp_path, DICTIONARY.split("paragraphs:")[0]))
    assert "One row per term. Use the ID\nin specs instead of redefining the word." in out


def test_crlf_kept(tmp_path):
    out = localize_template(TEMPLATE.replace("\n", "\r\n"), "pl", _dict(tmp_path))
    assert "Jeden wiersz na pojęcie. W specyfikacjach używaj ID.\r\n" in out
    assert "\n" not in out.replace("\r\n", "")


def test_lint_paragraphs(tmp_path):
    tpl = tmp_path / "tpl"
    tpl.mkdir()
    (tpl / "t.md").write_text(TEMPLATE, encoding="utf-8")
    terms = "terms:\n" + "".join(f"  {k}: x\n" for k in EN_TERMS)
    d = _dict(tmp_path, DICTIONARY.replace("terms: {}\n", terms) + '  "Gone paragraph.": "Stary."\n')
    results = {r.check_id: r for r in lint_i18n(tpl, d)}
    missing = [r for r in results.values() if r.check_id.startswith("i18n.pl.paragraph") and
               r.status is CheckStatus.FAILED]
    assert [r.check_id for r in missing] == ["i18n.pl.paragraph.stale"], missing
    assert "Gone paragraph." in results["i18n.pl.paragraph.stale"].message
    # the placeholder of generated sections is a term, never a paragraph to translate
    assert all("No data yet." not in r.message for r in results.values())


def test_lint_paragraph_missing(tmp_path):
    tpl = tmp_path / "tpl"
    tpl.mkdir()
    (tpl / "t.md").write_text(TEMPLATE + "\nA new hint.\n", encoding="utf-8")
    terms = "terms:\n" + "".join(f"  {k}: x\n" for k in EN_TERMS)
    d = _dict(tmp_path, DICTIONARY.replace("terms: {}\n", terms))
    failed = [r for r in lint_i18n(tpl, d) if r.status is CheckStatus.FAILED]
    assert len(failed) == 1 and "A new hint." in failed[0].message, failed
