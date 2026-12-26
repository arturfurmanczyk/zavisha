"""Work logs: the hours actually worked in one period, read into typed rows."""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from .artifact import Artifact, parse_artifact
from .estimate_digest import is_frozen
from .estimate_spec import _bare, _headers, _MissingColumn, _records, load_estimate, parse_number, round_files
from .results import CheckResult, CheckStatus

FOLDER = "knowledge/work-log"
FIELDS: tuple[str, ...] = ("Period", "Pool hours", "Warn at", "Step", "Carry over", "Currency", "Amounts in report",
                           "Rate set", "Client rates confirmed", "Last commit covered")

_MONTH_RE = re.compile(r"([0-9]{4})-([0-9]{2})")
_RANGE_RE = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})--([0-9]{4}-[0-9]{2}-[0-9]{2})")
_CURRENCY_RE = re.compile(r"[A-Z]{3}")
_FORMAT_ID = "work-log.format"
# A longer number cannot be summed or divided exactly, and no hours, pool or step needs one.
_MAX_DIGITS = 12


@dataclass(frozen=True)
class Period:
    name: str
    start: date
    end: date


def _month_end(day: date) -> date:
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def parse_period(name: str) -> Period:
    """`YYYY-MM` or `YYYY-MM-DD--YYYY-MM-DD`. ValueError otherwise; the message does not repeat the text."""
    month = _MONTH_RE.fullmatch(name)
    if month:
        start = date(int(month.group(1)), int(month.group(2)), 1)
        return Period(name, start, _month_end(start))
    span = _RANGE_RE.fullmatch(name)
    if not span:
        raise ValueError("a period is YYYY-MM or YYYY-MM-DD--YYYY-MM-DD")
    start, end = (date.fromisoformat(part) for part in span.groups())
    if start > end:
        raise ValueError("the period ends before it starts")
    if start.day == 1 and end == _month_end(start):
        raise ValueError("a whole calendar month is written as YYYY-MM")
    return Period(name, start, end)


def log_path(root: Path, name: str) -> Path:
    return Path(root) / FOLDER / f"{name}.md"


def is_work_log_path(path: Path) -> bool:
    path = Path(path)
    if path.suffix != ".md" or (path.parent.parent.name, path.parent.name) != ("knowledge", "work-log"):
        return False
    try:
        parse_period(path.stem)
    except ValueError:
        return False
    return True


def log_files(root: Path) -> list[tuple[Period, Path]]:
    folder = Path(root) / FOLDER
    if not folder.is_dir():
        return []
    found = [(parse_period(p.stem), p) for p in folder.glob("*.md") if p.is_file() and is_work_log_path(p)]
    return sorted(found, key=lambda item: (item[0].start, item[0].end))


# --- values of the settings ----------------------------------------------------------------------------
# Each raises ValueError with a message that does not repeat the value.

def _exact(text: str) -> Decimal:
    """`parse_number` with at most `_MAX_DIGITS` digits. ValueError otherwise."""
    value = parse_number(text)
    if sum(c.isdigit() for c in text) > _MAX_DIGITS:
        raise ValueError("the number has too many digits")
    return value


def _number(text: str, message: str) -> Decimal:
    try:
        return _exact(text)
    except ValueError:
        raise ValueError(message) from None


def parse_pool(text: str) -> Decimal | None:
    message = "the pool must be a number of hours above zero, or none"
    if text == "none":
        return None
    value = _number(text, message)
    if value <= 0:
        raise ValueError(message)
    return value


def parse_warn(text: str) -> tuple[Decimal, ...]:
    message = "the thresholds must be percents from 1 to 100 in ascending order, separated by commas"
    values = tuple(_number(part, message) for part in text.split(","))
    if any(not 1 <= v <= 100 for v in values) or any(a >= b for a, b in zip(values, values[1:])):
        raise ValueError(message)
    return values


def parse_step(text: str) -> Decimal:
    message = "the step must be a number above zero"
    value = _number(text, message)
    if value <= 0:
        raise ValueError(message)
    return value


def parse_yes_no(text: str) -> bool:
    if text not in ("yes", "no"):
        raise ValueError("the value must be yes or no")
    return text == "yes"


def parse_currency(text: str) -> str:
    if not _CURRENCY_RE.fullmatch(text):
        raise ValueError("the currency must be three capital letters")
    return text


def _confirmed(text: str) -> bool:
    return bool(text) and parse_yes_no(text)


def _commit(text: str) -> str:
    if not text:
        raise ValueError("the value must be a commit or none")
    return text


# --- the file ------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Settings:
    pool: Decimal | None
    warn: tuple[Decimal, ...]
    step: Decimal
    carry_over: bool
    currency: str
    amounts: bool
    rate_set: str
    client_confirmed: bool
    last_commit: str


@dataclass(frozen=True)
class Entry:
    id: str
    date: str
    work: str
    spec: str
    hours: str
    billed: str
    corrects: str
    earlier: str
    evidence: str
    line: int

    def value(self) -> Decimal | None:
        try:
            return _exact(_bare(self.hours))
        except ValueError:
            return None


