"""The log of one release: `knowledge/releases/REL-NNN-log.yml`, a YAML list of `{at, event, id, result, note}`.

Append only: a write keeps the bytes of the earlier entries and adds one block after them. The new file is written
beside the log and then replaces it, so an interrupted write leaves the old log whole. Writers hold one lock of the
project, because only one release may be in progress. A log that cannot be read is an error, never an empty list.
"""
from __future__ import annotations

import os
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Iterator, Sequence

import yaml

from .flags import _try_lock, _unlock
from .release_spec import (EVENTS, OUTCOMES, RELEASE_ID_RE, RELEASES_DIR, STEP_RESULTS, LogEntry, ReleaseError, Step,
                           log_path, now_text, one_line)
from .results import CheckResult

LOCK_SECONDS = 10.0
MAX_NOTE = 500
_FIELDS = {"at", "event", "id", "result", "note"}
_SUFFIX = "-log.yml"


def load(root: Path, release_id: str) -> list[LogEntry]:
    return _read(log_path(root, release_id))[1]


def start(root: Path, release_id: str, target: str, now: datetime, note: str = "") -> None:
    path = log_path(root, release_id)
    entry = _entry(now, "started", target, "ok", note)
    with _locked(root):
        raw, entries = _read(path)
        running = in_progress(root)
        if running:
            raise _refuse(f"{running[0]} is in progress; finish it first")
        if entries:
            raise _refuse(f"{release_id} was already started")
        _append(path, raw, entries, [entry])


def record_step(root: Path, release_id: str, step_id: str, result: str, note: str, now: datetime,
                rollback: bool = False) -> None:
    if result not in STEP_RESULTS:
        raise _refuse(f"'{one_line(result)}' is not a step result ({', '.join(STEP_RESULTS)})")
    entry = _entry(now, "rollback-step" if rollback else "step", step_id, result, note)
    if result != "done" and not entry.note:
        raise _refuse(f"a {result} step needs a note")
    _add(root, release_id, [entry], reopen=rollback and result != "skipped")


def record_health(root: Path, release_id: str, results: Sequence[CheckResult], now: datetime) -> None:
    _add(root, release_id, [
        _entry(now, "health", r.check_id.removeprefix("release.health."), r.status.value, r.message)
        for r in results])


def finish(root: Path, release_id: str, outcome: str, note: str, now: datetime) -> None:
    if outcome not in OUTCOMES:
        raise _refuse(f"'{one_line(outcome)}' is not an outcome ({', '.join(OUTCOMES)})")
    entry = _entry(now, "finished", outcome, outcome, note)
    if outcome != "released" and not entry.note:
        raise _refuse(f"the outcome {outcome} needs a note")
    _add(root, release_id, [entry])


def in_progress(root: Path) -> list[str]:
    """Ids of the releases that were started and not finished, oldest first."""
    return [release_id for release_id, entries in _all_logs(root)
            if _find(entries, "started") and outcome(entries) is None]


def outcome(entries: Sequence[LogEntry]) -> LogEntry | None:
    """The entry that closed the release; None while it runs, also when a rollback began after the end."""
    for entry in reversed(entries):
        if entry.event == "finished":
            return entry
        if entry.event == "rollback-step":
            return None
    return None


def can_reopen(root: Path, release_id: str) -> bool:
    """A closed release can still be rolled back when it touched production last and was not rolled back."""
    newest: tuple[datetime, str, str] | None = None
    for other, entries in _all_logs(root):
        end = outcome(entries)
        if end is None or (end.result == "stopped"
                           and not any(e.event == "step" and e.result != "skipped" for e in entries)):
            continue  # stopped before anything was done
        at = datetime.fromisoformat(end.at)
        if newest is None or at >= newest[0]:
            newest = (at, other, end.result)
    return (newest is not None and newest[1] == release_id and newest[2] in ("released", "stopped")
            and not in_progress(root))


def next_step(steps: Sequence[Step], entries: Sequence[LogEntry], migrations: bool,
              rollback: bool = False) -> Step | None:
    """The first step whose latest entry of this kind is not `done` or `skipped`; a failed step comes again."""
    event = "rollback-step" if rollback else "step"
    latest = {e.id: e.result for e in entries if e.event == event}
    for step in steps:
        if step.only == "migrations" and not migrations:
            continue
        if latest.get(step.id) not in ("done", "skipped"):
            return step
    return None


