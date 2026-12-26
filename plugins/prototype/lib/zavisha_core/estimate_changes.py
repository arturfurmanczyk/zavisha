"""What changed between two rounds of an estimate. The program computes the differences; a person gives the causes."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from .artifact import parse_artifact
from .estimate_calc import hour_totals
from .estimate_digest import is_frozen
from .estimate_people import split_code
from .estimate_scenarios import MAIN_NAME, SCENARIO_ITEM, scenarios, view
from .estimate_spec import (ChangeRow, Cost, Estimate, Range, WorkItem, format_number, load_estimate, round_files,
                            round_of)
from .estimate_tables import replace_rows, write_text
from .results import CheckResult, CheckStatus

TOTAL = "total"
_CHECK_ID = "estimate.changes"
_TOTAL_SCOPES = ("first", "all")
_ZERO = Range(Decimal(0), Decimal(0), Decimal(0))


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _text(cell: str) -> str:
    return " ".join(_bare(cell).split())


def _signed(value: Decimal) -> str:
    text = format_number(value)
    return f"+{text}" if value > 0 else text


def _difference(old: Range, new: Range) -> str:
    return " / ".join(_signed(b - a) for a, b in
                      ((old.low, new.low), (old.likely, new.likely), (old.high, new.high)))


def _by_id(rows: list) -> dict:
    return {_bare(row.id): row for row in rows}


def _order(key: str) -> tuple[str, int, str]:
    prefix, _, number = key.rpartition("-")
    return prefix, int(number) if number.isdecimal() else 0, key


def _role_hours(est: Estimate, item_id: str) -> dict[str, Range]:
    found: dict[str, Range] = {}
    for row in est.effort:
        if _bare(row.item) != item_id:
            continue
        value = row.hours()
        if value is None:
            raise ValueError(f"hours of {_bare(row.role)} / {item_id} in {est.path.name} cannot be read")
        role = _bare(row.role)
        found[role] = found.get(role, _ZERO) + value
    return found


def _item_fields(item: WorkItem) -> tuple:
    return _text(item.name), _bare(item.kind), _bare(item.release), {_bare(c) for c in item.covers}


def _item_changes(old: Estimate, new: Estimate) -> list[ChangeRow]:
    before, after = _by_id(old.items), _by_id(new.items)
    rows: list[ChangeRow] = []
    for key in sorted(before.keys() | after.keys(), key=_order):
        was = _role_hours(old, key) if key in before else {}
        now = _role_hours(new, key) if key in after else {}
        if key not in before:
            change = "added"
        elif key not in after:
            change = "removed"
        elif _item_fields(before[key]) != _item_fields(after[key]) or was != now:
            change = "changed"
        else:
            continue
        difference = _difference(sum(was.values(), _ZERO), sum(now.values(), _ZERO))
        rows.append(ChangeRow(change, key, difference, "h", "", 0))
    return rows


def _cost_fields(cost: Cost) -> tuple:
    return _text(cost.name), _bare(cost.kind), _bare(cost.release), cost.amount()


def _cost_changes(old: Estimate, new: Estimate) -> list[ChangeRow]:
    before, after = _by_id(old.costs), _by_id(new.costs)
    rows: list[ChangeRow] = []
    for key in sorted(before.keys() | after.keys(), key=_order):
        if key not in before:
            change = "added"
        elif key not in after:
            change = "removed"
        elif _cost_fields(before[key]) != _cost_fields(after[key]):
            change = "changed"
        else:
            continue
        was = before[key].amount() if key in before else _ZERO
        now = after[key].amount() if key in after else _ZERO
        difference = "no data" if was is None or now is None else _difference(was, now)
        rows.append(ChangeRow(change, key, difference, "price", "", 0))
    return rows


def _one_off_hours(est: Estimate) -> dict[str, Range]:
    """Own and business hours per scope; yearly hours are per year, so they are not added to them."""
    found = {scope: _ZERO for scope in _TOTAL_SCOPES}
    for scope, hours, value in hour_totals(est):
        if scope in found and hours != "yearly":
            found[scope] += value
    return found


def _used_modes(est: Estimate) -> dict[str, str]:
    """base code -> the one mode its rows use; a base with several modes has none."""
    found: dict[str, set[str]] = {}
    for row in est.effort:
        code = _bare(row.role)
        if code.startswith("SPEC-"):
            base, mode = split_code(code)
            found.setdefault(base, set()).add(mode)
    return {base: next(iter(modes)) for base, modes in found.items() if len(modes) == 1}


def _by_scenario(est: Estimate) -> dict[str, tuple[dict[str, str], Estimate]]:
    """name -> (modes, view) in the order of the file; without scenario rows all of it is the main scenario."""
    if not est.scenario_rows:
        return {MAIN_NAME: (_used_modes(est), est)}
    return {s.name: (s.modes, view(est, s.name)) for s in scenarios(est)}


def _scenario_changes(old: Estimate, new: Estimate) -> list[ChangeRow]:
    if not old.scenario_rows and not new.scenario_rows:
        return []
    before, after = _by_scenario(old), _by_scenario(new)
    named = {_bare(cost.id) for cost in [*old.costs, *new.costs] if cost.scenarios}

    def own_costs(est: Estimate) -> dict[str, tuple]:
        return {key: _cost_fields(cost) for key, cost in _by_id(est.costs).items() if key in named}

    rows: list[ChangeRow] = []
    for name in [*after, *(name for name in before if name not in after)]:
        if name not in before:
            change = "added"
        elif name not in after:
            change = "removed"
        elif before[name][0] != after[name][0] or own_costs(before[name][1]) != own_costs(after[name][1]):
            change = "changed"
        else:
            continue
        was = _one_off_hours(before[name][1])["all"] if name in before else _ZERO
        now = _one_off_hours(after[name][1])["all"] if name in after else _ZERO
        rows.append(ChangeRow(change, f"{SCENARIO_ITEM}{name}", _difference(was, now), "h", "", 0))
    return rows


def compute_changes(old: Estimate, new: Estimate) -> list[ChangeRow]:
    """Items, costs, scenarios, then the two totals; causes are empty. Raises ValueError when hours cannot be read."""
    scenario_rows = _scenario_changes(old, new)
    old, new = view(old), view(new)
    rows = _item_changes(old, new) + _cost_changes(old, new) + scenario_rows
    was, now = _one_off_hours(old), _one_off_hours(new)
    rows += [ChangeRow(TOTAL, scope, _difference(was[scope], now[scope]), "h", "", 0) for scope in _TOTAL_SCOPES]
    return rows


def previous_round(path: Path) -> Path | None:
    """The file of the round before the one of `path`, or None when there is none."""
    return round_files(Path(path).parent).get((round_of(path) or 0) - 1)


def write_changes(path: Path, causes: dict[str, str]) -> list[CheckResult]:
    """Write the `changes` table of the file. `causes` maps an id to its cause; causes already there are kept."""
    path = Path(path)

    def failed(message: str, check_id: str = _CHECK_ID) -> list[CheckResult]:
        return [CheckResult(check_id, CheckStatus.FAILED, message, str(path))]

    art = parse_artifact(path)
    if isinstance(art, CheckResult):
        return [art]
    if is_frozen(art):
        return failed("the estimate is approved or sent and is not changed", "estimate.frozen")
    new = load_estimate(path)
    if isinstance(new, CheckResult):
        return [new]
    source = previous_round(path)
    if source is None:
        return failed("there is no previous round to compare with")
    old = load_estimate(source)
    if isinstance(old, CheckResult):
        return [old]
    try:
        rows = compute_changes(old, new)
        unknown = sorted(set(causes) - {row.item for row in rows if row.change != TOTAL})
        if unknown:
            return failed(f"not a changed item or cost: {', '.join(unknown)}")
        kept = {(_bare(r.change), _bare(r.item)): r.cause for r in new.changes}
        cells = [{"Change": row.change, "Item": row.item, "Difference": row.difference, "Unit": row.unit,
                  "Cause": " ".join(causes.get(row.item, kept.get((row.change, row.item), "")).split())}
                 for row in rows]
        text = replace_rows(path.read_bytes().decode("utf-8"), "changes", cells)
    except ValueError as exc:
        return failed(str(exc))
    write_text(path, text)
    return [CheckResult(_CHECK_ID, CheckStatus.PASSED, "the changes are written", str(path))]
