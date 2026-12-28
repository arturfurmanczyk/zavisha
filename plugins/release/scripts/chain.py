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
from zavisha_core.chain import RegisterError  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402

TEMPLATES = PLUGIN / "templates" / "analysis"


def run(argv: list[str], root: Path | None = None, now: date | None = None) -> tuple[list[str], list[CheckResult]]:
    now = now or date.today()
    args = _parser().parse_args(argv)
    root = Path(root or args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    lines: list[str] = []
    results: list[CheckResult] = []
    try:
        if args.command == "status":
            name = chain.current_chain(root, TEMPLATES, now)
            lines.append(f"{name} asked {chain.asked(root, name)}/{chain.QUESTION_BUDGET}")
        elif args.command == "new":
            name = chain.new_chain(root, now, TEMPLATES)
            lines.append(f"{name} asked 0/{chain.QUESTION_BUDGET}")
        elif args.command == "ask":
            qid, res = chain.ask(root, args.skill, args.question, args.default, now, TEMPLATES)
            results.append(res)
            if res.status is not CheckStatus.ERROR:
                name = chain.current_chain(root, TEMPLATES, now)
                lines.append(f"{name} asked {chain.asked(root, name)}/{chain.QUESTION_BUDGET}")
            if qid:
                lines.append(qid)
        else:
            aid, res = chain.answer(root, args.qid, args.answer, args.origin, args.impact, now, TEMPLATES)
            results.append(res)
            if aid:
                lines.append(aid)
    except RegisterError as exc:
        results.append(exc.result)
    except OSError as exc:
        results.append(CheckResult("chain.register", CheckStatus.ERROR,
                                   f"cannot read or write the assumptions register under {root}: "
                                   f"{type(exc).__name__}: {exc}"))
    return lines, results


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Chain-wide question budget and assumptions register.")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=argparse.SUPPRESS, help="project root (also accepted after the command)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", parents=[common])
    sub.add_parser("new", parents=[common])
    ask = sub.add_parser("ask", parents=[common])
    ask.add_argument("--skill", required=True)
    ask.add_argument("--question", required=True)
    ask.add_argument("--default", required=True)
    ans = sub.add_parser("answer", parents=[common])
    ans.add_argument("qid")
    ans.add_argument("--answer", required=True)
    ans.add_argument("--origin", choices=["user", "default"], required=True)
    ans.add_argument("--impact", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    lines, results = run(list(sys.argv[1:] if argv is None else argv))
    for line in lines:
        print(line)
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
