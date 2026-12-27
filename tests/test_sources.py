"""Source import: conversion of PDF/Office/images, quarantine, manifest and the CLI."""
import importlib.util
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from zavisha_core import sources
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
FIX = REPO / "tests" / "fixtures" / "sources"
SCRIPT = REPO / "plugins" / "analyst" / "scripts" / "source_import.py"
NOW = datetime(2026, 12, 4, 10, 0, 0)


def _statuses(results):
    return {r.status for r in results}


def _load_script():
    spec = importlib.util.spec_from_file_location("source_import_script", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(tmp_path / "sec"))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    root = tmp_path / "proj"
    (root / "raw").mkdir(parents=True)
    (root / ".zavisha").mkdir()
    return root


def _level(root, level):
    # level is quoted: YAML 1.1 reads a bare off as false
    (root / ".zavisha" / "config.yml").write_text(f'privacy:\n  level: "{level}"\n', encoding="utf-8")


def _put(root, name, source=None, data=None):
    dest = root / "raw" / name
    if source is not None:
        shutil.copyfile(FIX / source, dest)
    else:
        dest.write_bytes(data)
    return dest


def _ner_unavailable(model_id, allow_download=False):
    from zavisha_core.ner import NerUnavailable, download_hint

    def ner(text):
        raise NerUnavailable("GLiNER2 model is not downloaded", download_hint(model_id))
    return ner


def _run(root, raw, *extra):
    return _load_script().run(raw, root, images_reviewed="--images-reviewed" in extra)


# --- conversion -----------------------------------------------------------------------------------------------

def test_supported_extensions():
    assert sources.SUPPORTED == {".pdf", ".docx", ".xlsx", ".pptx", ".png", ".jpg", ".jpeg", ".webp"}


def test_pdf_markers_and_text(tmp_path):
    outs, results = sources.convert(FIX / "fixture.pdf", tmp_path)
    assert CheckStatus.ERROR not in _statuses(results)
    md = (tmp_path / "fixture.md").read_text(encoding="utf-8")
    assert "<!-- page: 1 -->" in md and "<!-- page: 2 -->" in md
    assert "Fixture Alpha page one" in md and "Fixture Alpha page two" in md
    assert (tmp_path / "fixture.md") in outs


def test_pdf_renders_pngs(tmp_path):
    outs, _ = sources.convert(FIX / "fixture.pdf", tmp_path)
    pngs = sorted(p.name for p in outs if p.suffix == ".png")
    assert pngs == ["fixture-p1.png", "fixture-p2.png"]
    assert all((tmp_path / n).read_bytes().startswith(b"\x89PNG") for n in pngs)
    import pymupdf
    width = pymupdf.Pixmap(str(tmp_path / "fixture-p1.png")).width
    assert width == round(300 / 72 * 150)  # 150 dpi of a 300 pt wide page


def test_docx_paragraphs_and_table(tmp_path):
    _, results = sources.convert(FIX / "fixture.docx", tmp_path)
    assert CheckStatus.ERROR not in _statuses(results)
    md = (tmp_path / "fixture.md").read_text(encoding="utf-8")
    assert "# Fixture Document" in md
    assert "zażółć gęślą jaźń" in md
    assert "| Item | Quantity |" in md and "| Widget | 3 |" in md and "| --- | --- |" in md


def test_xlsx_table_per_sheet(tmp_path):
    _, results = sources.convert(FIX / "fixture.xlsx", tmp_path)
    assert CheckStatus.ERROR not in _statuses(results)
    md = (tmp_path / "fixture.md").read_text(encoding="utf-8")
    assert "<!-- sheet: Orders -->" in md and "<!-- sheet: Zażółć -->" in md
    assert "| Order | Amount |" in md and "| Fixture-1 | 100 |" in md
    assert "pipe \\| inside" in md


def test_pptx_text_per_slide(tmp_path):
    _, results = sources.convert(FIX / "fixture.pptx", tmp_path)
    assert CheckStatus.ERROR not in _statuses(results)
    md = (tmp_path / "fixture.md").read_text(encoding="utf-8")
    assert "<!-- slide: 1 -->" in md and "<!-- slide: 2 -->" in md
    assert "Slide One Title" in md and "Second slide body" in md


