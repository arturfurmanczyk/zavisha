# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Run a quality gate:
  uv run --script gate.py b1 [PATHS...] [--changed-from REF] [--root PATH]
  uv run --script gate.py b2 PATH [--context PATH...] [--passes 1|2] [--root PATH]
  uv run --script gate.py run PATH [--path short|full] [--context PATH...] [--passes 1|2] [--root PATH]

Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Relative PATHS are taken from the current directory.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.gates import record_finding_signals, run_b1, run_b2, run_gate  # noqa: E402
from zavisha_core.judge import write_gate_report  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402

PROMPT = Path(__file__).resolve().parents[1] / "templates" / "judge" / "review-prompt.md"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a Zavisha quality gate.")
    sub = parser.add_subparsers(dest="gate", required=True)
    b1 = sub.add_parser("b1", help="deterministic checks on knowledge and spec artifacts")
    b1.add_argument("paths", nargs="*", help="files or directories to check (default: everything)")
    b1.add_argument("--changed-from", default=None, metavar="REF", help="only files changed relative to REF")
    b1.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    b2 = sub.add_parser("b2", help="model review of one artifact against approved knowledge")
    run = sub.add_parser("run", help="run the short (B1) or full (B1 + B2) path and write a gate report")
    for p in (b2, run):
        p.add_argument("path", help="the artifact to review")
        p.add_argument("--context", nargs="+", default=None, metavar="PATH",
                       help="context files (default: approved files under knowledge/)")
        p.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
        p.add_argument("--passes", type=int, choices=[1, 2], default=1,
                       help="2 = ask the judge twice and join the findings (slower, twice the usage)")
    run.add_argument("--path", dest="mode", choices=["short", "full"], default=None,
                     help="short = B1, full = B1 + B2 (default: gates.path_default)")
    args = parser.parse_args(argv)
    if args.gate == "run" and args.passes == 2:
        if args.mode == "short":
            parser.error("--passes 2 needs the model review: use --path full")
        args.mode = "full"
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    if args.gate in ("b2", "run"):
        return _judged(args, root)
    targets = [Path.cwd() / p for p in args.paths] if args.paths else None
    results = run_b1(root, targets, args.changed_from)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    if targets is not None or args.changed_from:
        sys.stdout.write("note: cross-file knowledge checks (IDs, references, terms, sources, orphans, review dates) "
                         "were not run; run `gate.py b1` without paths for them.\n")
    return exit_code(results)


def _judged(args: argparse.Namespace, root: Path) -> int:
    target = Path.cwd() / args.path
    context = [Path.cwd() / p for p in args.context] if args.context else None
    instructions = PROMPT.read_text(encoding="utf-8")
    if args.gate == "run":
        results = run_gate(root, target, args.mode, context, instructions=instructions, passes=args.passes)
    else:
        findings: list = []
        try:
            artifact_bytes: bytes | None = target.read_bytes()
        except OSError:
            artifact_bytes = None
        results = run_b2(root, target, context, instructions=instructions, findings_out=findings,
                         artifact_bytes=artifact_bytes, passes=args.passes)
        try:
            write_gate_report(root, target, results, findings, artifact_bytes)
        except (OSError, ValueError) as exc:
            results.append(CheckResult("gate.report", CheckStatus.ERROR, f"cannot write the gate report: {exc}",
                                       str(target)))
        results += record_finding_signals(root, target, findings, None, artifact_bytes)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
