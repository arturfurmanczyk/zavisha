# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Code review stage with the cc-review plugin, always in no-fix mode:
  uv run --script code_review.py [--base REF] [--profile quick|thorough] [--root PATH]

Writes the findings to .zavisha/gates/code-review.json as `gate: code` for the sha of the reviewed diff.
A critical or major finding is a `failed` row (exit 1); no proceeding or approving while a critical one is open.
The scope of the review is chosen by cc-review; commit the change first.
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

from zavisha_core.code_review import (PROFILES, SCOPE, check_prerequisites, diff_sha,  # noqa: E402
                                      findings_to_results, record, run_code_review)
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402


def run(root: Path, base: str, profile: str, **kwargs) -> tuple[list[CheckResult], list[str]]:
    """Results and warnings. Tool detection runs first (a missing tool is `skipped`), then the diff sha."""
    warnings: list[str] = []
    detect = {k: kwargs[k] for k in ("which", "run") if k in kwargs}
    pre = check_prerequisites(root, **detect)
    if isinstance(pre, CheckResult):
        return [pre], warnings
    sha = diff_sha(root, base, **({"run": kwargs["run"]} if "run" in kwargs else {}))
    if isinstance(sha, CheckResult):
        return [sha], warnings
    stray = Path(root) / "review-findings.md"
    existed = stray.exists()
    outcome = run_code_review(root, base, profile, check_tools=False, **kwargs)
    if not existed and stray.exists():
        warnings.append("review-findings.md appeared in the project root during the review; it was not "
                        "there before and was left in place: check it and delete it if it is not yours")
    if isinstance(outcome, CheckResult):
        return [outcome], warnings
    results = findings_to_results(outcome)
    try:
        path = record(root, base, sha, outcome, datetime.now(timezone.utc))
    except OSError as exc:
        return results + [CheckResult("code.record", CheckStatus.ERROR, f"cannot write the gate report: {exc}")], warnings
    critical = sum(1 for f in outcome if f.severity == "critical")
    note = f"{len(outcome)} code finding(s) recorded, {critical} critical"
    if critical:
        note += "; do not proceed or approve while a critical finding is open"
    return results + [CheckResult("code.record", CheckStatus.PASSED, note,
                                  path.relative_to(root.resolve()).as_posix())], warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zavisha code review stage (cc-review, no-fix).")
    parser.add_argument("--base", default="main", help="ref the changes are reviewed against (default: main)")
    parser.add_argument("--profile", choices=PROFILES, default="quick", help="quick, or thorough before a release")
    parser.add_argument("--timeout", type=int, default=None, metavar="SECONDS",
                        help="review time limit (default: 900 for quick, 1800 for thorough)")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    if args.timeout is not None and args.timeout <= 0:
        parser.error("--timeout must be a positive number of seconds")
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    timeout = args.timeout or (1800 if args.profile == "thorough" else 900)
    results, warnings = run(root, args.base, args.profile, timeout=timeout)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    sys.stdout.write(f"scope: {SCOPE} (the report sha identifies `git diff {args.base}`, not the files reviewed)\n")
    for warning in warnings:
        sys.stdout.write(f"warning: {warning}\n")
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
