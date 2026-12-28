"""Deterministic checks of a work log (see work_log_spec for the format)."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from .analysis_checks import check_inputs
from .artifact import Artifact, required_sections
from .estimate_digest import check_frozen
from .estimate_leaks import check_no_rates
from .estimate_people import is_known
from .estimate_spec import _bare, format_number
from .results import CheckResult, CheckStatus
from .work_log_calc import total_lines
from .work_log_spec import Entry, WorkLog, load_work_log, log_files, named_by_estimate

SECTIONS = ("settings", "entries", "totals")
NAMED_SET = ("this set is named by an estimate and may hold costs, not prices; name another set, or confirm that it is "
             "meant for the client")
MARKET_SET = ("this set holds rates taken from the market, which are not the prices agreed with the client; name "
              "another set, or confirm that it is meant for the client")
_ID_RE = re.compile(r"WL-[0-9]+")
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _result(check_id: str, status: CheckStatus, message: str, log: WorkLog, line: int | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, f"{log.path}:{line}" if line else str(log.path))


def _verdict(check_id: str, found: list[CheckResult], ok_message: str, log: WorkLog) -> list[CheckResult]:
    return found or [_result(check_id, CheckStatus.PASSED, ok_message, log)]


def _date(text: str) -> date | None:
    if not _DATE_RE.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _correction_problems(entry: Entry, log: WorkLog, others: list[WorkLog]) -> list[str]:
    ref = _bare(entry.corrects)
    target = next((e for other in others if other.closed for e in other.entries if e.id == ref), None)
    if target is None:
        return [f"Corrects '{ref}' is not an entry of a closed work log"]
    problems = []
    if _bare(target.corrects):
        problems.append(f"{ref} is itself a correction")
    if _bare(target.spec) != _bare(entry.spec):
        problems.append(f"the specialisation differs from the one of {ref}")
    if _bare(target.billed) != _bare(entry.billed):
        problems.append(f"Billed differs from the one of {ref}")
    related = [target] + [e for each in [log, *others] for e in each.entries if _bare(e.corrects) == ref]
    if sum((e.value() or Decimal(0) for e in related), Decimal(0)) < 0:
        problems.append(f"{ref} and all its corrections are below zero")
    return problems


def _entry_problems(entry: Entry, log: WorkLog, others: list[WorkLog], root: Path) -> list[str]:
    problems = []
    if not _ID_RE.fullmatch(entry.id):
        problems.append("ID must be WL- and digits")
    corrects, earlier = _bare(entry.corrects), _bare(entry.earlier)
    day = _date(_bare(entry.date))
    if corrects and earlier == "yes":
        problems.append("an entry cannot be both a correction and from an earlier period")
    elif day is None:
        problems.append("Date must be YYYY-MM-DD")
    elif earlier == "yes":
        if day >= log.period.start:
            problems.append("an entry of an earlier period needs a date before the period")
    elif not log.period.start <= day <= log.period.end:
        problems.append("the date is outside the period")
    if _bare(entry.billed) not in ("yes", "no"):
        problems.append("Billed must be yes or no")
    if earlier not in ("", "yes", "no"):
        problems.append("Earlier must be yes, no or empty")
    if not _bare(entry.work):
        problems.append("Work is empty")
    spec = _bare(entry.spec)
    if not spec.startswith("SPEC-") or not is_known(spec, root):
        problems.append("Specialisation must be a known SPEC- code")
    if _bare(entry.hours):
        value = entry.value()
        step = log.settings.step
        if value is None or value == 0 or value % step != 0:
            problems.append(f"Hours must be empty or a non-zero multiple of {format_number(step)}")
        elif value < 0 and not corrects:
            problems.append("only a correction may have negative hours")
    if corrects:
        problems += _correction_problems(entry, log, others)
    return problems


def _check_entries(log: WorkLog, others: list[WorkLog], root: Path) -> list[CheckResult]:
    check_id = "work-log.entries"
    found = [_result(check_id, CheckStatus.FAILED, f"{entry.id}: {problem}", log, entry.line)
             for entry in log.entries for problem in _entry_problems(entry, log, others, root)]
    return _verdict(check_id, found, "every entry is valid", log)


def _check_hours(log: WorkLog) -> list[CheckResult]:
    check_id = "work-log.hours"
    found = []
    for entry in log.entries:
        if _bare(entry.hours):
            continue
        if _bare(entry.billed) == "no":
            found.append(_result(check_id, CheckStatus.PASSED, f"{entry.id}: no hours yet (not billed)", log,
                                 entry.line))
        else:
            found.append(_result(check_id, CheckStatus.UNVERIFIED, f"{entry.id}: no hours yet", log, entry.line))
    return _verdict(check_id, found, "every entry has hours", log)


def _check_settings(log: WorkLog) -> list[CheckResult]:
    check_id = "work-log.settings"
    settings = log.settings
    found = []
    # An approved log is not judged by estimates made later. A digest alone does not count: a draft may carry one
    # written by hand.
    approved = str(log.art.meta.get("status", "")).strip() == "approved"
    if settings.amounts and not settings.rate_set:
        found.append(_result(check_id, CheckStatus.FAILED, "'Amounts in report' is yes without a 'Rate set'", log))
    elif settings.amounts and not settings.client_confirmed and not approved:
        from .estimate_market import load_market  # late: they import the gates
        from .estimate_market_accept import holds_market
        from .estimate_rates import load_rates

        root = log.path.resolve().parents[2]
        market, sets = load_market(root), load_rates(root)
        broken = [loaded for loaded in (market, sets) if isinstance(loaded, CheckResult)]
        if broken:  # nobody can tell whether the set holds market rates
            found += broken
        elif holds_market(market, sets.get(settings.rate_set), settings.rate_set):
            found.append(_result(check_id, CheckStatus.FAILED, MARKET_SET, log))
        if named_by_estimate(root, settings.rate_set):
            found.append(_result(check_id, CheckStatus.FAILED, NAMED_SET, log))
    return _verdict(check_id, found, "the settings agree with each other", log)


def _check_periods(log: WorkLog, root: Path) -> list[CheckResult]:
    check_id = "work-log.periods"
    own = log.path.resolve()
    found = [_result(check_id, CheckStatus.FAILED, f"the period overlaps the work log {period.name}", log)
             for period, path in log_files(root)
             if path.resolve() != own and period.start <= log.period.end and period.end >= log.period.start]
    return _verdict(check_id, found, "the period overlaps no other work log", log)


def _check_totals(log: WorkLog, others: list[WorkLog]) -> list[CheckResult]:
    check_id = "work-log.totals"
    try:
        expected = total_lines(log, [*others, log])
    except ValueError as exc:  # `work-log.entries` fails for it
        return [_result(check_id, CheckStatus.SKIPPED, str(exc), log)]
    stored = [(_bare(r.name), _bare(r.spec), _bare(r.hours)) for r in log.totals]
    found = []
    if stored != expected:
        line = log.totals[0].line if log.totals else None
        found.append(_result(check_id, CheckStatus.FAILED,
                             "the totals table is not up to date; run work_log.py totals", log, line))
    return _verdict(check_id, found, "the totals match the entries", log)


def check_work_log(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    """All checks of one parsed work log."""
    root = Path(root)
    results = required_sections(art, list(SECTIONS))
    results += check_inputs(art, root)
    results += check_no_rates(art, root)
    results += check_frozen(art)
    log = load_work_log(art.path)
    if isinstance(log, CheckResult):
        return results + [log]
    others: list[WorkLog] = []
    for _period, path in log_files(root):
        if path.resolve() == log.path.resolve():
            continue
        other = load_work_log(path)
        if isinstance(other, CheckResult):
            results.append(other)
        else:
            others.append(other)
    results += _check_entries(log, others, root)
    results += _check_hours(log)
    results += _check_settings(log)
    results += _check_periods(log, root)
    results += _check_totals(log, others)
    return results
