"""What of the planned work still fits in the hours left of a pool. Nothing is written."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from .estimate_paths import round_files
from .estimate_scenarios import missing_rows, scenarios, view
from .estimate_spec import Effort, Range, _bare, load_estimate, parse_number
from .results import CheckResult, CheckStatus

_CHECK_ID = "work-log.fit"
_ZERO = Decimal(0)


@dataclass(frozen=True)
class Planned:
    name: str
    hours: Range
    mark: str  # "confirmed" | "proposed" | "given"


def parse_planned(text: str) -> Planned:
    """`name|low|likely|high[|proposed]`. ValueError otherwise; the message does not repeat the text."""
    message = "work is name|low|likely|high[|proposed] with 0 <= low <= likely <= high"
    parts = [part.strip() for part in text.split("|")]
    if len(parts) not in (4, 5) or not parts[0] or (len(parts) == 5 and parts[4] != "proposed"):
        raise ValueError(message)
    try:
        hours = Range(*(parse_number(part) for part in parts[1:4]))
    except ValueError:
        raise ValueError(message) from None
    if not hours.ordered:
        raise ValueError(message)
    return Planned(parts[0], hours, "proposed" if len(parts) == 5 else "given")


def _failed(message: str, location: str) -> CheckResult:
    return CheckResult(_CHECK_ID, CheckStatus.FAILED, message, location)


def _sum(rows: list[Effort]) -> Range | None:
    """The hours of all rows together; None when there is no row or one of them has no ordered range."""
    total = Range(_ZERO, _ZERO, _ZERO)
    for row in rows:
        hours = row.hours()
        if hours is None or not hours.ordered:
            return None
        total += hours
    return total if rows else None


def from_estimate(root: Path, slug: str, items: list[str] | None) -> list[Planned] | CheckResult:
    """Work items of the newest round of one estimate, each with the sum of its effort rows."""
    estimates = Path(root) / "knowledge" / "estimates"
    if slug in ("", ".", "..") or "/" in slug or "\\" in slug or ":" in slug:
        return _failed("the estimate is named by its folder, not by a path", str(estimates))
    folder = estimates / slug
    rounds = round_files(folder)
    if not rounds:
        return _failed("there is no estimate with this name", str(folder))
    path = rounds[max(rounds)]
    loaded = load_estimate(path)
    if isinstance(loaded, CheckResult):
        return loaded
    estimate = view(loaded)
    # the main scenario is the first one of the file; without scenarios nothing is missing
    main = scenarios(loaded)[0].name if loaded.scenario_rows else None
    missing = {item for item, _code in missing_rows(loaded, main)}

    known = {_bare(item.id): item for item in estimate.items}
    if items is None:
        chosen = [code for code, item in known.items()
                  if _bare(item.release) == "first" and _bare(item.kind) != "maintenance"]
    else:
        chosen = items
        if any(code not in known for code in chosen):
            return _failed("a named work item is not in the estimate", str(path))
        if len(set(chosen)) != len(chosen):
            return _failed("a work item is named twice", str(path))
    if not chosen:
        return _failed("there is no work item to plan", str(path))

    works = []
    for code in chosen:
        if code in missing:
            return _failed(f"{code}: a row of the main scenario is missing", f"{path}:{known[code].line}")
        rows = [row for row in estimate.effort if _bare(row.item) == code]
        hours = _sum(rows)
        if hours is None:
            return _failed(f"{code}: there is no effort row, or one has no ordered range of hours",
                           f"{path}:{known[code].line}")
        confirmed = all(_bare(row.status) == "confirmed" for row in rows)
        name = f"{code} {_bare(known[code].name)}".strip()
        works.append(Planned(name, hours, "confirmed" if confirmed else "proposed"))
    return works


def fit(left: Decimal, works: list[Planned]) -> list[tuple[Planned, str]]:
    """In the given order: `fits`, `uncertain` or `move`. Moved work takes no hours from the work after it."""
    likely = high = _ZERO
    verdicts = []
    for work in works:
        if high + work.hours.high <= left:
            verdict = "fits"
        elif likely + work.hours.likely <= left:
            verdict = "uncertain"
        else:
            verdict = "move"
        if verdict != "move":
            likely += work.hours.likely
            high += work.hours.high
        verdicts.append((work, verdict))
    return verdicts