def test_image_copied_with_markdown_link(tmp_path):
    outs, results = sources.convert(FIX / "fixture.png", tmp_path)
    assert CheckStatus.ERROR not in _statuses(results)
    assert (tmp_path / "fixture.png").read_bytes() == (FIX / "fixture.png").read_bytes()
    assert "![fixture](fixture.png)" in (tmp_path / "fixture.md").read_text(encoding="utf-8")
    assert {p.name for p in outs} == {"fixture.md", "fixture.png"}


def test_polish_filename(tmp_path):
    src = tmp_path / "Umowa zażółć.docx"
    shutil.copyfile(FIX / "fixture.docx", src)
    out_dir = tmp_path / "out"
    outs, results = sources.convert(src, out_dir)
    assert CheckStatus.ERROR not in _statuses(results)
    assert [p.name for p in outs] == ["Umowa zażółć.md"]
    assert "Fixture Document" in (out_dir / "Umowa zażółć.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("name,data", [
    ("broken.docx", b"PK\x03\x04 not really a zip"),
    ("broken.xlsx", b"garbage"),
    ("broken.pptx", b"garbage"),
    ("broken.pdf", b"%PDF-1.7 garbage"),
    ("report.odt", b"PK\x03\x04odt"),
])
def test_convert_errors_return_empty_list(tmp_path, name, data):
    src = tmp_path / name
    src.write_bytes(data)
    outs, results = sources.convert(src, tmp_path / "out")
    assert outs == []
    assert [r.status for r in results] == [CheckStatus.ERROR]
    assert not list((tmp_path / "out").glob("*")) if (tmp_path / "out").exists() else True


def _encrypted_pdf(path):
    import pymupdf
    doc = pymupdf.open()
    doc.new_page().insert_text((20, 40), "secret text")
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="pw-for-tests", owner_pw="pw-for-tests")
    doc.close()


def test_encrypted_pdf_is_error(tmp_path):
    src = tmp_path / "locked.pdf"
    _encrypted_pdf(src)
    outs, results = sources.convert(src, tmp_path / "out")
    assert outs == [] and results[0].status is CheckStatus.ERROR
    assert "password" in results[0].message
    assert "secret text" not in results[0].message


# --- quarantine and manifest ----------------------------------------------------------------------------------

def test_quarantine_moves_and_notes_reason(project):
    raw = _put(project, "a.odt", data=b"x")
    dest = sources.quarantine(raw, project, "unsupported format")
    assert dest == project / "raw" / "_quarantine" / "a.odt" and dest.is_file() and not raw.exists()
    readme = (project / "raw" / "_quarantine" / "README.md").read_text(encoding="utf-8")
    assert "a.odt" in readme and "unsupported format" in readme


def test_quarantine_never_overwrites(project):
    first = sources.quarantine(_put(project, "a.odt", data=b"1"), project, "r1")
    second = sources.quarantine(_put(project, "a.odt", data=b"2"), project, "r2")
    assert first != second and first.read_bytes() == b"1" and second.read_bytes() == b"2"
    readme = (project / "raw" / "_quarantine" / "README.md").read_text(encoding="utf-8")
    assert "r1" in readme and "r2" in readme


def test_manifest_ids_increment(project):
    raw = _put(project, "fixture.docx", "fixture.docx")
    out = project / "sources" / "fixture" / "fixture.md"
    out.parent.mkdir(parents=True)
    out.write_text("x", encoding="utf-8")
    ids = [sources.register(project, raw, [out], "rules", NOW) for _ in range(3)]
    assert ids == ["S-001", "S-002", "S-003"]
    data = yaml.safe_load((project / "sources" / "manifest.yml").read_text(encoding="utf-8"))
    entry = data["sources"][0]
    assert entry["id"] == "S-001" and entry["original_name"] == "fixture.docx" and entry["kind"] == "docx"
    assert entry["date"] == "2026-12-04" and entry["privacy_level"] == "rules"
    assert entry["files"] == ["fixture/fixture.md"]
    assert entry["sha256"] == __import__("hashlib").sha256(raw.read_bytes()).hexdigest()


