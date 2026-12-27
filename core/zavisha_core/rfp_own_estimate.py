"""The own estimate beside the offers, per part of the order. Confidential: own hours, rates and amounts.

It goes into the second comparison file only, which never reaches a firm. An amount is computed only from the rates of
the set the estimate names; without rates only the hours are shown. No rate or amount goes into a message or a `repr`.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path

from .estimate_money import Amount, _check_rates, labour, other_costs
from .estimate_paths import round_files
from .estimate_rates import RATES_REL, RateSet, load_rates
from .estimate_scenarios import view
from .estimate_spec import Estimate, Range, load_estimate
from .i18n import text
from .results import CheckResult, CheckStatus
from .rfp_offers import Offer, Offers
from .rfp_spec import Request
from .rfp_totals import settled

CHECK_ID = "rfp.own"
_KINDS = ("one-off", "yearly")
_TOLERANCE = Decimal("0.005")
_NOTHING = Range(Decimal(0), Decimal(0), Decimal(0))
_MONEY = "#,##0.00"
_HEADER_ROW = 4
_FIRST_ROW = 5


@dataclass(frozen=True)
class PartCost:
    hours: Range = field(repr=False)
    cost: Amount | None = field(repr=False)     # None: there are no rates


@dataclass(frozen=True)
class OwnEstimate:
    slug: str
    round: int
    parts: dict[str, dict[str, PartCost]]       # part id -> `one-off` or `yearly` -> what the own work of it takes
    unmapped: tuple[tuple[str, str, Range], ...] = field(repr=False)   # work items in no part: id, name, hours
    unmapped_costs: tuple[tuple[str, str], ...] = field(repr=False)    # costs in no part: id, name
    rates: bool = True


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _failed(message: str, location: object = None) -> CheckResult:
    return CheckResult(CHECK_ID, CheckStatus.FAILED, message, None if location is None else str(location))


def _estimate_path(root: Path, request: Request) -> Path | None:
    if request.estimate is None:
        return None
    slug, number = request.estimate
    if not slug.replace("-", "").isalnum():
        return None
    return round_files(Path(root) / "knowledge" / "estimates" / slug).get(number)


def own_sources(root: Path, request: Request) -> dict[Path, bytes]:
    """The files `own_parts` reads, as they are now, so that an export notices a change."""
    found = [_estimate_path(root, request), Path(root) / RATES_REL]
    return {p: p.read_bytes() for p in found if p is not None and p.is_file()}


def _rates_of(root: Path, est: Estimate) -> RateSet | None | CheckResult:
    name = _bare(est.rate_set)
    if not (Path(root) / RATES_REL).exists() or not any(c.isalnum() for c in name) or name.startswith("<"):
        return None
    sets = load_rates(root)
    if isinstance(sets, CheckResult):
        return sets
    rates = sets.get(name)
    if rates is None:
        return _failed("the rates file has no set with the name the estimate gives", est.path)
    try:
        _check_rates(est, rates)
    except ValueError as exc:  # names the set only
        return _failed(str(exc), est.path)
    return rates


def _hours(rows: list) -> Range:
    total = _NOTHING
    for row in rows:
        hours = row.hours()
        if hours is None:
            raise ValueError(f"hours of {_bare(row.role)} / {_bare(row.item)} cannot be read")
        total += hours
    return total


def own_parts(root: Path, request: Request) -> OwnEstimate | CheckResult:
    """Per part the hours and amounts of the work items and costs the request maps to it, in the main scenario."""
    path = _estimate_path(root, request)
    if path is None:
        return _failed("the request names no estimate that is there")
    est = load_estimate(path)
    if isinstance(est, CheckResult):
        return est
    est = view(est)
    if (_bare(est.currency), _bare(est.context.get("Amounts", "")).lower()) != (request.currency, request.amounts):
        return _failed("the estimate is in another currency, or net against gross, than the request", path)
    rates = _rates_of(root, est)
    if isinstance(rates, CheckResult):
        return rates
    maintenance = {_bare(i.id) for i in est.items if _bare(i.kind) == "maintenance"}
    mapped = {m.part: m for m in request.mapped}
    try:
        parts = {}
        for part in request.parts:
            entry = mapped.get(part.id)
            items = set(entry.items) if entry else set()
            costs = set(entry.costs) if entry else set()
            sub = replace(est, items=[i for i in est.items if _bare(i.id) in items],
                          effort=[e for e in est.effort if _bare(e.item) in items],
                          costs=[c for c in est.costs if _bare(c.id) in costs])
            found = {}
            for kind in _KINDS:
                yearly = kind == "yearly"
                rows = [e for e in sub.effort if (_bare(e.item) in maintenance) == yearly]
                priced = [c for c in sub.costs if _bare(c.kind) == kind]
                if not rows and not priced and kind != part.payment:
                    continue
                amount = None if rates is None else (labour(sub, rates, "all", yearly)
                                                     + other_costs(sub, "all", yearly))
                found[kind] = PartCost(_hours(rows), amount)
            parts[part.id] = found
        used_items = {i for m in request.mapped for i in m.items}
        used_costs = {c for m in request.mapped for c in m.costs}
        unmapped = tuple((_bare(i.id), i.name, _hours([e for e in est.effort if _bare(e.item) == _bare(i.id)]))
                         for i in est.items if _bare(i.id) not in used_items)
    except ValueError as exc:  # the messages of the money functions name ids, never a rate
        return _failed(str(exc), path)
    costs = tuple((_bare(c.id), c.name) for c in est.costs if _bare(c.id) not in used_costs)
    slug, number = request.estimate
    return OwnEstimate(slug, number, parts, unmapped, costs, rates is not None)


# --- the sheet ----------------------------------------------------------------------------------------

def _range(value: Range) -> tuple[Decimal, Decimal, Decimal]:
    return value.low, value.likely, value.high


def _rows(request: Request, own: OwnEstimate) -> list[tuple]:
    return [(part, kind, cost) for part in request.parts for kind, cost in own.parts.get(part.id, {}).items()]


def add_own_sheet(book, request: Request, compared: list[Offer], own: OwnEstimate, prices_title: str,
                  columns: dict[str, str], part_rows: dict[str, int], lang: str) -> None:
    """A sheet with the own hours and cost per part and, beside them, the price of each offer and the difference."""
    from openpyxl.utils import get_column_letter

    from .estimate_xlsx import _header, _layout, _put, _put_text, _quoted

    def t(key: str) -> str:
        return text(f"rfp.own.{key}", lang)

    sheet = book.create_sheet(t("sheet"))
    _put_text(sheet, 1, 1, t("confidential"))
    _put_text(sheet, 2, 1, t("heading"))
    if not own.rates:
        _put_text(sheet, 3, 1, t("hours_only"))
    sides = [t(f"column_{side}") for side in ("low", "likely", "high")]
    titles = [text("rfp.compare.column_id", lang), text("rfp.compare.column_part", lang),
              text("rfp.compare.column_payment", lang), *(f"{t('column_hours')}: {s}" for s in sides)]
    if own.rates:
        titles += [f"{t('column_cost')}: {s}" for s in sides]
    first_offer = len(titles) + 1
    width = 2 if own.rates else 1
    for offer in compared:
        titles.append(f"{offer.id} {t('column_offer_price')}")
        if own.rates:
            titles.append(f"{offer.id} {t('difference')}")
    titles.append(text("rfp.compare.column_remark", lang))
    _header(sheet, _HEADER_ROW, titles)
    row = _FIRST_ROW
    for part, kind, cost in _rows(request, own):
        _put_text(sheet, row, 1, part.id)
        _put_text(sheet, row, 2, part.name)
        _put_text(sheet, row, 3, text(f"rfp.payment.{kind}", lang))
        for column, value in zip((4, 5, 6), _range(cost.hours)):
            _put(sheet, row, column, value, "#,##0.00")
        complete = cost.cost is not None and cost.cost.complete
        if cost.cost is not None:
            for column, value in zip((7, 8, 9), _range(cost.cost.value)):
                _put(sheet, row, column, value, _MONEY)
            if not complete:
                _put_text(sheet, row, len(titles), text("rfp.compare.at_least_without", lang).split(
                    "{value}")[0] + ", ".join(cost.cost.missing))
        for index, offer in enumerate(compared):
            column = first_offer + width * index
            if kind != part.payment or offer.versions[-1].round != request.round:
                continue
            price = f"{get_column_letter(column)}{row}"
            _put(sheet, row, column, f"={_quoted(prices_title)}!{columns[offer.id]}{part_rows[part.id]}", _MONEY)
            if complete:
                _put(sheet, row, column + 1, f'=IF(ISNUMBER({price}), {price} - H{row}, "")', _MONEY)
        row += 1
    if own.unmapped or own.unmapped_costs:
        row += 1
        _put_text(sheet, row, 1, t("unmapped"))
        for ident, name, hours in own.unmapped:
            row += 1
            _put_text(sheet, row, 1, ident)
            _put_text(sheet, row, 2, name)
            for column, value in zip((4, 5, 6), _range(hours)):
                _put(sheet, row, column, value, "#,##0.00")
        for ident, name in own.unmapped_costs:
            row += 1
            _put_text(sheet, row, 1, ident)
            _put_text(sheet, row, 2, name)
    _layout(sheet, (12, 36, 14, *(14,) * (len(titles) - 3)), f"D{_FIRST_ROW}")


def own_problems(book, request: Request, offers: Offers, own: OwnEstimate, values: dict) -> list[str]:
    """Where the sheet does not give the hours, the cost or the difference that the program computes."""
    weights = any(c.weight is not None for c in request.criteria)
    if len(book.worksheets) != (7 if weights else 6):
        return ["the workbook does not hold the sheet of the own estimate"]
    sheet = book.worksheets[-1]
    compared = sorted((o for o in offers.offers if o.versions), key=lambda o: (len(o.id), o.id))
    problems: list[str] = []

    def check(row: int, column: int, wanted: Decimal | None) -> None:
        address = sheet.cell(row=row, column=column).coordinate
        found = values.get((sheet.title, address))
        if wanted is None:
            ok = not isinstance(found, Decimal)
        else:
            ok = isinstance(found, Decimal) and abs(found - wanted) < _TOLERANCE
        if not ok:
            problems.append(f"{sheet.title}!{address} does not give what the program computes")

    first_offer, width = (10, 2) if own.rates else (7, 1)
    for row, (part, kind, cost) in enumerate(_rows(request, own), start=_FIRST_ROW):
        if sheet.cell(row, 1).value != part.id:
            return [f"{sheet.title}!A{row} is not as built"]
        for column, wanted in zip((4, 5, 6), _range(cost.hours)):
            check(row, column, wanted)
        if cost.cost is not None:
            for column, wanted in zip((7, 8, 9), _range(cost.cost.value)):
                check(row, column, wanted)
        for index, offer in enumerate(compared):
            version = offer.versions[-1]
            if kind != part.payment or version.round != request.round:
                continue
            value = settled(request, version).parts.get(part.id)
            price = None
            if value is not None and value.state == "price" and not value.differs and value.amount is not None:
                price = value.amount if value.amount >= 0 else None
            column = first_offer + width * index
            check(row, column, price)
            if cost.cost is not None and cost.cost.complete:
                check(row, column + 1, None if price is None else price - cost.cost.value.likely)
    return problems
