# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "faster-whisper>=1.1", "av", "numpy", "pillow"]
# ///
"""Import a recording as an anonymised transcript:
uv run --script media_import.py RAW_FILE [--allow-download] [--no-slides] [--images-reviewed] [--root PATH]

Transcribes an audio or video file from raw/ on this computer with faster-whisper (`media.whisper_model`,
`media.device` from .zavisha/config.yml) into sources/<id>/ as Markdown with `<!-- time: hh:mm:ss -->` markers,
plus slide frames at scene changes for video (withheld until the human confirms with --images-reviewed),
anonymises the text by `privacy.level` and records it in sources/manifest.yml. The recording never leaves the
computer. The Whisper model is downloaded only with --allow-download, which is passed only after the user agreed
to that model and its size; without it a missing model is `unverified` and the file stays in raw/.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. Prints only check results, never the
transcript. A corrupt or unsupported recording is moved to raw/_quarantine/.
Exit codes: 0 ok, 1 failed (level full), 2 unverified or error (a recording always has `sources.speakers`
`unverified`: speakers are not separated).
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.anonymize import never_result, show  # noqa: E402
from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.media import MEDIA, WHISPER_SIZES_MB, ModelMissing, WhisperTranscriber  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.sources import SUPPORTED, import_source  # noqa: E402

SCRIPT_PATH = Path(__file__).resolve().as_posix()


NOT_INSTALLED = (f"faster-whisper is not installed. Run the script with uv run --script {SCRIPT_PATH} raw/<file> "
                 "(its header installs it)")


def whisper_package_problem() -> str | None:
    """None when faster-whisper imports; otherwise why not. --allow-download cannot fix either case."""
    if importlib.util.find_spec("faster_whisper") is None:
        return NOT_INSTALLED
    try:
        import faster_whisper  # noqa: F401
    except Exception as exc:  # e.g. a native library blocked by Windows Application Control
        detail = " ".join(str(exc).split())[:160]
        return (f"faster-whisper is installed but cannot be loaded ({type(exc).__name__}: {detail}); check that "
                "this computer allows its native libraries (ctranslate2) to run")
    return None


def model_missing_message(model: str) -> str:
    return (f"Whisper model '{model}' (about {WHISPER_SIZES_MB.get(model, '?')} MB) is not downloaded. "
            "With the user's consent, rerun with --allow-download.")


def _package_missing(problem: str | None, raw: Path, root: Path) -> list[CheckResult]:
    return [CheckResult("media.package", CheckStatus.ERROR,
                        f"{problem or NOT_INSTALLED}; the file was left in raw/.", show(raw, root))]


def _model_missing(model: str, raw: Path, root: Path) -> list[CheckResult]:
    return [CheckResult("media.model", CheckStatus.UNVERIFIED, model_missing_message(model), show(raw, root))]


def run(raw: Path, root: Path, allow_download: bool = False, slides: bool = True,
        images_reviewed: bool = False) -> list[CheckResult]:
    root, raw = Path(root).resolve(), Path(raw).resolve()
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        return [CheckResult("sources.import", CheckStatus.ERROR, str(exc), ".zavisha/config.yml")]
    if cfg.privacy_mode == "never":
        return never_result(show(raw, root))
    if not raw.is_file():
        return [CheckResult("sources.import", CheckStatus.ERROR, "input file not found", show(raw, root))]
    suffix = raw.suffix.lower()
    if suffix in SUPPORTED:
        return [CheckResult("sources.import", CheckStatus.ERROR,
                            "documents and images are imported with source_import.py; the file was left in raw/",
                            show(raw, root))]
    transcriber = WhisperTranscriber(cfg.whisper_model, cfg.media_device, allow_download)
    # Checked before conversion, offline; an unsupported container (.avi) goes on to be quarantined.
    if suffix in MEDIA and not transcriber.available():
        # available() is False both for a missing model and for a package that will not load: tell them apart,
        # so the user is never asked to download a model that could not run anyway
        problem = whisper_package_problem()
        if problem:
            return _package_missing(problem, raw, root)
        if not allow_download:
            return _model_missing(cfg.whisper_model, raw, root)
    try:
        return import_source(raw, root, images_reviewed, transcriber=transcriber, slides=slides)
    except ModelMissing as exc:
        if exc.package_missing:
            return _package_missing(whisper_package_problem(), raw, root)
        return _model_missing(exc.model, raw, root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Transcribe and anonymise a raw recording into sources/.")
    parser.add_argument("raw_file")
    parser.add_argument("--allow-download", action="store_true",
                        help="the user agreed to download the configured Whisper model (size shown first)")
    parser.add_argument("--no-slides", action="store_true", help="do not extract slide frames from video")
    parser.add_argument("--images-reviewed", action="store_true",
                        help="the human confirmed that the frames contain no sensitive data")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    results = run(Path(args.raw_file), root, args.allow_download, not args.no_slides, args.images_reviewed)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
