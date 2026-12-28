"""Change records (.zavisha/changes/<date>-<slug>/), progress log and model choice per stage."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from .config import WorkshopConfig, project_language
from .i18n import localize_template
from .profiles import escalate
from .results import CheckResult, CheckStatus
from .spec_engine import slugify

WAYS = ("team", "explore", "full")
STAGES = ("explore", "specify", "plan", "build", "review")
REVIEW_AFTER_DAYS = 182  # review_by of a new change record: about six months after it was created

_WAY_STAGES = {
    "team": ("specify", "plan", "build", "review"),
    "explore": ("explore",),
    "full": STAGES,
}
_STAGE_TIER = {"explore": "explore", "specify": "specify", "plan": "specify", "build": "build",
               "review": "review_task"}
# at most 3 fix rounds: rounds 1-2 on the stage tier, round 3 (after 2 failures) one tier up
_ESCALATE_AFTER = 2
_WAY_BLOCK = re.compile(r"<!-- way:(\w+) -->\n(.*?)<!-- /way -->\n", re.DOTALL)
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")
# every code point str.splitlines() splits on
_LINE_BREAKS = re.compile("[\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029|]")
_PROGRESS_LINE = re.compile(
    r"^- (?P<time>.+?) \| stage: (?P<stage>.*?) \| task: (?P<task>.*?) \| model: (?P<model>.*?) "
    r"\| result: (?P<result>.*)$"
)


def _template_path() -> Path:
    """change.md template: plugins/zavisha/templates/change (vendored lib: <plugin>/templates/change)."""
    here = Path(__file__).resolve()
    for base in (here.parents[2], here.parents[2] / "plugins" / "zavisha"):
        candidate = base / "templates" / "change" / "change.md"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("change.md template not found")


PHASE_FILES = ("dor.md", "dod.md")  # Definition of Ready / Done of a phased change (AI-First, AI-Assist)


def write_phase_files(change_dir: Path, template_dir: Path | None = None) -> list[Path]:
    """Write `dor.md` and `dod.md` into a change directory, in the project's content language. A file already there
    is kept (never overwritten). Returns the files written. Raises ValueError for a directory without change.md."""
    change_dir = Path(change_dir)
    if not (change_dir / "change.md").is_file():
        raise ValueError(f"'{change_dir}' is not a change directory (no change.md)")
    template_dir = Path(template_dir) if template_dir else _template_path().parent
    lang = project_language(change_dir)
    written = []
    for name in PHASE_FILES:
        target = change_dir / name
        if target.exists():
            continue
        text = localize_template((template_dir / name).read_text(encoding="utf-8"), lang)
        target.write_text(text, encoding="utf-8", newline="\n")
        written.append(target)
    return written


def _render(template: str, values: dict[str, str], way: str) -> str:
    text = _WAY_BLOCK.sub(lambda m: m.group(2) if m.group(1) == way else "", template)
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), text)


def new_change(root: Path, title: str, way: str, now: datetime, template: Path | None = None) -> Path:
    """Create .zavisha/changes/<YYYYMMDD>-<slug>/ with change.md and an empty progress.md."""
    if way not in WAYS:
        raise ValueError(f"unknown way '{way}'; expected one of {list(WAYS)}")
    slug = slugify(title)
    if not slug:
        raise ValueError("title has no letters or digits to build a name from")
    base = Path(root) / ".zavisha" / "changes"
    stem = f"{now:%Y%m%d}-{slug}"
    directory, n = base / stem, 1
    while directory.exists():
        n += 1
        directory = base / f"{stem}-{n}"
    text = _render(
        (template or _template_path()).read_text(encoding="utf-8"),
        {
            "title": json.dumps(title, ensure_ascii=False),
            "way": way,
            "created": now.replace(microsecond=0).isoformat(),
            "date": now.date().isoformat(),
            "review_by": (now.date() + timedelta(days=REVIEW_AFTER_DAYS)).isoformat(),
            "stages": "[" + ", ".join(_WAY_STAGES[way]) + "]",
        },
        way,
    )
    text = localize_template(text, project_language(root))
    directory.mkdir(parents=True)
    (directory / "change.md").write_text(text, encoding="utf-8", newline="\n")
    (directory / "progress.md").write_text("", encoding="utf-8", newline="\n")
    return directory


def _one_line(value: str) -> str:
    return _LINE_BREAKS.sub(" ", value)


def log_progress(change_dir: Path, stage: str, task: str, model: str, result: str, now: datetime) -> None:
    """Append one line to progress.md; task and result are flattened to a single line."""
    change_dir = Path(change_dir)
    if not (change_dir / "change.md").is_file():
        raise ValueError(f"'{change_dir}' is not a change directory (no change.md)")
    if stage not in STAGES:
        raise ValueError(f"unknown stage '{stage}'; expected one of {list(STAGES)}")
    line = (f"- {now.replace(microsecond=0).isoformat()} | stage: {stage} | task: {_one_line(task)} "
            f"| model: {_one_line(model)} | result: {_one_line(result)}\n")
    with (Path(change_dir) / "progress.md").open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(line)


def read_progress(change_dir: Path) -> list[dict]:
    """Parsed progress lines (keys time, stage, task, model, result); unparseable lines are skipped."""
    path = Path(change_dir) / "progress.md"
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        m = _PROGRESS_LINE.match(line)
        if m:
            rows.append(m.groupdict())
    return rows


def model_for(cfg: WorkshopConfig, stage: str, mechanical: bool = False, failed_rounds: int = 0,
              final: bool = False) -> str:
    """Model for a stage per the configured tiers; escalated one tier once 2 rounds have failed
    (round 3 is the last; after it the human takes over)."""
    if stage not in STAGES:
        raise ValueError(f"unknown stage '{stage}'; expected one of {list(STAGES)}")
    if stage == "build" and mechanical:
        tier = "build_mechanical"
    elif stage == "review" and final:
        tier = "review_final"
    else:
        tier = _STAGE_TIER[stage]
    model = cfg.model_tiers[tier]
    return escalate(model) if failed_rounds >= _ESCALATE_AFTER else model

PROBLEM_GOAL_SECTION = "problem-and-goal"
_PG_LABEL = re.compile(r"^[ \t>*\-]*\**(Problem|Goal|Stated solution|Go on without analysis)\**:\**[ \t]*(.*)$", re.M)
_PG_ID = re.compile(r"\b(?:PROB|GOAL)-\d+\b")
_PG_PLACEHOLDER = re.compile(r"^<.*>$")


def check_problem_goal(art) -> list[CheckResult]:
    """`change.problem-goal` on a change record (`Artifact`): the section `problem-and-goal` states the problem
    and the goal. Missing section (a record made before 1.16.0): skipped. `Problem:` or `Goal:` empty or still
    a template placeholder: failed. Way `explore` or `full` with no `PROB-`/`GOAL-` id in the section:
    unverified, also when the user decided to go on without analysis. Otherwise passed."""
    location = str(art.path)
    body = art.sections.get(PROBLEM_GOAL_SECTION)
    if body is None:
        return [CheckResult("change.problem-goal", CheckStatus.SKIPPED,
                            "no problem-and-goal section (a change record made before 1.16.0)", location)]
    values: dict[str, str] = {}
    for m in _PG_LABEL.finditer(body):
        values.setdefault(m.group(1), m.group(2).strip().strip("*").strip())
    empty = [label for label in ("Problem", "Goal")
             if not values.get(label) or _PG_PLACEHOLDER.match(values[label])]
    if empty:
        return [CheckResult("change.problem-goal", CheckStatus.FAILED,
                            f"{' and '.join(empty)} not stated: write whose problem it is and the goal it serves "
                            "(cite a PROB-/GOAL- id, a source or ASSUMPTION)", location)]
    way = str(art.meta.get("way", "")).strip()
    if way in ("explore", "full") and not _PG_ID.search(body):
        note = (" The user decided to go on without analysis (Go on without analysis: "
                f"{values['Go on without analysis']})." if values.get("Go on without analysis") else "")
        return [CheckResult("change.problem-goal", CheckStatus.UNVERIFIED,
                            f"way {way}: the problem and goal cite no PROB- or GOAL- id from knowledge/; run "
                            f"/analyst:problem-frame or record the decision to go on.{note}", location)]
    return [CheckResult("change.problem-goal", CheckStatus.PASSED, "problem and goal are stated", location)]