# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "pymupdf"]
# ///
"""Write and show the legal case file of a project (knowledge/analysis/legal/<slug>.md):
uv run --script legal.py <op> --slug S --data FILE.json [--root PATH]
uv run --script legal.py status --slug S [--root PATH]
uv run --script legal.py check --slug S [--root PATH]

`check` runs the deterministic checks of the case and of the rules and requirements of the project (no network).
<op> is new, material, area, question, provision, provision-missing, provision-verdict, answer or sent. The values
travel in the data file (outside the project), never on the command line, as quotes and answers hold quotation
marks; the data file is deleted only after a successful write.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Exit codes: 0 ok, 1 failed, 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core import legal_case, legal_checks, web_sources  # noqa: E402
from zavisha_core.artifact import parse_artifact  # noqa: E402
from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.web_address import WebError  # noqa: E402

OPERATIONS = ("new", "material", "area", "question", "provision", "provision-missing", "provision-verdict", "answer",
              "sent")


def _refused(message: str) -> CheckResult:
    return CheckResult(legal_case.CHECK_ID, CheckStatus.FAILED, f"{message}; nothing was written")


def _read_data(path: Path, root: Path) -> dict:
    """The object in the data file, read by the same rules as a web request file; `WebError` when refused."""
    web_sources._check_file(path, root)
    data = web_sources._parse(web_sources._read_bytes(path))
    if not isinstance(data, dict):
        raise WebError("sources.request", "the request is not a JSON object")
    return data


def write(op: str, slug: str, data_file: Path, root: Path) -> list[CheckResult]:
    try:
        data = _read_data(data_file, root)
    except WebError as exc:
        return [_refused(exc.message.replace("request", "data"))]
    result = legal_case.apply(root, slug, op, data, date.today())
    results = [result]
    if result.status is CheckStatus.PASSED:
        try:
            data_file.unlink()
        except OSError:
            results.append(CheckResult("legal.data", CheckStatus.UNVERIFIED,
                                       "the change was written, but the data file could not be deleted; delete it "
                                       "by hand"))
    return results


def status(slug: str, root: Path) -> tuple[list[str], list[CheckResult]]:
    """(lines describing the case, result rows)."""
    try:
        case = legal_case.load(root, slug)
        if case is None:
            return [], [CheckResult(legal_case.CHECK_ID, CheckStatus.FAILED, "there is no case file")]
        lang = load_config(root).language
    except legal_case.CaseError as exc:
        return [], [exc.result]
    except ConfigError as exc:
        return [], [CheckResult(legal_case.CHECK_ID, CheckStatus.ERROR, str(exc), ".zavisha/config.yml")]

    lines = [f"Stage: {case.stage}", "Areas:"]
    lines += [f"  {row.area}: {row.result}" for row in case.areas]
    lines.append("Questions:")
    for question in case.questions:
        lines.append(f"  {question.id} ({question.flag}, {question.needed_by}): {question.question}")
        holds, oral = legal_case.effective_answer(case, question.id)
        if holds is None:
            lines.append("    no effective answer")
        else:
            lines.append(f"    {legal_case.decision_prefix(holds, lang)}{holds.answer} [{holds.outcome}]")
        if oral is not None:
            # with a written answer this is a second value; without one it only reopens the question
            lines.append(f"    later oral answer {oral.id}: {oral.answer} [{oral.outcome}]")
        lines += [f"    provision {p.act} {p.provision}: {p.state}"
                  for p in case.provisions if p.question == question.id]
    return lines, [CheckResult(legal_case.CHECK_ID, CheckStatus.PASSED, f"{len(case.questions)} question(s)")]


def _row_targets(root: Path) -> list[tuple[Path, tuple[str, ...]]]:
    """The knowledge files whose rows may rest on law or on an answer, with their tables."""
    kdir = root / "knowledge"
    targets = [(path, sections) for name, sections in legal_checks.LAYER_SECTIONS.items()
               if (path := kdir / f"{name}.md").is_file()]
    analysis = kdir / "analysis"
    for path in sorted(analysis.rglob("*.md")) if analysis.is_dir() else []:
        art = parse_artifact(path)
        if isinstance(art, CheckResult):
            continue
        sections = legal_checks.ARTIFACT_SECTIONS.get(art.meta.get("artifact"))
        if sections:
            targets.append((path, sections))
    return targets


def check(slug: str, root: Path) -> list[CheckResult]:
    path = legal_case.case_path(root, slug)
    if not path.is_file():
        return [CheckResult(legal_case.CHECK_ID, CheckStatus.FAILED, "there is no case file")]
    art = parse_artifact(path)
    if isinstance(art, CheckResult):
        return [art]
    try:
        lang = load_config(root).language
    except ConfigError as exc:
        return [CheckResult(legal_case.CHECK_ID, CheckStatus.ERROR, str(exc), ".zavisha/config.yml")]
    return legal_checks.check_case(art, root, lang) + legal_checks.legal_rows(_row_targets(root), root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write and show the legal case file.")
    subparsers = parser.add_subparsers(dest="command", required=True,
                                       metavar="{" + ",".join(OPERATIONS) + ",status,check}")
    reading = {"status": "show the case", "check": "check the case and the rows that rest on it"}
    for name in (*OPERATIONS, *reading):
        sub = subparsers.add_parser(name, help=reading.get(name, f"write: {name}"))
        sub.add_argument("--slug", required=True, help="name of the case")
        if name not in reading:
            sub.add_argument("--data", required=True, help="JSON file outside the project with the values")
        sub.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    sys.stdout.reconfigure(encoding="utf-8")
    lines: list[str] = []
    try:
        if args.command == "status":
            lines, results = status(args.slug, root)
        elif args.command == "check":
            results = check(args.slug, root)
        else:
            results = write(args.command, args.slug, Path(args.data), root)
    except Exception as exc:  # last resort: no traceback, and no message that holds the data
        results = [CheckResult(legal_case.CHECK_ID, CheckStatus.ERROR, f"the command failed ({type(exc).__name__})")]
    for line in lines:
        print(line)
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
