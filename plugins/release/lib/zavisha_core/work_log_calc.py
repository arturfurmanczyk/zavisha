"""Totals of a work log and the state of its pool. Every number is computed from the hours in the file."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from .estimate_spec import _bare, format_number, parse_number
from .estimate_tables import replace_rows, write_text
from .results import CheckResult, CheckStatus
from .work_log_spec import Entry, WorkLog, load_all, load_work_log

_CHECK_ID = "work-log.totals"
_ZERO = Decimal(0)
_ABOVE = "above the pool"


@dataclass(frozen=True)
class PoolState:
    agreed: Decimal | None
    carried: Decimal
    used: Decimal
    left: Decimal | None
    above: Decimal | None
    without_hours: tuple[str, ...]
    passed: tuple[str, ...]
    note: str


def _billed(entry: Entry) -> bool:
    return _bare(entry.billed) == "yes"


def _sum(entries: list[Entry]) -> Decimal:
    return sum((v for v in (e.value() for e in entries) if v is not None), _ZERO)


def _stored(log: WorkLog, name: str) -> Decimal | None:
    """The number of one line of the stored totals table; None when it is missing or not a number."""
    for row in log.totals:
        if _bare(row.name) == name:
            try:
                return parse_number(_bare(row.hours))
            except ValueError:
                return None
    return None


def carried_over(log: WorkLog, logs: list[WorkLog]) -> tuple[Decimal, str]:
    """(hours, note). A closed log keeps the hours of its own stored totals."""
    if log.closed:
        stored = _stored(log, "carried over")
        if stored is None:
            return _ZERO, "the closed log stores no carried over hours"
        return stored, ""
    if not log.settings.carry_over or log.settings.pool is None:
        return _ZERO, ""
    day_before = log.period.start - timedelta(days=1)
    previous = next((other for other in logs if other.period.end == day_before), None)
    if previous is None:
        return _ZERO, f"nothing carried over: there is no work log that ends on {day_before.isoformat()}"
    name = previous.period.name
    if not previous.closed:
        return _ZERO, f"nothing carried over: the work log {name} is not closed"
    agreed = previous.settings.pool
    if agreed is None:
        return _ZERO, f"nothing carried over: the work log {name} has no pool"
    carried_in, used = _stored(previous, "carried over"), _stored(previous, "used")
    if carried_in is None or used is None:
        return _ZERO, f"nothing carried over: the totals of the work log {name} cannot be read"
    # carried hours are used first, so only the rest of `used` comes out of the previous pool
    unused = min(agreed, max(_ZERO, agreed - max(_ZERO, used - carried_in)))
    return unused, f"carried over from the work log {name}"


def pool_state(log: WorkLog, logs: list[WorkLog]) -> PoolState:
    agreed = log.settings.pool
    carried, note = carried_over(log, logs)
    used = _sum([e for e in log.entries if _billed(e)])
    without = tuple(e.id for e in log.entries if not _bare(e.hours))
    if agreed is None:
        return PoolState(None, carried, used, None, None, without, (), note)
    total = agreed + carried
    passed = [f"{format_number(t)}%" for t in log.settings.warn if used * 100 >= t * total]
    if used > total:
        passed.append(_ABOVE)
    return PoolState(agreed, carried, used, max(_ZERO, total - used), max(_ZERO, used - total), without,
                     tuple(passed), note)


def _check_readable(log: WorkLog) -> None:
    """ValueError when an entry cannot be counted."""
    for entry in log.entries:
        if _bare(entry.hours) and entry.value() is None:
            raise ValueError(f"{entry.id}: the hours are not a number")
        if _bare(entry.billed) not in ("yes", "no"):
            raise ValueError(f"{entry.id}: Billed is not yes or no")
        if _bare(entry.earlier) not in ("", "yes", "no"):
            raise ValueError(f"{entry.id}: Earlier is not yes or no")


def total_lines(log: WorkLog, logs: list[WorkLog]) -> list[tuple[str, str, str]]:
    """(line, specialisation, hours) of the totals table. ValueError when an entry cannot be counted."""
    _check_readable(log)
    state = pool_state(log, logs)
    billed = [e for e in log.entries if _billed(e)]
    plain = [e for e in billed if not _bare(e.corrects)]
    with_hours = [e for e in billed if e.value() is not None]

    def number(value: Decimal | None) -> str:
        return "" if value is None else format_number(value)

    lines = [("specialisation", code, format_number(_sum([e for e in with_hours if _bare(e.spec) == code])))
             for code in sorted({_bare(e.spec) for e in with_hours})]
    lines += [
        ("work", "", format_number(_sum([e for e in plain if _bare(e.earlier) != "yes"]))),
        ("earlier", "", format_number(_sum([e for e in plain if _bare(e.earlier) == "yes"]))),
        ("corrections", "", format_number(_sum([e for e in billed if _bare(e.corrects)]))),
        ("total", "", format_number(state.used)),
        ("not billed", "", format_number(_sum([e for e in log.entries if not _billed(e)]))),
        ("agreed", "", "none" if state.agreed is None else format_number(state.agreed)),
        ("carried over", "", format_number(state.carried)),
        ("used", "", format_number(state.used)),
        ("left", "", number(state.left)),
        ("above pool", "", number(state.above)),
        ("without hours", "", str(len(state.without_hours))),
    ]
    return lines


def write_totals(path: Path) -> list[CheckResult]:
    """Replace the totals table of one work log. A closed log is refused."""
    path = Path(path).resolve()

    def result(status: CheckStatus, message: str) -> list[CheckResult]:
        return [CheckResult(_CHECK_ID, status, message, str(path))]

    log = load_work_log(path)
    if isinstance(log, CheckResult):
        return [log]
    if log.closed:
        return result(CheckStatus.FAILED, "the work log is closed (frozen); it is not changed")
    logs = load_all(path.parents[2])
    if isinstance(logs, CheckResult):
        return [logs]
    try:
        rows = [{"Line": line, "Specialisation": spec, "Hours": hours}
                for line, spec, hours in total_lines(log, logs)]
        text = replace_rows(path.read_bytes().decode("utf-8"), "totals", rows)
    except ValueError as exc:
        return result(CheckStatus.FAILED, str(exc))
    write_text(path, text)
    return result(CheckStatus.PASSED, "totals written")


def pool_lines(state: PoolState) -> list[str]:
    def number(value: Decimal | None) -> str:
        return "none" if value is None else format_number(value)

    lines = [
        f"agreed: {number(state.agreed)}",
        f"carried over: {number(state.carried)}",
        f"used: {number(state.used)}",
        f"left: {number(state.left)}",
        f"entries without hours: {', '.join(state.without_hours) or 'none'}",
        f"thresholds passed: {', '.join(state.passed) or 'none'}",
    ]
    return lines + ([state.note] if state.note else [])
