"""Level full: rules plus local NER, fail-closed when NER is unavailable. Fake NER only; no model is loaded."""
import pytest

from zavisha_core import anonymize, sources
from zavisha_core.ner import (GLINER2_MODEL_SIZE_MB, NerUnavailable, Span, download_hint)
from zavisha_core.results import CheckStatus

CONTENT = "Zoe Example works at Example Corp. Mail zoe@example.com.\n"


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(tmp_path / "sec"))
    root = tmp_path / "proj"
    (root / "raw").mkdir(parents=True)
    (root / ".zavisha").mkdir()
    (root / ".zavisha" / "config.yml").write_text('privacy:\n  level: "full"\n', encoding="utf-8")
    note = root / "raw" / "notes.md"
    note.write_text(CONTENT, encoding="utf-8")
    return root


def factory_with(spans_for=lambda text: [], seen=None):
    def factory(model_id, allow_download=False):
        if seen is not None:
            seen.append((model_id, allow_download))
        return spans_for
    return factory


def zoe_ner(text):
    spans = []
    for surface, label in (("Zoe Example", "person"), ("Example Corp", "org")):
        at = text.find(surface)
        if at >= 0:
            spans.append(Span(at, at + len(surface), label, 0.9))
    return spans


def unavailable_factory(model_id, allow_download=False):
    def ner(text):
        raise NerUnavailable(f"GLiNER2 model '{model_id}' is not downloaded", download_hint(model_id))
    return ner


def test_full_success_writes_output(project):
    out = project / "sources" / "notes.md"
    seen = []
    results = anonymize.run(project / "raw" / "notes.md", out, None, project, ner_factory=factory_with(zoe_ner, seen))
    text = out.read_text(encoding="utf-8")
    assert "Zoe" not in text and "Example Corp" not in text and "zoe@example.com" not in text
    assert "⟦person:" in text and "⟦org:" in text and "⟦email:" in text
    ner = next(r for r in results if r.check_id == "privacy.ner")
    assert ner.status is CheckStatus.PASSED and "NER masked 2" in ner.message and "Polish" in ner.message
    assert seen == [("fastino/gliner2-privacy-filter-PII-multi", False)]  # offline unless the user consented
    assert not (project / "raw" / "_quarantine").exists()


def test_allow_download_is_passed_through(project):
    seen = []
    anonymize.run(project / "raw" / "notes.md", project / "sources" / "n.md", None, project, allow_download=True,
                  ner_factory=factory_with(zoe_ner, seen))
    assert seen[0][1] is True


def test_full_unavailable_quarantines_and_fails(project):
    out = project / "sources" / "notes.md"
    results = anonymize.run(project / "raw" / "notes.md", out, None, project, ner_factory=unavailable_factory)
    assert [r.status for r in results] == [CheckStatus.FAILED] and results[0].check_id == "privacy.level"
    assert "--allow-ner-download" in results[0].message and str(GLINER2_MODEL_SIZE_MB) in results[0].message
    assert "Polish" in results[0].message
    assert not out.exists() and not (project / "sources").exists()
    assert not (project / "raw" / "notes.md").exists()
    assert (project / "raw" / "_quarantine" / "notes.md").is_file()


def test_full_never_silently_rules(project):
    """Even a NER that finds nothing at all is a success; only unavailability fails, and it never falls back."""
    out = project / "sources" / "notes.md"
    results = anonymize.run(project / "raw" / "notes.md", out, None, project, ner_factory=unavailable_factory)
    assert results[0].status is CheckStatus.FAILED and not out.exists()  # rules were NOT applied instead
    other = project / "raw" / "other.md"
    other.write_text("mail a@example.com\n", encoding="utf-8")

    def crashing(model_id, allow_download=False):
        def ner(text):
            raise RuntimeError("boom Zoe Example")
        return ner
    results = anonymize.run(other, project / "sources" / "other.md", None, project, ner_factory=crashing)
    assert results[0].status is CheckStatus.FAILED and "Zoe" not in results[0].message
    assert not (project / "sources" / "other.md").exists()