def test_manifest_ids_not_reused_after_removal(project):
    raw = _put(project, "fixture.docx", "fixture.docx")
    out = project / "sources" / "f.md"
    out.parent.mkdir(parents=True)
    out.write_text("x", encoding="utf-8")
    for _ in range(3):
        sources.register(project, raw, [out], "rules", NOW)
    path = project / "sources" / "manifest.yml"
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["sources"] = [e for e in data["sources"] if e["id"] != "S-002"]
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert sources.register(project, raw, [out], "rules", NOW) == "S-004"
    data["sources"] = [e for e in data["sources"] if e["id"] == "S-001"]
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert sources.register(project, raw, [out], "rules", NOW) == "S-002"  # max+1, only the survivors count


def test_register_rejects_corrupt_manifest(project):
    raw = _put(project, "fixture.docx", "fixture.docx")
    (project / "sources").mkdir()
    (project / "sources" / "manifest.yml").write_text("sources: [unclosed", encoding="utf-8")
    with pytest.raises(sources.SourceError):
        sources.register(project, raw, [], "rules", NOW)
    assert (project / "sources" / "manifest.yml").read_text(encoding="utf-8") == "sources: [unclosed"


# --- the import run (what the CLI does) -----------------------------------------------------------------------

def test_import_docx_rules_masks_and_registers(project):
    _level(project, "rules")
    raw = _put(project, "fixture.docx", "fixture.docx")
    results = _run(project, raw)
    assert CheckStatus.ERROR not in _statuses(results) and CheckStatus.FAILED not in _statuses(results)
    text = (project / "sources" / "S-001" / "S-001.md").read_text(encoding="utf-8")
    assert "jan.testowy@example.com" not in text and "+48 600 700 800" not in text
    assert "⟦email:" in text and "⟦phone:" in text and "Fixture Document" in text
    manifest = yaml.safe_load((project / "sources" / "manifest.yml").read_text(encoding="utf-8"))
    assert manifest["sources"][0]["files"] == ["S-001/S-001.md"]
    assert raw.is_file()  # the original stays in raw/
    assert not (project / "raw" / "_work" / "fixture").exists()


def test_import_level_off_copies_unchanged(project):
    _level(project, "off")
    results = _run(project, _put(project, "fixture.docx", "fixture.docx"))
    text = (project / "sources" / "fixture" / "fixture.md").read_text(encoding="utf-8")
    assert "jan.testowy@example.com" in text
    assert any(r.check_id == "privacy.level" and r.status is CheckStatus.UNVERIFIED for r in results)


def test_import_level_full_quarantines(project):
    """Level full with NER unavailable: quarantine and fail (NER itself is faked, never started)."""
    _level(project, "full")
    raw = _put(project, "fixture.docx", "fixture.docx")
    results = sources.import_source(raw, project, ner_factory=_ner_unavailable)
    assert any(r.status is CheckStatus.FAILED for r in results)
    assert not raw.exists() and (project / "raw" / "_quarantine" / "fixture.docx").is_file()
    assert not [p for p in (project / "sources").rglob("*") if p.is_file()]


def test_images_need_review_flag(project):
    _level(project, "rules")
    raw = _put(project, "fixture.png", "fixture.png")
    results = _run(project, raw)
    folder = project / "sources" / "S-001"
    assert (folder / "S-001.md").is_file() and not (folder / "S-001.png").exists()
    assert any(r.check_id == "sources.image" and r.status is CheckStatus.UNVERIFIED for r in results)
    entry = yaml.safe_load((project / "sources" / "manifest.yml").read_text(encoding="utf-8"))["sources"][0]
    assert entry["files"] == ["S-001/S-001.md"]
    # second run with the human's confirmation
    shutil.rmtree(project / "sources")
    results = _run(project, raw, "--images-reviewed")
    assert (folder / "S-001.png").is_file()
    assert not any(r.check_id == "sources.image" for r in results)
    entry = yaml.safe_load((project / "sources" / "manifest.yml").read_text(encoding="utf-8"))["sources"][0]
    assert sorted(entry["files"]) == ["S-001/S-001.md", "S-001/S-001.png"]


