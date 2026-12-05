# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Anonymise a text file: uv run --script anonymize.py IN --out OUT [--level off|rules|full] [--root PATH] [--allow-ner-download]

Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. The level defaults to
`privacy.level` from .zavisha/config.yml; a weaker --level (off < rules < full) is refused, and
`privacy.mode: never` refuses before the file is read. The pseudonym map lives outside the project
($ZAVISHA_SECRETS_DIR or ~/.secrets/zavisha/<project-slug>/). Prints only counts per type and check
results, never file content or pseudonyms.
Exit codes: 0 ok, 1 failed (level full: local NER unavailable), 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.anonymize import run  # noqa: E402
from zavisha_core.results import exit_code, format_results  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Anonymise a text file with stable pseudonyms.")
    parser.add_argument("input")
    parser.add_argument("--out", required=True)
    parser.add_argument("--level", choices=("off", "rules", "full"), default=None,
                        help="default: privacy.level from the project config; never weaker than it")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    parser.add_argument("--allow-ner-download", action="store_true",
                        help="level full: the user agreed to download the local NER model (name and size shown first)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    results = run(Path(args.input), Path(args.out), args.level, root, args.allow_ner_download)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
