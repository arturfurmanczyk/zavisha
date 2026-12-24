# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "openpyxl>=3.1.5", "python-docx>=1.2.0"]
# ///
"""Every command of the worked hours skills: uv run --script work_log.py COMMAND [options] [--root PATH]

Commands: new, totals, check.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Exit codes: 0 ok, 1 failed, 2 error or unverified.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.work_log_edit import create_log  # noqa: E402

TEMPLATES = PLUGIN / "templates" / "work-log"


class _Problem(Exception):
    """The command cannot run. The message must not repeat a value that may be a rate."""

    def __init__(self, message: str, status: CheckStatus = CheckStatus.FAILED) -> None:
        super().__init__(message)
        self.status = status


class _Parser(argparse.ArgumentParser):
    """A wrong argument is reported without its value: it may be a rate typed in the wrong place."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> None:
        if message.startswith("the following arguments are required") or message.endswith("expected one argument"):
            safe = message
        elif ": invalid " in message:
            safe = f"{message.split(': invalid ')[0]}: invalid value"
        else:
            safe = "unknown or wrong arguments"
        raise _Problem(f"{safe}; see `{self.prog} --help`", CheckStatus.ERROR)


# --- commands ------------------------------------------------------------------------------------------

def _new(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return create_log(root, args.period, TEMPLATES, date.today(), currency=args.currency, owner=args.owner,
                      pool=args.pool, warn=args.warn, step=args.step, carry_over=args.carry_over)


def _existing(root: Path, period: str) -> Path:
    from zavisha_core.work_log_spec import log_path, parse_period

    try:
        name = parse_period(period).name
    except ValueError as exc:
        raise _Problem(f"bad period: {exc}") from None
    path = log_path(root, name)
    if not path.is_file():
        raise _Problem("there is no work log for this period")
    return path


def _totals(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    from zavisha_core.work_log_calc import write_totals

    return write_totals(_existing(root, args.period))


def _check(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    from zavisha_core.artifact import parse_artifact
    from zavisha_core.config import project_language
    from zavisha_core.work_log_checks import check_work_log

    art = parse_artifact(_existing(root, args.period))
    if isinstance(art, CheckResult):
        return [art]
    return check_work_log(art, root, project_language(root))


# --- arguments -----------------------------------------------------------------------------------------

def _parser() -> _Parser:
    parser = _Parser(prog="work_log.py", description="Hours actually worked, per period.")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(group, name: str, run) -> argparse.ArgumentParser:
        sub = group.add_parser(name)
        sub.set_defaults(run=run)
        sub.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
        return sub

    new = command(commands, "new", _new)
    new.add_argument("--period", required=True, help="YYYY-MM or YYYY-MM-DD--YYYY-MM-DD")
    new.add_argument("--currency", required=True)
    new.add_argument("--owner", required=True, help="ROLE-, STK- or SPEC- id")
    new.add_argument("--pool", default=None, help="hours, or none")
    new.add_argument("--warn", default=None, help="percents, for example 70,90")
    new.add_argument("--step", default=None, help="hours, for example 0.25")
    new.add_argument("--carry-over", choices=("yes", "no"), default=None)

    for name, run in (("totals", _totals), ("check", _check)):
        command(commands, name, run).add_argument("--period", required=True,
                                                  help="YYYY-MM or YYYY-MM-DD--YYYY-MM-DD")
    return parser


def _run(argv: list[str] | None) -> list[CheckResult]:
    try:
        args = _parser().parse_args(argv)
        root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve()
        if not root.is_dir():
            raise _Problem("the project root is not a folder", CheckStatus.ERROR)
        return args.run(root, args)
    except _Problem as exc:
        return [CheckResult("work-log.command", exc.status, str(exc))]
    except Exception as exc:  # never a traceback; the text of the exception may hold a rate, so only its type is named
        return [CheckResult("work-log.command", CheckStatus.ERROR,
                            f"the command could not finish ({type(exc).__name__})")]


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    results = _run(argv)
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