def test_default_factory_is_the_subprocess_ner(project, monkeypatch):
    """With no factory the real SubprocessNer is used (here with a fake run, never a real worker)."""
    import subprocess
    from zavisha_core import ner as ner_mod

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs["env"]))
        return subprocess.CompletedProcess(cmd, 3, "", "model unavailable: OSError")

    monkeypatch.setattr(ner_mod, "run_bounded", fake_run)
    results = anonymize.run(project / "raw" / "notes.md", project / "sources" / "notes.md", None, project)
    assert results[0].status is CheckStatus.FAILED and "--allow-ner-download" in results[0].message
    assert calls and "--offline" in calls[0][0] and calls[0][1]["HF_HUB_OFFLINE"] == "1"


def _docx(root, name="case.docx", text="Zoe Example works at Example Corp."):
    import docx

    raw = root / "raw" / name
    document = docx.Document()
    document.add_paragraph(text)
    document.save(raw)
    return raw


def test_import_source_full_with_fake_ner(project):
    raw = _docx(project)
    results = sources.import_source(raw, project, ner_factory=factory_with(zoe_ner))
    assert any(r.check_id == "privacy.ner" for r in results)
    text = next((project / "sources").rglob("*.md")).read_text(encoding="utf-8")
    assert "Zoe" not in text and "Example Corp" not in text and "⟦person:" in text


def test_import_source_full_unavailable_quarantines(project):
    raw = _docx(project)
    results = sources.import_source(raw, project, ner_factory=unavailable_factory)
    assert any(r.status is CheckStatus.FAILED and "--allow-ner-download" in r.message for r in results)
    assert not raw.exists() and (project / "raw" / "_quarantine" / "case.docx").is_file()
    assert not [p for p in (project / "sources").rglob("*") if p.is_file()]  # nothing written to sources/


def test_pseudonym_error_is_reported_like_at_rules(project, monkeypatch):
    from zavisha_core.pseudonyms import PseudonymError, PseudonymMap

    def broken_map(self, type_, value):
        raise PseudonymError("the pseudonym key is damaged")

    monkeypatch.setattr(PseudonymMap, "pseudonym", broken_map)
    src = project / "raw" / "notes.md"
    results = anonymize.run(src, project / "sources" / "notes.md", None, project, ner_factory=factory_with(zoe_ner))
    assert [(r.check_id, r.status) for r in results] == [("privacy.anonymize", CheckStatus.ERROR)]
    assert "damaged" in results[0].message and src.is_file()  # not quarantined: it is the project's problem


def test_original_name_is_masked_with_the_ner(project):
    import yaml

    raw = _docx(project, name="Notatka Zoe Example.docx")
    sources.import_source(raw, project, ner_factory=factory_with(name_ner))
    manifest = (project / "sources" / "manifest.yml").read_text(encoding="utf-8")
    assert "Zoe Example" not in manifest and "Notatka" in manifest and "⟦person:" in manifest
    entry = yaml.safe_load(manifest)["sources"][0]
    assert "Zoe" not in entry["original_name"]


def test_original_name_unavailable_ner_quarantines_up_front(project):
    raw = _docx(project, name="Notatka Zoe Example.docx")
    results = sources.import_source(raw, project, ner_factory=unavailable_factory)
    assert any(r.check_id == "privacy.level" and r.status is CheckStatus.FAILED for r in results)
    assert not raw.exists() and (project / "raw" / "_quarantine" / "Notatka Zoe Example.docx").is_file()
    assert not (project / "sources" / "manifest.yml").exists()
    assert not [p for p in (project / "raw" / "_work").rglob("*") if p.is_file()]


def test_failed_import_leaves_only_the_original_in_quarantine(project):
    """NER dies after the name check (content step): the derived Markdown is deleted, not quarantined."""
    calls = []

    def flaky(model_id, allow_download=False):
        def ner(text):
            calls.append(text)
            if len(calls) > 1:
                raise NerUnavailable("went away", download_hint(model_id))
            return []
        return ner

    raw = _docx(project)
    results = sources.import_source(raw, project, ner_factory=flaky)
    assert any(r.status is CheckStatus.FAILED for r in results)
    assert sorted(p.name for p in (project / "raw" / "_quarantine").iterdir() if p.name != "README.md") == ["case.docx"]
    assert not [p for p in (project / "raw" / "_work").rglob("*") if p.is_file()]


def name_ner(text):
    at = text.find("Zoe Example")
    return [Span(at, at + 11, "person", 0.9)] if at >= 0 else []
