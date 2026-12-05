"""Local transcription core and slide frames (synthetic fixtures; a fake Transcriber, never a real model)."""
import importlib.util
from pathlib import Path

import pytest

from zavisha_core import media
from zavisha_core.media import Segment
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
FIX = REPO / "tests" / "fixtures" / "sources"
NOTE = "Speakers are not separated; label them with /analyst:interview-transcript."


class FakeTranscriber:
    def __init__(self, segments):
        self.segments = segments
        self.calls = []

    def __call__(self, path, language):
        self.calls.append((Path(path), language))
        return list(self.segments)


SEGMENTS = [Segment(0.5, 1.8, "Opening words."), Segment(2.4, 3.9, "Second scene talk."),
            Segment(4.2, 5.5, "Closing remarks.")]


def _by_id(results, check_id):
    return [r for r in results if r.check_id == check_id]


def test_constants():
    assert media.MEDIA == media.AUDIO | media.VIDEO
    assert ".wav" in media.AUDIO and ".mp4" in media.VIDEO
    assert media.WHISPER_SIZES_MB["tiny"] == 75 and media.WHISPER_SIZES_MB["large-v3"] == 3100


def test_format_ts():
    assert media.format_ts(0) == "00:00:00"
    assert media.format_ts(59.9) == "00:00:59"
    assert media.format_ts(3725.2) == "01:02:05"


def test_detect_slides_three_scenes():
    frames = media.detect_slides(FIX / "clip.mp4")
    times = [t for t, _ in frames]
    assert len(times) == 3
    for got, want in zip(times, [0, 2, 4]):
        assert abs(got - want) <= 1.0
    assert all(img.size == (320, 180) for _, img in frames)


def test_transcript_markdown_time_markers():
    md = media.transcript_markdown(SEGMENTS, [])
    assert md.splitlines()[0] == NOTE
    assert "<!-- time: 00:00:02 -->\n[00:00:02] Second scene talk." in md
    assert md.count("<!-- time: ") == 3


def test_transcript_markdown_without_note():
    assert NOTE not in media.transcript_markdown(SEGMENTS, [], speakers_note=False)


def test_frames_inserted_before_matching_segment():
    md = media.transcript_markdown(SEGMENTS, [(0.0, "x-t000000.png"), (2.0, "x-t000002.png"), (9.0, "x-t000009.png")])
    first = md.index("<!-- frame: 00:00:00 -->")
    assert first < md.index("[00:00:00] Opening words.")
    second = md.index("<!-- frame: 00:00:02 -->\n![frame 00:00:02](x-t000002.png)")
    assert md.index("[00:00:00] Opening words.") < second < md.index("[00:00:02] Second scene talk.")
    # a frame after the last segment still appears, at the end
    assert md.index("[00:00:04] Closing remarks.") < md.index("<!-- frame: 00:00:09 -->")


def test_convert_audio_with_fake_transcriber(tmp_path):
    fake = FakeTranscriber(SEGMENTS[:1])
    written, results = media.convert_media(FIX / "tone.wav", tmp_path, "S-001", fake, "pl")
    assert [p.name for p in written] == ["S-001.md"]
    assert fake.calls == [(FIX / "tone.wav", "pl")]
    text = written[0].read_text(encoding="utf-8")
    assert "[00:00:00] Opening words." in text and "<!-- frame:" not in text
    assert CheckStatus.ERROR not in {r.status for r in results}
    assert _by_id(results, "sources.transcript")[0].status == CheckStatus.PASSED


def test_convert_video_writes_frames(tmp_path):
    written, results = media.convert_media(FIX / "clip.mp4", tmp_path, "S-002", FakeTranscriber(SEGMENTS), None)
    names = [p.name for p in written]
    assert names[0] == "S-002.md"
    pngs = names[1:]
    assert len(pngs) == 3 and all(n.startswith("S-002-t") and n.endswith(".png") for n in pngs)
    assert pngs[0] == "S-002-t000000.png"
    assert all(len(n) == len("S-002-t000000.png") for n in pngs)
    assert all((tmp_path / n).is_file() for n in pngs)
    text = written[0].read_text(encoding="utf-8")
    assert text.count("<!-- frame: ") == 3 and "![frame 00:00:00](S-002-t000000.png)" in text
    assert CheckStatus.ERROR not in {r.status for r in results}


def test_no_slides_flag(tmp_path):
    written, _ = media.convert_media(FIX / "clip.mp4", tmp_path, "S-003", FakeTranscriber(SEGMENTS), None,
                                     slides=False)
    assert [p.name for p in written] == ["S-003.md"]
    assert not list(tmp_path.glob("*.png"))
    assert "<!-- frame:" not in written[0].read_text(encoding="utf-8")


