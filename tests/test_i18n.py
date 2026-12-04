from pathlib import Path

import pytest

from atelier_core.i18n import EN_TERMS, heading, lint_i18n, term
from atelier_core.paths import DEFAULT_I18N_DIR
from atelier_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "atelier" / "templates" / "knowledge"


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


def test_heading_unknown_language_raises(tmp_path):
    tpl, i18n = make_dirs(tmp_path)
    with pytest.raises(KeyError):
        heading("purpose", "zz", i18n, tpl)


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
    results = lint_i18n(TEMPLATES, DEFAULT_I18N_DIR)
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
