# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Question budget and assumptions register of the analysis chain:
uv run --script chain.py status | new | ask --skill S --question Q --default D | answer Q-NNN --answer X --origin user|default --impact I [--root PATH]

At most 5 questions per chain, counted across all analyst skills. Every skill calls `ask` before asking the user.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Exit codes: 0 ok, 1 failed (for example the budget is used), 2 error.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core import chain  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402

TEMPLATES = PLUGIN / "templates" / "analysis"


def run(argv: list[str], root: Path, now: date | None = None) -> tuple[list[str], list[CheckResult]]:
    now = now or date.today()
    args = _parser().parse_args(argv)
    lines: list[str] = []
    results: list[CheckResult] = []
    if args.command == "status":
        name = chain.current_chain(root, TEMPLATES)
        lines.append(f"{name} asked {chain.asked(root, name)}/{chain.QUESTION_BUDGET}")
    elif args.command == "new":
        name = chain.new_chain(root, now, TEMPLATES)
        lines.append(f"{name} asked 0/{chain.QUESTION_BUDGET}")
    elif args.command == "ask":
        qid, res = chain.ask(root, args.skill, args.question, args.default, now, TEMPLATES)
        results.append(res)
        name = chain.current_chain(root, TEMPLATES)
        lines.append(f"{name} asked {chain.asked(root, name)}/{chain.QUESTION_BUDGET}")
        if qid:
            lines.append(qid)
    else:
        aid, res = chain.answer(root, args.qid, args.answer, args.origin, args.impact, now, TEMPLATES)
        results.append(res)
        if aid:
            lines.append(aid)
    return lines, results


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Chain-wide question budget and assumptions register.")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    sub.add_parser("new")
    ask = sub.add_parser("ask")
    ask.add_argument("--skill", required=True)
    ask.add_argument("--question", required=True)
    ask.add_argument("--default", required=True)
    ans = sub.add_parser("answer")
    ans.add_argument("qid")
    ans.add_argument("--answer", required=True)
    ans.add_argument("--origin", choices=["user", "default"], required=True)
    ans.add_argument("--impact", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # --root may come before or after the subcommand
    root_arg = None
    if "--root" in argv:
        i = argv.index("--root")
        root_arg = argv[i + 1] if i + 1 < len(argv) else None
        del argv[i:i + 2]
    root = Path(root_arg or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        lines, results = run(argv, root)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        results = [CheckResult("chain.error", CheckStatus.ERROR, str(exc), None)]
        lines = []
    for line in lines:
        print(line)
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
