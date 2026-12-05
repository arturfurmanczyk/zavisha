# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Code review stage with the cc-review plugin, always in no-fix mode:
  uv run --script code_review.py [--base REF] [--profile quick|thorough] [--root PATH]

Writes the findings to .zavisha/gates/code-review.json as `gate: code` for the sha of the reviewed diff.
A critical or major finding is a `failed` row (exit 1) and a critical one blocks until it is resolved.
When cc-review or a tool it needs is missing the stage is `skipped`, never a pretend review.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Exit codes: 0 ok (or skipped), 1 a finding, 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.code_review import (PROFILES, diff_sha, findings_to_results, record,  # noqa: E402
                                      run_code_review)
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402


def run(root: Path, base: str, profile: str, **kwargs) -> list[CheckResult]:
    sha = diff_sha(root, base, **({"run": kwargs["run"]} if "run" in kwargs else {}))
    if isinstance(sha, CheckResult):
        return [sha]
    outcome = run_code_review(root, base, profile, **kwargs)
    if isinstance(outcome, CheckResult):
        return [outcome]
    results = findings_to_results(outcome)
    try:
        path = record(root, base, sha, outcome, datetime.now(timezone.utc))
    except OSError as exc:
        return results + [CheckResult("code.record", CheckStatus.ERROR, f"cannot write the gate report: {exc}")]
    critical = sum(1 for f in outcome if f.severity == "critical")
    note = f"{len(outcome)} code finding(s) recorded, {critical} critical"
    if critical:
        note += "; a critical finding blocks until it is resolved"
    return results + [CheckResult("code.record", CheckStatus.PASSED, note, path.relative_to(root.resolve()).as_posix())]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zavisha code review stage (cc-review, no-fix).")
    parser.add_argument("--base", default="main", help="ref the changes are reviewed against (default: main)")
    parser.add_argument("--profile", choices=PROFILES, default="quick", help="quick, or thorough before a release")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    results = run(root, args.base, args.profile)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
