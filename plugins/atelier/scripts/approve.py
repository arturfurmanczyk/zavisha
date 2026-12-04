# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Human-only approval: uv run --script approve.py <file> --by <name> [--note "..."]

Run it yourself with Claude Code's '!' prefix. Project root is the current directory.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from atelier_core.approval import approve  # noqa: E402
from atelier_core.results import exit_code, format_results  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Approve a knowledge artifact (draft -> approved).")
    parser.add_argument("file")
    parser.add_argument("--by", required=True, help="approver name")
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)
    root = Path.cwd()
    results = approve(Path(args.file), args.by, args.note, datetime.now(), root / "knowledge" / "log.md")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
