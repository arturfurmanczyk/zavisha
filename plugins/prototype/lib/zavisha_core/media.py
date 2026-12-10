"""Recordings as Markdown: local transcription (faster-whisper) with time markers and slide frames at scene changes.

The recording never leaves the computer. A Whisper model is only ever downloaded when the caller passes
`allow_download=True` (the skill does so only after the user agreed to a named model and its size).
Heavy libraries (PyAV, NumPy, Pillow, faster-whisper) are imported inside the functions that need them, so this
module loads in plugins that do not ship them. Messages never contain transcript content.
"""
from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Iterator, Protocol
from urllib.parse import quote

from .results import CheckResult, CheckStatus

if TYPE_CHECKING:  # pragma: no cover
    import PIL.Image

AUDIO = {".mp3", ".wav", ".m4a", ".ogg", ".flac"}
VIDEO = {".mp4", ".mov", ".mkv", ".webm"}
MEDIA = AUDIO | VIDEO

# Approximate download sizes in MB, shown to the user as "approx." before asking for consent.
WHISPER_SIZES_MB = {"tiny": 75, "base": 145, "small": 485, "medium": 1500, "large-v3": 3100, "turbo": 1600}

SPEAKERS_NOTE = "Speakers are not separated; label them with /analyst:interview-transcript."


@dataclass
class Segment:
    start: float
    end: float
    text: str


class Transcriber(Protocol):
    def __call__(self, path: Path, language: str | None) -> list[Segment]: ...


class ModelMissing(Exception):
    """Local transcription is not possible: the Whisper model is not downloaded (and downloading is not allowed),
    or, with `package_missing=True`, faster-whisper itself is not installed (`--allow-download` cannot fix that)."""

    def __init__(self, model: str, message: str | None = None, package_missing: bool = False) -> None:
        self.model = model
        self.package_missing = package_missing
        default = "faster-whisper is not installed" if package_missing else f"Whisper model '{model}' is not downloaded"
        super().__init__(message or default)


ENGINE_MESSAGE = ("{library} could not load its native library (blocked by Windows Application Control or missing). "
                  "The recording stayed in raw/. Options: allow the library, or run the import under WSL/Linux.")


class EngineUnavailable(ModelMissing):
    """A native library (faster-whisper/ctranslate2, or PyAV) is installed but will not load: blocked by a policy
    such as Windows Application Control, or a DLL is missing. Downloading a model cannot fix it. The message is
    fixed English text; the OS error text is never included (it can be garbled and is not actionable)."""

    def __init__(self, model: str = "", library: str = "faster-whisper") -> None:
        self.library = library
        super().__init__(model, ENGINE_MESSAGE.format(library=library))


def whisper_engine_status() -> str:
    """`ok`, `not-installed` (faster-whisper or a dependency is absent) or `unloadable` (a native library failed)."""
    if importlib.util.find_spec("faster_whisper") is None:
        return "not-installed"
    try:
        import faster_whisper  # noqa: F401  (imports ctranslate2)
    except ModuleNotFoundError:
        return "not-installed"
    except Exception:  # a blocked/missing native library, or a broken install: never a traceback
        return "unloadable"
    return "ok"


class WhisperTranscriber:
    """faster-whisper on the local machine. Never downloads unless `allow_download` is True."""

    def __init__(self, model: str, device: str = "auto", allow_download: bool = False) -> None:
        self.model = model
        self.device = device
        self.allow_download = allow_download

    def available(self) -> bool:
        """True when faster-whisper is installed and the model is in the local cache (checked offline)."""
        try:
            from faster_whisper.utils import download_model
        except Exception:  # not installed, or a native library will not load: never an exception here
            return False
        try:
            download_model(self.model, local_files_only=True)
        except Exception:  # not cached, unknown size name, broken cache: all mean "not available"
            return False
        return True

    def _on_cpu(self) -> bool:
        if self.device == "cpu":
            return True
        if self.device != "auto":
            return False
        try:
            import ctranslate2

            return ctranslate2.get_cuda_device_count() == 0
        except Exception:
            return True

    def __call__(self, path: Path, language: str | None) -> list[Segment]:
        try:
            from faster_whisper import WhisperModel
        except ModuleNotFoundError:
            raise ModelMissing(self.model, package_missing=True) from None
        except Exception:  # a blocked/missing native library, or a broken install
            raise EngineUnavailable(self.model) from None
        if not self.allow_download and not self.available():
            raise ModelMissing(self.model)
        whisper = WhisperModel(self.model, device=self.device,
                               compute_type="int8" if self._on_cpu() else "default",
                               local_files_only=not self.allow_download)
        segments, _info = whisper.transcribe(str(path), language=language, vad_filter=True)
        return [Segment(float(s.start), float(s.end), s.text.strip()) for s in segments if s.text.strip()]


