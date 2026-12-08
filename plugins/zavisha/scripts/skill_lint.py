# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Lint a skill: uv run --script skill_lint.py <skill_dir> [--evals-root <dir>]

The skill directory is <plugin>/skills/<skill>. Default evals root: <plugin>/evals.
Also flags a SKILL.md that tells the user to run a command themselves (skill.user-commands).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.results import exit_code, format_results  # noqa: E402
from zavisha_core.skill_lint import lint_skill, lint_user_commands  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lint a skill directory.")
    parser.add_argument("skill_dir")
    parser.add_argument("--evals-root", default=None, help="default: <plugin>/evals")
    args = parser.parse_args(argv)
    evals_root = Path(args.evals_root) if args.evals_root else None
    results = lint_skill(Path(args.skill_dir), evals_root) + lint_user_commands(Path(args.skill_dir))
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
