"""media_import.py: the model check before conversion, quarantine rules and the CLI (no real model is used)."""
import importlib.util
import shutil
from pathlib import Path

import pytest
import yaml

from zavisha_core import media
from zavisha_core.media import Segment
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
FIX = REPO / "tests" / "fixtures" / "sources"
SCRIPT = REPO / "plugins" / "analyst" / "scripts" / "media_import.py"
MISSING = ("Whisper model 'small' (about 485 MB) is not downloaded. With the user's consent, rerun with "
           "--allow-download.")


def _load_script(state=None):
    spec = importlib.util.spec_from_file_location("media_import_script", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if state is not None:  # faster-whisper is not a dev dependency: the package check is faked too
        state.monkeypatch.setattr(mod, "whisper_package_problem",
                                  lambda: None if state.package else mod.NOT_INSTALLED)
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
        package = True
        calls = []
        inits = []

    state = State()

    def init(self, model, device="auto", allow_download=False):
        self.model, self.device, self.allow_download = model, device, allow_download
        state.inits.append((model, device, allow_download))

    def available(self):
        return state.available

    def call(self, path, language):
        if not state.package:
            raise media.ModelMissing(self.model, package_missing=True)
        if not state.available and not self.allow_download:
            raise AssertionError("transcriber ran although the model is not available")
        state.calls.append((Path(path), language))
        return list(state.segments)

    monkeypatch.setattr(media.WhisperTranscriber, "__init__", init)
    monkeypatch.setattr(media.WhisperTranscriber, "available", available)
    monkeypatch.setattr(media.WhisperTranscriber, "__call__", call)
    state.monkeypatch = monkeypatch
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
    results = _load_script(whisper).run(raw, project)
    assert whisper.inits == [("tiny", "cpu", False)]
    assert whisper.calls and whisper.calls[0][1] == "pl"
    assert _by_id(results, "sources.import")[0].status is CheckStatus.PASSED
    text = (project / "sources" / "S-001" / "S-001.md").read_text(encoding="utf-8")
    assert "<!-- time: 00:00:00 -->" in text and "payment" in text


def test_model_missing_unverified_no_download_no_quarantine(project, whisper):
    whisper.available = False
    raw = _put(project, "call.wav", "tone.wav")
    mod = _load_script(whisper)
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
    results = _load_script(whisper).run(raw, project, allow_download=True)
    assert whisper.inits == [("small", "auto", True)] and whisper.calls
    assert _by_id(results, "sources.import")[0].status is CheckStatus.PASSED


def test_package_missing_hints_uv_not_download(project, whisper):
    whisper.available = False
    whisper.package = False
    raw = _put(project, "call.wav", "tone.wav")
    for allow in (False, True):
        results = _load_script(whisper).run(raw, project, allow_download=allow)
        assert [(r.check_id, r.status) for r in results] == [("media.package", CheckStatus.ERROR)]
        assert "uv run --script" in results[0].message and "media_import.py" in results[0].message
        assert "--allow-download" not in results[0].message
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()
    assert not (project / "sources").exists()


def test_package_present_but_unloadable(monkeypatch):
    """A blocked DLL (Windows Application Control) is not a missing model: say so, never suggest a download."""
    import builtins

    mod = _load_script()
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "faster_whisper" or name.startswith("faster_whisper."):
            raise ImportError("DLL load failed while importing _ext")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(mod.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(builtins, "__import__", fake_import)
    problem = mod.whisper_package_problem()
    assert problem and "cannot be loaded" in problem and "ImportError" in problem
    assert "--allow-download" not in problem
    monkeypatch.setattr(mod.importlib.util, "find_spec", lambda name: None)
    assert mod.whisper_package_problem() == mod.NOT_INSTALLED


def test_corrupt_mp4_quarantined(project, whisper):
    raw = _put(project, "broken.mp4", data=bytes(range(256)) * 64)
    results = _load_script(whisper).run(raw, project)
    assert _by_id(results, "sources.convert")[0].status is CheckStatus.ERROR
    assert _by_id(results, "sources.quarantine")
    assert not raw.exists() and (project / "raw" / "_quarantine" / "broken.mp4").is_file()
    assert not (project / "sources").exists()


def test_avi_unsupported_quarantined(project, whisper):
    raw = _put(project, "clip.avi", data=b"RIFF0000AVI LIST")
    results = _load_script(whisper).run(raw, project)
    convert = _by_id(results, "sources.convert")
    assert convert and convert[0].status is CheckStatus.ERROR and ".avi" in convert[0].message
    assert not raw.exists() and (project / "raw" / "_quarantine" / "clip.avi").is_file()
    assert not (project / "sources").exists()


def test_no_speech_still_imported_unverified(project, whisper):
    whisper.segments = []
    raw = _put(project, "call.wav", "tone.wav")
    results = _load_script(whisper).run(raw, project)
    transcript = _by_id(results, "sources.transcript")[0]
    assert transcript.status is CheckStatus.UNVERIFIED and "no speech" in transcript.message
    assert _by_id(results, "sources.import")[0].status is CheckStatus.PASSED
    assert (project / "sources" / "S-001" / "S-001.md").is_file()
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()


def test_document_refused_without_quarantine(project, whisper):
    raw = _put(project, "fixture.docx", "fixture.docx")
    results = _load_script(whisper).run(raw, project)
    assert [(r.check_id, r.status) for r in results] == [("sources.import", CheckStatus.ERROR)]
    assert "source_import.py" in results[0].message
    assert raw.is_file() and not (project / "raw" / "_quarantine").exists()


def test_privacy_never_reads_nothing(project, whisper):
    (project / ".zavisha" / "config.yml").write_text("privacy: {mode: never}\n", encoding="utf-8")
    raw = _put(project, "call.wav", "tone.wav")
    results = _load_script(whisper).run(raw, project)
    assert results and results[0].check_id == "privacy.mode" and whisper.inits == []
    assert raw.is_file() and not (project / "sources").exists()


def test_cli_flags_and_output_has_no_transcript(project, whisper, monkeypatch, capsys):
    whisper.segments = [Segment(0.0, 1.0, "SECRET-TRANSCRIPT-LINE")]
    raw = _put(project, "demo.mp4", "clip.mp4")
    monkeypatch.chdir(project)
    code = _load_script(whisper).main(["raw/demo.mp4", "--no-slides", "--images-reviewed"])
    out = capsys.readouterr().out
    assert out.startswith("| check | status | message | location |")
    assert "SECRET-TRANSCRIPT-LINE" not in out
    assert code == 2  # sources.speakers is always unverified
    entry = yaml.safe_load((project / "sources" / "manifest.yml").read_text(encoding="utf-8"))["sources"][0]
    assert entry["kind"] == "video" and entry["files"] == ["S-001/S-001.md"]  # --no-slides: no frames
    assert raw.is_file()