def test_images_copied_at_level_off_without_flag(project):
    _level(project, "off")
    _run(project, _put(project, "fixture.png", "fixture.png"))
    assert (project / "sources" / "fixture" / "fixture.png").is_file()


def test_pdf_pages_withheld_without_review(project):
    _level(project, "rules")
    results = _run(project, _put(project, "fixture.pdf", "fixture.pdf"))
    folder = project / "sources" / "S-001"
    assert (folder / "S-001.md").is_file() and not list(folder.glob("*.png"))
    assert any(r.check_id == "sources.image" and "2 image" in r.message for r in results)


def test_corrupted_docx_quarantined(project):
    _level(project, "rules")
    raw = _put(project, "broken.docx", data=b"PK\x03\x04 broken")
    results = _run(project, raw)
    assert any(r.status is CheckStatus.ERROR for r in results)
    assert not raw.exists() and (project / "raw" / "_quarantine" / "broken.docx").is_file()
    assert not (project / "sources").exists() and not (project / "raw" / "_work" / "broken").exists()


def test_encrypted_pdf_quarantined(project):
    _level(project, "rules")
    raw = project / "raw" / "locked.pdf"
    _encrypted_pdf(raw)
    results = _run(project, raw)
    assert any(r.status is CheckStatus.ERROR for r in results)
    assert (project / "raw" / "_quarantine" / "locked.pdf").is_file() and not raw.exists()
    assert not (project / "sources").exists()


def test_unsupported_odt_quarantined(project):
    _level(project, "rules")
    raw = _put(project, "notes.odt", data=b"PK\x03\x04odt")
    results = _run(project, raw)
    assert any(r.status is CheckStatus.ERROR and "unsupported" in r.message for r in results)
    assert (project / "raw" / "_quarantine" / "notes.odt").is_file()
    assert not (project / "sources").exists()


def test_failed_run_leaves_manifest_unchanged(project):
    _level(project, "rules")
    _run(project, _put(project, "fixture.docx", "fixture.docx"))
    before = (project / "sources" / "manifest.yml").read_bytes()
    _run(project, _put(project, "broken.docx", data=b"nope"))
    assert (project / "sources" / "manifest.yml").read_bytes() == before


def test_polish_filename_import(project):
    _level(project, "rules")
    raw = _put(project, "Umowa Jan Kowalski zażółć.docx", "fixture.docx")
    (project / ".zavisha" / "config.yml").write_text(
        'privacy:\n  level: "rules"\n  dictionary:\n    persons: ["Jan Kowalski"]\n', encoding="utf-8")
    results = _run(project, raw)
    assert CheckStatus.ERROR not in _statuses(results)
    assert (project / "sources" / "S-001" / "S-001.md").is_file()
    everything = "\n".join(p.relative_to(project / "sources").as_posix() for p in (project / "sources").rglob("*"))
    everything += "".join(p.read_text(encoding="utf-8") for p in (project / "sources").rglob("*") if p.suffix in
                          (".md", ".yml"))
    assert "Kowalski" not in everything and "Jan" not in everything
    entry = yaml.safe_load((project / "sources" / "manifest.yml").read_text(encoding="utf-8"))["sources"][0]
    assert "⟦person:" in entry["original_name"] and entry["original_name"].endswith("zażółć.docx")


def test_level_off_keeps_raw_stem(project):
    _level(project, "off")
    _run(project, _put(project, "Umowa zażółć.docx", "fixture.docx"))
    assert (project / "sources" / "Umowa zażółć" / "Umowa zażółć.md").is_file()
    entry = yaml.safe_load((project / "sources" / "manifest.yml").read_text(encoding="utf-8"))["sources"][0]
    assert entry["original_name"] == "Umowa zażółć.docx"


