from pathlib import Path

import pytest

from zavisha_core.i18n import EN_TERMS, heading, lint_i18n, term
from zavisha_core.paths import DEFAULT_I18N_DIR
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "zavisha" / "templates" / "knowledge"
ANALYSIS_TEMPLATES = REPO / "plugins" / "analyst" / "templates" / "analysis"
ARCHITECTURE_TEMPLATES = REPO / "plugins" / "architect" / "templates" / "architecture"
# every template folder a script writes project files from (scripts/check_all.py lints the same list)
ALL_TEMPLATES = [TEMPLATES, ANALYSIS_TEMPLATES, ARCHITECTURE_TEMPLATES,
                 REPO / "plugins" / "analyst" / "templates" / "knowledge",
                 REPO / "plugins" / "architect" / "templates" / "knowledge",
                 REPO / "plugins" / "architect" / "templates" / "analysis",
                 REPO / "plugins" / "diagram" / "templates" / "diagram",
                 REPO / "plugins" / "zavisha" / "templates" / "change",
                 REPO / "plugins" / "zavisha" / "templates" / "analysis",
                 REPO / "plugins" / "estimate" / "templates" / "estimate",
                 REPO / "plugins" / "estimate" / "templates" / "rfp",
                 REPO / "plugins" / "estimate" / "templates" / "offer",
                 REPO / "plugins" / "estimate" / "templates" / "work-log",
                 REPO / "plugins" / "legal" / "templates" / "analysis",
                 REPO / "plugins" / "release" / "templates" / "analysis"]


def make_dirs(tmp_path, pl_text="sections: {}\nterms: {}\n", template_extra=""):
    i18n = tmp_path / "i18n"
    i18n.mkdir()
    (i18n / "pl.yml").write_text(pl_text, encoding="utf-8")
    tpl = tmp_path / "tpl"
    tpl.mkdir()
    (tpl / "t.md").write_text(
        "---\nlayer: product\n---\n<!-- section: purpose -->\n## Purpose\n\ntext\n" + template_extra,
        encoding="utf-8",
    )
    return tpl, i18n


def test_heading_en_from_template():
    assert heading("purpose", "en", DEFAULT_I18N_DIR, TEMPLATES) == "Purpose"


def test_heading_pl_from_dictionary(tmp_path):
    tpl, i18n = make_dirs(tmp_path, "sections:\n  purpose: Cel\nterms: {}\n")
    assert heading("purpose", "pl", i18n, tpl) == "Cel"


def test_heading_missing_translation_raises(tmp_path):
    tpl, i18n = make_dirs(tmp_path)
    with pytest.raises(KeyError):
        heading("purpose", "pl", i18n, tpl)


def test_language_without_dictionary_falls_back_to_english(tmp_path):
    tpl, i18n = make_dirs(tmp_path)
    assert heading("purpose", "zz", i18n, tpl) == heading("purpose", "en", i18n, tpl)
    assert term("assumption", "zz", i18n) == "ASSUMPTION"


def test_heading_en_missing_section_raises(tmp_path):
    tpl, i18n = make_dirs(tmp_path)
    with pytest.raises(KeyError):
        heading("nope", "en", i18n, tpl)


def test_term_en_and_pl():
    assert term("assumption", "en", DEFAULT_I18N_DIR) == "ASSUMPTION"
    assert term("assumption", "pl", DEFAULT_I18N_DIR) == "ZAŁOŻENIE"


def test_term_missing_raises(tmp_path):
    _, i18n = make_dirs(tmp_path)
    with pytest.raises(KeyError):
        term("assumption", "pl", i18n)
    with pytest.raises(KeyError):
        term("nope", "en", i18n)


