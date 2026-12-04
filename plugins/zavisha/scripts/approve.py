# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Human-only approval: uv run --script approve.py <file> --by <name> [--note "..."]

Run it yourself: in the Claude Code CLI with the '!' prefix, in the desktop app or an IDE in a
terminal (e.g. the Terminal panel). Project root: $CLAUDE_PROJECT_DIR if the file
is inside it, else the nearest ancestor of the file holding a `knowledge` directory, else the cwd.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.approval import approve, unverified_gate_note  # noqa: E402
from zavisha_core.results import exit_code, format_results  # noqa: E402


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def find_root(artifact: Path, env: dict[str, str] | None = None, cwd: Path | None = None) -> Path:
    artifact = Path(artifact).resolve()
    env = os.environ if env is None else env
    declared = env.get("CLAUDE_PROJECT_DIR")
    if declared:
        root = Path(declared).resolve()
        if _inside(artifact, root):
            return root
    for parent in artifact.parents:
        if (parent / "knowledge").is_dir() and _inside(artifact, parent / "knowledge"):
            return parent
    return Path(cwd) if cwd else Path.cwd()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Approve a knowledge artifact (draft -> approved).")
    parser.add_argument("file")
    parser.add_argument("--by", required=True, help="approver name")
    parser.add_argument("--note", default="")
    args = parser.parse_args(argv)
    artifact = Path(args.file).resolve()
    root = find_root(artifact)
    results = approve(artifact, args.by, args.note, datetime.now(), root / "knowledge" / "log.md")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    note_line = unverified_gate_note(results)
    if note_line:
        sys.stdout.write(note_line + "\n")  # exit code 2 here means "approved, gate unverified", not a failure
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
