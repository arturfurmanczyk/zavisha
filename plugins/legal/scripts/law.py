# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "pymupdf"]
# ///
"""Read and cite law acts from the two official services:
uv run --script law.py find --title WORDS | show --act A | read --act A --article N | cite --act A --article N
| recheck --case S [--root PATH]

A is DU/<year>/<position>, MP/<year>/<position> or a CELEX number. `recheck` compares the provisions of the legal
case S with the wording in force. Only the act identifier or the words of a title go out. `privacy.mode: never` in .zavisha/config.yml refuses every command.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Exit codes: 0 ok, 1 failed (refused, for example a repealed act), 2 unverified or error (for example no network).
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, datetime, timezone
from functools import partial
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core import law_acts, law_cite, legal_case  # noqa: E402
from zavisha_core.law_text import article, articles, normalize_article  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.web_text import neutralise  # noqa: E402


def _one_line(value: str) -> str:
    return " ".join(neutralise(value).split())


def _passed(check_id: str, message: str) -> CheckResult:
    return CheckResult(check_id, CheckStatus.PASSED, message)


def _find(words: str, get) -> tuple[list[str], list[CheckResult]]:
    found = law_acts.find(words, get=get)
    lines = [f"{act.ref.value} | {'in force' if act.in_force else 'not in force'} | {_one_line(act.title)}"
             for act in found]
    return lines, [_passed("law.find", f"{len(found)} act(s) found")]


def _show(ref, root: Path, lang: str, today: date, get, lines: list[str]) -> list[CheckResult]:
    current = law_acts.state(ref, lang, today, get=get)
    lines += [f"Act: {ref.value}", f"Title: {_one_line(current.title)}",
              f"In force: {'yes' if current.in_force else 'no'}", f"Version: {current.version}"]
    results = law_cite.upcoming_rows(current, lang)
    if not current.in_force:
        return results + [CheckResult("law.repealed", CheckStatus.FAILED, "the act is not in force")]
    act = law_acts.text(root, ref, lang, today, get=get)
    lines.append("Articles: " + ", ".join(articles(act)))
    return results + [_passed("law.show", "the act was read")]


def _read(ref, number: str, root: Path, lang: str, today: date, get,
          lines: list[str]) -> list[CheckResult]:
    wanted = normalize_article(number)  # refused before anything is asked
    act = law_cite.current_text(root, ref, lang, today, get=get)
    found = article(act, wanted)
    lines += [f"{ref.value}, version {act.state.version}", law_cite.WARNING, "", found.text, ""]
    return [_passed("law.read", f"article {found.number} read"), *law_cite.upcoming_rows(act.state, lang)]


def run(args, root: Path, get) -> tuple[list[str], list[CheckResult]]:
    """(lines to print before the results, result rows) of one command."""
    cfg, rows = law_cite.settings(root)
    if cfg is None:
        return [], rows
    lines: list[str] = []
    now = datetime.now(timezone.utc)
    try:
        if args.command == "find":
            return _find(args.title, get)
        if args.command == "recheck":
            compare = partial(law_cite.compare, get=get)
            return lines, legal_case.recheck(root, args.case, now.date(), compare=compare)
        ref = law_acts.parse_ref(args.act)
        if args.command == "show":
            return lines, _show(ref, root, cfg.language, now.date(), get, lines)
        if args.command == "read":
            return lines, _read(ref, args.article, root, cfg.language, now.date(), get, lines)
        return lines, law_cite.cite(root, ref, args.article, now, get=get)[1]
    except law_acts.LawError as exc:
        return lines, [law_cite.refusal(exc)]


def main(argv: list[str] | None = None, get=None) -> int:
    parser = argparse.ArgumentParser(description="Read and cite law acts from the official services.")
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="{find,show,read,cite,recheck}")
    for name, help_text in (("find", "search Polish acts by words of the title"),
                            ("show", "title, state, coming changes and articles of an act"),
                            ("read", "print one article of the current wording"),
                            ("cite", "save one article as a source"),
                            ("recheck", "compare the provisions of a legal case with the wording in force")):
        sub = subparsers.add_parser(name, help=help_text)
        if name == "recheck":
            sub.add_argument("--case", required=True, help="slug of the legal case")
        elif name == "find":
            sub.add_argument("--title", required=True, help=f"at most {law_acts.MAX_WORDS} words of the title")
        else:
            sub.add_argument("--act", required=True, help="DU/2014/827, MP/<year>/<position> or a CELEX number")
        if name in ("read", "cite"):
            sub.add_argument("--article", required=True, help="for example 6, 3a, 22[1] or anx_III")
        sub.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        lines, results = run(args, root, get or law_acts.fetch)
    except Exception as exc:  # last resort: no traceback, and no message that holds the query or the address
        lines, results = [], [CheckResult(f"law.{args.command}", CheckStatus.ERROR,
                                          f"the command failed ({type(exc).__name__})")]
    for line in lines:
        print(line)
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