def test_empty_transcript_unverified(tmp_path):
    written, results = media.convert_media(FIX / "clip.mp4", tmp_path, "S-004", FakeTranscriber([]), None)
    transcript = _by_id(results, "sources.transcript")
    assert transcript and transcript[0].status == CheckStatus.UNVERIFIED
    assert "no speech recognised" in transcript[0].message
    text = written[0].read_text(encoding="utf-8")
    assert NOTE in text and text.count("<!-- frame: ") == 3 and "<!-- time:" not in text
    assert len(written) == 4


def test_corrupt_media_error(tmp_path):
    bad = tmp_path / "broken.mp4"
    bad.write_bytes(bytes(range(256)) * 64)
    out = tmp_path / "out"
    fake = FakeTranscriber(SEGMENTS)
    written, results = media.convert_media(bad, out, "S-005", fake, None)
    assert written == []
    assert [r.status for r in results] == [CheckStatus.ERROR]
    assert results[0].check_id == "sources.convert"
    assert fake.calls == []
    assert not out.exists() or not list(out.iterdir())


def test_silent_video_skips_transcriber_and_is_unverified(tmp_path):
    def must_not_run(path, language):
        raise AssertionError("transcriber called on a file without an audio stream")

    written, results = media.convert_media(FIX / "clip.mp4", tmp_path, "S-009", must_not_run, None)
    assert len(written) == 4 and written[0].name == "S-009.md"
    assert CheckStatus.ERROR not in {r.status for r in results}
    transcript = _by_id(results, "sources.transcript")[0]
    assert transcript.status == CheckStatus.UNVERIFIED and "no speech recognised" in transcript.message
    assert "no audio" in transcript.message


def test_transcriber_failure_is_not_corruption(tmp_path):
    def boom(path, language):
        raise RuntimeError("CUDA out of memory: SECRET-TRANSCRIPT-TEXT")

    written, results = media.convert_media(FIX / "tone.wav", tmp_path, "S-010", boom, None)
    assert written == [] and not list(tmp_path.glob("S-010*"))
    assert len(results) == 1
    r = results[0]
    assert r.status == CheckStatus.ERROR and r.check_id == "sources.transcript"
    assert "transcription failed" in r.message and "RuntimeError" in r.message
    assert "corrupt" not in r.message and "SECRET" not in r.message


def test_unsupported_suffix_error(tmp_path):
    clip = tmp_path / "clip.avi"
    clip.write_bytes(b"RIFF0000AVI ")
    written, results = media.convert_media(clip, tmp_path / "out", "S-006", FakeTranscriber(SEGMENTS), None)
    assert written == [] and [r.status for r in results] == [CheckStatus.ERROR]


def test_speakers_always_unverified(tmp_path):
    for src, segs in [(FIX / "tone.wav", SEGMENTS), (FIX / "clip.mp4", [])]:
        _, results = media.convert_media(src, tmp_path / src.stem, "S-007", FakeTranscriber(segs), None)
        speakers = _by_id(results, "sources.speakers")
        assert len(speakers) == 1 and speakers[0].status == CheckStatus.UNVERIFIED
        assert "/analyst:interview-transcript" in speakers[0].message


def test_model_missing_propagates(tmp_path):
    def missing(path, language):
        raise media.ModelMissing("small")

    with pytest.raises(media.ModelMissing) as info:
        media.convert_media(FIX / "tone.wav", tmp_path, "S-008", missing, None)
    assert info.value.model == "small"
    assert not list(tmp_path.glob("S-008*"))


def test_whisper_missing_module(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "faster_whisper" or name.startswith("faster_whisper."):
            raise ModuleNotFoundError("No module named 'faster_whisper'")  # what Python raises
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert media.WhisperTranscriber("tiny").available() is False
    with pytest.raises(media.ModelMissing) as info:
        media.WhisperTranscriber("tiny")(FIX / "tone.wav", None)
    assert info.value.package_missing is True and info.value.model == "tiny"


def test_model_missing_defaults():
    exc = media.ModelMissing("small")
    assert exc.model == "small" and exc.package_missing is False


def test_core_imports_without_media_libraries():
    import ast

    tree = ast.parse((REPO / "core" / "zavisha_core" / "media.py").read_text(encoding="utf-8"))
    names = set()
    for node in tree.body:  # module level only; function-level imports are the point
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split(".")[0])
    assert not names & {"av", "numpy", "PIL", "faster_whisper"}


def _tiny_cached() -> bool:
    if importlib.util.find_spec("faster_whisper") is None:
        return False
    try:
        return media.WhisperTranscriber("tiny").available()
    except Exception:
        return False


@pytest.mark.skipif(not _tiny_cached(), reason="faster_whisper or the cached 'tiny' model is not available")
def test_real_whisper(tmp_path):
    segments = media.WhisperTranscriber("tiny", device="cpu")(FIX / "tone.wav", "en")
    assert isinstance(segments, list)
    assert all(isinstance(s, Segment) for s in segments)


def _block_import(monkeypatch, prefixes, exc):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if any(name == p or name.startswith(p + ".") for p in prefixes):
            raise exc
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)


