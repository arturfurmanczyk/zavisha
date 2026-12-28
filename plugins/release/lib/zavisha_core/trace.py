"""Traceability: requirement -> scenario -> tasks -> tests, plus the model report of a change.

Convention (plain-text search, any language):
- in a change's `tasks.md` and in Superpowers plans (`docs/superpowers/plans/*.md`) a task points at a
  scenario with `[scenario: <slug>]`;
- in a test file (`test_*`, `*_test.*`, `*.test.*`, `*.spec.*`) a comment or docstring says
  `scenario: <slug>` (the bracket form counts too).
`<slug>` is the scenario name slugified (see `spec_engine.slugify`).

A test tag must follow a comment marker (`#`, `//`, `--`, `/*`, `*`, `<!--`, triple quotes) or use the
bracket form, must not be glued to a word (`myscenario: x`), and the slug must end the sentence (end of
line, `]`, `,`, `.`, `)`, a quote or a comment closer), so prose like `# the scenario: when the user ...`
is not a tag. A test tag for a slug shared by several changes counts for each of them, and a test tag is an
orphan only if no scenario in the main specs or any change has that slug.

A plan in `docs/superpowers/plans/` counts for a change only if it mentions the change id as a whole token;
its tags for scenarios of other changes or the main specs are ignored, unknown ones are orphans.
"""
from __future__ import annotations

import fnmatch
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .changes import STAGES, read_progress
from .config import ConfigError, load_config
from .diagnosis import SKIP_DIRS
from .epics import story_epic_ids
from .knowledge_checks import is_placeholder, problem_ids, table_rows
from .results import CheckResult, CheckStatus
from .spec_engine import Requirement, SpecReadError, get_engine

TASK_TAG_RE = re.compile(r"\[scenario:\s*([a-z0-9][a-z0-9-]*)\]")
# left boundary, slug, then a sentence end (never more words, never "_" or other word characters)
TEST_TAG_RE = re.compile(r"(?<![\w-])scenario:\s*([a-z0-9][a-z0-9-]*)(?=\s*(?:$|-->|\*/|[\],.)\"']))")
COMMENT_MARKERS = ("#", "//", "--", "/*", "*", "<!--", '"""', "'''")
TEST_FILE_PATTERNS = ("test_*", "*_test.*", "*.test.*", "*.spec.*")
PLANS_DIR = ("docs", "superpowers", "plans")
WALK_SKIP_DIRS = SKIP_DIRS | {".git", ".zavisha", "openspec"}
MAX_FILE_BYTES = 1_000_000
TASK_TEXT_CHARS = 80
MAX_LISTED_SKIPS = 10


@dataclass
class TraceRow:
    requirement: str
    scenario: str
    tasks: list[str]
    tests: list[str]
    orphan: bool = False  # True: a tag slug that matches no scenario (requirement is empty)


class TraceUnavailable(Exception):
    """The matrix cannot be built; `result` is the single CheckResult to report."""

    def __init__(self, result: CheckResult):
        super().__init__(result.message)
        self.result = result


def _read_lines(path: Path, skipped: list[str] | None = None) -> list[str]:
    """Lines of a text file; an unreadable, non-UTF-8 or oversized file is recorded in `skipped`."""
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise OSError("too large")
        return path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        if skipped is not None:
            skipped.append(path.as_posix())
        return []


