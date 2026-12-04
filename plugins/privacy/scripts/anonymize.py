# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Anonymise a text file: uv run --script anonymize.py IN --out OUT [--level off|rules|full] [--root PATH]

Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. The level defaults to
`privacy.level` from .zavisha/config.yml. The pseudonym map lives outside the project
($ZAVISHA_SECRETS_DIR or ~/.secrets/zavisha/<project-slug>/). Prints only counts per type and check
results, never file content or pseudonyms.
Exit codes: 0 ok, 1 failed (level full), 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.anonymize import apply_level, error, show  # noqa: E402
from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.results import CheckResult, exit_code, format_results  # noqa: E402


def run(src: Path, out: Path, level: str | None, root: Path) -> list[CheckResult]:
    root = root.resolve()
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        return error(str(exc), ".zavisha/config.yml")
    level = level or cfg.privacy_level
    src, out = src.resolve(), out.resolve()
    if not src.is_file():
        return error("input file not found", show(src, root))
    if out == src:
        return error("the output file must not be the input file", show(src, root))

    try:
        return apply_level(src, out, level, root, cfg)
    except OSError as exc:
        return error(f"file operation failed: {exc.strerror or type(exc).__name__}", show(out, root))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Anonymise a text file with stable pseudonyms.")
    parser.add_argument("input")
    parser.add_argument("--out", required=True)
    parser.add_argument("--level", choices=("off", "rules", "full"), default=None,
                        help="default: privacy.level from the project config")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    results = run(Path(args.input), Path(args.out), args.level, root)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