@dataclass(frozen=True)
class TotalLine:
    name: str
    spec: str
    hours: str
    line: int


@dataclass
class WorkLog:
    path: Path
    art: Artifact
    period: Period
    settings: Settings
    entries: list[Entry]
    totals: list[TotalLine]

    @property
    def closed(self) -> bool:
        return is_frozen(self.art)


class _Unreadable(Exception):
    def __init__(self, message: str, line: int | None = None) -> None:
        super().__init__(message)
        self.line = line


def _table(path: Path, section: str, columns: tuple[str, ...],
           ids: tuple[str, ...] = ()) -> list[tuple[list[str], int]]:
    if not _headers(path, section):
        raise _Unreadable(f"there is no table in section '{section}'")
    return _records(path, section, columns, ids)


def _settings(path: Path, period: Period) -> Settings:
    names = {name.lower(): name for name in FIELDS}
    rows: dict[str, tuple[str, int]] = {}
    for (field, value), line in _table(path, "settings", ("Field", "Value")):
        name = names.get(_bare(field).lower())
        if name is None:
            continue
        if name in rows:
            raise _Unreadable(f"the setting '{name}' is written twice", line)
        rows[name] = (_bare(value), line)

    def read(name: str, parse):
        if name not in rows:
            raise _Unreadable(f"the setting '{name}' is missing")
        value, line = rows[name]
        try:
            return parse(value)
        except ValueError as exc:
            raise _Unreadable(f"setting '{name}': {exc}", line) from None

    def same_period(value: str) -> str:
        if value != period.name:
            raise ValueError("the period differs from the file name")
        return value

    read("Period", same_period)
    return Settings(
        pool=read("Pool hours", parse_pool),
        warn=read("Warn at", parse_warn),
        step=read("Step", parse_step),
        carry_over=read("Carry over", parse_yes_no),
        currency=read("Currency", parse_currency),
        amounts=read("Amounts in report", parse_yes_no),
        rate_set=read("Rate set", str),
        client_confirmed=read("Client rates confirmed", _confirmed),
        last_commit=read("Last commit covered", _commit),
    )


def load_work_log(path: Path) -> WorkLog | CheckResult:
    """Read one work log. Bad content gives a CheckResult, never an exception."""
    path = Path(path)
    art = parse_artifact(path)
    if isinstance(art, CheckResult):
        return art

    def error(message: str, line: int | None = None) -> CheckResult:
        return CheckResult(_FORMAT_ID, CheckStatus.ERROR, message, f"{path}:{line}" if line else str(path))

    if art.meta.get("artifact") != "work-log":
        return error("the artifact is not 'work-log'")
    try:
        period = parse_period(path.stem)
    except ValueError as exc:
        return error(f"the file name is not a period: {exc}")
    try:
        return WorkLog(
            path=path,
            art=art,
            period=period,
            settings=_settings(path, period),
            entries=[
                Entry(_bare(c[0]), *c[1:], line=line)
                for c, line in _table(path, "entries", ("ID", "Date", "Work", "Specialisation", "Hours", "Billed",
                                                        "Corrects", "Earlier", "Evidence"), ("ID",))
            ],
            totals=[TotalLine(*c, line=line)
                    for c, line in _table(path, "totals", ("Line", "Specialisation", "Hours"))],
        )
    except (_Unreadable, _MissingColumn) as exc:
        return error(str(exc), exc.line)


def load_all(root: Path) -> list[WorkLog] | CheckResult:
    """Every work log by period start; the first unreadable file gives its result."""
    logs: list[WorkLog] = []
    for _period, path in log_files(root):
        log = load_work_log(path)
        if isinstance(log, CheckResult):
            return log
        logs.append(log)
    return logs


# --- rate sets -----------------------------------------------------------------------------------------

def closed_rate_sets(root: Path) -> frozenset[str] | CheckResult:
    """The rate set of every closed log. An unreadable log gives its result: it may be a closed one."""
    logs = load_all(root)
    if isinstance(logs, CheckResult):
        return logs
    return frozenset(log.settings.rate_set for log in logs if log.closed and log.settings.rate_set)


def closed_billed(root: Path, set_name: str) -> frozenset[str] | CheckResult:
    """The specialisations billed in the closed logs whose report shows amounts at the rates of this set."""
    logs = load_all(root)
    if isinstance(logs, CheckResult):
        return logs
    return frozenset(_bare(entry.spec) for log in logs
                     if log.closed and log.settings.amounts and log.settings.rate_set == set_name
                     for entry in log.entries if _bare(entry.billed) != "no")


def named_by_estimate(root: Path, set_name: str) -> bool:
    """True when any round of any estimate names this rate set. A round that cannot be read counts as naming it."""
    base = Path(root) / "knowledge" / "estimates"
    for folder in base.iterdir() if base.is_dir() else ():
        for path in round_files(folder).values():
            est = load_estimate(path)
            if isinstance(est, CheckResult) or _bare(est.rate_set) == set_name:
                return True
    return False
