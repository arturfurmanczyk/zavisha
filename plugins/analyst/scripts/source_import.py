# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "pymupdf", "python-docx", "openpyxl", "python-pptx"]
# ///
"""Import a raw source as anonymised Markdown: uv run --script source_import.py RAW_FILE [--root PATH] [--images-reviewed] [--allow-ner-download]

Converts a PDF, DOCX, XLSX, PPTX or image from raw/ into sources/<name>/ (Markdown, with page, sheet or slide
markers), anonymises the text by `privacy.level` from .zavisha/config.yml and records it in sources/manifest.yml.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. Prints only check results and the
source id, never file content. A source that fails any step is moved to raw/_quarantine/.
Exit codes: 0 ok, 1 failed (level full: NER unavailable), 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.results import CheckResult, exit_code, format_results  # noqa: E402
from zavisha_core.sources import import_source  # noqa: E402


def run(raw: Path, root: Path, images_reviewed: bool = False, allow_ner_download: bool = False) -> list[CheckResult]:
    return import_source(raw, root, images_reviewed, allow_download=allow_ner_download)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Convert and anonymise a raw source into sources/.")
    parser.add_argument("raw_file")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    parser.add_argument("--images-reviewed", action="store_true",
                        help="the human confirmed that the images contain no sensitive data")
    parser.add_argument("--allow-ner-download", action="store_true",
                        help="level full: the user agreed to download the local NER model (name and size shown first)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    results = run(Path(args.raw_file), root, args.images_reviewed, args.allow_ner_download)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
