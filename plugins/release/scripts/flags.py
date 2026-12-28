# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Consequence flag register of a project (knowledge/analysis/flags.md):
flags.py add --area A --fact F --source S --found-by "<skill>: <path>" [--change C]... | looked --for <change|path> --stage S --material M [--material M]... --result law="nothing seen" [--result money=FLAG-002]... | link FLAG-NNN --change C | unlink FLAG-NNN --change C --by R --reason T | reopen FLAG-NNN --source S --reason T | decide FLAG-NNN --status S --by R --reason T [--evidence E] | list [--change C] [--area A] [--unresolved] [--unassigned] [--root PATH]

The subcommand stands right after the script name; options come after it, so --root exists only on the subcommands.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Exit codes: 0 ok, 1 failed (for example an unknown change folder), 2 error.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core import flags  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402

TEMPLATES = PLUGIN / "templates" / "analysis"


def _is_folder_name(value: str) -> bool:
    return bool(value) and value not in (".", "..") and "/" not in value and "\\" not in value


def _change_problem(root: Path, value: str, check_id: str, must_exist: bool) -> CheckResult | None:
    changes_dir = root / ".zavisha" / "changes"
    if not _is_folder_name(value):
        return CheckResult(check_id, CheckStatus.FAILED,
                           f"change '{value}' must be one folder name under .zavisha/changes/ "
                           "(not a path, '.' or '..', and no trailing slash)",
                           str(changes_dir))
    if must_exist and not (changes_dir / value).is_dir():
        return CheckResult(check_id, CheckStatus.FAILED,
                           f"unknown change '{value}': there is no folder .zavisha/changes/{value}/ "
                           "under the project root",
                           str(changes_dir / value))
    return None


def _parse_results(values: list[str]) -> tuple[dict[str, str] | None, CheckResult | None]:
    parsed: dict[str, str] = {}
    for raw in values:
        if "=" not in raw:
            return None, CheckResult("flags.looked", CheckStatus.FAILED,
                                     f"--result '{raw}' must be area=value")
        area, value = (part.strip() for part in raw.split("=", 1))
        if area in parsed:
            return None, CheckResult("flags.looked", CheckStatus.FAILED,
                                     f"--result for area '{area}' was given twice")
        parsed[area] = value
    return parsed, None


def run(argv: list[str], root: Path | None = None, now: date | None = None) -> tuple[list[str], list[CheckResult]]:
    now = now or date.today()
    args = _parser().parse_args(argv)
    root = Path(root or args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    lines: list[str] = []
    results: list[CheckResult] = []
    try:
        if args.command == "add":
            for change in args.change or []:
                problem = _change_problem(root, change, "flags.add", must_exist=True)
                if problem is not None:
                    results.append(problem)
                    return lines, results
            fid, res = flags.add(root, args.area, args.fact, args.source, args.found_by,
                                 args.change or [], now, TEMPLATES)
            results.append(res)
            if fid:
                lines.append(fid)
        elif args.command == "looked":
            parsed, problem = _parse_results(args.results)
            if problem is not None:
                results.append(problem)
                return lines, results
            results.append(flags.looked(root, args.subject, args.stage, args.material,
                                        parsed or {}, now, TEMPLATES))
        elif args.command == "link":
            problem = _change_problem(root, args.change, "flags.link", must_exist=True)
            if problem is not None:
                results.append(problem)
                return lines, results
            results.append(flags.link(root, args.flag_id, args.change, now))
        elif args.command == "unlink":
            problem = _change_problem(root, args.change, "flags.unlink", must_exist=False)
            if problem is not None:
                results.append(problem)
                return lines, results
            results.append(flags.unlink(root, args.flag_id, args.change, args.by, args.reason, now))
        elif args.command == "reopen":
            results.append(flags.reopen(root, args.flag_id, args.source, args.reason, now))
        elif args.command == "decide":
            results.append(flags.decide(root, args.flag_id, args.status, args.by, args.reason,
                                        args.evidence or "", now))
        else:
            if args.change is not None:
                problem = _change_problem(root, args.change, "flags.list", must_exist=False)
                if problem is not None:
                    results.append(problem)
                    return lines, results
            register = flags.load(root)
            if register is None:
                lines.append("no register: nothing has been looked at yet")
            else:
                selected = register.flags
                if args.change is not None:
                    selected = [flag for flag in selected if args.change in flag.changes]
                if args.area is not None:
                    selected = [flag for flag in selected if flag.area == args.area]
                if args.unresolved:
                    selected = [flag for flag in selected if flag.status in flags.UNRESOLVED]
                if args.unassigned:
                    selected = [flag for flag in selected if not flag.changes]
                if selected:
                    for flag in selected:
                        lines.append(f"{flag.id} | {flag.area} | {flag.status} | {flag.fact} | "
                                     f"{flag.source} | {', '.join(flag.changes) or '-'}")
                else:
                    lines.append("no flags match")
                if args.change is not None:
                    for area, state in flags.coverage(register, args.change).items():
                        lines.append(f"coverage {area}: {state}")
    except flags.RegisterError as exc:
        results.append(exc.result)
    except OSError as exc:
        results.append(CheckResult("flags.register", CheckStatus.ERROR,
                                   f"cannot read or write the flag register under {root}: "
                                   f"{type(exc).__name__}: {exc}"))
    return lines, results


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Consequence flag register.")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", parents=[common])
    add.add_argument("--area", required=True)
    add.add_argument("--fact", required=True)
    add.add_argument("--source", required=True)
    add.add_argument("--found-by", required=True)
    add.add_argument("--change", action="append")

    looked = sub.add_parser("looked", parents=[common])
    looked.add_argument("--for", dest="subject", required=True, help="change or path that was looked at")
    looked.add_argument("--stage", required=True)
    looked.add_argument("--material", action="append", required=True)
    looked.add_argument("--result", action="append", required=True, dest="results",
                        help="area=value, for example law=nothing seen")

    link = sub.add_parser("link", parents=[common])
    link.add_argument("flag_id", metavar="FLAG-NNN")
    link.add_argument("--change", required=True)

    unlink = sub.add_parser("unlink", parents=[common])
    unlink.add_argument("flag_id", metavar="FLAG-NNN")
    unlink.add_argument("--change", required=True)
    unlink.add_argument("--by", required=True)
    unlink.add_argument("--reason", required=True)

    reopen = sub.add_parser("reopen", parents=[common])
    reopen.add_argument("flag_id", metavar="FLAG-NNN")
    reopen.add_argument("--source", required=True)
    reopen.add_argument("--reason", required=True)

    decide = sub.add_parser("decide", parents=[common])
    decide.add_argument("flag_id", metavar="FLAG-NNN")
    decide.add_argument("--status", required=True)
    decide.add_argument("--by", required=True)
    decide.add_argument("--reason", required=True)
    decide.add_argument("--evidence")

    listing = sub.add_parser("list", parents=[common])
    listing.add_argument("--change")
    listing.add_argument("--area")
    listing.add_argument("--unresolved", action="store_true")
    listing.add_argument("--unassigned", action="store_true")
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
