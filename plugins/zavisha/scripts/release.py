# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Human-only skill attestation:
  uv run --script release.py attest --plugin <p> --skill <s> --report <series>/report.json --version 1.0.0 --by <name>

Run it yourself, like the approval script: in the Claude Code CLI with the '!' prefix, in the desktop app or
an IDE in a terminal. Agents are blocked from running it. It writes plugins/<p>/evals/<s>/attestation.yml
only when the skill is release ready in that report and unchanged since the series evaluated it.

Exit codes: 0 written; 1 refused (below the bar, skill changed, unreadable report, bad input).
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.eval.release import AttestationRefused, attest  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402

DEFAULT_PLUGINS_ROOT = Path(__file__).resolve().parents[2]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Attest that a skill passed the release bar (human-only).")
    sub = parser.add_subparsers(dest="command", required=True)
    a = sub.add_parser("attest", help="write plugins/<plugin>/evals/<skill>/attestation.yml")
    a.add_argument("--plugin", required=True)
    a.add_argument("--skill", required=True)
    a.add_argument("--report", required=True, help="report.json of a series that evaluated this skill")
    a.add_argument("--version", required=True, help="plugin version the attestation is for, e.g. 1.0.0")
    a.add_argument("--by", required=True, help="name of the person who decides")
    a.add_argument("--plugins-root", default=str(DEFAULT_PLUGINS_ROOT), help="folder holding the plugins")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        path = attest(Path(args.plugins_root), args.plugin, args.skill, Path(args.report), args.version, args.by,
                      datetime.now())
    except AttestationRefused as exc:
        results = [exc.result]
    else:
        results = [CheckResult(f"attest.{args.plugin}.{args.skill}", CheckStatus.PASSED,
                               f"written {path.name} for version {args.version}",
                               path.relative_to(Path(args.plugins_root)).as_posix())]
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
