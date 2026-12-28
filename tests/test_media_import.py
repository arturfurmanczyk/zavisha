"""media_import.py: the model check before conversion, quarantine rules and the CLI (no real model is used)."""
import importlib.util
import shutil
from pathlib import Path

import pytest
import yaml

from zavisha_core import media, sources
from zavisha_core.media import Segment
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
FIX = REPO / "tests" / "fixtures" / "sources"
REAL_ENGINE_STATUS = media.whisper_engine_status  # captured before any fixture fakes it
SCRIPT = REPO / "plugins" / "analyst" / "scripts" / "media_import.py"
MISSING = ("Whisper model 'small' (about 485 MB) is not downloaded. With the user's consent, rerun with "
           "--allow-download.")
ENGINE = ("faster-whisper could not load its native library (blocked by Windows Application Control or missing). "
          "The recording stayed in raw/. Options: allow the library, or run the import under WSL/Linux.")


def _load_script(state=None):
    spec = importlib.util.spec_from_file_location("media_import_script", SCRIPT)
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


@pytest.fixture
def whisper(monkeypatch):
    """A fake WhisperTranscriber: `state.available` and `state.segments` drive it; calls are recorded."""

    class State:
        available = True
        segments = [Segment(0.0, 1.5, "The order ships after payment is confirmed.")]
        engine = "ok"  # or "not-installed" / "unloadable"
        calls = []
        inits = []

    state = State()

    def init(self, model, device="auto", allow_download=False):
        self.model, self.device, self.allow_download = model, device, allow_download
        state.inits.append((model, device, allow_download))

    def available(self):
        return state.available

    def call(self, path, language):
        if state.engine == "not-installed":
            raise media.ModelMissing(self.model, package_missing=True)
        if state.engine == "unloadable":
            raise media.EngineUnavailable(self.model)
        if not state.available and not self.allow_download:
            raise AssertionError("transcriber ran although the model is not available")
        state.calls.append((Path(path), language))
        return list(state.segments)

    monkeypatch.setattr(media.WhisperTranscriber, "__init__", init)
    monkeypatch.setattr(media.WhisperTranscriber, "available", available)
    monkeypatch.setattr(media.WhisperTranscriber, "__call__", call)
    # faster-whisper is not a dev dependency: its import check is faked too
    monkeypatch.setattr(media, "whisper_engine_status", lambda: state.engine)
    return state


def _put(root, name, source=None, data=None):
    dest = root / "raw" / name
    if source is not None:
        shutil.copyfile(FIX / source, dest)
    else:
        dest.write_bytes(data)
    return dest


def _by_id(results, check_id):
    return [r for r in results if r.check_id == check_id]


def test_header_and_dependencies():
    head = SCRIPT.read_text(encoding="utf-8").split("# ///", 2)[1]
    for dep in ('"pyyaml>=6"', '"jsonschema>=4"', '"faster-whisper>=1.1"', '"av"', '"numpy"', '"pillow"'):
        assert dep in head


def test_imports_wav(project, whisper):
    (project / ".zavisha" / "config.yml").write_text("language: pl\nmedia: {whisper_model: tiny, device: cpu}\n",
                                                     encoding="utf-8")
    raw = _put(project, "call.wav", "tone.wav")
    results = _load_script().run(raw, project)
    assert whisper.inits == [("tiny", "cpu", False)]
    assert whisper.calls and whisper.calls[0][1] == "pl"
    assert _by_id(results, "sources.import")[0].status is CheckStatus.PASSED
    text = (project / "sources" / "S-001" / "S-001.md").read_text(encoding="utf-8")
    assert "<!-- time: 00:00:00 -->" in text and "payment" in text


def test_model_missing_unverified_no_download_no_quarantine(project, whisper):
    whisper.available = False
    raw = _put(project, "call.wav", "tone.wav")
    mod = _load_script()
    results = mod.run(raw, project)
    assert [(r.check_id, r.status) for r in results] == [("media.model", CheckStatus.UNVERIFIED)]
    assert results[0].message == MISSING
    assert whisper.calls == [] and whisper.inits == [("small", "auto", False)]
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()
    assert not (project / "sources").exists()
    from zavisha_core.results import exit_code

    assert exit_code(results) == 2


def test_allow_download_runs_transcriber(project, whisper):
    whisper.available = False
    raw = _put(project, "call.wav", "tone.wav")
    results = _load_script().run(raw, project, allow_download=True)
    assert whisper.inits == [("small", "auto", True)] and whisper.calls
    assert _by_id(results, "sources.import")[0].status is CheckStatus.PASSED


def test_package_missing_hints_uv_not_download(project, whisper):
    whisper.available = False
    whisper.engine = "not-installed"
    raw = _put(project, "call.wav", "tone.wav")
    for allow in (False, True):
        results = _load_script().run(raw, project, allow_download=allow)
        assert [(r.check_id, r.status) for r in results] == [("media.package", CheckStatus.ERROR)]
        assert "uv run --script" in results[0].message and "media_import.py" in results[0].message
        assert "--allow-download" not in results[0].message
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()
    assert not (project / "sources").exists()


