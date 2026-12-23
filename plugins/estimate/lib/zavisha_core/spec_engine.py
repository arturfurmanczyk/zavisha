"""Spec engine abstraction: the stage contract every engine adapter fulfils.

An engine (OpenSpec or Spec Kit) owns the on-disk format of specs and
changes. Zavisha only needs to detect it, list changes, read requirements with their
scenarios, validate a change and know which file carries the change's approval status.
"""
from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol

from .results import CheckResult, CheckStatus
from .textutil import fold_diacritics

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_DRAIN_TIMEOUT_S = 5


class SpecReadError(ValueError):
    """A spec file exists but cannot be read (I/O error or not UTF-8)."""

    def __init__(self, path: Path, reason: str):
        super().__init__(f"cannot read {path.as_posix()}: {reason}")
        self.path = path


def _kill_tree(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=_DRAIN_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.kill()
    except OSError:
        pass


def run_bounded(cmd: list[str], *, timeout: float, cwd: Path | None = None, env: dict[str, str] | None = None,
                input: str | None = None, **_ignored) -> subprocess.CompletedProcess:
    """Run `cmd` and return within roughly `timeout` seconds even if grandchildren hold its pipes.

    The child gets its own process group/session. On timeout the whole tree is killed
    (`taskkill /T /F` on Windows, `killpg` elsewhere), the pipes are drained for at most a few
    seconds, and `subprocess.TimeoutExpired` is raised. `input` (text) is written to stdin, otherwise
    stdin is closed. Other `subprocess.run`-style keyword arguments are accepted and ignored so it can
    stand in for it; output is always captured as UTF-8 text.
    """
    flags: dict = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
                   else {"start_new_session": True})
    stdin = subprocess.DEVNULL if input is None else subprocess.PIPE
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace", **flags)
    try:
        try:
            out, err = proc.communicate(input, timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)
            try:
                proc.communicate(timeout=_DRAIN_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                pass
            raise subprocess.TimeoutExpired(cmd, timeout) from None
        except BaseException:  # KeyboardInterrupt and friends: never leave the tree running
            _kill_tree(proc)
            raise
        return subprocess.CompletedProcess(cmd, proc.returncode, out, err)
    finally:
        _reap(proc)


def _reap(proc: subprocess.Popen) -> None:
    """Close our pipe ends and reap the child, bounded, even if kill or drain failed."""
    for name in ("stdout", "stderr"):
        stream = getattr(proc, name)
        # On Windows communicate() reads in daemon threads that close the pipe themselves at EOF;
        # closing it under a live reader would block on the buffer lock, so leave it to the thread.
        reader = getattr(proc, f"{name}_thread", None)
        if stream is None or (reader is not None and reader.is_alive()):
            continue
        try:
            stream.close()
        except OSError:
            pass
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=_DRAIN_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        pass


def slugify(text: str) -> str:
    """Fold diacritics, lowercase; every run of characters outside [a-z0-9] becomes one '-'; no edge '-'."""
    return _SLUG_RE.sub("-", fold_diacritics(text).lower()).strip("-")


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
    # Optional (first, last) 1-based line ranges the forbidden-term scan covers instead of the default
    # window (heading to next level 1-3 heading). Spec Kit sets it: the FR row plus its linked scenarios.
    scan: list[tuple[int, int]] = field(default_factory=list)


class SpecEngine(Protocol):
    name: str
    pinned_version: str

    def detect(self, root: Path) -> bool: ...

    def changes(self, root: Path) -> list[str]: ...

    def requirements(self, root: Path, change: str | None) -> list[Requirement]:
        """Requirements of `change`, or of the main specs when `change` is None.

        Raises ValueError for an invalid change id and SpecReadError for an unreadable spec file.
        """
        ...

    def validate(self, root: Path, change: str, which: Callable[[str], str | None] = shutil.which,
                 run: Callable[..., subprocess.CompletedProcess] = run_bounded) -> list[CheckResult]:
        """Never raises for bad input: an invalid change or unreadable spec is an `error` result."""
        ...

    def status_file(self, root: Path, change: str) -> Path:
        """The file `/zavisha:approve` acts on for this change (may not exist yet).

        Raises ValueError for an invalid change id (path traversal guard).
        """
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
        from .adapters.speckit import SpecKitEngine
        return SpecKitEngine()
    raise ValueError(f"unknown spec engine: {name!r} (expected 'openspec' or 'speckit')")
