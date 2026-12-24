# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Lint the knowledge base: uv run --script knowledge_lint.py [--root PATH]

Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.knowledge_checks import lint_knowledge  # noqa: E402
from zavisha_core.results import exit_code, format_results  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lint the knowledge/ directory of a project.")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    results = lint_knowledge(root, date.today())
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
