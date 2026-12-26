"""Copy market rates that the user chose into a rate set of `.zavisha/estimate/rates.yml`.

A rate that was taken is an own rate from then on, so no message of this module holds a number; and no message repeats
a value that breaks a rule. The market file records what was taken (never the number): a work log asks for the client
confirmation because of that record, so the record is written before the rates and goes back only when no rate was
written.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Sequence, Set
from dataclasses import replace as changed
from decimal import Decimal
from pathlib import Path

from .estimate_market import (_COUNTRY_RE, DEFAULT_KIND, KINDS, LEVELS, MARKET_CHECK, MARKET_REL, Group, Market, Taken,
                              group_for, groups, load_market, save_market, shown)
from .estimate_people import is_hour_code, split_code
from .estimate_rates import (_KEY_RULE, _SET_RE, _SET_RULE, RATES_REL, RateSet, _write, load_rates, protected_path,
                             rate_of, set_rates)
from .estimate_spec import format_number
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded
from .work_log_spec import load_all


def taken_into(market: Market, set_name: str) -> bool:
    """True when the market file records that market rates were copied into this set."""
    return any(taken.set_name == set_name for taken in market.taken)


def holds_market(market: Market, rate_set: RateSet | None, set_name: str) -> bool:
    """True when the set holds market rates: by its own mark, which stays when it is renamed or copied or when the
    market file is lost, or by the record."""
    return taken_into(market, set_name) or (rate_set is not None and rate_set.market)


def mark_replaced(root: Path, set_name: str, codes: Sequence[str], run: Callable = run_bounded) -> list[CheckResult]:
    """Record that the user changed taken rates, so that they no longer count as rates of the market. Gives only
    problems."""
    market = load_market(root)
    if isinstance(market, CheckResult):
        return [market]
    taken = tuple(changed(t, replaced=True) if t.set_name == set_name and t.code in codes else t for t in market.taken)
    if taken == market.taken:
        return []
    return [r for r in save_market(root, changed(market, taken=taken), "recorded", run)
            if r.status is not CheckStatus.PASSED]


def _wrong_values(root: Path, set_name: str, level: str, codes: Sequence[str], kind: str | None,
                  country: str | None) -> list[str]:
    found = []
    if not _SET_RE.fullmatch(set_name):
        found.append(_SET_RULE)
    if level not in LEVELS:
        found.append(f"the level must be one of: {', '.join(LEVELS)}")
    if kind is not None and kind not in KINDS:
        found.append(f"the kind must be one of: {', '.join(KINDS)}")
    if country is not None and not _COUNTRY_RE.fullmatch(country):
        found.append("the country must be two capital letters")
    if not codes:
        found.append("name at least one code")
    found += [f"code {position} {_KEY_RULE}" for position, code in enumerate(codes, start=1)
              if not is_hour_code(code, root)]
    return found


def _pairs(found: Sequence[Group], codes: Sequence[str], kind: str, country: str) -> set[tuple[str, str]]:
    """The currency and amounts of every group with data that could be meant by one of the codes."""
    wanted = {name for code in codes for name in (code, split_code(code)[0])}
    return {(group.currency, group.amounts) for group in found
            if group.code in wanted and (group.kind, group.country) == (kind, country) and group.typical is not None}


def _contents(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _put_back(root: Path, market_before: bytes, rates_before: bytes | None) -> bool:
    """Take the record out again. It stays (False) when the rates file is not surely the one from before."""
    try:
        if _contents(root / RATES_REL) != rates_before:
            return False
        _write(root / MARKET_REL, market_before.decode("utf-8"))
    except OSError:
        return False
    return True


def accept_rates(root: Path, set_name: str, level: str, codes: Sequence[str], today: dt.date, *,
                 used_sets: Set[str],
                 filled_in_later: Callable[[Path, str, dict[str, str]], list[CheckResult]],
                 kind: str | None = None, country: str | None = None,
                 run: Callable = run_bounded) -> list[CheckResult]:
    """Copy the `level` rates of `codes` into a set, all or nothing; a code that has a rate there is skipped.

    `set_rates` alone does not protect a frozen set, so both protections of `rates set` must be given: `used_sets`, the
    sets of approved or sent rounds and of closed work logs, and `filled_in_later(root, set_name, values)`, which
    gives the refusals of rates that a closed period was reported without. Without `kind` and `country` the shown ones
    count.
    """
    root = Path(root)
    rates_path, market_path = root / RATES_REL, root / MARKET_REL

    def failed(message: str, path: Path = rates_path) -> CheckResult:
        return CheckResult(MARKET_CHECK, CheckStatus.FAILED, message, str(path))

    codes = list(dict.fromkeys(codes))
    wrong = _wrong_values(root, set_name, level, codes, kind, country)
    if wrong:
        return [failed(problem) for problem in wrong]
    guards = [protected_path(root, rel, run) for rel in (MARKET_REL, RATES_REL)]
    if any(guard.status is not CheckStatus.PASSED for guard in guards):
        return [guard for guard in guards if guard.status is not CheckStatus.PASSED]
    market, sets, logs = load_market(root), load_rates(root), load_all(root)
    for loaded in (market, sets, logs):
        if isinstance(loaded, CheckResult):  # an unreadable work log may name this set
            return [loaded]

    where = f"set '{set_name}'"
    shown_kind, shown_country = shown(market)
    country = country or shown_country
    if kind is None and shown_kind != DEFAULT_KIND:
        return [failed(f"the shown kind is {shown_kind}, not {DEFAULT_KIND}: name the kind with --kind", market_path)]
    kind = kind or shown_kind
    if country is None:
        return [failed("the country is not known: name it with --country, or choose it with `market show`",
                       market_path)]
    if any(taken.set_name == set_name and taken.kind != kind for taken in market.taken):
        return [failed(f"{where} has market rates of another kind; a set takes rates of one kind: use another set")]
    if any(log.settings.rate_set == set_name for log in logs):
        return [failed(f"{where} is named by a work log, so its rates go to a client; use another set")]
    old = sets.get(set_name)
    if old is not None and old.market and not taken_into(market, set_name):
        return [failed(f"{where} holds market rates, but the market file does not say of which kind: use another set")]
    if old is None and set_name in used_sets:
        return [failed(f"{where} is used by an approved or sent round but is not in the file: restore the file, or "
                       "use another set")]

    priced = [code for code in codes if rate_of(old, code) is not None]
    skipped = [CheckResult(MARKET_CHECK, CheckStatus.SKIPPED, f"{where}: {code} already has a rate and keeps it",
                           str(rates_path)) for code in priced]
    codes = [code for code in codes if code not in priced]
    if not codes:
        return skipped

    found = groups(market, today)
    pairs = _pairs(found, codes, kind, country)
    if old is not None:
        currency, amounts = old.currency, old.amounts
    elif len(pairs) > 1:
        return [failed(f"{where} is new, and the market rates of these codes differ in currency or in net or gross: "
                       "take codes that agree, or use a set that has a currency and net or gross", market_path)]
    elif pairs:
        currency, amounts = next(iter(pairs))
    else:
        currency, amounts = "", ""  # no group has data, so every code is refused below

    refused: list[CheckResult] = []
    values: dict[str, str] = {}
    names: list[str] = []
    for code in codes:
        group = group_for(found, code, kind, currency, amounts, country)
        rate: Decimal | None = getattr(group, level) if group is not None else None
        if rate is not None and group.code != code and group.code in codes:
            skipped.append(CheckResult(MARKET_CHECK, CheckStatus.SKIPPED,
                                       f"{where}: {code} uses the rate of {group.code}, which is taken too",
                                       str(rates_path)))
        elif rate is not None:
            values[code] = format_number(rate)
            names.append(code if group.code == code else f"{code} (from {group.code})")
        elif old is not None and _pairs(found, [code], kind, country) - {(currency, amounts)}:
            refused.append(failed(f"{code}: its market rates have another currency, or net or gross, than {where}; "
                                  "nothing is converted", market_path))
        else:
            refused.append(failed(f"{code}: no data for {kind}, {country}", market_path))
    refused = refused or filled_in_later(root, set_name, values)
    if refused:
        return refused

    market_before, rates_before = market_path.read_bytes(), _contents(rates_path)
    taken = tuple(t for t in market.taken if t.set_name != set_name or t.code not in values)
    taken += tuple(Taken(set_name, code, kind, level, today) for code in values)
    recorded = save_market(root, changed(market, taken=taken), "recorded", run)
    if any(r.status is not CheckStatus.PASSED for r in recorded):
        return recorded
    done, kept = False, False
    try:
        written = set_rates(root, set_name, values, today, None if old else currency, None if old else amounts,
                            used_sets=used_sets, run=run, market=True)
        done = bool(written) and all(r.status is CheckStatus.PASSED for r in written)
    finally:
        if not done:
            kept = not _put_back(root, market_before, rates_before)
    if not done:
        note = [failed(f"the market file still records rates taken into {where}", market_path)] if kept else []
        return written + note
    return skipped + [CheckResult(MARKET_CHECK, CheckStatus.PASSED,
                                  f"{where}: took the {level} rates ({kind}, {country}, {currency} {amounts}) of "
                                  f"{', '.join(names)}", str(rates_path))]