def format_ts(seconds: float) -> str:
    """Seconds as `hh:mm:ss` (truncated to whole seconds)."""
    total = max(0, int(seconds))
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


def iter_slides(video: Path, threshold: float = 0.12, sample_every: float = 1.0,
                min_gap: float = 2.0) -> Iterator[tuple[float, "PIL.Image.Image"]]:
    """Yield frames at scene changes as they are found (only the last kept frame stays in memory): one decoded
    frame every `sample_every` s, compared as 64x36 greyscale.

    The difference is the mean absolute pixel difference / 255 against the last kept frame. The first frame is
    always kept; a later one is kept when the difference exceeds `threshold` and `min_gap` s have passed.
    """
    import av
    import numpy as np

    last: "np.ndarray | None" = None
    last_t = 0.0
    next_sample = 0.0
    with av.open(str(video)) as container:
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        for frame in container.decode(stream):
            if frame.time is not None:
                t = float(frame.time)
            elif frame.pts is not None and stream.time_base is not None:
                t = float(frame.pts * stream.time_base)
            else:
                continue
            if t + 1e-6 < next_sample:
                continue
            next_sample = t + sample_every
            image = frame.to_image()
            small = np.asarray(image.convert("L").resize((64, 36)), dtype=np.float32)
            if last is None or (float(np.abs(small - last).mean()) / 255.0 > threshold and t - last_t >= min_gap):
                last, last_t = small, t
                yield t, image


def detect_slides(video: Path, threshold: float = 0.12, sample_every: float = 1.0,
                  min_gap: float = 2.0) -> list[tuple[float, "PIL.Image.Image"]]:
    """All frames from `iter_slides` as a list (keeps every image in memory; `convert_media` streams instead)."""
    return list(iter_slides(video, threshold, sample_every, min_gap))


def _frame_block(t: float, file: str) -> str:
    return f"<!-- frame: {format_ts(t)} -->\n![frame {format_ts(t)}]({file})"


def transcript_markdown(segments: list[Segment], frames: list[tuple[float, str]], speakers_note: bool = True) -> str:
    """Markdown transcript: a time marker per segment; each frame before the first segment starting at or after it.

    Frames later than every segment come at the end.
    """
    blocks = [SPEAKERS_NOTE] if speakers_note else []
    pending = sorted(frames, key=lambda f: f[0])
    for seg in segments:
        while pending and seg.start >= pending[0][0]:
            blocks.append(_frame_block(*pending.pop(0)))
        ts = format_ts(seg.start)
        blocks.append(f"<!-- time: {ts} -->\n[{ts}] {seg.text}")
    blocks.extend(_frame_block(t, file) for t, file in pending)
    return "\n\n".join(blocks) + "\n"


def _res(status: CheckStatus, check_id: str, message: str, location: str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, location)


def _probe(path: Path) -> tuple[bool, bool]:
    """Open the file with PyAV; return (has_audio, has_video). Raises on a corrupt/unsupported file, and
    `EngineUnavailable` when PyAV itself will not load (that is not the file's fault)."""
    try:
        import av
    except ModuleNotFoundError:  # PyAV not installed: an environment problem, never the file's fault
        raise ModelMissing("", "PyAV is not installed", package_missing=True) from None
    except (ImportError, OSError):
        raise EngineUnavailable(library="PyAV") from None

    with av.open(str(path)) as container:
        has_audio, has_video = bool(container.streams.audio), bool(container.streams.video)
    if not has_audio and not has_video:
        raise ValueError("no audio or video stream")
    return has_audio, has_video


def _cleanup(paths: list[Path]) -> None:
    for p in paths:
        try:
            p.unlink(missing_ok=True)
        except OSError:  # a locked file: the caller's work-folder cleanup gets another try
            pass


def _unsupported(path: Path) -> CheckResult:
    suffix = path.suffix.lower()
    return _res(CheckStatus.ERROR, "sources.convert",
                f"unsupported recording format {suffix or '(no extension)'}; supported: {', '.join(sorted(MEDIA))}",
                path.name)


def _unreadable(path: Path, exc: Exception) -> CheckResult:
    return _res(CheckStatus.ERROR, "sources.convert",
                f"cannot read the recording ({type(exc).__name__}): corrupted or not a valid {path.suffix.lower()[1:]}",
                path.name)