def test_same_stem_does_not_overwrite(project):
    _level(project, "off")
    _run(project, _put(project, "fixture.docx", "fixture.docx"))
    _run(project, _put(project, "fixture.xlsx", "fixture.xlsx"))
    entries = yaml.safe_load((project / "sources" / "manifest.yml").read_text(encoding="utf-8"))["sources"]
    assert entries[0]["files"] != entries[1]["files"]
    assert "Fixture Document" in (project / "sources" / "fixture" / "fixture.md").read_text(encoding="utf-8")


def test_missing_file_is_error(project):
    results = _run(project, project / "raw" / "nope.pdf")
    assert [r.status for r in results] == [CheckStatus.ERROR]
    assert not (project / "raw" / "_quarantine").exists()


def test_broken_config_is_error_and_keeps_file(project):
    (project / ".zavisha" / "config.yml").write_text("privacy: [", encoding="utf-8")
    raw = _put(project, "fixture.docx", "fixture.docx")
    results = _run(project, raw)
    assert results[0].status is CheckStatus.ERROR and raw.is_file()


def test_privacy_mode_never_refuses_without_reading(project, monkeypatch):
    (project / ".zavisha" / "config.yml").write_text("privacy:\n  mode: never\n", encoding="utf-8")
    raw = _put(project, "fixture.docx", "fixture.docx")

    def no_read(*args, **kwargs):
        raise AssertionError("the source must not be read")

    monkeypatch.setattr(sources, "convert", no_read)
    monkeypatch.setattr(sources, "_sha256", no_read)
    results = _run(project, raw)
    assert [(r.check_id, r.status) for r in results] == [("privacy.mode", CheckStatus.ERROR)]
    assert raw.is_file() and not (project / "sources").exists()
    assert not (project / "raw" / "_quarantine").exists()


def test_broken_manifest_does_not_quarantine_good_source(project):
    _level(project, "rules")
    raw = _put(project, "fixture.docx", "fixture.docx")
    (project / "sources").mkdir()
    (project / "sources" / "manifest.yml").write_text("sources: [unclosed", encoding="utf-8")
    results = _run(project, raw)
    assert [r.status for r in results] == [CheckStatus.ERROR]
    assert "manifest" in results[0].message
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()


def test_broken_pseudonym_map_does_not_quarantine_good_source(project, monkeypatch):
    from zavisha_core.pseudonyms import PseudonymError
    _level(project, "rules")
    raw = _put(project, "fixture.docx", "fixture.docx")

    def broken(*args, **kwargs):
        raise PseudonymError("pseudonym map is corrupt")

    monkeypatch.setattr(sources, "mask_text", broken)
    results = _run(project, raw)
    assert [r.status for r in results] == [CheckStatus.ERROR]
    assert "pseudonym map is corrupt" in results[0].message
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()


def test_cli_via_uv_script(project, tmp_path):
    _level(project, "rules")
    _put(project, "fixture.xlsx", "fixture.xlsx")
    env = {**os.environ, "ZAVISHA_SECRETS_DIR": str(tmp_path / "sec")}
    env.pop("CLAUDE_PROJECT_DIR", None)
    r = subprocess.run(["uv", "run", "--script", str(SCRIPT), "raw/fixture.xlsx"], cwd=project, env=env,
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "| passed |" in r.stdout and "S-001" in r.stdout
    assert "Fixture-1" not in r.stdout  # never prints content
    assert (project / "sources" / "S-001" / "S-001.md").is_file()


# --- fix round 1: error path, names, images, config -----------------------------------------------------------

def test_quarantine_failure_is_an_error_not_a_traceback(project, monkeypatch):
    _level(project, "rules")
    raw = _put(project, "notes.odt", data=b"PKodt")

    def locked_move(src, dst, *a, **k):  # Windows: the copy succeeds, the unlink fails (file open elsewhere)
        shutil.copy2(src, dst)
        raise PermissionError(13, "in use")

    monkeypatch.setattr(shutil, "move", locked_move)
    results = _run(project, raw)
    quarantine_rows = [r for r in results if r.check_id == "sources.quarantine"]
    assert len(quarantine_rows) == 1 and quarantine_rows[0].status is CheckStatus.ERROR
    assert "could not move to quarantine: PermissionError" in quarantine_rows[0].message
    assert "close the file and rerun" in quarantine_rows[0].message
    assert raw.is_file()
    qdir = project / "raw" / "_quarantine"
    assert not qdir.exists() or not [p for p in qdir.iterdir() if p.suffix == ".odt"]
    assert not (project / "sources").exists()


def test_quarantine_oserror_never_escapes(project, tmp_path, monkeypatch):
    _level(project, "rules")
    raw = _put(project, "notes.odt", data=b"x")
    monkeypatch.setattr(shutil, "move", lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "in use")))
    results = _run(project, raw)
    assert all(isinstance(r.message, str) for r in results) and raw.is_file()


