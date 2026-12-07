"""Triage a feedback export into draft regression eval cases (maintainer tool).

  uv run python scripts/triage.py --inbox feedback/inbox            preview: report on stdout, writes nothing
  uv run python scripts/triage.py --inbox feedback/inbox --write    also write the draft cases

--inbox is a directory of `export-*.md` files (from `/zavisha:feedback`) or one such file. Drafts go to
plugins/<plugin>/evals/<skill>/regression-<slug>/case.yaml and must be reviewed by a human before use.
Exit codes: 0 ok, 1 a record was refused (for example personal data found), 2 unverified or error.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "core"))

from zavisha_core.eval import triage  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inbox", required=True, help="directory with export-*.md files, or one export file")
    ap.add_argument("--write", action="store_true", help="write the draft cases (default: preview only)")
    ap.add_argument("--plugins-root", default=str(REPO / "plugins"), help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    inbox = Path(args.inbox)
    if inbox.is_dir():
        files = sorted(inbox.glob("export-*.md"))
    else:
        files = [inbox] if inbox.is_file() else []
    if not files:
        print(format_results([CheckResult("triage.inbox", CheckStatus.UNVERIFIED,
                                          "no export-*.md file found; run /zavisha:feedback export and copy the "
                                          "file into the inbox", str(inbox))]), end="")
        return 2
    items: list[triage.FeedbackItem] = []
    parse_results: list[CheckResult] = []
    for f in files:
        try:
            parsed = triage.parse_export_checked(f.read_text(encoding="utf-8"), f.name)
        except (OSError, UnicodeDecodeError) as exc:
            print(format_results([CheckResult("triage.read", CheckStatus.ERROR, str(exc), str(f))]), end="")
            return 2
        items += parsed.items
        announced = "unknown" if parsed.announced is None else str(parsed.announced)
        print(f"{f.name}: parsed {len(parsed.items)} of {announced} announced record(s)")
        status = CheckStatus.FAILED if parsed.mismatch else CheckStatus.PASSED
        message = "; ".join(parsed.warnings) or f"parsed {len(parsed.items)} of {announced} announced record(s)"
        parse_results.append(CheckResult(f"triage.parse.{f.name}", status, message, f.name))
        for w in parsed.warnings:
            print(f"WARNING: {f.name}: {w}")
    groups = triage.group(items)
    outcomes = triage.draft_all(groups, Path(args.plugins_root), write=args.write)
    print(triage.triage_report(groups, outcomes))
    print(("Written." if args.write else "Preview only: nothing was written. Re-run with --write after review.") + "\n")
    results = parse_results + [CheckResult(f"triage.{o.item.source}", o.status, o.message,
                           o.path.as_posix() if o.path else None) for o in outcomes
               if o.status is not CheckStatus.SKIPPED]
    print(format_results(results), end="")
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