@pytest.mark.parametrize("allow", [False, True])
def test_engine_unloadable_unverified(project, whisper, allow):
    """A blocked or missing native library (Windows Application Control): never a download prompt."""
    whisper.available = False
    whisper.engine = "unloadable"
    raw = _put(project, "call.wav", "tone.wav")
    results = _load_script().run(raw, project, allow_download=allow)
    assert [(r.check_id, r.status, r.message) for r in results] == [("media.engine", CheckStatus.UNVERIFIED, ENGINE)]
    assert whisper.calls == []
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists() and not (project / "sources").exists()
    from zavisha_core.results import exit_code

    assert exit_code(results) == 2


def test_engine_failure_during_transcription_unverified(project, whisper):
    """available() said yes, the load still failed in __call__: same result, no traceback, no quarantine."""
    whisper.engine = "unloadable"
    raw = _put(project, "call.wav", "tone.wav")
    results = _load_script().run(raw, project)
    assert [(r.check_id, r.status) for r in results] == [("media.engine", CheckStatus.UNVERIFIED)]
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists() and not (project / "sources").exists()


@pytest.mark.parametrize("name,data", [("broken.mp4", bytes(range(256)) * 64), ("clip.avi", b"RIFF0000AVI LIST")])
def test_broken_file_quarantined_before_model_check(project, whisper, name, data):
    whisper.available = False  # the model is missing too: no consent prompt for a broken file
    raw = _put(project, name, data=data)
    results = _load_script().run(raw, project)
    assert _by_id(results, "sources.convert")[0].status is CheckStatus.ERROR
    assert not _by_id(results, "media.model") and not _by_id(results, "media.engine")
    assert whisper.calls == [] and whisper.inits == [("small", "auto", False)]
    assert not raw.exists() and (project / "raw" / "_quarantine" / name).is_file()
    assert not (project / "sources").exists()


def test_messages_have_no_os_text(project, whisper):
    whisper.available = False
    whisper.engine = "unloadable"
    raw = _put(project, "call.wav", "tone.wav")
    for r in _load_script().run(raw, project):
        assert "DLL" not in r.message and "Zasady" not in r.message


def test_corrupt_mp4_quarantined(project, whisper):
    raw = _put(project, "broken.mp4", data=bytes(range(256)) * 64)
    results = _load_script().run(raw, project)
    assert _by_id(results, "sources.convert")[0].status is CheckStatus.ERROR
    assert _by_id(results, "sources.quarantine")
    assert not raw.exists() and (project / "raw" / "_quarantine" / "broken.mp4").is_file()
    assert not (project / "sources").exists()


def test_avi_unsupported_quarantined(project, whisper):
    raw = _put(project, "clip.avi", data=b"RIFF0000AVI LIST")
    results = _load_script().run(raw, project)
    convert = _by_id(results, "sources.convert")
    assert convert and convert[0].status is CheckStatus.ERROR and ".avi" in convert[0].message
    assert not raw.exists() and (project / "raw" / "_quarantine" / "clip.avi").is_file()
    assert not (project / "sources").exists()


def test_no_speech_still_imported_unverified(project, whisper):
    whisper.segments = []
    raw = _put(project, "call.wav", "tone.wav")
    results = _load_script().run(raw, project)
    transcript = _by_id(results, "sources.transcript")[0]
    assert transcript.status is CheckStatus.UNVERIFIED and "no speech" in transcript.message
    assert _by_id(results, "sources.import")[0].status is CheckStatus.PASSED
    assert (project / "sources" / "S-001" / "S-001.md").is_file()
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()


def test_document_refused_without_quarantine(project, whisper):
    raw = _put(project, "fixture.docx", "fixture.docx")
    results = _load_script().run(raw, project)
    assert [(r.check_id, r.status) for r in results] == [("sources.import", CheckStatus.ERROR)]
    assert "source_import.py" in results[0].message
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()


def test_privacy_never_reads_nothing(project, whisper):
    (project / ".zavisha" / "config.yml").write_text("privacy: {mode: never}\n", encoding="utf-8")
    raw = _put(project, "call.wav", "tone.wav")
    results = _load_script().run(raw, project)
    assert results and results[0].check_id == "privacy.mode" and whisper.inits == []
    assert raw.is_file() and not (project / "sources").exists()


def test_cli_output_has_no_transcript(project, whisper, monkeypatch, capsys):
    whisper.segments = [Segment(0.0, 1.0, "SECRET-TRANSCRIPT-LINE")]
    raw = _put(project, "call.wav", "tone.wav")  # has audio: the transcriber really runs
    monkeypatch.chdir(project)
    code = _load_script().main(["raw/call.wav"])
    out = capsys.readouterr().out
    assert whisper.calls, "the transcriber must have run for this assertion to mean anything"
    assert "SECRET-TRANSCRIPT-LINE" in (project / "sources" / "S-001" / "S-001.md").read_text(encoding="utf-8")
    assert out.startswith("| check | status | message | location |")
    assert "SECRET-TRANSCRIPT-LINE" not in out
    assert code == 2  # sources.speakers is always unverified
    assert raw.is_file()


