"""Hour totals of an estimate and the items that drive its range. The program computes; no rate is used."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from .artifact import parse_artifact
from .estimate_digest import is_frozen
from .estimate_scenarios import view
from .estimate_spec import Effort, Estimate, Range, format_number, load_estimate
from .estimate_tables import replace_rows, write_text
from .knowledge_checks import is_no_data
from .results import CheckResult, CheckStatus

_SCOPES = ("first", "later", "all")
_HOURS = ("own", "business", "yearly")
_ZERO = Decimal(0)


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _hours(row: Effort) -> Range:
    value = row.hours()
    if value is None:
        raise ValueError(f"hours of {_bare(row.role)} / {_bare(row.item)} cannot be read")
    return value


def _column(kind: str) -> str:
    return {"business-time": "business", "maintenance": "yearly"}.get(kind, "own")


def hour_totals(est: Estimate) -> list[tuple[str, str, Range]]:
    """Nine rows (scope, hours, range), always in the same order; `yearly` is hours per year."""
    est = view(est)
    items = {_bare(i.id): i for i in est.items}
    totals = {(scope, hours): Range(_ZERO, _ZERO, _ZERO) for scope in _SCOPES for hours in _HOURS}
    for row in est.effort:
        value = _hours(row)
        item = items.get(_bare(row.item))
        if item is None:  # `estimate.range` reports it
            continue
        column = _column(_bare(item.kind))
        for scope in {_bare(item.release), "all"}:
            if (scope, column) in totals:
                totals[scope, column] += value
    return [(scope, hours, value) for (scope, hours), value in totals.items()]


def widest(est: Estimate, count: int = 5) -> list[tuple[str, str]]:
    """(id, reason) of what drives the range: costs with no data first, then items and costs by share of spread."""
    est = view(est)
    unknown: list[tuple[str, str]] = []
    known: list[tuple[str, Range, str]] = []
    for cost in est.costs:
        amount = cost.amount()
        if amount is not None:
            known.append((_bare(cost.id), amount, cost.source))
        elif any(is_no_data(_bare(c)) for c in (cost.low, cost.likely, cost.high)):
            unknown.append((_bare(cost.id), cost.source))

    by_item: dict[str, list[tuple[Range, str]]] = {_bare(i.id): [] for i in est.items}
    for row in est.effort:
        value = _hours(row)
        if _bare(row.item) in by_item:
            by_item[_bare(row.item)].append((value, row.reason))

    shares: list[tuple[Decimal, str, str]] = []
    total = sum((value.likely for rows in by_item.values() for value, _ in rows), _ZERO)
    for item_id, rows in by_item.items():
        if rows and total:
            spread = sum((value.high - value.low for value, _ in rows), _ZERO)
            reason = max(rows, key=lambda r: r[0].high - r[0].low)[1]
            shares.append((spread / total, item_id, reason))
    total = sum((amount.likely for _, amount, _ in known), _ZERO)
    if total:
        shares += [((amount.high - amount.low) / total, cost_id, source) for cost_id, amount, source in known]

    ranked = [(key, reason) for share, key, reason in sorted(shares, key=lambda s: (-s[0], s[1])) if share > 0]
    return (sorted(unknown) + ranked)[:count]


def write_totals(path: Path) -> list[CheckResult]:
    """Put the nine rows of `hour_totals` into the `totals` table of the file. A frozen file is not changed."""
    path = Path(path)
    art = parse_artifact(path)
    if isinstance(art, CheckResult):
        return [art]
    if is_frozen(art):
        return [CheckResult("estimate.frozen", CheckStatus.FAILED,
                            "the estimate is approved or sent and is not changed", str(path))]
    est = load_estimate(path)
    if isinstance(est, CheckResult):
        return [est]
    try:
        rows = [{"Scope": scope, "Hours": hours, "Low": format_number(v.low), "Likely": format_number(v.likely),
                 "High": format_number(v.high)} for scope, hours, v in hour_totals(est)]
        text = replace_rows(path.read_bytes().decode("utf-8"), "totals", rows)
    except ValueError as exc:
        return [CheckResult("estimate.totals", CheckStatus.FAILED, str(exc), str(path))]
    write_text(path, text)
    return [CheckResult("estimate.totals", CheckStatus.PASSED, "the hour totals are written", str(path))]
