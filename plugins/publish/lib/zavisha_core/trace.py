"""Traceability: requirement -> scenario -> tasks -> tests, plus the model report of a change.

Convention (plain-text search, any language):
- in a change's `tasks.md` and in Superpowers plans (`docs/superpowers/plans/*.md`) a task points at a
  scenario with `[scenario: <slug>]`;
- in a test file (`test_*`, `*_test.*`, `*.test.*`, `*.spec.*`) a comment or docstring says
  `scenario: <slug>` (the bracket form counts too).
`<slug>` is the scenario name slugified (see `spec_engine.slugify`).
"""
from __future__ import annotations

import fnmatch
import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .changes import STAGES, read_progress
from .config import ConfigError, load_config
from .diagnosis import SKIP_DIRS
from .results import CheckResult, CheckStatus
from .spec_engine import Requirement, SpecReadError, get_engine

TASK_TAG_RE = re.compile(r"\[scenario:\s*([a-z0-9][a-z0-9-]*)\]")
TEST_TAG_RE = re.compile(r"scenario:\s*([a-z0-9][a-z0-9-]*)")
TEST_FILE_PATTERNS = ("test_*", "*_test.*", "*.test.*", "*.spec.*")
PLANS_DIR = ("docs", "superpowers", "plans")
WALK_SKIP_DIRS = SKIP_DIRS | {".git", ".zavisha", "openspec"}
MAX_FILE_BYTES = 1_000_000
TASK_TEXT_CHARS = 80
ORPHAN = ""  # TraceRow.requirement of a tag that matches no scenario


@dataclass
class TraceRow:
    requirement: str
    scenario: str
    tasks: list[str]
    tests: list[str]


class TraceUnavailable(Exception):
    """The matrix cannot be built; `result` is the single CheckResult to report."""

    def __init__(self, result: CheckResult):
        super().__init__(result.message)
        self.result = result


def _read_lines(path: Path) -> list[str]:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return []
        return path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []


def _rel(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _task_refs(root: Path, files: list[Path]) -> list[tuple[str, str]]:
    """(slug, 'file:line: task text') for every task tag in `files`."""
    refs = []
    for path in files:
        for number, line in enumerate(_read_lines(path), start=1):
            for slug in TASK_TAG_RE.findall(line):
                text = line.strip()[:TASK_TEXT_CHARS]
                refs.append((slug, f"{_rel(root, path)}:{number}: {text}"))
    return refs


def _is_test_file(name: str) -> bool:
    return any(fnmatch.fnmatch(name, pattern) for pattern in TEST_FILE_PATTERNS)


def _test_refs(root: Path) -> list[tuple[str, str]]:
    """(slug, 'file:line') for every test tag in the repo's test files (vendor and Zavisha dirs skipped)."""
    refs = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in WALK_SKIP_DIRS)
        for name in sorted(filenames):
            if not _is_test_file(name):
                continue
            path = Path(dirpath) / name
            for number, line in enumerate(_read_lines(path), start=1):
                for slug in TEST_TAG_RE.findall(line):
                    refs.append((slug, f"{_rel(root, path)}:{number}"))
    return refs


def _unverified(message: str) -> TraceUnavailable:
    return TraceUnavailable(CheckResult("trace.engine", CheckStatus.UNVERIFIED, message))


def _scope(root: Path, change: str | None):
    """Engine and requirements in scope; raises TraceUnavailable (or ValueError for a bad change id)."""
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        raise TraceUnavailable(CheckResult("trace.config", CheckStatus.ERROR, str(exc))) from None
    try:
        engine = get_engine(cfg.spec_engine)
    except NotImplementedError as exc:
        raise _unverified(str(exc)) from None
    except ValueError as exc:
        raise TraceUnavailable(CheckResult("trace.engine", CheckStatus.ERROR, str(exc))) from None
    if not engine.detect(root):
        raise _unverified(f"no {engine.name} project found under {Path(root).as_posix()}")
    if change is not None:
        engine.status_file(root, change)  # ValueError for an invalid change id
        if change not in engine.changes(root):
            raise _unverified(f"unknown change '{change}'")
    try:
        return engine, engine.requirements(root, change)
    except SpecReadError as exc:
        raise TraceUnavailable(CheckResult("trace.spec", CheckStatus.ERROR, str(exc), exc.path.as_posix())) from None


def _all_slugs(root: Path, engine, scope: list[Requirement]) -> set[str]:
    """Scenario slugs of the scope plus main specs and every change (tests may tag any of them)."""
    slugs = {s.slug for r in scope for s in r.scenarios}
    for target in [None, *engine.changes(root)]:
        try:
            slugs |= {s.slug for r in engine.requirements(root, target) for s in r.scenarios}
        except (SpecReadError, ValueError):
            continue
    return slugs


def _build(root: Path, change: str | None) -> tuple[list[TraceRow], bool]:
    root = Path(root)
    engine, reqs = _scope(root, change)
    tasks_known = change is not None
    task_refs: list[tuple[str, str]] = []
    if tasks_known:
        files = [engine.status_file(root, change).parent / "tasks.md"]
        files += sorted(root.joinpath(*PLANS_DIR).glob("*.md"))
        task_refs = _task_refs(root, files)
    test_refs = _test_refs(root)

    scope_slugs = {s.slug for r in reqs for s in r.scenarios}
    known = _all_slugs(root, engine, reqs)
    rows = [TraceRow(r.name, s.slug,
                     [text for slug, text in task_refs if slug == s.slug],
                     [loc for slug, loc in test_refs if slug == s.slug])
            for r in reqs for s in r.scenarios]
    orphans: dict[str, TraceRow] = {}
    for slug, text in task_refs:
        if slug not in scope_slugs:
            orphans.setdefault(slug, TraceRow(ORPHAN, slug, [], [])).tasks.append(text)
    for slug, loc in test_refs:
        if slug not in known:
            orphans.setdefault(slug, TraceRow(ORPHAN, slug, [], [])).tests.append(loc)
    return rows + [orphans[k] for k in sorted(orphans)], tasks_known


