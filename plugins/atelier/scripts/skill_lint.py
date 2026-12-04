# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Lint a skill: uv run --script skill_lint.py <skill_dir> [--evals-root <dir>]

The skill directory is <plugin>/skills/<skill>. Default evals root: ./evals (current directory).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from atelier_core.results import exit_code, format_results  # noqa: E402
from atelier_core.skill_lint import lint_skill  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lint a skill directory.")
    parser.add_argument("skill_dir")
    parser.add_argument("--evals-root", default=None, help="default: <cwd>/evals")
    args = parser.parse_args(argv)
    evals_root = Path(args.evals_root) if args.evals_root else Path.cwd() / "evals"
    results = lint_skill(Path(args.skill_dir), evals_root)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
