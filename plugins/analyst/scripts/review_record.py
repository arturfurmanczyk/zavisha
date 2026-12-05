# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Record B3 review findings into the gate report of an artifact:
  uv run --script review_record.py TARGET --findings FILE [--root PATH]
FILE is JSON: {"findings": [{"severity": "critical|major|minor", "message": ..., "quote": ..., "location": ...}]}.
Works without the zavisha plugin: the report is written to .zavisha/gates/ (created when missing).
Exit codes: 0 recorded, 2 unverified (no current gate report) or error (unreadable findings file,
missing target, target outside the root).
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.review_b3 import load_findings, record  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Record B3 review findings into the gate report.")
    parser.add_argument("target", help="the reviewed artifact")
    parser.add_argument("--findings", required=True, help="JSON file with the findings")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    target = Path(args.target)
    if not (target if target.is_absolute() else root / target).is_file():
        sys.stderr.write(f"error: {target} not found\n")
        return 2
    loaded = load_findings(Path(args.findings))
    if isinstance(loaded, CheckResult):
        sys.stdout.write(format_results([loaded]))
        return exit_code([loaded])
    try:
        _, results = record(root, target, loaded, datetime.now(timezone.utc))
    except (OSError, ValueError) as exc:
        results = [CheckResult("b3.record", CheckStatus.ERROR, str(exc), target.as_posix())]
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