def test_unexpected_exception_quarantines_and_cleans(project, monkeypatch):
    _level(project, "rules")
    raw = _put(project, "fixture.docx", "fixture.docx")

    def boom(*a, **k):
        raise RuntimeError("secret content must not leak")

    monkeypatch.setattr(sources, "apply_level", boom)
    results = _run(project, raw)
    assert any(r.status is CheckStatus.ERROR for r in results)
    assert "secret content" not in "".join(r.message for r in results)
    assert "RuntimeError" in "".join(r.message for r in results)
    assert not raw.exists() and (project / "raw" / "_quarantine" / "fixture.docx").is_file()
    assert not (project / "sources").exists() or not any((project / "sources").iterdir())
    assert not (project / "raw" / "_work" / "fixture").exists()


def test_corrupt_image_is_error(tmp_path):
    src = tmp_path / "broken.png"
    src.write_bytes(b"this is not a png")
    outs, results = sources.convert(src, tmp_path / "out")
    assert outs == [] and results[0].status is CheckStatus.ERROR
    assert not (tmp_path / "out" / "broken.png").exists()


def test_corrupt_image_quarantined(project):
    _level(project, "rules")
    raw = _put(project, "broken.jpg", data=b"not a jpeg")
    results = _run(project, raw)
    assert any(r.status is CheckStatus.ERROR for r in results)
    assert (project / "raw" / "_quarantine" / "broken.jpg").is_file() and not (project / "sources").exists()


def test_convert_stem_override(tmp_path):
    outs, _ = sources.convert(FIX / "fixture.pdf", tmp_path, stem="S-007")
    assert sorted(p.name for p in outs) == ["S-007-p1.png", "S-007-p2.png", "S-007.md"]
    outs, _ = sources.convert(FIX / "fixture.png", tmp_path / "img", stem="S-007")
    assert sorted(p.name for p in outs) == ["S-007.md", "S-007.png"]
    assert "![S-007](S-007.png)" in (tmp_path / "img" / "S-007.md").read_text(encoding="utf-8")


def test_full_message_is_caller_neutral(project):
    _level(project, "full")
    results = sources.import_source(_put(project, "fixture.docx", "fixture.docx"), project,
                                    ner_factory=_ner_unavailable)
    message = next(r.message for r in results if r.check_id == "privacy.level")
    assert "--level" not in message and "--allow-ner-download" in message


# --- recordings (a fake transcriber; the real one is media_import.py's job) ------------------------------------

from zavisha_core.media import Segment  # noqa: E402

FAKE_PESEL = "44051401359"  # synthetic, valid checksum


class FakeTranscriber:
    def __init__(self, segments):
        self.segments = segments
        self.calls = []

    def __call__(self, path, language):
        self.calls.append((Path(path), language))
        return list(self.segments)


def _manifest(root):
    return yaml.safe_load((root / "sources" / "manifest.yml").read_text(encoding="utf-8"))["sources"]


def test_media_without_transcriber_errors_no_quarantine(project):
    raw = _put(project, "call.wav", "tone.wav")
    results = sources.import_source(raw, project, now=NOW)
    assert [(r.check_id, r.status) for r in results] == [("sources.import", CheckStatus.ERROR)]
    assert "media_import.py" in results[0].message
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()
    assert not (project / "sources").exists()