def probe_media(path: Path) -> CheckResult | None:
    """Check, without any model, that `path` is a supported, readable recording. None when it is; otherwise the
    `sources.convert` `error` that `convert_media` would give (quarantine is appropriate). Raises
    `EngineUnavailable` when PyAV will not load."""
    path = Path(path)
    if path.suffix.lower() not in MEDIA:
        return _unsupported(path)
    if not path.is_file():
        return _res(CheckStatus.ERROR, "sources.convert", "file not found", path.name)
    try:
        _probe(path)
    except ModelMissing:
        raise
    except Exception as exc:  # PyAV/codec errors are many and varied; none may escape as a traceback
        return _unreadable(path, exc)
    return None


def convert_media(path: Path, out_dir: Path, stem: str, transcriber: Transcriber, language: str | None,
                  slides: bool = True) -> tuple[list[Path], list[CheckResult]]:
    """Transcribe a recording into `out_dir/<stem>.md` (plus `<stem>-tSSSSSS.png` slide frames for video).

    Returns the written files (Markdown first) and results. Failure contract (the caller decides on quarantine):
    - `error` under `sources.convert`, empty list: the file itself is unreadable (corrupt or unsupported format,
      no audio or video stream); quarantining it is appropriate.
    - `error` under `sources.transcript`, empty list: the file is readable but the transcriber failed (GPU/memory,
      a failed download, a bug); the recording is fine and must NOT be quarantined.
    - `error` under `sources.frames`, empty list: slide frames could not be written or held (full disk, locked
      folder, out of memory) after a readable decode; the recording is fine and must NOT be quarantined.
    - `ModelMissing` (and its subclass `EngineUnavailable`, a native library that will not load) is not handled
      here: it propagates (no files are left behind).
    A recording without an audio stream is not transcribed: `unverified` "no speech recognised", frames are kept.
    """
    path, out_dir = Path(path), Path(out_dir)
    suffix = path.suffix.lower()
    problem = probe_media(path)
    if problem is not None:
        return [], [problem]

    def unreadable(exc: Exception) -> tuple[list[Path], list[CheckResult]]:
        return [], [_unreadable(path, exc)]

    try:
        has_audio, has_video = _probe(path)
    except ModelMissing:
        raise
    except Exception as exc:  # PyAV/codec errors are many and varied; none may escape as a traceback
        return unreadable(exc)

    segments: list[Segment] = []
    if has_audio:
        try:
            segments = transcriber(path, language)
        except ModelMissing:
            raise
        except Exception as exc:  # never the transcript text: only the exception type
            return [], [_res(CheckStatus.ERROR, "sources.transcript",
                             f"transcription failed ({type(exc).__name__}); the recording itself was readable",
                             path.name)]

    written: list[Path] = []
    frames: list[tuple[float, str]] = []

    def frames_failed(exc: BaseException) -> tuple[list[Path], list[CheckResult]]:
        _cleanup(written)
        return [], [_res(CheckStatus.ERROR, "sources.frames",
                         f"could not write slide frames ({type(exc).__name__}); the recording was left in raw/",
                         path.name)]

    if slides and has_video and suffix in VIDEO:
        import av

        try:
            out_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return frames_failed(exc)
        found = iter_slides(path)
        while True:
            try:  # decoding: only FFmpeg errors mean the file itself is bad
                item = next(found, None)
            except av.error.FFmpegError as exc:
                _cleanup(written)
                return unreadable(exc)
            except Exception as exc:  # MemoryError and anything else is not the file's fault
                return frames_failed(exc)
            if item is None:
                break
            t, image = item
            png = out_dir / f"{stem}-t{int(t):06d}.png"
            try:  # saved as soon as kept, so no frame waits in memory
                image.save(png, format="PNG")
            except Exception as exc:  # full disk, locked folder, out of memory
                written.append(png)  # a partial file, if any, is removed with the rest
                return frames_failed(exc)
            written.append(png)
            frames.append((t, quote(png.name)))
    out_dir.mkdir(parents=True, exist_ok=True)
    md = out_dir / f"{stem}.md"
    md.write_text(transcript_markdown(segments, frames), encoding="utf-8", newline="\n")
    written.insert(0, md)

    results = [_res(CheckStatus.PASSED, "sources.convert", f"converted to {len(written)} file(s)", path.name)]
    if segments:
        results.append(_res(CheckStatus.PASSED, "sources.transcript", f"{len(segments)} segment(s) transcribed",
                            path.name))
    elif not has_audio:
        results.append(_res(CheckStatus.UNVERIFIED, "sources.transcript",
                            "no speech recognised (the recording has no audio stream)", path.name))
    else:
        results.append(_res(CheckStatus.UNVERIFIED, "sources.transcript", "no speech recognised", path.name))
    results.append(_res(CheckStatus.UNVERIFIED, "sources.speakers",
                        "speakers are not separated; label them with /analyst:interview-transcript", path.name))
    return written, results
