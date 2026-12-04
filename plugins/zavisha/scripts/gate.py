# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Run a quality gate: uv run --script gate.py b1 [PATHS...] [--changed-from REF] [--root PATH]

Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Relative PATHS are taken from the current directory.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.gates import run_b1  # noqa: E402
from zavisha_core.results import exit_code, format_results  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a Zavisha quality gate.")
    sub = parser.add_subparsers(dest="gate", required=True)
    b1 = sub.add_parser("b1", help="deterministic checks on knowledge and spec artifacts")
    b1.add_argument("paths", nargs="*", help="files or directories to check (default: everything)")
    b1.add_argument("--changed-from", default=None, metavar="REF", help="only files changed relative to REF")
    b1.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    targets = [Path.cwd() / p for p in args.paths] if args.paths else None
    results = run_b1(root, targets, args.changed_from)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    if targets is not None or args.changed_from:
        sys.stdout.write("note: cross-file knowledge checks (IDs, references, terms, sources, orphans, review dates) "
                         "were not run; run `gate.py b1` without paths for them.\n")
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
