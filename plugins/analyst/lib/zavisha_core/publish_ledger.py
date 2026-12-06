"""Publish ledger: which unit went to which tracker item, with the content hashes seen at publish time.

The ledger is versioned in the repo (`.zavisha/publish/ledger.json`) and written atomically. A missing file
is an empty ledger; a corrupt or wrongly shaped file is an error result, never an empty ledger."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from .chain import _atomic_write
from .results import CheckResult, CheckStatus

LEDGER_VERSION = 1
LEDGER_REL = Path(".zavisha") / "publish" / "ledger.json"
STATES = ("published", "in_flight")
_FIELDS = ("target", "unit_id", "remote_id", "remote_url", "local_sha", "remote_sha", "published_at",
           "operation_id", "state")


@dataclass
class LedgerEntry:
    target: str
    unit_id: str
    remote_id: str | None
    remote_url: str | None
    local_sha: str
    remote_sha: str | None
    published_at: datetime  # timezone-aware
    operation_id: str
    state: Literal["published", "in_flight"]


@dataclass
class Ledger:
    entries: list[LedgerEntry] = field(default_factory=list)

    def for_target(self, target: str) -> dict[str, LedgerEntry]:
        return {e.unit_id: e for e in self.entries if e.target == target}

    def upsert(self, entry: LedgerEntry) -> None:
        self.entries = [e for e in self.entries if (e.target, e.unit_id) != (entry.target, entry.unit_id)]
        self.entries.append(entry)


def ledger_path(root: Path) -> Path:
    return Path(root) / LEDGER_REL


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def iso_utc(value: datetime) -> str:
    return _aware(value).astimezone(timezone.utc).isoformat()


def parse_utc(text: str) -> datetime:
    return _aware(datetime.fromisoformat(text))


def _err(message: str, path: Path) -> CheckResult:
    return CheckResult("publish.ledger", CheckStatus.ERROR, message, str(path))


def _entry_from(item: object) -> LedgerEntry:
    if not isinstance(item, dict):
        raise ValueError("entry is not an object")
    missing = [k for k in _FIELDS if k not in item]
    if missing:
        raise ValueError(f"entry is missing {', '.join(missing)}")
    if item["state"] not in STATES:
        raise ValueError(f"unknown state {item['state']!r}")
    for key in ("target", "unit_id", "local_sha", "operation_id"):
        if not isinstance(item[key], str) or not item[key]:
            raise ValueError(f"entry field {key} must be a non-empty string")
    for key in ("remote_id", "remote_url", "remote_sha"):
        if item[key] is not None and not isinstance(item[key], str):
            raise ValueError(f"entry field {key} must be a string or null")
    if not isinstance(item["published_at"], str):
        raise ValueError("entry field published_at must be an ISO 8601 string")
    return LedgerEntry(**{**{k: item[k] for k in _FIELDS}, "published_at": parse_utc(item["published_at"])})


def load_ledger(root: Path) -> Ledger | CheckResult:
    """The ledger; empty when the file does not exist; an error result when it cannot be trusted."""
    path = ledger_path(root)
    if not path.is_file():
        return Ledger()
    try:
        data = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return _err(f"ledger is not readable JSON: {exc}", path)
    if not isinstance(data, dict) or data.get("version") != LEDGER_VERSION or not isinstance(data.get("entries"), list):
        return _err(f"ledger has an unexpected shape (expected version {LEDGER_VERSION} with entries)", path)
    try:
        return Ledger([_entry_from(e) for e in data["entries"]])
    except (ValueError, TypeError) as exc:
        return _err(f"ledger entry is invalid: {exc}", path)


def save_ledger(root: Path, ledger: Ledger) -> Path:
    path = ledger_path(root)
    entries = []
    for e in ledger.entries:
        d = asdict(e)
        d["published_at"] = iso_utc(e.published_at)
        entries.append(d)
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps({"version": LEDGER_VERSION, "entries": entries}, indent=2, ensure_ascii=False) + "\n")
    return path