def last_released(root: Path) -> str | None:
    """The commit of the release that finished last with `released`."""
    best: tuple[datetime, str] | None = None
    for release_id, entries in _all_logs(root):
        done = outcome(entries)
        if done is None or done.result != "released":
            continue
        began = _find(entries, "started")
        if began is None:
            raise _damaged(release_id + _SUFFIX)
        at = datetime.fromisoformat(done.at)
        if best is None or at >= best[0]:
            best = (at, began.id)
    return best[1] if best else None


# --- files ------------------------------------------------------------------------------------------------------

def _refuse(message: str) -> ReleaseError:
    return ReleaseError("release.log", message)


def _damaged(name: str) -> ReleaseError:
    return _refuse(f"the log '{name}' is damaged; repair it by hand, it is never written over")


def _find(entries: Sequence[LogEntry], event: str) -> LogEntry | None:
    return next((e for e in entries if e.event == event), None)


def _all_logs(root: Path) -> list[tuple[str, list[LogEntry]]]:
    folder = Path(root) / RELEASES_DIR
    names = [p.name.removesuffix(_SUFFIX) for p in folder.glob("REL-*" + _SUFFIX)]
    ids = sorted((n for n in names if RELEASE_ID_RE.fullmatch(n)), key=lambda n: int(n.split("-")[1]))
    return [(release_id, load(root, release_id)) for release_id in ids]


def _read(path: Path) -> tuple[bytes, list[LogEntry]]:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return b"", []
    except OSError:
        raise _refuse(f"the log '{path.name}' cannot be read") from None
    return raw, _parse(raw, path.name)


def _parse(raw: bytes, name: str) -> list[LogEntry]:
    try:
        data = yaml.safe_load(raw.decode("utf-8-sig"))
        if not isinstance(data, list) or not data:
            raise ValueError("not a list of entries")
        entries = []
        for row in data:
            if not isinstance(row, dict) or set(row) != _FIELDS or not all(isinstance(v, str) for v in row.values()):
                raise ValueError("not an entry")
            if row["event"] not in EVENTS or datetime.fromisoformat(row["at"]).tzinfo is None:
                raise ValueError("unknown event or time without a zone")
            entries.append(LogEntry(**row))
    except (yaml.YAMLError, ValueError, TypeError, RecursionError):
        raise _damaged(name) from None
    return entries


def _entry(now: datetime, event: str, entry_id: str, result: str, note: str) -> LogEntry:
    text = one_line(note)
    if len(text) > MAX_NOTE:
        cut = text[:MAX_NOTE]
        if cut.endswith("\\") and text[MAX_NOTE] == "|":  # do not split an escaped pipe
            cut = cut[:-1]
        text = cut
    return LogEntry(now_text(now), event, one_line(entry_id), result, text)


def _add(root: Path, release_id: str, new: list[LogEntry], reopen: bool = False) -> None:
    """Append to a release that is in progress, or with `reopen` to the one `can_reopen` allows."""
    path = log_path(root, release_id)
    with _locked(root):
        raw, entries = _read(path)
        if not _find(entries, "started"):
            raise _refuse(f"{release_id} was not started")
        if outcome(entries) is not None and not (reopen and can_reopen(root, release_id)):
            raise _refuse(f"{release_id} is finished")
        _append(path, raw, entries, new)


def _append(path: Path, raw: bytes, entries: list[LogEntry], new: list[LogEntry]) -> None:
    if not new:
        return
    block = yaml.safe_dump([asdict(e) for e in new], allow_unicode=True, sort_keys=False,
                           default_flow_style=False, width=1000).encode("utf-8")
    if b"\r\n" in raw:
        block = block.replace(b"\n", b"\r\n")
    if raw and not raw.endswith(b"\n"):
        raw += b"\n"
    content = raw + block
    if _parse(content, path.name) != entries + new:  # a hand-written layout that a new block would break
        raise _damaged(path.name)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        _replace(path, content)
    except OSError:
        raise _refuse(f"the log '{path.name}' cannot be written") from None


def _replace(path: Path, content: bytes) -> None:
    draft = tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False)
    try:
        with draft:
            draft.write(content)
            draft.flush()
            os.fsync(draft.fileno())
        os.replace(draft.name, path)
    except BaseException:
        Path(draft.name).unlink(missing_ok=True)
        raise


@contextmanager
def _locked(root: Path) -> Iterator[None]:
    lock_path = Path(root) / ".zavisha" / "state" / "releases.lock"
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock = open(lock_path, "a+b")
    except OSError:
        raise _refuse("cannot open the lock of the release log") from None
    try:
        deadline = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                _try_lock(lock)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise _refuse("timed out waiting for the release log; another run holds it") from None
                time.sleep(0.02)
        try:
            yield
        finally:
            try:
                _unlock(lock)
            except OSError:
                pass
    finally:
        lock.close()