def _rel(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _task_refs(root: Path, files: list[Path], skipped: list[str]) -> list[tuple[str, str]]:
    """(slug, 'file:line: task text') for every task tag in `files`."""
    refs = []
    for path in files:
        for number, line in enumerate(_read_lines(path, skipped), start=1):
            for slug in TASK_TAG_RE.findall(line):
                text = line.strip()[:TASK_TEXT_CHARS]
                refs.append((slug, f"{_rel(root, path)}:{number}: {text}"))
    return refs


def _test_tags(line: str) -> list[str]:
    """Slugs tagged on a test-file line: bracket form, or after a comment marker; never prose."""
    slugs = []
    for m in TEST_TAG_RE.finditer(line):
        before = line[:m.start()]
        if before.rstrip().endswith("[") or any(marker in before for marker in COMMENT_MARKERS):
            slugs.append(m.group(1))
    return slugs


def _is_test_file(name: str) -> bool:
    return any(fnmatch.fnmatch(name, pattern) for pattern in TEST_FILE_PATTERNS)


def _test_refs(root: Path, skipped: list[str]) -> list[tuple[str, str]]:
    """(slug, 'file:line') for every test tag in the repo's test files (vendor and Zavisha dirs skipped)."""
    refs = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in WALK_SKIP_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if not _is_test_file(name) or not path.is_file():
                continue
            for number, line in enumerate(_read_lines(path, skipped), start=1):
                for slug in _test_tags(line):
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


@dataclass
class _Built:
    rows: list[TraceRow]
    tasks_known: bool
    notes: list[CheckResult]  # trace.skipped / trace.tasks
    no_tasks_file: bool


def _mentions(text: str, change: str) -> bool:
    return re.search(r"(?<![A-Za-z0-9._-])" + re.escape(change) + r"(?![A-Za-z0-9._-])", text) is not None


def _build(root: Path, change: str | None) -> _Built:
    root = Path(root)
    engine, reqs = _scope(root, change)
    tasks_known = change is not None
    skipped: list[str] = []
    md_refs: list[tuple[str, str]] = []
    plan_refs: list[tuple[str, str]] = []
    no_tasks_file = False
    if tasks_known:
        tasks_md = engine.status_file(root, change).parent / "tasks.md"
        if tasks_md.is_file():
            md_refs = _task_refs(root, [tasks_md], skipped)
        else:
            no_tasks_file = True
        plans = [p for p in sorted(root.joinpath(*PLANS_DIR).glob("*.md")) if p.is_file()]
        counted = [p for p in plans if _mentions("\n".join(_read_lines(p, skipped)), change)]
        plan_refs = _task_refs(root, counted, [])
    test_refs = _test_refs(root, skipped)

    scope_slugs = {s.slug for r in reqs for s in r.scenarios}
    known = _all_slugs(root, engine, reqs)
    task_refs = md_refs + [(slug, t) for slug, t in plan_refs if slug in scope_slugs]
    rows = [TraceRow(r.name, s.slug,
                     [text for slug, text in task_refs if slug == s.slug],
                     [loc for slug, loc in test_refs if slug == s.slug])
            for r in reqs for s in r.scenarios]
    orphans: dict[str, TraceRow] = {}

    def orphan(slug: str) -> TraceRow:
        return orphans.setdefault(slug, TraceRow("", slug, [], [], orphan=True))

    for slug, text in md_refs:
        if slug not in scope_slugs:
            orphan(slug).tasks.append(text)
    for slug, text in plan_refs:
        if slug not in known:
            orphan(slug).tasks.append(text)
    for slug, loc in test_refs:
        if slug not in known:
            orphan(slug).tests.append(loc)

    notes = []
    if skipped:
        listed = ", ".join(skipped[:MAX_LISTED_SKIPS])
        more = f" and {len(skipped) - MAX_LISTED_SKIPS} more" if len(skipped) > MAX_LISTED_SKIPS else ""
        notes.append(CheckResult("trace.skipped", CheckStatus.UNVERIFIED,
                                 f"{len(skipped)} file(s) skipped (unreadable, not UTF-8 or over 1 MB): "
                                 f"{listed}{more}"))
    if no_tasks_file:
        notes.append(CheckResult("trace.tasks", CheckStatus.UNVERIFIED,
                                 f"no tasks.md for change '{change}', so tasks could not be checked"))
    return _Built(rows + [orphans[k] for k in sorted(orphans)], tasks_known, notes, no_tasks_file)


def build_matrix(root: Path, change: str | None) -> list[TraceRow]:
    """Matrix rows, one per scenario, then one orphan row (`orphan=True`) per unknown tag slug.

    `change=None` traces the main specs; tasks are then not read. Raises TraceUnavailable when no
    matrix can be built (no engine, unknown change, unreadable spec) and ValueError for an invalid change id.
    """
    return _build(root, change).rows


def _location(ref: str) -> str:
    return ref.split(": ", 1)[0]


def trace_checks(rows: list[TraceRow], tasks_known: bool = True) -> list[CheckResult]:
    """trace.scenario-has-task, trace.scenario-has-test, trace.duplicate-scenario, trace.orphan-tag.

    Warning: `tasks_known` defaults to True; pass False when no tasks were read (main specs), or the
    has-task check reports every scenario as failed. `run_trace` always passes it.
    """
    scenarios = [r for r in rows if not r.orphan]
    orphans = [r for r in rows if r.orphan]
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
        built = _build(root, change)
    except TraceUnavailable as exc:
        return [], [exc.result]
    except ValueError as exc:
        return [], [CheckResult("trace.change", CheckStatus.ERROR, str(exc))]
    results = trace_checks(built.rows, built.tasks_known)
    if built.no_tasks_file:
        results = [r for r in results if r.check_id != "trace.scenario-has-task"]
    return built.rows, results + built.notes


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
    """Latest `.zavisha/changes/<YYYYMMDD>-<change_id>` (optional `-N` suffix), or None.

    Ordered by date, then numeric suffix. Ambiguity: id `x` also matches the directory of a change
    whose id is `x-2`; use distinct ids.
    """
    base = Path(root) / ".zavisha" / "changes"
    if not base.is_dir():
        return None
    pattern = re.compile(r"(\d{8})-" + re.escape(change_id) + r"(?:-(\d+))?")
    found = []
    for p in base.iterdir():
        m = pattern.fullmatch(p.name)
        if m and p.is_dir():
            found.append(((m.group(1), int(m.group(2) or 1)), p))
    return max(found)[1] if found else None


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


# --- goal report: GOAL -> US -> AC -> scenario ---------------------------------------------------------

_GOAL_ID_RE = re.compile(r"\bGOAL-\d+\b")
_US_ID_RE = re.compile(r"\bUS-\d+\b")
_PROB_ID_RE = re.compile(r"\bPROB-\d+\b")
_THM_ID_RE = re.compile(r"\bTHM-\d+\b")
STORIES_DIR = ("knowledge", "analysis", "user-stories")


def _col(row, name: str) -> str:
    header = [h.strip().lower() for h in (row.header or [])]
    i = header.index(name) if name in header else -1
    return row.cells[i].strip() if 0 <= i < len(row.cells) else ""


@dataclass
class GoalRow:
    goal: str
    story: str
    criterion: str
    path: str
    scenarios: list[str] = field(default_factory=list)
    epic: str = ""
    coverage: dict[str, tuple[int, int]] = field(default_factory=dict)  # slug -> (tasks, tests)
    problem: str = ""  # `PROB-` ids the goal cites, joined with ", "


def _problem_themes(root: Path) -> dict[str, list[str]]:
    """`PROB-` id -> the `THM-` ids its Evidence cites, from `knowledge/analysis/problems/*.md`."""
    folder = root / "knowledge" / "analysis" / "problems"
    found: dict[str, list[str]] = {}
    for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        for row in table_rows(path, "problems"):
            pid = row.cells[0].strip() if row.cells else ""
            if _PROB_ID_RE.fullmatch(pid) and not is_placeholder(row):
                for t in _THM_ID_RE.findall(_col(row, "evidence")):
                    if t not in found.setdefault(pid, []):
                        found[pid].append(t)
    return found


def goal_rows(root: Path, scenario_slugs: list[str], matrix: list[TraceRow] | None = None) -> list[GoalRow]:
    """Upward trace from what the analysis already holds: problems of `knowledge/analysis/problems/`, goals of `knowledge/product.md`, the `Goal` column
    of the stories in `knowledge/analysis/user-stories/`, their criteria, and spec scenarios whose name
    starts with the criterion id (`Scenario: AC-001 ...`, as `stories.py scenarios` writes them).

    A goal no story cites gets a row with an empty story; a story citing no goal gets an empty goal. The
    epic is the first real `EP-` id of the story's `Epic` cell. With a `matrix`, each scenario also gets
    its number of distinct tasks and tests (union over the rows sharing the slug). The report adds no check: the analysis checks and the knowledge lint already judge these gaps.
    """
    root = Path(root)
    product = root / "knowledge" / "product.md"
    goal_cells = [r for r in table_rows(product, "goals") if not is_placeholder(r)] if product.is_file() else []
    goals = [r.cells[0].strip() for r in goal_cells]
    goal_problems = {r.cells[0].strip(): _PROB_ID_RE.findall(_col(r, "problem")) for r in goal_cells}
    cited_problems = {p for ids in goal_problems.values() for p in ids}
    loose_problems = [p for p in problem_ids(root / "knowledge") if p not in cited_problems]
    stories: list[tuple[str, list[str], list[tuple[str, str]], str]] = []
    for path in sorted(root.joinpath(*STORIES_DIR).glob("*.md")):
        criteria = table_rows(path, "acceptance-criteria")
        for s in table_rows(path, "stories"):
            sid = s.cells[0].strip()
            if not _US_ID_RE.fullmatch(sid):
                continue
            acs = [(c.cells[0].strip(), _col(c, "path")) for c in criteria
                   if sid in _US_ID_RE.findall(_col(c, "story"))]
            epic = (story_epic_ids(s) or [""])[0]
            stories.append((sid, _GOAL_ID_RE.findall(_col(s, "goal")), acs, epic))
    if not goals and not stories and not loose_problems:
        return []
    themes = _problem_themes(root)

    def with_themes(ids: str) -> str:
        return ", ".join(f"{p} ({', '.join(themes[p])})" if themes.get(p) else p
                         for p in (x.strip() for x in ids.split(",")) if p)

    def scen(ac: str) -> list[str]:
        return [slug for slug in scenario_slugs if re.match(rf"{re.escape(ac.lower())}(?:-|$)", slug)]

    def counts(slugs: list[str]) -> dict[str, tuple[int, int]]:
        if matrix is None:
            return {}
        out = {}
        for slug in slugs:
            mine = [r for r in matrix if r.scenario == slug and not r.orphan]
            out[slug] = (len({t for r in mine for t in r.tasks}), len({t for r in mine for t in r.tests}))
        return out

    def story_rows(goal: str, sid: str, acs: list[tuple[str, str]], epic: str) -> list[GoalRow]:
        made = [(ac, p, scen(ac)) for ac, p in acs]
        rows = [GoalRow(goal, sid, ac, p, found, epic, counts(found)) for ac, p, found in made]
        return rows or [GoalRow(goal, sid, "", "", epic=epic)]

    rows: list[GoalRow] = []
    for goal in goals:
        mine = [(sid, acs, epic) for sid, cited, acs, epic in stories if goal in cited]
        rows += [r for sid, acs, epic in mine for r in story_rows(goal, sid, acs, epic)] or [GoalRow(goal, "", "", "")]
        for r in rows:
            if r.goal == goal and not r.problem:
                r.problem = with_themes(", ".join(goal_problems.get(goal, [])))
    rows += [GoalRow("", "", "", "", problem=with_themes(p)) for p in loose_problems]
    for sid, cited, acs, epic in stories:
        if not [g for g in cited if g in goals]:
            rows += story_rows(", ".join(cited), sid, acs, epic)
    return rows


def format_goal_rows(rows: list[GoalRow]) -> str:
    lines = ["| problem | goal | epic | story | criterion | path | scenario |", "| --- | --- | --- | --- | --- | --- | --- |"]

    def scenario(r: GoalRow, slug: str) -> str:
        if slug not in r.coverage:
            return slug
        tasks, tests = r.coverage[slug]
        return f"{slug} (tasks {tasks}, tests {tests})"

    for r in rows:
        lines.append("| " + " | ".join((
            _cell(r.problem or "-"), _cell(r.goal or "(no goal)"), _cell(r.epic or "-"), _cell(r.story or "(no story)"),
            _cell(r.criterion or "-"), _cell(r.path or "-"),
            "<br>".join(_cell(scenario(r, s)) for s in r.scenarios) or "-")) + " |")
    return "\n".join(lines) + "\n"
