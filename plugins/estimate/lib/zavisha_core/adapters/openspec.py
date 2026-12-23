"""OpenSpec adapter, format pinned to @fission-ai/openspec 2.3.0.

Layout written by `openspec init` (schema spec-driven) and `openspec new change <id>`:

    openspec/config.yaml
    openspec/specs/<capability>/spec.md            main specs ("## Requirements")
    openspec/changes/<id>/.openspec.yaml           schema + created date
    openspec/changes/<id>/proposal.md, tasks.md, README.md, design.md (optional)
    openspec/changes/<id>/specs/<capability>/spec.md   deltas ("## ADDED Requirements", ...)
    openspec/changes/archive/<date>-<id>/          archived changes (not listed)

Inside a spec: `### Requirement: <name>`, the requirement text (SHALL/MUST), then one or more
`#### Scenario: <name>` blocks with `- **WHEN** ...` and `- **THEN** ...` lines. A capability path
may be nested (identity/user-auth), so spec files are found recursively.

Change ids are guarded (`_change_dir`): they must match CHANGE_ID_RE, contain no "..", and resolve
inside openspec/changes. `/zavisha:approve` acts on `status_file`, so this is a security boundary.

Status file decision: `openspec validate <change> --strict` 2.3.0 accepts YAML frontmatter at the
top of proposal.md (verified: the change stays valid with `status`/`version` frontmatter), so
`/zavisha:approve` acts on `openspec/changes/<id>/proposal.md` directly.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

from ..results import CheckResult, CheckStatus
from ..spec_engine import Requirement, Scenario, SpecReadError, run_bounded, slugify, structural_checks

PACKAGE = "@fission-ai/openspec"
PINNED_VERSION = "2.3.0"
TIMEOUT_S = 120
ROOT_DIR = "openspec"
CHANGES_DIR = "changes"
SPECS_DIR = "specs"
ARCHIVE_DIR = "archive"
SPEC_FILE = "spec.md"
STATUS_FILE = "proposal.md"
MAIN_SECTIONS = ("Requirements",)
DELTA_SECTIONS = ("ADDED Requirements", "MODIFIED Requirements")  # REMOVED/RENAMED carry no scenarios
CHANGE_ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")  # always used with fullmatch

_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
_REQUIREMENT_RE = re.compile(r"^Requirement:\s*(.+)$")
_SCENARIO_RE = re.compile(r"^Scenario:\s*(.+)$")
_WHEN_RE = re.compile(r"^\s*[-*]\s*(\*\*)?WHEN\b")
_THEN_RE = re.compile(r"^\s*[-*]\s*(\*\*)?THEN\b")
_NORMATIVE_RE = re.compile(r"\b(SHALL|MUST)\b")
_EXCERPT_CHARS = 600


def _read_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise SpecReadError(path, f"not UTF-8 ({exc.reason})") from None
    except OSError as exc:
        raise SpecReadError(path, exc.strerror or str(exc)) from None


def _parse_spec(path: Path, sections: tuple[str, ...]) -> list[Requirement]:
    reqs: list[Requirement] = []
    texts: list[list[str]] = []
    in_section = False
    fence: str | None = None      # opening fence marker while inside a fenced block
    req: Requirement | None = None
    block = "none"                # what the current line belongs to: text | scenario | none
    for number, line in enumerate(_read_lines(path), start=1):
        if fence is not None:
            m = _FENCE_RE.match(line)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line[m.end():].strip():
                fence = None
            continue
        if m := _FENCE_RE.match(line):
            fence = m.group(1)
            continue
        if m := _HEADING_RE.match(line):
            level, title = len(m.group(1)), m.group(2)
            if level <= 2:
                in_section, req, block = level == 2 and title in sections, None, "none"
            elif not in_section:
                continue
            elif level == 3:
                req, block = None, "none"
                if r := _REQUIREMENT_RE.match(title):
                    req = Requirement(r.group(1), slugify(r.group(1)), False, [], path, number)
                    reqs.append(req)
                    texts.append([])
                    block = "text"
            elif req is not None and (s := _SCENARIO_RE.match(title)):
                req.scenarios.append(Scenario(s.group(1), slugify(s.group(1)), False, False))
                block = "scenario"
            else:
                block = "none"    # any other heading ends the current scenario / requirement text
            continue
        if req is None:
            continue
        if block == "text":
            texts[-1].append(line)
        elif block == "scenario":
            scenario = req.scenarios[-1]
            scenario.when |= bool(_WHEN_RE.match(line))
            scenario.then |= bool(_THEN_RE.match(line))
    for r, text in zip(reqs, texts):
        r.normative = bool(_NORMATIVE_RE.search("\n".join(text)))
    return reqs


def _excerpt(proc: subprocess.CompletedProcess) -> str:
    text = "\n".join(s.strip() for s in (proc.stderr, proc.stdout) if s and s.strip())
    text = " ".join(text.split())
    return text[:_EXCERPT_CHARS] + ("..." if len(text) > _EXCERPT_CHARS else "") if text else "no output"


def _valid_id(change: str) -> bool:
    return (isinstance(change, str) and bool(CHANGE_ID_RE.fullmatch(change)) and ".." not in change
            and change != ARCHIVE_DIR)


def _change_dir(root: Path, change: str) -> Path:
    """Directory of `change`; ValueError unless the id is valid and stays inside openspec/changes."""
    changes_dir = Path(root) / ROOT_DIR / CHANGES_DIR
    if not _valid_id(change):
        raise ValueError(f"invalid change id {change!r}: expected {CHANGE_ID_RE.pattern} without '..'")
    target = changes_dir / change
    if not target.resolve().is_relative_to(changes_dir.resolve()):
        raise ValueError(f"change id {change!r} resolves outside {changes_dir.as_posix()}")
    return target


class OpenSpecEngine:
    name = "openspec"
    pinned_version = PINNED_VERSION

    def detect(self, root: Path) -> bool:
        base = Path(root) / ROOT_DIR
        return base.is_dir() and any(
            p.exists() for p in (base / "config.yaml", base / SPECS_DIR, base / CHANGES_DIR))

    def changes(self, root: Path) -> list[str]:
        changes_dir = Path(root) / ROOT_DIR / CHANGES_DIR
        if not changes_dir.is_dir():
            return []
        found = []
        for p in changes_dir.iterdir():
            if not p.is_dir() or not _valid_id(p.name):
                continue
            try:
                _change_dir(root, p.name)
            except ValueError:
                continue      # e.g. a symlink pointing outside openspec/changes
            found.append(p.name)
        return sorted(found)

    def requirements(self, root: Path, change: str | None) -> list[Requirement]:
        base = Path(root) / ROOT_DIR
        if change is None:
            specs, sections = base / SPECS_DIR, MAIN_SECTIONS
        else:
            specs, sections = _change_dir(root, change) / SPECS_DIR, DELTA_SECTIONS
        if not specs.is_dir():
            return []
        return [r for path in sorted(specs.rglob(SPEC_FILE)) for r in _parse_spec(path, sections)]

    def status_file(self, root: Path, change: str) -> Path:
        return _change_dir(root, change) / STATUS_FILE

    def validate(self, root: Path, change: str, which: Callable[[str], str | None] = shutil.which,
                 run: Callable[..., subprocess.CompletedProcess] = run_bounded) -> list[CheckResult]:
        root = Path(root)
        changes_dir = (root / ROOT_DIR / CHANGES_DIR).as_posix()
        try:
            _change_dir(root, change)
        except ValueError as exc:
            return [CheckResult("spec.change", CheckStatus.ERROR, str(exc), changes_dir)]
        if change not in self.changes(root):
            return [CheckResult("spec.change", CheckStatus.ERROR, f"change '{change}' not found", changes_dir)]
        try:
            reqs = self.requirements(root, change)
        except SpecReadError as exc:
            return [CheckResult("spec.read", CheckStatus.ERROR, str(exc), exc.path.as_posix())]
        return structural_checks(reqs) + [self._engine_validate(root, change, which, run)]

    def _engine_validate(self, root: Path, change: str, which, run) -> CheckResult:
        check_id = "spec.engine-validate"
        # --no-interactive: documented 2.3.0 flag; prevents prompts in a captured subprocess.
        args = ["validate", change, "--strict", "--no-interactive"]
        if local := which("openspec"):
            cmd = [local, *args]
        elif npx := which("npx"):
            cmd = [npx, "--yes", f"{PACKAGE}@{PINNED_VERSION}", *args]
        else:
            return CheckResult(check_id, CheckStatus.UNVERIFIED,
                               f"neither openspec nor npx found; install Node.js, then run: "
                               f"npm install -g {PACKAGE}@{PINNED_VERSION}")
        shown = " ".join([Path(cmd[0]).stem, *cmd[1:]])
        env = {**os.environ, "OPENSPEC_TELEMETRY": "0", "DO_NOT_TRACK": "1", "NO_COLOR": "1"}
        try:
            proc = run(cmd, cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=TIMEOUT_S, env=env)
        except subprocess.TimeoutExpired:
            # No verdict from the engine (often a slow first npx download): never a pass, not a spec defect.
            return CheckResult(check_id, CheckStatus.UNVERIFIED, f"`{shown}` timed out after {TIMEOUT_S} s")
        except OSError as exc:
            return CheckResult(check_id, CheckStatus.UNVERIFIED, f"could not run `{shown}`: {exc}")
        if proc.returncode == 0:
            return CheckResult(check_id, CheckStatus.PASSED, f"`{shown}` reports the change valid")
        return CheckResult(check_id, CheckStatus.FAILED,
                           f"`{shown}` exited with {proc.returncode}: {_excerpt(proc)}")
