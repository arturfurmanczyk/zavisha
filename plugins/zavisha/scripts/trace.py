# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Traceability matrix and model report:
  uv run --script trace.py [--change ID] [--models] [--root PATH]

Without --models: prints the requirement -> scenario -> tasks -> tests matrix, the goal -> story ->
criterion -> scenario table (when knowledge/ holds goals or stories), then the check table.
With --models (needs --change): prints stage x model x task counts from the change's progress.md.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Exit codes: 0 ok, 1 a check failed, 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.trace import (find_change_dir, format_goal_rows, format_matrix, goal_rows,  # noqa: E402
                                model_report, run_trace)


def _models(root: Path, change: str | None) -> tuple[str, list[CheckResult]]:
    if not change:
        return "", [CheckResult("trace.models", CheckStatus.UNVERIFIED, "--models needs --change ID")]
    change_dir = find_change_dir(root, change)
    if change_dir is None:
        return "", [CheckResult("trace.models", CheckStatus.UNVERIFIED,
                                f"no change record .zavisha/changes/<date>-{change} found")]
    try:
        return model_report(change_dir), []
    except (OSError, UnicodeDecodeError) as exc:
        return "", [CheckResult("trace.models", CheckStatus.ERROR, f"cannot read progress.md: {exc}")]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zavisha traceability matrix and model report.")
    parser.add_argument("--change", default=None, help="change id (default: main specs)")
    parser.add_argument("--models", action="store_true", help="print the model report of the change")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    sys.stdout.reconfigure(encoding="utf-8")
    if args.models:
        text, results = _models(root, args.change)
    else:
        rows, results = run_trace(root, args.change)
        text = format_matrix(rows) + "\n" if rows else ""
        goals = goal_rows(root, [r.scenario for r in rows if not r.orphan], rows)
        if goals:
            text += "Problems to goals, epics, stories, criteria, scenarios, tasks and tests:\n\n" + format_goal_rows(goals) + "\n"
    sys.stdout.write(text)
    if results:
        sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
