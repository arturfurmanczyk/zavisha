"""Consequence flag register of a project (knowledge/analysis/flags.md).

Consequences of a change (law, security, money, integration, irreversible steps) are recorded while work goes on
as `FLAG-NNN` rows. Only this module writes the register. It keeps its template layout: a new row is appended to
the end of its table, a status change rewrites one row, the rest of the file is kept. Placeholder rows of the
template (first cell literally `FLAG-NNN`) are dropped when the first real row is appended. A malformed register
is an error, never silently skipped. Every writing function holds an exclusive lock on
`.zavisha/state/flags.lock` of the project around reading, choosing the id and writing.
"""
from __future__ import annotations

import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterator, Sequence

from . import chain
from .analysis_spec import ARTIFACTS, _result, create_artifact, next_id
from .chain import _atomic_write, _cell, _lines, _table_span
from .knowledge_checks import _split_row, collect_ids
from .results import CheckResult, CheckStatus

AREAS = ("law", "security", "money", "integration", "irreversible")
UNRESOLVED = ("open", "handed-over")
DECISIONS = ("not-applicable", "addressed", "handed-over", "accepted")
LOOK_STAGES = ("analysis", "explore", "specify", "plan", "build", "review")

NOTHING_SEEN = "nothing seen"
CANNOT_TELL = "cannot tell"
LOCK_SECONDS = 10.0
_FLAG_RE = re.compile(r"^FLAG-\d+$")
_ADDRESS_RE = re.compile(r"^(REQ|NFR|RULE)-\d+$")
_PLACEHOLDER = "FLAG-NNN"
_COLUMNS = {"flags": 7, "decisions": 6, "coverage": 6}


class RegisterError(Exception):
    """The register file is unusable; carries the `flags.register` error result."""

    def __init__(self, message: str, location: Path | str | None = None) -> None:
        super().__init__(message)
        self.result = _result("flags.register", CheckStatus.ERROR, message, location)


class _Refused(Exception):
    """The input is invalid; nothing is written."""


@dataclass(frozen=True)
class Flag:
    id: str
    area: str
    fact: str
    source: str
    found_by: str
    changes: tuple[str, ...]
    status: str
    line: int


@dataclass(frozen=True)
class Decision:
    flag: str
    date: str
    status: str
    by: str
    reason: str
    evidence: str


@dataclass(frozen=True)
class Look:
    subject: str
    area: str
    stage: str
    date: str
    material: tuple[str, ...]
    result: str


@dataclass(frozen=True)
class Register:
    flags: list[Flag]
    decisions: list[Decision]
    looks: list[Look]


def _templates_dir() -> Path:
    """templates/analysis next to the vendored lib/ (plugin) or in plugins/zavisha (repo checkout)."""
    here = Path(__file__).resolve()
    for candidate in (here.parents[2] / "templates" / "analysis",
                      here.parents[2] / "plugins" / "zavisha" / "templates" / "analysis"):
        if candidate.is_dir():
            return candidate
    return here.parents[2] / "templates" / "analysis"


def register_path(root: Path) -> Path:
    return Path(root) / "knowledge" / ARTIFACTS["flags"].path_pattern


# --- lock -------------------------------------------------------------------------------------------------------

def _try_lock(f) -> None:
    f.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(f) -> None:
    if os.name == "nt":
        import msvcrt
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    # POSIX: closing the file releases the flock.


@contextmanager
def _locked(root: Path) -> Iterator[None]:
    lock_path = Path(root) / ".zavisha" / "state" / "flags.lock"
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        f = open(lock_path, "a+b")
    except OSError as exc:
        raise RegisterError(f"cannot open the register lock: {exc}", lock_path) from exc
    try:
        deadline = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                _try_lock(f)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise RegisterError("timed out waiting for the register lock; another run holds it",
                                        lock_path) from None
                time.sleep(0.02)
        try:
            yield
        finally:
            try:
                _unlock(f)
            except OSError:
                pass
    finally:
        f.close()


# --- reading ----------------------------------------------------------------------------------------------------

def _span(lines: list[str], section: str, path: Path) -> tuple[int, int]:
    try:
        return _table_span(lines, section, path)
    except chain.RegisterError as exc:
        raise RegisterError(str(exc), path) from exc


