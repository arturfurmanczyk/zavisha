# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "openpyxl>=3.1.5", "python-docx>=1.2.0"]
# ///
"""Every command of the worked hours skills: uv run --script work_log.py COMMAND [options] [--root PATH]

Commands: new, add, edit, remove, settings, status, totals, check, fit, traces, cover, export.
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
from zavisha_core.work_log_edit import (add_entries, change_settings, create_log, edit_entry,  # noqa: E402
                                        parse_entry, recorded_hashes, remove_entry, set_last_commit)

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


def _add(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    entries = []
    for position, text in enumerate(args.entry, start=1):
        try:
            entries.append(parse_entry(text))
        except ValueError as exc:
            raise _Problem(f"entry {position}: {exc}") from None
    return add_entries(root, args.period, entries)


def _given(args: argparse.Namespace, names: tuple[str, ...]) -> dict[str, str]:
    return {name: getattr(args, name) for name in names if getattr(args, name) is not None}


def _edit(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return edit_entry(root, args.period, args.id,
                      _given(args, ("date", "work", "spec", "hours", "billed", "evidence")))


def _remove(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return remove_entry(root, args.period, args.id)


def _settings(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    names = ("pool", "warn", "step", "carry_over", "currency", "amounts", "rate_set")
    return change_settings(root, args.period, _given(args, names), client_confirmed=args.client_confirmed)


def _status(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    from zavisha_core.estimate_spec import format_number
    from zavisha_core.work_log_calc import pool_lines, pool_state
    from zavisha_core.work_log_spec import load_all, load_work_log, log_files

    if args.period is not None:
        path = _existing(root, args.period)
    else:
        files = log_files(root)
        if not files:
            raise _Problem("there is no work log")
        path = files[-1][1]
    log = load_work_log(path)
    if isinstance(log, CheckResult):
        return [log]
    logs = load_all(root)
    if isinstance(logs, CheckResult):
        return [logs]
    s = log.settings
    lines = [
        f"period: {log.period.name}",
        f"state: {'closed' if log.closed else 'open'}",
        f"pool: {'none' if s.pool is None else format_number(s.pool)}",
        f"warn at: {', '.join(format_number(v) for v in s.warn)}",
        f"step: {format_number(s.step)}",
        f"carry over: {'yes' if s.carry_over else 'no'}",
        f"currency: {s.currency}",
    ]
    results = [CheckResult("work-log.status", CheckStatus.PASSED, line, str(path)) for line in lines]
    return results + [CheckResult("work-log.pool", CheckStatus.PASSED, line, str(path))
                      for line in pool_lines(pool_state(log, logs))]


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


def _fit(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    from zavisha_core.estimate_spec import format_number
    from zavisha_core.work_log_calc import pool_state
    from zavisha_core.work_log_fit import fit, from_estimate, parse_planned
    from zavisha_core.work_log_spec import load_all, load_work_log

    if args.items is not None and args.estimate is None:
        raise _Problem("--items goes only with --estimate", CheckStatus.ERROR)
    path = _existing(root, args.period)
    log = load_work_log(path)
    if isinstance(log, CheckResult):
        return [log]
    logs = load_all(root)
    if isinstance(logs, CheckResult):
        return [logs]
    state = pool_state(log, logs)
    if state.left is None:
        raise _Problem("this period has no pool, so there are no hours left to compare with")

    if args.estimate is None:
        works = []
        for position, text in enumerate(args.work, start=1):
            try:
                works.append(parse_planned(text))
            except ValueError as exc:
                raise _Problem(f"work {position}: {exc}") from None
    else:
        items = None if args.items is None else [part.strip() for part in args.items.split(",")]
        works = from_estimate(root, args.estimate, items)
        if isinstance(works, CheckResult):
            return [works]

    def line(check_id: str, message: str) -> CheckResult:
        return CheckResult(check_id, CheckStatus.PASSED, message, str(path))

    results = [line("work-log.fit", f"{verdict}: {work.name}: {work.hours.text()} ({work.mark})")
               for work, verdict in fit(state.left, works)]
    return results + [
        line("work-log.pool", f"left: {format_number(state.left)}"),
        line("work-log.pool", f"entries without hours: {', '.join(state.without_hours) or 'none'}"),
    ]


def _traces(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    from zavisha_core.work_log_spec import load_all
    from zavisha_core.work_traces import collect, format_traces

    if not (root / ".zavisha" / "config.yml").is_file():
        raise _Problem("there is no .zavisha/config.yml in the project root")
    logs = load_all(root)
    if isinstance(logs, CheckResult):
        return [logs]
    if not logs:
        raise _Problem("there is no work log")
    since, start = None, args.start
    if start is None:
        since = next((log.settings.last_commit for log in reversed(logs) if log.settings.last_commit != "none"), None)
        if since is None:
            start = logs[-1].period.start.isoformat()
    found = collect(root, since_commit=since, start=start, end=args.end, path=args.path, skip=recorded_hashes(logs))
    if isinstance(found, CheckResult):
        return [found]
    lines = ["days show when there are traces; they are not an amount of time", *format_traces(found, days=True)]
    return [CheckResult("work-log.traces", CheckStatus.PASSED, line, str(root)) for line in lines]


def _cover(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    from zavisha_core.work_traces import resolve_commit

    commit = resolve_commit(root, args.last_commit)
    if commit is None:
        raise _Problem("this is not a commit of the current history")
    return set_last_commit(root, args.period, commit)


def _export(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    from zavisha_core.work_log_export import export_report

    kinds = ("docx", "xlsx") if args.only is None else (args.only,)
    return export_report(root, args.period, kinds, overwrite=args.overwrite,
                         include_not_billed=args.include_not_billed)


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

    add = command(commands, "add", _add)
    add.add_argument("--entry", action="append", required=True,
                     help="DATE|SPEC|HOURS|WORK|EVIDENCE[|billed=no][|corrects=WL-001][|earlier=yes]")

    edit = command(commands, "edit", _edit)
    for option in ("--date", "--work", "--spec", "--hours", "--billed", "--evidence"):
        edit.add_argument(option, default=None)

    remove = command(commands, "remove", _remove)
    for sub in (edit, remove):
        sub.add_argument("--id", required=True, help="WL- id")

    settings = command(commands, "settings", _settings)
    for option in ("--pool", "--warn", "--step", "--carry-over", "--currency"):
        settings.add_argument(option, default=None)
    settings.add_argument("--amounts-in-report", dest="amounts", choices=("yes", "no"), default=None)
    settings.add_argument("--rate-set", default=None, help="name of a rate set meant for the client")
    settings.add_argument("--client-rates-confirmed", dest="client_confirmed", action="store_true",
                          help="the user confirmed that the rate set is meant for the client")

    traces = command(commands, "traces", _traces)
    traces.add_argument("--from", dest="start", default=None, help="YYYY-MM-DD; default: the last commit covered")
    traces.add_argument("--to", dest="end", default=None, help="YYYY-MM-DD")
    traces.add_argument("--path", default=None, help="a file or folder of the project")

    cover = command(commands, "cover", _cover)
    cover.add_argument("--last-commit", required=True, help="commit hash")

    export = command(commands, "export", _export)
    export.add_argument("--only", choices=("docx", "xlsx"), default=None, help="default: both files")
    export.add_argument("--include-not-billed", action="store_true", help="list the entries that are not billed")
    export.add_argument("--overwrite", action="store_true", help="replace existing files")

    for sub in (add, edit, remove, settings, cover, export):
        sub.add_argument("--period", required=True, help="YYYY-MM or YYYY-MM-DD--YYYY-MM-DD")
    command(commands, "status", _status).add_argument("--period", default=None,
                                                     help="default: the log with the latest start")

    fit = command(commands, "fit", _fit)
    source = fit.add_mutually_exclusive_group(required=True)
    source.add_argument("--work", action="append", help="NAME|LOW|LIKELY|HIGH[|proposed]")
    source.add_argument("--estimate", help="folder name of an estimate")
    fit.add_argument("--items", default=None, help="with --estimate: WI-001,WI-002")

    totals, check = (command(commands, name, run) for name, run in (("totals", _totals), ("check", _check)))
    for sub in (totals, check, fit):
        sub.add_argument("--period", required=True, help="YYYY-MM or YYYY-MM-DD--YYYY-MM-DD")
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