@pytest.mark.parametrize("exc", [ImportError("DLL load failed while importing _ext: blocked"),
                                 OSError("[WinError 4551] blocked by policy")])
def test_whisper_native_load_failure(monkeypatch, exc):
    _block_import(monkeypatch, ("faster_whisper", "ctranslate2"), exc)
    monkeypatch.setattr(media.importlib.util, "find_spec", lambda name: object())
    transcriber = media.WhisperTranscriber("tiny")
    assert transcriber.available() is False  # no exception
    with pytest.raises(media.EngineUnavailable) as info:
        transcriber(FIX / "tone.wav", None)
    assert isinstance(info.value, media.ModelMissing) and info.value.model == "tiny"
    assert not info.value.package_missing
    assert "DLL" not in str(info.value) and "WinError" not in str(info.value)
    assert media.whisper_engine_status() == "unloadable"


def test_whisper_engine_status_not_installed(monkeypatch):
    monkeypatch.setattr(media.importlib.util, "find_spec", lambda name: None)
    assert media.whisper_engine_status() == "not-installed"
    _block_import(monkeypatch, ("faster_whisper",), ModuleNotFoundError("No module named 'ctranslate2'"))
    monkeypatch.setattr(media.importlib.util, "find_spec", lambda name: object())
    assert media.whisper_engine_status() == "not-installed"  # a missing dependency is "not installed" too


def test_probe_media():
    assert media.probe_media(FIX / "tone.wav") is None
    assert media.probe_media(FIX / "clip.mp4") is None


def test_probe_media_broken(tmp_path):
    bad = tmp_path / "broken.mp4"
    bad.write_bytes(bytes(range(256)) * 64)
    avi = tmp_path / "clip.avi"
    avi.write_bytes(b"RIFF0000AVI ")
    for path in (bad, avi, tmp_path / "missing.wav"):
        err = media.probe_media(path)
        assert err is not None and err.status is CheckStatus.ERROR and err.check_id == "sources.convert"


def test_pyav_load_failure_is_engine_not_corruption(monkeypatch, tmp_path):
    _block_import(monkeypatch, ("av",), OSError("DLL blocked"))
    with pytest.raises(media.EngineUnavailable) as info:
        media.probe_media(FIX / "tone.wav")
    assert info.value.library == "PyAV"
    with pytest.raises(media.EngineUnavailable):
        media.convert_media(FIX / "tone.wav", tmp_path, "S-011", FakeTranscriber(SEGMENTS), None)
    assert not list(tmp_path.glob("S-011*"))


def test_whisper_engine_status_other_exception(monkeypatch):
    _block_import(monkeypatch, ("faster_whisper",), RuntimeError("broken install"))
    monkeypatch.setattr(media.importlib.util, "find_spec", lambda name: object())
    assert media.whisper_engine_status() == "unloadable"
    with pytest.raises(media.EngineUnavailable):
        media.WhisperTranscriber("tiny")(FIX / "tone.wav", None)


def test_iter_slides_is_a_generator():
    import types

    gen = media.iter_slides(FIX / "clip.mp4")
    assert isinstance(gen, types.GeneratorType)
    assert [round(t) for t, _ in gen] == [round(t) for t, _ in media.detect_slides(FIX / "clip.mp4")]


def test_frame_write_failure_is_not_corruption(monkeypatch, tmp_path):
    import PIL.Image

    saved = []
    real_save = PIL.Image.Image.save

    def failing_save(self, fp, *args, **kwargs):
        if saved:  # the first frame is written, the second hits a full disk
            raise OSError(28, "No space left on device")
        saved.append(fp)
        return real_save(self, fp, *args, **kwargs)

    monkeypatch.setattr(PIL.Image.Image, "save", failing_save)
    written, results = media.convert_media(FIX / "clip.mp4", tmp_path, "S-012", FakeTranscriber([]), None)
    assert written == [] and not list(tmp_path.glob("S-012*"))
    assert [(r.check_id, r.status) for r in results] == [("sources.frames", CheckStatus.ERROR)]
    assert results[0].message == "could not write slide frames (OSError); the recording was left in raw/"


@pytest.mark.parametrize("exc,check_id", [(MemoryError(), "sources.frames"), ("ffmpeg", "sources.convert")])
def test_frame_decode_failures_classified(monkeypatch, tmp_path, exc, check_id):
    import av

    if exc == "ffmpeg":
        exc = av.error.InvalidDataError(1094995529, "Invalid data")

    def broken(video, *args, **kwargs):
        yield 0.0, __import__("PIL.Image", fromlist=["Image"]).new("RGB", (8, 8))
        raise exc

    monkeypatch.setattr(media, "iter_slides", broken)
    written, results = media.convert_media(FIX / "clip.mp4", tmp_path, "S-013", FakeTranscriber([]), None)
    assert written == [] and not list(tmp_path.glob("S-013*"))
    assert [(r.check_id, r.status) for r in results] == [(check_id, CheckStatus.ERROR)]
