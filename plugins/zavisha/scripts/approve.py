# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "tzdata>=2025.2; sys_platform == 'win32'"]
# ///
"""Human-only approval: uv run --script approve.py <file> --by <name> [--note "..."]

Run it yourself: in the Claude Code CLI with the '!' prefix, in the desktop app or an IDE in a
terminal (e.g. the Terminal panel). Project root: the nearest ancestor of the file holding
`.zavisha/config.yml`, else the nearest ancestor whose `knowledge` directory holds the file. When
neither exists the script stops with an error and writes nothing (it never uses the cwd).
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.approval import approve, find_project_root, no_root_result, unverified_gate_note  # noqa: E402
from zavisha_core.results import exit_code, format_results  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Approve a knowledge artifact (draft -> approved).")
    parser.add_argument("file")
    parser.add_argument("--by", required=True, help="approver name")
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)
    artifact = Path(args.file).resolve()
    sys.stdout.reconfigure(encoding="utf-8")
    root = find_project_root(artifact)
    if root is None:
        results = [no_root_result(artifact)]
        sys.stdout.write(format_results(results))
        return exit_code(results)
    results = approve(artifact, args.by, args.note, datetime.now(), root / "knowledge" / "log.md")
    sys.stdout.write(format_results(results))
    note_line = unverified_gate_note(results)
    if note_line:
        sys.stdout.write(note_line + "\n")  # exit code 2 here means "approved, gate unverified", not a failure
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
