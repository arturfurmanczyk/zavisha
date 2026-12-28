"""Feedback signals: an append-only JSONL log of how the gates and approvals went.

One JSON object per line in `.zavisha/feedback/signals.jsonl`:
`{"ts": ISO-8601 UTC, "kind": ..., **data}`. Signals never carry artifact content: only paths
relative to the project root (never absolute: a file outside the root is recorded by name with
`outside_root: true`), counts, severities and finding messages. Every string value is cut to 200
characters. `gate-finding` signals carry the artifact's `sha256` so repeated findings on unchanged
content can be de-duplicated by the feedback summary.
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
    clean = {k: truncate(v) if isinstance(v, str) else v for k, v in data.items()}
    line = json.dumps({"ts": _timestamp(now), "kind": kind, **clean}, ensure_ascii=False)
    path = Path(root) / SIGNALS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(line + "\n")


def record_gate_findings(root: Path, target: str, findings: Iterable, now: datetime,
                         sha256: str | None = None, outside_root: bool = False) -> int:
    """One `gate-finding` signal per critical/major finding; returns how many were written.

    `target` is the artifact path relative to the root (file name when `outside_root`). `findings`
    items need `severity` and `message`. `sha256` identifies the artifact content the findings are about.
    """
    extra: dict = {}
    if sha256:
        extra["sha256"] = sha256
    if outside_root:
        extra["outside_root"] = True
    written = 0
    for finding in findings:
        if finding.severity not in ("critical", "major"):
            continue
        record(root, "gate-finding", {"target": target, "severity": finding.severity,
                                      "message": truncate(finding.message), **extra}, now)
        written += 1
    return written