def test_cli_no_slides_flag(project, whisper, monkeypatch, capsys):
    raw = _put(project, "demo.mp4", "clip.mp4")
    monkeypatch.chdir(project)
    code = _load_script().main(["raw/demo.mp4", "--no-slides", "--images-reviewed"])
    capsys.readouterr()
    assert code == 2
    entry = yaml.safe_load((project / "sources" / "manifest.yml").read_text(encoding="utf-8"))["sources"][0]
    assert entry["kind"] == "video" and entry["files"] == ["S-001/S-001.md"]  # --no-slides: no frames
    assert raw.is_file()


def test_level_full_asks_for_the_whisper_model_first(project, whisper):
    """Level full no longer short-circuits: a missing Whisper model is reported before any NER question."""
    (project / ".zavisha" / "config.yml").write_text('privacy:\n  level: "full"\n', encoding="utf-8")
    whisper.available = False
    raw = _put(project, "call.wav", "tone.wav")
    results = _load_script().run(raw, project)
    assert _by_id(results, "media.model") and not _by_id(results, "privacy.level")
    assert raw.is_file() and whisper.calls == []


def test_engine_import_runtime_error_unverified(project, whisper, monkeypatch):
    """Any exception while importing faster-whisper is an engine problem, never a traceback."""
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "faster_whisper" or name.startswith("faster_whisper."):
            raise RuntimeError("broken install")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(media, "whisper_engine_status", REAL_ENGINE_STATUS)
    monkeypatch.setattr(media.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(builtins, "__import__", fake_import)
    whisper.available = False
    raw = _put(project, "call.wav", "tone.wav")
    results = _load_script().run(raw, project)
    assert [(r.check_id, r.status) for r in results] == [("media.engine", CheckStatus.UNVERIFIED)]
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()


# --- level full: the NER has its own consent flag ---------------------------------------------------------------

def _full(project):
    (project / ".zavisha" / "config.yml").write_text('privacy:\n  level: "full"\n', encoding="utf-8")


def _fake_ner_run(monkeypatch, code=3, stderr="model unavailable: OSError"):
    import subprocess

    from zavisha_core import ner as ner_mod

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs["env"]))
        return subprocess.CompletedProcess(cmd, code, "", stderr)

    monkeypatch.setattr(ner_mod, "run_bounded", fake_run)
    return calls


def test_ner_flag_is_passed_through_and_whisper_flag_is_not(project, whisper, monkeypatch):
    mod = _load_script()
    seen = []
    monkeypatch.setattr(mod, "import_source", lambda *a, **k: seen.append(k["allow_download"]) or [])
    raw = _put(project, "call.wav", "tone.wav")
    mod.run(raw, project)
    mod.run(raw, project, allow_download=True)  # Whisper consent alone
    mod.run(raw, project, allow_ner_download=True)
    assert seen == [False, False, True]


def test_whisper_flag_alone_does_not_enable_the_ner_download(project, whisper, monkeypatch):
    _full(project)
    calls = _fake_ner_run(monkeypatch)
    raw = _put(project, "call.wav", "tone.wav")
    results = _load_script().run(raw, project, allow_download=True)
    assert calls and "--offline" in calls[0][0] and calls[0][1]["HF_HUB_OFFLINE"] == "1"
    assert _by_id(results, "privacy.level")[0].status is CheckStatus.FAILED
    assert "--allow-ner-download" in _by_id(results, "privacy.level")[0].message


def test_ner_flag_enables_the_ner_download(project, whisper, monkeypatch):
    _full(project)
    calls = _fake_ner_run(monkeypatch)
    raw = _put(project, "call.wav", "tone.wav")
    _load_script().run(raw, project, allow_ner_download=True)
    assert calls and "--offline" not in calls[0][0] and "HF_HUB_OFFLINE" not in calls[0][1]


def test_level_full_whisper_available_ner_unavailable_quarantines(project, whisper, monkeypatch):
    _full(project)
    _fake_ner_run(monkeypatch)
    raw = _put(project, "call.wav", "tone.wav")
    results = _load_script().run(raw, project)
    assert _by_id(results, "privacy.level")[0].status is CheckStatus.FAILED
    assert whisper.calls == []  # NER availability was checked before transcribing
    assert not raw.exists() and (project / "raw" / "_quarantine" / "call.wav").is_file()
    assert not [p for p in (project / "sources").rglob("*") if p.is_file()] if (project / "sources").exists() else True


# RFP-AC-9: a recording among the offers goes no further than a document does
@pytest.mark.parametrize("data", [None, b"not a recording"])
def test_a_recording_of_an_offer_is_refused(project, whisper, data):
    folder = project / "raw" / "offers"
    folder.mkdir(parents=True)
    offer = folder / "offer.wav"
    if data is None:
        shutil.copyfile(FIX / "tone.wav", offer)
    else:
        offer.write_bytes(data)
    results = _load_script().run(offer, project)
    assert [(r.status, r.message) for r in results] == [(CheckStatus.ERROR, sources.OFFERS_REFUSED)]
    assert offer.is_file() and not (project / "sources").exists() and not (project / "raw" / "_quarantine").exists()