def test_audio_import_registers_kind_audio(project):
    (project / ".zavisha" / "config.yml").write_text("language: pl\n", encoding="utf-8")
    raw = _put(project, "call.wav", "tone.wav")
    fake = FakeTranscriber([Segment(0.2, 1.5, "The order ships after payment.")])
    results = sources.import_source(raw, project, now=NOW, transcriber=fake)
    assert CheckStatus.ERROR not in _statuses(results) and CheckStatus.FAILED not in _statuses(results)
    assert fake.calls and fake.calls[0][1] == "pl"  # language from the config
    entry = _manifest(project)[0]
    assert entry["id"] == "S-001" and entry["kind"] == "audio" and entry["files"] == ["S-001/S-001.md"]
    text = (project / "sources" / "S-001" / "S-001.md").read_text(encoding="utf-8")
    assert "<!-- time: 00:00:00 -->" in text and "order ships" in text
    assert any(r.check_id == "sources.speakers" and r.status is CheckStatus.UNVERIFIED for r in results)
    assert raw.is_file()


def test_video_frames_withheld_without_review(project):
    raw = _put(project, "demo.mp4", "clip.mp4")
    results = sources.import_source(raw, project, now=NOW, transcriber=FakeTranscriber([]))
    folder = project / "sources" / "S-001"
    assert (folder / "S-001.md").is_file() and not list(folder.glob("*.png"))
    image = [r for r in results if r.check_id == "sources.image"]
    assert image and image[0].status is CheckStatus.UNVERIFIED and "3 image" in image[0].message
    entry = _manifest(project)[0]
    assert entry["kind"] == "video" and entry["files"] == ["S-001/S-001.md"]


def test_video_frames_copied_with_review(project):
    raw = _put(project, "demo.mp4", "clip.mp4")
    results = sources.import_source(raw, project, images_reviewed=True, now=NOW, transcriber=FakeTranscriber([]))
    folder = project / "sources" / "S-001"
    pngs = sorted(p.name for p in folder.glob("*.png"))
    assert len(pngs) == 3 and pngs[0] == "S-001-t000000.png"
    assert not any(r.check_id == "sources.image" for r in results)
    assert len(_manifest(project)[0]["files"]) == 4


def test_video_no_slides(project):
    raw = _put(project, "demo.mp4", "clip.mp4")
    sources.import_source(raw, project, images_reviewed=True, now=NOW, transcriber=FakeTranscriber([]),
                          slides=False)
    assert not list((project / "sources" / "S-001").glob("*.png"))


def test_transcript_anonymised(project):
    raw = _put(project, "call.wav", "tone.wav")
    fake = FakeTranscriber([Segment(0.0, 2.0, f"My PESEL is {FAKE_PESEL}."),
                            Segment(2.5, 4.0, "Write to jan.kowalski@example.com please.")])
    results = sources.import_source(raw, project, now=NOW, transcriber=fake)
    assert CheckStatus.ERROR not in _statuses(results)
    text = (project / "sources" / "S-001" / "S-001.md").read_text(encoding="utf-8")
    assert FAKE_PESEL not in text and "jan.kowalski@example.com" not in text
    assert "⟦pesel:" in text and "⟦email:" in text
    assert "<!-- time: 00:00:02 -->" in text  # markers survive anonymisation
    assert not any(FAKE_PESEL in r.message or "jan.kowalski" in r.message for r in results)


def test_transcriber_failure_not_quarantined(project):
    raw = _put(project, "call.wav", "tone.wav")

    def boom(path, language):
        raise RuntimeError("out of memory")

    results = sources.import_source(raw, project, now=NOW, transcriber=boom)
    assert any(r.check_id == "sources.transcript" and r.status is CheckStatus.ERROR for r in results)
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()
    assert not (project / "sources").exists() and not (project / "raw" / "_work" / "call").exists()


def test_model_missing_propagates_from_import(project):
    from zavisha_core.media import ModelMissing

    raw = _put(project, "call.wav", "tone.wav")

    def missing(path, language):
        raise ModelMissing("small")

    with pytest.raises(ModelMissing):
        sources.import_source(raw, project, now=NOW, transcriber=missing)
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()
    assert not (project / "sources").exists() and not (project / "raw" / "_work" / "call").exists()


