# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "faster-whisper>=1.1", "av", "numpy", "pillow"]
# ///
"""Import a recording as an anonymised transcript:
uv run --script media_import.py RAW_FILE [--allow-download] [--allow-ner-download] [--no-slides] [--images-reviewed] [--root PATH]

Transcribes an audio or video file from raw/ on this computer with faster-whisper (`media.whisper_model`,
`media.device` from .zavisha/config.yml) into sources/<id>/ as Markdown with `<!-- time: hh:mm:ss -->` markers,
plus slide frames at scene changes for video (withheld until the human confirms with --images-reviewed),
anonymises the text by `privacy.level` and records it in sources/manifest.yml. The recording never leaves the
computer. The Whisper model is downloaded only with --allow-download, which is passed only after the user agreed
to that model and its size; without it a missing model is `unverified` and the file stays in raw/.
At level full the local NER model (GLiNER2) has its own flag, --allow-ner-download; --allow-download never
covers it. NER availability is checked before transcribing; if it is unavailable the recording is quarantined. Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. Prints only check results, never the
transcript. The file is probed first, without a model: a corrupt or unsupported recording is moved to
raw/_quarantine/ before any model question. A native library that will not load (blocked by Windows Application
Control or missing) is `media.engine` `unverified`; faster-whisper or PyAV not installed is `media.package`
`error`; in both cases the file stays in raw/ and no download is suggested.
Exit codes: 0 ok, 1 failed (level full: NER unavailable), 2 unverified or error (a recording always has `sources.speakers`
`unverified`: speakers are not separated).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core import media  # noqa: E402
from zavisha_core.anonymize import never_result, show  # noqa: E402
from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.media import WHISPER_SIZES_MB, EngineUnavailable, ModelMissing, WhisperTranscriber  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.sources import SUPPORTED, import_source  # noqa: E402

SCRIPT_PATH = Path(__file__).resolve().as_posix()

NOT_INSTALLED = (f"faster-whisper or PyAV is not installed. Run the script with uv run --script {SCRIPT_PATH} "
                 "raw/<file> (its header installs it); the file was left in raw/.")


def model_missing_message(model: str) -> str:
    return (f"Whisper model '{model}' (about {WHISPER_SIZES_MB.get(model, '?')} MB) is not downloaded. "
            "With the user's consent, rerun with --allow-download.")


def _environment(exc: ModelMissing, raw: Path, root: Path) -> list[CheckResult]:
    """Results for an engine that cannot run here. Fixed English text only, never the OS error, never a download
    suggestion (a download cannot fix either case)."""
    if isinstance(exc, EngineUnavailable):  # a native library is blocked (Application Control) or missing
        return [CheckResult("media.engine", CheckStatus.UNVERIFIED, str(exc), show(raw, root))]
    if exc.package_missing:
        return [CheckResult("media.package", CheckStatus.ERROR, NOT_INSTALLED, show(raw, root))]
    return [CheckResult("media.model", CheckStatus.UNVERIFIED, model_missing_message(exc.model), show(raw, root))]


def run(raw: Path, root: Path, allow_download: bool = False, slides: bool = True,
        images_reviewed: bool = False, allow_ner_download: bool = False) -> list[CheckResult]:
    root, raw = Path(root).resolve(), Path(raw).resolve()
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        return [CheckResult("sources.import", CheckStatus.ERROR, str(exc), ".zavisha/config.yml")]
    if cfg.privacy_mode == "never":
        return never_result(show(raw, root))
    if not raw.is_file():
        return [CheckResult("sources.import", CheckStatus.ERROR, "input file not found", show(raw, root))]
    if raw.suffix.lower() in SUPPORTED:
        return [CheckResult("sources.import", CheckStatus.ERROR,
                            "documents and images are imported with source_import.py; the file was left in raw/",
                            show(raw, root))]
    transcriber = WhisperTranscriber(cfg.whisper_model, cfg.media_device, allow_download)
    try:
        # 1. What would be rejected anyway goes straight to import_source, which quarantines it, so nobody is
        #    asked to download a model for nothing: the file itself probed without any model (corrupt or
        #    unsupported recording).
        if media.probe_media(raw) is None and not transcriber.available():
            # 2. available() is False for a missing model and for an engine that cannot load: tell them apart
            status = media.whisper_engine_status()
            if status == "not-installed":
                raise ModelMissing(cfg.whisper_model, package_missing=True)
            if status == "unloadable":
                raise EngineUnavailable(cfg.whisper_model)
            if not allow_download:
                raise ModelMissing(cfg.whisper_model)
        return import_source(raw, root, images_reviewed, transcriber=transcriber, slides=slides,
                             allow_download=allow_ner_download)
    except ModelMissing as exc:  # includes EngineUnavailable; nothing quarantined, nothing downloaded
        return _environment(exc, raw, root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Transcribe and anonymise a raw recording into sources/.")
    parser.add_argument("raw_file")
    parser.add_argument("--allow-download", action="store_true",
                        help="the user agreed to download the configured Whisper model (size shown first); "
                             "never covers the NER model")
    parser.add_argument("--allow-ner-download", action="store_true",
                        help="level full: the user agreed to download the local NER model (name and size shown first)")
    parser.add_argument("--no-slides", action="store_true", help="do not extract slide frames from video")
    parser.add_argument("--images-reviewed", action="store_true",
                        help="the human confirmed that the frames contain no sensitive data")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    results = run(Path(args.raw_file), root, args.allow_download, not args.no_slides, args.images_reviewed,
                  args.allow_ner_download)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