def _table(lines: list[str], section: str, path: Path) -> tuple[int, int, list[tuple[int, list[str]]]]:
    """(start, end, valid rows as (line index, cells)); placeholder rows are skipped, malformed ones raise."""
    start, end = _span(lines, section, path)
    columns = _COLUMNS[section]
    rows: list[tuple[int, list[str]]] = []
    for n in range(start + 2, end):
        cells = _split_row(lines[n])
        if cells and cells[0] == _PLACEHOLDER:
            continue
        bad_id = section != "coverage" and cells and not _FLAG_RE.match(cells[0])
        if len(cells) != columns or bad_id:
            what = f"{columns} cells" + ("" if section == "coverage" else " and a FLAG-NNN id")
            raise RegisterError(f"malformed row in section '{section}' at line {n + 1} (expected {what})", path)
        rows.append((n, cells))
    return start, end, rows


def _parse(lines: list[str], path: Path) -> Register:
    flags = [Flag(c[0], c[1], c[2], c[3], c[4],
                  () if c[5] == "-" else tuple(t.strip() for t in c[5].split(",") if t.strip()), c[6], n + 1)
             for n, c in _table(lines, "flags", path)[2]]
    decisions = [Decision(*c) for _, c in _table(lines, "decisions", path)[2]]
    looks = [Look(c[0], c[1], c[2], c[3], tuple(m.strip() for m in c[4].split(";") if m.strip()), c[5])
             for _, c in _table(lines, "coverage", path)[2]]
    return Register(flags, decisions, looks)


def _read_lines(path: Path) -> list[str]:
    try:
        return _lines(path)
    except (OSError, UnicodeDecodeError) as exc:
        raise RegisterError(f"cannot read the register: {exc}", path) from exc


def load(root: Path) -> Register | None:
    """The register, None when there is no file. Raises RegisterError when it is broken."""
    path = register_path(root)
    if not path.is_file():
        return None
    return _parse(_read_lines(path), path)


# --- writing helpers --------------------------------------------------------------------------------------------

def _row(cells: Sequence[str]) -> str:
    return "| " + " | ".join(_cell(c) for c in cells) + " |"


def _append(lines: list[str], section: str, cells: Sequence[str], path: Path) -> None:
    start, end, _ = _table(lines, section, path)
    kept = [ln for ln in lines[start + 2:end] if _split_row(ln)[:1] != [_PLACEHOLDER]]
    lines[start + 2:end] = kept + [_row(cells)]


def _save(path: Path, lines: list[str]) -> None:
    try:
        _atomic_write(path, "\n".join(lines))
    except OSError as exc:
        raise RegisterError(f"cannot write the register: {exc}", path) from exc


def _ensure(root: Path, now: date, templates_dir: Path | None) -> Path:
    path = register_path(root)
    if not path.is_file():
        try:
            _, results = create_artifact(root, "flags", Path(templates_dir) if templates_dir else _templates_dir(), now)
        except OSError as exc:
            raise RegisterError(f"cannot create the flag register: {exc}", path) from exc
        bad = [r for r in results if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]
        if bad or not path.is_file():
            why = "; ".join(r.message for r in bad) or "the file was not created"
            raise RegisterError(f"cannot create the flag register: {why}", path)
    return path


def _existing(root: Path) -> Path:
    path = register_path(root)
    if not path.is_file():
        raise _Refused("there is no flag register yet (knowledge/analysis/flags.md)")
    return path


def _flag_row(lines: list[str], flag_id: str, path: Path) -> tuple[int, list[str]]:
    for n, cells in _table(lines, "flags", path)[2]:
        if cells[0] == flag_id:
            return n, cells
    raise _Refused(f"flag {flag_id} not found")


def _blank(value: str) -> bool:
    return not isinstance(value, str) or value.strip() in ("", "-")


def _require(**fields: str) -> None:
    for name, value in fields.items():
        if _blank(value):
            raise _Refused(f"{name} must not be blank")


def _token(change: str) -> str:
    if not isinstance(change, str) or not change or change == "-" or "," in change or re.search(r"\s", change):
        raise _Refused(f"change '{change}' must be one token: no comma, no whitespace, not '-'")
    return change


