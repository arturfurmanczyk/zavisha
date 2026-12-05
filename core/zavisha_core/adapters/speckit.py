"""Spec Kit adapter, format pinned to github/spec-kit v1.4.8.

Layout written by `specify init` and the `/speckit.specify` command:

    .specify/memory/constitution.md
    specs/<NNN-slug>/spec.md       the feature spec (spec-template.md)
    specs/<NNN-slug>/plan.md, tasks.md   optional; Zavisha never asks for `/speckit.tasks`

Inside spec.md (templates/spec-template.md at v1.4.8):

    ## User Scenarios & Testing *(mandatory)*
    ### User Story 1 - <title> (Priority: P1)
    1. **Given** <state>, **When** <action>, **Then** <outcome>
    ## Requirements *(mandatory)*
    ### Functional Requirements
    - **FR-001**: System MUST <capability>

Spec Kit does not tie a scenario to a requirement. Zavisha does: a scenario belongs to the
requirement `FR-NNN` when the scenario line, or the heading of its user story, mentions that id.
The `specify` stage of /zavisha:start writes the link as `(FR-NNN, ...)` in the story heading.

Change ids are guarded (`_change_dir`): they must match CHANGE_ID_RE, contain no "..", and resolve
inside specs/. `/zavisha:approve` acts on `status_file`, so this is a security boundary.

Status file decision: Spec Kit has no spec validator, so YAML frontmatter at the top of spec.md
cannot upset it; `/zavisha:approve` acts on `specs/<id>/spec.md` directly. The parser skips the
frontmatter.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

from ..markdown_scan import FenceTracker
from ..results import CheckResult, CheckStatus
from ..spec_engine import Requirement, Scenario, SpecReadError, run_bounded, slugify, structural_checks

PACKAGE = "specify-cli"
# Git tag of the release (`uv tool install specify-cli --from git+https://github.com/github/spec-kit.git@v1.4.8`).
# Keeps the leading "v": strip it before comparing with the bare number `specify version` prints.
PINNED_VERSION = "v1.4.8"
ROOT_DIR = ".specify"
SPECS_DIR = "specs"
SPEC_FILE = "spec.md"
CHANGE_ID_RE = re.compile(r"[0-9]{3}-[a-z0-9][a-z0-9-]*")  # always used with fullmatch

_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
_ANNOTATION_RE = re.compile(r"\s*\*\(.*?\)\*\s*$")      # "*(mandatory)*"
_FR_ID_RE = re.compile(r"\bFR-\d{3,}\b")
_FR_LINE_RE = re.compile(r"^\s*[-*]\s+\*\*(FR-\d{3,}):?\*\*:?\s*(.*)$")
_ITEM_RE = re.compile(r"^\s{0,6}\d+[.)]\s+(.*)$")
_GIVEN_RE = re.compile(r"\*\*Given\*\*")
_WHEN_RE = re.compile(r"\*\*When\*\*")
_THEN_RE = re.compile(r"\*\*Then\*\*")
_NORMATIVE_RE = re.compile(r"\b(SHALL|MUST)\b")
_SCENARIOS_TITLE = "User Scenarios & Testing"
_REQUIREMENTS_TITLE = "Requirements"
_FR_TITLE = "Functional Requirements"
_NAME_CHARS = 80


def _read_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise SpecReadError(path, f"not UTF-8 ({exc.reason})") from None
    except OSError as exc:
        raise SpecReadError(path, exc.strerror or str(exc)) from None


def _body_start(lines: list[str]) -> int:
    """Index of the first line after a leading YAML frontmatter block (0 when there is none)."""
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return i + 1
    return 0


def _parse_spec(path: Path) -> list[Requirement]:
    lines = _read_lines(path)
    fence = FenceTracker()
    section = ""                  # "scenarios" | "requirements" | ""
    in_fr = False                 # inside "### Functional Requirements"
    story_frs: set[str] = set()   # FR ids named in the heading of the current user story
    reqs: list[Requirement] = []
    texts: list[list[str]] = []
    scenarios: list[tuple[Scenario, set[str]]] = []
    ranges: dict[int, list[int]] = {}      # id(scenario) -> [first, last] line (1-based)
    fr_ranges: list[list[int]] = []        # per requirement: [first, last] line
    item: tuple[Scenario, set[str]] | None = None
    for number in range(_body_start(lines), len(lines)):
        line = lines[number]
        if fence.skip(line):
            continue
        if m := _HEADING_RE.match(line):
            level, title = len(m.group(1)), _ANNOTATION_RE.sub("", m.group(2)).strip()
            item = None
            if level <= 2:
                section = ("scenarios" if level == 2 and title == _SCENARIOS_TITLE else
                           "requirements" if level == 2 and title == _REQUIREMENTS_TITLE else "")
                in_fr, story_frs = False, set()
            elif level == 3:
                in_fr = section == "requirements" and title == _FR_TITLE
                story_frs = set(_FR_ID_RE.findall(title)) if section == "scenarios" else set()
            continue
        if section == "scenarios":
            if m := _ITEM_RE.match(line):
                text = m.group(1)
                if _GIVEN_RE.search(text) or _WHEN_RE.search(text) or _THEN_RE.search(text):
                    name = " ".join(text.replace("**", "").split())[:_NAME_CHARS]
                    scenario = Scenario(name, slugify(name), False, False)
                    item = (scenario, set(story_frs))
                    scenarios.append(item)
                    ranges[id(scenario)] = [number + 1, number + 1]
                else:
                    item = None
            elif item is None or not line.strip():
                if not line.strip():
                    item = None
                continue
            else:
                text = line                       # continuation line of the current scenario
            if item is not None:
                scenario, refs = item
                ranges[id(scenario)][1] = number + 1
                scenario.when |= bool(_WHEN_RE.search(text))
                scenario.then |= bool(_THEN_RE.search(text))
                refs.update(_FR_ID_RE.findall(text))
        elif in_fr:
            if m := _FR_LINE_RE.match(line):
                reqs.append(Requirement(m.group(1), slugify(m.group(1)), False, [], path, number + 1))
                texts.append([m.group(2)])
                fr_ranges.append([number + 1, number + 1])
            elif reqs and line.strip() and not line.lstrip().startswith(("-", "*")):
                texts[-1].append(line)            # wrapped continuation of the requirement text
                fr_ranges[-1][1] = number + 1
    for r, text, fr_range in zip(reqs, texts, fr_ranges):
        r.normative = bool(_NORMATIVE_RE.search("\n".join(text)))
        r.scenarios = [s for s, refs in scenarios if r.name in refs]
        r.scan = [(fr_range[0], fr_range[1])] + [tuple(ranges[id(s)]) for s in r.scenarios]
    return reqs


def _valid_id(change: str) -> bool:
    return isinstance(change, str) and bool(CHANGE_ID_RE.fullmatch(change)) and ".." not in change


def _change_dir(root: Path, change: str) -> Path:
    """Directory of `change`; ValueError unless the id is valid and stays inside specs/."""
    specs_dir = Path(root) / SPECS_DIR
    if not _valid_id(change):
        raise ValueError(f"invalid change id {change!r}: expected {CHANGE_ID_RE.pattern} without '..'")
    target = specs_dir / change
    if not target.resolve().is_relative_to(specs_dir.resolve()):
        raise ValueError(f"change id {change!r} resolves outside {specs_dir.as_posix()}")
    return target


class SpecKitEngine:
    name = "speckit"
    pinned_version = PINNED_VERSION

    def detect(self, root: Path) -> bool:
        return (Path(root) / ROOT_DIR).is_dir()

    def changes(self, root: Path) -> list[str]:
        specs_dir = Path(root) / SPECS_DIR
        if not specs_dir.is_dir():
            return []
        found = []
        for p in specs_dir.iterdir():
            if not p.is_dir() or not _valid_id(p.name):
                continue
            try:
                _change_dir(root, p.name)
            except ValueError:
                continue      # e.g. a symlink pointing outside specs/
            found.append(p.name)
        return sorted(found)

    def requirements(self, root: Path, change: str | None) -> list[Requirement]:
        if change is None:      # Spec Kit has no separate main specs: all features together
            return [r for c in self.changes(root) for r in self.requirements(root, c)]
        spec = _change_dir(root, change) / SPEC_FILE
        return _parse_spec(spec) if spec.is_file() else []

    def status_file(self, root: Path, change: str) -> Path:
        return _change_dir(root, change) / SPEC_FILE

    def validate(self, root: Path, change: str, which: Callable[[str], str | None] = shutil.which,
                 run: Callable[..., subprocess.CompletedProcess] = run_bounded) -> list[CheckResult]:
        root = Path(root)
        specs_dir = (root / SPECS_DIR).as_posix()
        try:
            _change_dir(root, change)
        except ValueError as exc:
            return [CheckResult("spec.change", CheckStatus.ERROR, str(exc), specs_dir)]
        if change not in self.changes(root):
            return [CheckResult("spec.change", CheckStatus.ERROR, f"change '{change}' not found", specs_dir)]
        try:
            reqs = self.requirements(root, change)
        except SpecReadError as exc:
            return [CheckResult("spec.read", CheckStatus.ERROR, str(exc), exc.path.as_posix())]
        return structural_checks(reqs) + [CheckResult(
            "spec.engine-validate", CheckStatus.SKIPPED, "Spec Kit has no spec validator; structural checks only")]
