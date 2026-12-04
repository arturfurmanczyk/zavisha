"""Feedback signals: an append-only JSONL log of how the gates and approvals went.

One JSON object per line in `.zavisha/feedback/signals.jsonl`:
`{"ts": ISO-8601 UTC, "kind": ..., **data}`. Signals never carry artifact content: only paths
relative to the project root, counts, severities and finding messages (each cut to 200 characters).
Recording can fail (disk, permissions); callers decide whether that matters - approval never blocks on it.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

SIGNALS_FILE = Path(".zavisha") / "feedback" / "signals.jsonl"
KINDS = frozenset({"approval", "approval-no-gate", "approval-fast", "approval-blocked-critical", "gate-finding"})
MESSAGE_LIMIT = 200


def truncate(message: str, limit: int = MESSAGE_LIMIT) -> str:
    return message if len(message) <= limit else message[: limit - 1] + "…"


def _timestamp(now: datetime) -> str:
    moment = now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now.astimezone(timezone.utc)
    return moment.isoformat().replace("+00:00", "Z")


def record(root: Path, kind: str, data: dict, now: datetime) -> None:
    """Append one signal line; creates parent directories. Raises ValueError (bad input) or OSError."""
    if kind not in KINDS:
        raise ValueError(f"unknown signal kind: {kind}")
    if "ts" in data or "kind" in data:
        raise ValueError("signal data must not contain 'ts' or 'kind'")
    line = json.dumps({"ts": _timestamp(now), "kind": kind, **data}, ensure_ascii=False)
    path = Path(root) / SIGNALS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(line + "\n")


def record_gate_findings(root: Path, target: str, findings: Iterable, now: datetime) -> int:
    """One `gate-finding` signal per critical/major finding; returns how many were written.

    `target` is the artifact path relative to the root. `findings` items need `severity` and `message`.
    """
    written = 0
    for finding in findings:
        if finding.severity not in ("critical", "major"):
            continue
        record(root, "gate-finding", {"target": target, "severity": finding.severity,
                                      "message": truncate(finding.message)}, now)
        written += 1
    return written