def _changes_of(cell: str) -> list[str]:
    return [] if cell == "-" else [t.strip() for t in cell.split(",") if t.strip()]


def _changes_cell(changes: Sequence[str]) -> str:
    return ", ".join(changes) if changes else "-"


def _run(check_id: str, root: Path, work) -> CheckResult:
    """Run `work` (returns the passed message) under the lock; refusals and register errors become results."""
    path = register_path(root)
    try:
        with _locked(root):
            message = work()
    except _Refused as exc:
        return _result(check_id, CheckStatus.FAILED, str(exc), path)
    except RegisterError as exc:
        return exc.result
    return _result(check_id, CheckStatus.PASSED, message, path)


# --- public operations ------------------------------------------------------------------------------------------

def add(root: Path, area: str, fact: str, source: str, found_by: str, changes: Sequence[str], now: date,
        templates_dir: Path | None = None) -> tuple[str | None, CheckResult]:
    root = Path(root)
    out: list[str] = []

    def work() -> str:
        if area not in AREAS:
            raise _Refused(f"area must be one of {', '.join(AREAS)}, got '{area}'")
        _require(fact=fact, source=source, found_by=found_by)
        new = [_token(c) for c in changes]
        path = _ensure(root, now, templates_dir)
        lines = _read_lines(path)
        reg = _parse(lines, path)
        key = _cell(source)
        same = next((f for f in reg.flags if f.area == area and _cell(f.source) == key), None)
        if same is not None:
            missing = [c for c in dict.fromkeys(new) if c not in same.changes]
            if missing:
                n, cells = _flag_row(lines, same.id, path)
                cells[5] = _changes_cell(_changes_of(cells[5]) + missing)
                lines[n] = _row(cells)
                _save(path, lines)
            out.append(same.id)
            linked = f"; linked {', '.join(missing)}" if missing else ""
            if " ".join(same.fact.lower().split()) != " ".join(_cell(fact).lower().split()):
                return (f"{same.id} already covers this source in the area {area} with the text '{same.fact}'; your text "
                        f"was not recorded. If it is a different fact, add it with a more exact source{linked}")
            return f"{same.id} already records this fact{linked}"
        fid = next_id(root / "knowledge", "FLAG")
        _append(lines, "flags", [fid, area, fact, source, found_by, _changes_cell(list(dict.fromkeys(new))), "open"],
                path)
        _save(path, lines)
        out.append(fid)
        return f"{fid} recorded ({area})"

    result = _run("flags.add", root, work)
    return (out[0] if out and result.status is CheckStatus.PASSED else None), result


def link(root: Path, flag_id: str, change: str, now: date) -> CheckResult:
    root = Path(root)

    def work() -> str:
        _token(change)
        path = _existing(root)
        lines = _read_lines(path)
        _parse(lines, path)
        n, cells = _flag_row(lines, flag_id, path)
        current = _changes_of(cells[5])
        if change in current:
            return f"{flag_id} is already linked to {change}"
        cells[5] = _changes_cell(current + [change])
        lines[n] = _row(cells)
        _save(path, lines)
        return f"{flag_id} linked to {change}"

    return _run("flags.link", root, work)


def unlink(root: Path, flag_id: str, change: str, by: str, reason: str, now: date) -> CheckResult:
    root = Path(root)

    def work() -> str:
        _require(by=by, reason=reason)
        path = _existing(root)
        lines = _read_lines(path)
        _parse(lines, path)
        n, cells = _flag_row(lines, flag_id, path)
        current = _changes_of(cells[5])
        if change not in current:
            raise _Refused(f"{flag_id} is not linked to '{change}'")
        current.remove(change)
        cells[5] = _changes_cell(current)
        lines[n] = _row(cells)
        _append(lines, "decisions", [flag_id, now.isoformat(), "unlinked", by, reason, change], path)
        _save(path, lines)
        return f"{flag_id} unlinked from {change}"

    return _run("flags.unlink", root, work)