def test_engine_unavailable_propagates_from_import(project):
    from zavisha_core.media import EngineUnavailable

    raw = _put(project, "call.wav", "tone.wav")

    def blocked(path, language):
        raise EngineUnavailable("small")

    with pytest.raises(EngineUnavailable):
        sources.import_source(raw, project, now=NOW, transcriber=blocked)
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()
    assert not (project / "sources").exists()


def test_frame_write_failure_not_quarantined(project, monkeypatch):
    import PIL.Image

    def failing_save(self, fp, *args, **kwargs):
        raise OSError(13, "Permission denied")

    monkeypatch.setattr(PIL.Image.Image, "save", failing_save)
    raw = _put(project, "demo.mp4", "clip.mp4")
    results = sources.import_source(raw, project, images_reviewed=True, now=NOW, transcriber=FakeTranscriber([]))
    frames = [r for r in results if r.check_id == "sources.frames"]
    assert frames and frames[0].status is CheckStatus.ERROR
    assert frames[0].message == "could not write slide frames (PermissionError); the recording was left in raw/"
    assert any(r.check_id == "sources.import" and r.status is CheckStatus.ERROR for r in results)
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()
    assert not (project / "sources").exists() and not (project / "raw" / "_work" / "demo").exists()


# --- offers of firms never reach sources/ -----------------------------------------------------------

def _offer(project, name="Example Alfa.docx"):
    folder = project / "raw" / "offers"
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(FIX / "fixture.docx", folder / name)
    return folder / name


def _assert_refused(project, results, stays):
    assert [r.status for r in results] == [CheckStatus.ERROR]
    assert "/estimate:compare-offers" in results[0].message
    assert "Alfa" not in str(results)
    assert stays.is_file()
    assert not (project / "sources").exists() and not (project / "raw" / "_quarantine").exists()


# RFP-AC-9
@pytest.mark.parametrize("given", ["raw/offers/Example Alfa.docx", "RAW/Offers/Example Alfa.docx",
                                   "sources/../raw/offers/Example Alfa.docx"])
def test_import_refuses_an_offer_in_any_letter_case(project, given):
    offer = _offer(project)
    _assert_refused(project, sources.import_source(project / given, project), offer)


# RFP-AC-9
def test_import_refuses_an_offer_in_a_subfolder_at_any_level(project):
    _level(project, "off")
    folder = project / "raw" / "offers" / "alfa"
    folder.mkdir(parents=True)
    shutil.copyfile(FIX / "fixture.docx", folder / "Example Alfa.docx")
    _assert_refused(project, sources.import_source(folder / "Example Alfa.docx", project),
                    folder / "Example Alfa.docx")


def _link(link, target):
    """A link to a folder; a junction on Windows, which needs no rights."""
    if os.name == "nt":
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if done.returncode:
            pytest.skip("no junction on this computer")
    else:
        os.symlink(target, link, target_is_directory=True)


# RFP-AC-9
def test_import_refuses_an_offer_through_a_link_into_the_folder(project):
    offer = _offer(project)
    _link(project / "raw" / "other", offer.parent)
    _assert_refused(project, sources.import_source(project / "raw" / "other" / offer.name, project), offer)


# RFP-AC-9
def test_import_refuses_a_link_in_the_folder_that_points_out_of_it(project):
    (project / "raw" / "kept").mkdir(parents=True)
    shutil.copyfile(FIX / "fixture.docx", project / "raw" / "kept" / "Example Alfa.docx")
    (project / "raw" / "offers").mkdir()
    _link(project / "raw" / "offers" / "linked", project / "raw" / "kept")
    given = project / "raw" / "offers" / "linked" / "Example Alfa.docx"
    _assert_refused(project, sources.import_source(given, project), project / "raw" / "kept" / "Example Alfa.docx")


def test_a_folder_that_only_starts_like_offers_is_imported(project):
    _level(project, "off")
    folder = project / "raw" / "offers-of-ours"
    folder.mkdir()
    shutil.copyfile(FIX / "fixture.docx", folder / "fixture.docx")
    results = sources.import_source(folder / "fixture.docx", project)
    assert not {CheckStatus.ERROR, CheckStatus.FAILED} & set(_statuses(results)), results
