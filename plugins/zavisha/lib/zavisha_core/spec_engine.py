"""Spec engine abstraction: the stage contract every engine adapter fulfils.

An engine (OpenSpec now, Spec Kit planned in plan 04) owns the on-disk format of specs and
changes. Zavisha only needs to detect it, list changes, read requirements with their
scenarios, validate a change and know which file carries the change's approval status.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol

from .results import CheckResult, CheckStatus

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(text: str) -> str:
    """Lowercase; every run of characters outside [a-z0-9] becomes one '-'; no leading/trailing '-'."""
    return _SLUG_RE.sub("-", text.lower()).strip("-")


@dataclass
class Scenario:
    name: str
    slug: str
    when: bool
    then: bool


@dataclass
class Requirement:
    name: str
    slug: str
    normative: bool
    scenarios: list[Scenario]
    source: Path
    line: int


class SpecEngine(Protocol):
    name: str
    pinned_version: str

    def detect(self, root: Path) -> bool: ...

    def changes(self, root: Path) -> list[str]: ...

    def requirements(self, root: Path, change: str | None) -> list[Requirement]:
        """Requirements of `change`, or of the main specs when `change` is None."""
        ...

    def validate(self, root: Path, change: str, which: Callable[[str], str | None] = shutil.which,
                 run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> list[CheckResult]: ...

    def status_file(self, root: Path, change: str) -> Path:
        """The file `/zavisha:approve` acts on for this change (may not exist yet)."""
        ...


def _where(req: Requirement) -> str:
    return f"{req.source.as_posix()}:{req.line}"


def structural_checks(requirements: list[Requirement]) -> list[CheckResult]:
    """Engine-neutral checks: spec.requirement-has-scenario, spec.normative, spec.scenario-when-then."""
    ids = ("spec.requirement-has-scenario", "spec.normative", "spec.scenario-when-then")
    if not requirements:
        return [CheckResult(i, CheckStatus.SKIPPED, "no requirements found") for i in ids]
    results: list[CheckResult] = []
    no_scenario = [r for r in requirements if not r.scenarios]
    results += [CheckResult(ids[0], CheckStatus.FAILED, f"requirement '{r.name}' has no scenario", _where(r))
                for r in no_scenario]
    if not no_scenario:
        results.append(CheckResult(ids[0], CheckStatus.PASSED, f"all {len(requirements)} requirements have a scenario"))
    vague = [r for r in requirements if not r.normative]
    results += [CheckResult(ids[1], CheckStatus.FAILED, f"requirement '{r.name}' has no SHALL or MUST", _where(r))
                for r in vague]
    if not vague:
        results.append(CheckResult(ids[1], CheckStatus.PASSED, "every requirement states SHALL or MUST"))
    incomplete = [(r, s) for r in requirements for s in r.scenarios if not (s.when and s.then)]
    for r, s in incomplete:
        missing = " and ".join(k for k, ok in (("WHEN", s.when), ("THEN", s.then)) if not ok)
        results.append(CheckResult(ids[2], CheckStatus.FAILED,
                                   f"scenario '{s.name}' of requirement '{r.name}' lacks {missing}", _where(r)))
    if not incomplete:
        results.append(CheckResult(ids[2], CheckStatus.PASSED, "every scenario has WHEN and THEN"))
    return results


def get_engine(name: str) -> SpecEngine:
    """Adapter for the `spec_engine` value of .zavisha/config.yml."""
    if name == "openspec":
        from .adapters.openspec import OpenSpecEngine
        return OpenSpecEngine()
    if name == "speckit":
        raise NotImplementedError("spec engine 'speckit' is planned in plan 04")
    raise ValueError(f"unknown spec engine: {name!r} (expected 'openspec' or 'speckit')")
