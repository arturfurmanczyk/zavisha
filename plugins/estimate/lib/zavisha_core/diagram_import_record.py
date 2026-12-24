"""The import record: the sha256 of the bytes of each diagram file `/diagram:import` applied, kept in
`.zavisha/diagrams-imported.json` so that `render` can tell a file it may overwrite from one with hand edits."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .analysis_spec import _result
from .chain import _atomic_write
from .results import CheckResult, CheckStatus

IMPORTED_FILE = ".zavisha/diagrams-imported.json"  # project path -> sha256 of the bytes import applied


def _record_key(root: Path, file: Path) -> str | None:
    try:
        return Path(file).resolve().relative_to(Path(root).resolve()).as_posix()
    except (ValueError, OSError):
        return None


def _read_record(root: Path) -> tuple[dict[str, str], bool]:
    """(recorded digests, readable?); a missing record is readable and empty."""
    path = Path(root) / IMPORTED_FILE
    if not path.exists():
        return {}, True
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}, False
    if not isinstance(data, dict):
        return {}, False
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}, True


def _imported(root: Path) -> dict[str, str]:
    return _read_record(root)[0]


def imported_digest(root: Path, file: Path) -> str | None:
    """The sha256 recorded when `file` was last imported, or None."""
    rel = _record_key(root, file)
    return _imported(root).get(rel) if rel else None


def record_import(root: Path, file: Path) -> CheckResult | None:
    """Record the sha256 of the bytes of `file` (a `.drawio` or `.mmd` just imported) in `.zavisha/
    diagrams-imported.json`, written atomically; nothing for a file outside the project. An unreadable record is
    started again, with an UNVERIFIED note saying so (None otherwise). Raises OSError when it cannot be written."""
    rel = _record_key(root, file)
    if rel is None:
        return None
    data, readable = _read_record(root)
    data[rel] = hashlib.sha256(Path(file).read_bytes()).hexdigest()
    target = Path(root) / IMPORTED_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(target, json.dumps(data, indent=2, sort_keys=True) + "\n")
    if readable:
        return None
    return _result("diagram.import", CheckStatus.UNVERIFIED,
                   "the import record was unreadable and was started again; render may ask to import other files "
                   "again", target)

