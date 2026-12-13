from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable


class CheckStatus(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    UNVERIFIED = "unverified"
    SKIPPED = "skipped"
    ERROR = "error"


@dataclass(frozen=True)
class CheckResult:
    check_id: str
    status: CheckStatus
    message: str
    location: str | None = None


def exit_code(results: Iterable[CheckResult]) -> int:
    """0: no failed/unverified/error; 1: any failed; 2: unverified or error without failed."""
    statuses = {r.status for r in results}
    if CheckStatus.FAILED in statuses:
        return 1
    if statuses & {CheckStatus.UNVERIFIED, CheckStatus.ERROR}:
        return 2
    return 0


def _cell(value: str | None) -> str:
    return (value or "").replace("|", "\\|").replace("\n", " ")


def format_results(results: Iterable[CheckResult], lang: str = "en") -> str:
    # Only English headers for now; translations arrive with i18n.
    lines = ["| check | status | message | location |", "| --- | --- | --- | --- |"]
    for r in results:
        lines.append(
            f"| {_cell(r.check_id)} | {r.status.value} | {_cell(r.message)} | {_cell(r.location)} |"
        )
    return "\n".join(lines) + "\n"
