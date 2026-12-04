# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Workshop feedback records and an anonymised export:
  uv run --script feedback.py add --skill S --skill-version V --type T --what-happened TEXT --expected TEXT
                                  [--input-excerpt TEXT] [--output-excerpt TEXT] [--root PATH]
  uv run --script feedback.py list [--root PATH]
  uv run --script feedback.py export [--root PATH]                     (preview and file path only)
  uv run --script feedback.py export --send [--accept-unverified]      (public GitHub issue; ask the human first)

Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Exit codes: 0 ok, 1 a check failed, 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core import feedback  # noqa: E402
from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402


def _add(root: Path, args) -> list[CheckResult]:
    try:
        path = feedback.add(root, args.skill, args.skill_version, args.type, args.what_happened, args.expected,
                            args.input_excerpt, args.output_excerpt, datetime.now().astimezone())
    except ValueError as exc:
        return [CheckResult("feedback.add", CheckStatus.FAILED, str(exc))]
    except OSError as exc:
        return [CheckResult("feedback.add", CheckStatus.ERROR, f"cannot write the record: {exc}")]
    return [CheckResult("feedback.add", CheckStatus.PASSED, "record written", path.relative_to(root).as_posix())]


def _list(root: Path) -> list[CheckResult]:
    *records, summary = feedback.list_records(root)
    for rec in records:
        print(f"- {rec['file']}: {rec['type']} ({rec.get('skill', '?')} {rec.get('skill_version', '')})")
    print(f"{len(records)} record(s)")
    for kind, count in sorted(summary["signals"].items()):
        print(f"signal {kind}: {count}")
    results = []
    if summary["signals_error"]:
        results.append(CheckResult("feedback.signals", CheckStatus.UNVERIFIED, summary["signals_error"]))
    if summary["malformed_signal_lines"]:
        results.append(CheckResult("feedback.signals", CheckStatus.UNVERIFIED,
                                   f"{summary['malformed_signal_lines']} malformed signal line(s) skipped"))
    if summary["unreadable_records"]:
        results.append(CheckResult("feedback.records", CheckStatus.UNVERIFIED,
                                   f"{summary['unreadable_records']} unreadable record file(s) skipped"))
    return results or [CheckResult("feedback.list", CheckStatus.PASSED, f"{len(records)} record(s)")]


def _exported_count(results: list[CheckResult]) -> int:
    """Records in the export, from its own result row ("N record(s), ...")."""
    head = results[0].message if results and results[0].check_id == "feedback.export" else ""
    return int(head.split(" ", 1)[0]) if head[:1].isdigit() else 0


def _export(root: Path, args) -> list[CheckResult]:
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        return [CheckResult("feedback.export", CheckStatus.ERROR, str(exc), ".zavisha/config.yml")]
    now = datetime.now().astimezone()
    path, results = feedback.export_project(root, cfg, now)
    exported = _exported_count(results)
    if any(r.status is CheckStatus.ERROR for r in results):
        return results
    print(path.read_text(encoding="utf-8"))
    if not args.send:
        print(f"Preview only. Nothing was sent. File: {path.relative_to(root).as_posix()}")
        print(f"--send would create a PUBLIC issue on {feedback.REPO} (GitHub issues have no private mode),")
        print("posted under the GitHub account `gh` is signed in to; you can paste the file into an issue by hand instead.")
        return results
    held = [r for r in results if r.status is CheckStatus.UNVERIFIED and r.check_id.startswith("privacy.")]
    if held and not args.accept_unverified:
        return results + [CheckResult("feedback.send", CheckStatus.UNVERIFIED,
                                      "not sent: the export has unmasked items listed above; fix the records "
                                      "or rerun with --accept-unverified after the human accepts them",
                                      path.relative_to(root).as_posix())]
    if not exported:
        return results + [CheckResult("feedback.send", CheckStatus.SKIPPED, "no records to send")]
    return results + feedback.send(root, path, now)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zavisha workshop feedback.")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="record one experience")
    add.add_argument("--skill", required=True)
    add.add_argument("--skill-version", required=True)
    add.add_argument("--type", required=True, help="one of: " + ", ".join(feedback.TYPES))
    add.add_argument("--what-happened", required=True)
    add.add_argument("--expected", required=True)
    add.add_argument("--input-excerpt", default="", help=f"max {feedback.EXCERPT_LIMIT} chars; never client data")
    add.add_argument("--output-excerpt", default="", help=f"max {feedback.EXCERPT_LIMIT} chars; never client data")
    sub.add_parser("list", help="list records and signal counts")
    export = sub.add_parser("export", help="anonymised export preview")
    export.add_argument("--send", action="store_true", help="create a PUBLIC GitHub issue (human must say yes)")
    export.add_argument("--accept-unverified", action="store_true",
                        help="send even though unmasked items were reported (human accepted them)")
    for p in (add, sub.choices["list"], export):  # accept --root after the subcommand as well
        p.add_argument("--root", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    sys.stdout.reconfigure(encoding="utf-8")
    if args.command == "add":
        results = _add(root, args)
    elif args.command == "list":
        results = _list(root)
    else:
        results = _export(root, args)
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