def build_matrix(root: Path, change: str | None) -> list[TraceRow]:
    """Matrix rows, one per scenario, then one orphan row (empty requirement) per unknown tag slug.

    `change=None` traces the main specs; tasks are then not read. Raises TraceUnavailable when no
    matrix can be built (no engine, unknown change, unreadable spec) and ValueError for an invalid change id.
    """
    return _build(root, change)[0]


def _location(ref: str) -> str:
    return ref.split(": ", 1)[0]


def trace_checks(rows: list[TraceRow], tasks_known: bool = True) -> list[CheckResult]:
    """trace.scenario-has-task, trace.scenario-has-test, trace.duplicate-scenario, trace.orphan-tag."""
    scenarios = [r for r in rows if r.requirement != ORPHAN]
    orphans = [r for r in rows if r.requirement == ORPHAN]
    results: list[CheckResult] = []
    if not scenarios:
        results += [CheckResult(i, CheckStatus.SKIPPED, "no scenarios found")
                    for i in ("trace.scenario-has-task", "trace.scenario-has-test", "trace.duplicate-scenario")]
    else:
        if not tasks_known:
            results.append(CheckResult("trace.scenario-has-task", CheckStatus.UNVERIFIED,
                                       "no change selected, so tasks were not read; pass --change ID"))
        else:
            results += _missing(scenarios, "trace.scenario-has-task", "task", lambda r: r.tasks)
        results += _missing(scenarios, "trace.scenario-has-test", "test", lambda r: r.tests)
        dupes = [s for s, n in Counter(r.scenario for r in scenarios).items() if n > 1]
        results += [CheckResult("trace.duplicate-scenario", CheckStatus.FAILED,
                                f"scenario slug '{s}' is used more than once, so tags are ambiguous")
                    for s in dupes]
        if not dupes:
            results.append(CheckResult("trace.duplicate-scenario", CheckStatus.PASSED, "scenario slugs are unique"))
    for r in orphans:
        for ref in r.tasks + r.tests:
            results.append(CheckResult("trace.orphan-tag", CheckStatus.FAILED,
                                       f"tag 'scenario: {r.scenario}' matches no scenario", _location(ref)))
    if not orphans:
        results.append(CheckResult("trace.orphan-tag", CheckStatus.PASSED, "every scenario tag matches a scenario"))
    return results


def _missing(scenarios: list[TraceRow], check_id: str, noun: str, refs) -> list[CheckResult]:
    bad = [r for r in scenarios if not refs(r)]
    results = [CheckResult(check_id, CheckStatus.FAILED,
                           f"scenario '{r.scenario}' of requirement '{r.requirement}' has no {noun}")
               for r in bad]
    if not bad:
        results.append(CheckResult(check_id, CheckStatus.PASSED, f"all {len(scenarios)} scenarios have a {noun}"))
    return results


def run_trace(root: Path, change: str | None) -> tuple[list[TraceRow], list[CheckResult]]:
    """Matrix and checks; never raises: an unavailable matrix or invalid change id is a single result."""
    try:
        rows, tasks_known = _build(root, change)
    except TraceUnavailable as exc:
        return [], [exc.result]
    except ValueError as exc:
        return [], [CheckResult("trace.change", CheckStatus.ERROR, str(exc))]
    return rows, trace_checks(rows, tasks_known)


def _cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def format_matrix(rows: list[TraceRow]) -> str:
    lines = ["| requirement | scenario | tasks | tests |", "| --- | --- | --- | --- |"]
    for r in rows:
        lines.append("| " + " | ".join((
            _cell(r.requirement or "(no scenario)"), _cell(r.scenario),
            "<br>".join(_cell(t) for t in r.tasks), "<br>".join(_cell(t) for t in r.tests))) + " |")
    return "\n".join(lines) + "\n"


def find_change_dir(root: Path, change_id: str) -> Path | None:
    """Latest `.zavisha/changes/<YYYYMMDD>-<change_id>` (optional `-N` suffix), or None."""
    base = Path(root) / ".zavisha" / "changes"
    if not base.is_dir():
        return None
    pattern = re.compile(r"\d{8}-" + re.escape(change_id) + r"(?:-\d+)?")
    found = sorted(p for p in base.iterdir() if p.is_dir() and pattern.fullmatch(p.name))
    return found[-1] if found else None


def model_report(change_dir: Path) -> str:
    """Markdown table stage | model | tasks (progress lines) in STAGES order, then by model."""
    counts = Counter((row["stage"], row["model"]) for row in read_progress(change_dir))
    lines = ["| Stage | Model | Tasks |", "| --- | --- | --- |"]
    if not counts:
        lines.append("| no progress recorded | - | 0 |")
    order = {s: i for i, s in enumerate(STAGES)}
    for (stage, model), n in sorted(counts.items(), key=lambda kv: (order.get(kv[0][0], len(order)), kv[0])):
        lines.append(f"| {_cell(stage)} | {_cell(model)} | {n} |")
    return "\n".join(lines) + "\n"