def reopen(root: Path, flag_id: str, source: str, reason: str, now: date) -> CheckResult:
    root = Path(root)

    def work() -> str:
        _require(source=source, reason=reason)
        path = _existing(root)
        lines = _read_lines(path)
        _parse(lines, path)
        n, cells = _flag_row(lines, flag_id, path)
        if cells[6] in UNRESOLVED:
            raise _Refused(f"{flag_id} is {cells[6]}; only a decided flag can be reopened")
        cells[6] = "open"
        lines[n] = _row(cells)
        _append(lines, "decisions", [flag_id, now.isoformat(), "open", "agent", reason, source], path)
        _save(path, lines)
        return f"{flag_id} reopened"

    return _run("flags.reopen", root, work)


def decide(root: Path, flag_id: str, status: str, by: str, reason: str, evidence: str, now: date) -> CheckResult:
    root = Path(root)

    def work() -> str:
        if status not in DECISIONS:
            raise _Refused(f"status must be one of {', '.join(DECISIONS)}, got '{status}'")
        _require(by=by, reason=reason)
        proof = (evidence or "").strip()
        if status == "addressed":
            if not _ADDRESS_RE.match(proof) or proof not in collect_ids(root / "knowledge"):
                raise _Refused("addressed needs evidence: a REQ-, NFR- or RULE- id defined in knowledge/")
        elif status == "handed-over" and not proof:
            raise _Refused("handed-over needs the role of the expert in evidence")
        path = _existing(root)
        lines = _read_lines(path)
        _parse(lines, path)
        n, cells = _flag_row(lines, flag_id, path)
        cells[6] = status
        lines[n] = _row(cells)
        _append(lines, "decisions", [flag_id, now.isoformat(), status, by, reason, proof or "-"], path)
        _save(path, lines)
        return f"{flag_id} {status}"

    return _run("flags.decide", root, work)


def looked(root: Path, subject: str, stage: str, material: Sequence[str], results: dict[str, str], now: date,
           templates_dir: Path | None = None) -> CheckResult:
    root = Path(root)

    def work() -> str:
        if stage not in LOOK_STAGES:
            raise _Refused(f"stage must be one of {', '.join(LOOK_STAGES)}, got '{stage}'")
        _require(subject=subject)
        items = [m.replace(";", ",").strip() for m in material if isinstance(m, str) and m.strip()]
        if not items:
            raise _Refused("name at least one material that was read")
        if not results:
            raise _Refused("give a result for at least one area")
        for area in results:
            if area not in AREAS:
                raise _Refused(f"area must be one of {', '.join(AREAS)}, got '{area}'")
        path = register_path(root)
        by_id: dict[str, Flag] = {}
        if path.is_file():
            by_id = {f.id: f for f in _parse(_read_lines(path), path).flags}
        stored: dict[str, str] = {}
        for area, value in results.items():
            value = value.strip() if isinstance(value, str) else ""
            if value in (NOTHING_SEEN, CANNOT_TELL):
                stored[area] = value
            elif value in by_id and by_id[value].area == area:
                stored[area] = f"flags: {value}"
            else:
                raise _Refused(f"result for {area} must be '{NOTHING_SEEN}', '{CANNOT_TELL}' or the id of an "
                               f"existing {area} flag, got '{value}'")
        path = _ensure(root, now, templates_dir)
        lines = _read_lines(path)
        _parse(lines, path)
        for area in AREAS:
            if area in stored:
                _append(lines, "coverage",
                        [subject, area, stage, now.isoformat(), "; ".join(items), stored[area]], path)
        _save(path, lines)
        return f"coverage of {subject.strip()} recorded for {', '.join(a for a in AREAS if a in stored)}"

    return _run("flags.looked", root, work)


def coverage(reg: Register, change: str) -> dict[str, str]:
    """Per area: "missing" (no look), "cannot tell" or "looked"."""
    out: dict[str, str] = {}
    for area in AREAS:
        state = "missing"
        seen: set[str] = set()
        for look in reg.looks:
            if look.subject != change or look.area != area:
                continue
            if look.result == CANNOT_TELL:
                state = "cannot tell"
                seen |= set(look.material)
            elif look.result.startswith("flags:"):
                state = "looked"
            elif look.result == NOTHING_SEEN:
                if state != "cannot tell":
                    state = "looked"
                elif look.stage != "review" and set(look.material) - seen:
                    state = "looked"
        out[area] = state
    return out