def test_lint_i18n_passes_on_repo():
    results = lint_i18n(ALL_TEMPLATES, DEFAULT_I18N_DIR)
    assert results
    assert all(r.status == CheckStatus.PASSED for r in results), [
        r for r in results if r.status != CheckStatus.PASSED
    ]
    ids = {r.check_id for r in results}
    assert "i18n.pl.purpose" in ids
    assert "i18n.pl.term.assumption" in ids


def test_lint_i18n_detects_missing_key(tmp_path):
    full = "sections:\n  purpose: Cel\nterms:\n" + "".join(f"  {k}: x\n" for k in EN_TERMS)
    tpl, i18n = make_dirs(tmp_path, full, "<!-- section: brand-new -->\n## New\n\ntext\n")
    results = {r.check_id: r for r in lint_i18n(tpl, i18n)}
    assert results["i18n.pl.brand-new"].status == CheckStatus.FAILED
    assert results["i18n.pl.purpose"].status == CheckStatus.PASSED


def test_lint_i18n_detects_missing_term(tmp_path):
    tpl, i18n = make_dirs(tmp_path, "sections:\n  purpose: Cel\nterms: {}\n")
    results = {r.check_id: r for r in lint_i18n(tpl, i18n)}
    assert results["i18n.pl.term.assumption"].status == CheckStatus.FAILED


def test_lint_i18n_detects_stale_keys(tmp_path):
    full = "sections:\n  purpose: Cel\n  gone: X\nterms:\n" + "".join(
        f"  {k}: x\n" for k in [*EN_TERMS, "old_term"])
    tpl, i18n = make_dirs(tmp_path, full)
    results = {r.check_id: r for r in lint_i18n(tpl, i18n)}
    assert results["i18n.pl.gone.stale"].status == CheckStatus.FAILED
    assert results["i18n.pl.term.old_term.stale"].status == CheckStatus.FAILED


def test_lint_i18n_covers_analysis_templates():
    results = lint_i18n(ALL_TEMPLATES, DEFAULT_I18N_DIR)
    assert all(r.status == CheckStatus.PASSED for r in results), [
        r for r in results if r.status != CheckStatus.PASSED]
    ids = {r.check_id for r in results}
    assert {"i18n.pl.stories", "i18n.pl.acceptance-criteria", "i18n.pl.term.as_a", "i18n.pl.term.then"} <= ids
    assert heading("stories", "pl", DEFAULT_I18N_DIR, [TEMPLATES, ANALYSIS_TEMPLATES]) == "Historyjki użytkownika"
    assert heading("stories", "en", DEFAULT_I18N_DIR, [TEMPLATES, ANALYSIS_TEMPLATES]) == "Stories"


def test_lint_i18n_covers_architecture_templates():
    dirs = ALL_TEMPLATES
    results = lint_i18n(dirs, DEFAULT_I18N_DIR)
    assert all(r.status == CheckStatus.PASSED for r in results), [
        r for r in results if r.status != CheckStatus.PASSED]
    assert {"i18n.pl.containers", "i18n.pl.options", "i18n.pl.register"} <= {r.check_id for r in results}
    assert heading("options", "pl", DEFAULT_I18N_DIR, dirs) == "Warianty"
    assert heading("options", "en", DEFAULT_I18N_DIR, dirs) == "Options"


def test_a_dictionary_is_parsed_once_until_its_file_changes(tmp_path, monkeypatch):
    from zavisha_core import i18n
    path = tmp_path / "xx.yml"
    path.write_text("terms:\n  source: One\n", encoding="utf-8")
    parsed = []
    real = i18n.yaml.safe_load
    monkeypatch.setattr(i18n.yaml, "safe_load", lambda text: parsed.append(1) or real(text))
    assert [term("source", "xx", tmp_path) for _ in range(5)] == ["One"] * 5
    assert len(parsed) == 1
    path.write_text("terms:\n  source: Another\n", encoding="utf-8")
    assert term("source", "xx", tmp_path) == "Another"
    path.unlink()
    with pytest.raises(KeyError):
        i18n._load_dictionary("xx", tmp_path)
