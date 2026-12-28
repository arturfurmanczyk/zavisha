"""The report of one period of a work log: its rows, sums per specialisation and the state of the pool.

No rate or amount goes into an exception message.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from .estimate_people import display_name
from .estimate_rates import RateSet
from .estimate_spec import _bare
from .work_log_calc import PoolState, pool_state, total_lines
from .work_log_spec import Entry, Period, WorkLog

_ZERO = Decimal(0)


@dataclass(frozen=True)
class Row:
    number: int
    date: str
    work: str
    code: str
    name: str
    hours: Decimal | None
    kind: str  # work, earlier, correction or not billed
    corrected_date: str


@dataclass(frozen=True)
class SpecLine:
    code: str
    name: str
    hours: Decimal
    rate: Decimal | None
    amount: Decimal | None


@dataclass(frozen=True)
class Report:
    period: Period
    rows: tuple[Row, ...]
    specs: tuple[SpecLine, ...]
    work: Decimal
    earlier: Decimal
    corrections: Decimal
    total: Decimal
    state: PoolState
    amounts: bool
    currency: str
    net_or_gross: str
    amount_total: Decimal | None
    missing: tuple[str, ...]
    closed: bool


def _billed(entry: Entry) -> bool:
    return _bare(entry.billed) == "yes"


def _kind(entry: Entry) -> str:
    if not _billed(entry):
        return "not billed"
    if _bare(entry.corrects):
        return "correction"
    return "earlier" if _bare(entry.earlier) == "yes" else "work"


def _sum(entries: list[Entry]) -> Decimal:
    return sum((v for v in (e.value() for e in entries) if v is not None), _ZERO)


def report_data(root: Path, log: WorkLog, logs: list[WorkLog], rates: RateSet | None, lang: str,
                include_not_billed: bool = False) -> Report:
    """The data of the report of `log`; `logs` are the other work logs, for carry-over and corrections.

    Raises ValueError when an entry cannot be counted, or when the log shows amounts and `rates` is not its set."""
    total_lines(log, logs)  # ValueError for hours, Billed or Earlier that cannot be counted
    settings = log.settings
    if settings.amounts:
        if rates is None:
            raise ValueError("the work log shows amounts and there is no rate set")
        if rates.name != settings.rate_set:
            raise ValueError("the rate set is not the one the work log names")
        if rates.currency != settings.currency:
            raise ValueError("the currency of the rate set differs from the one of the work log")

    dates = {e.id: _bare(e.date) for each in [*logs, log] for e in each.entries}
    listed = sorted((e for e in log.entries if include_not_billed or _billed(e)),
                    key=lambda e: (_bare(e.date), len(e.id), e.id))
    rows = tuple(
        Row(number, _bare(e.date), e.work.strip(), _bare(e.spec), display_name(_bare(e.spec), root, lang), e.value(),
            _kind(e), dates.get(_bare(e.corrects), "") if _bare(e.corrects) else "")
        for number, e in enumerate(listed, start=1))

    billed = [e for e in log.entries if _billed(e)]
    specs: list[SpecLine] = []
    missing: list[str] = []
    for code in sorted({_bare(e.spec) for e in billed if e.value() is not None}):
        hours = _sum([e for e in billed if _bare(e.spec) == code])
        name = display_name(code, root, lang)
        rate = rates.rates.get(code) if settings.amounts else None
        amount = None
        if settings.amounts:
            if rate is not None:
                amount = hours * rate
            elif hours == 0:
                amount = _ZERO
            else:
                missing.append(name)
        specs.append(SpecLine(code, name, hours, rate, amount))

    plain = [e for e in billed if not _bare(e.corrects)]
    return Report(
        period=log.period,
        rows=rows,
        specs=tuple(specs),
        work=_sum([e for e in plain if _bare(e.earlier) != "yes"]),
        earlier=_sum([e for e in plain if _bare(e.earlier) == "yes"]),
        corrections=_sum([e for e in billed if _bare(e.corrects)]),
        total=_sum(billed),
        state=pool_state(log, logs),
        amounts=settings.amounts,
        currency=settings.currency,
        net_or_gross=rates.amounts if settings.amounts else "",
        amount_total=sum((s.amount for s in specs if s.amount is not None), _ZERO) if settings.amounts else None,
        missing=tuple(missing),
        closed=log.closed,
    )
