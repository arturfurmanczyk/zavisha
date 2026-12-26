"""Deterministic checks of estimate and cost case files (see estimate_spec for the format)."""
from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from statistics import median
from typing import Callable

from .analysis_checks import check_inputs
from .artifact import Artifact, required_sections
from .estimate_calc import hour_totals
from .estimate_changes import TOTAL, compute_changes, previous_round
from .estimate_cost_case import check_source
from .estimate_digest import check_frozen
from .estimate_leaks import check_no_rates
from .estimate_people import is_hour_code, is_known, split_code
from .estimate_rounds import changed_requirements
from .estimate_scenarios import (CELL_OF_MODE, missing_rows, scenarios, structure_problems, unused_rows,
                                 view)
from .estimate_spec import (BASIS_VALUES, COST_KINDS, DONE, ESTIMATE_ARTIFACTS, KINDS, OUTCOMES, RELEASES,
                            ROUND_SECTIONS, WHOLE_SCOPE, WHOLE_SCOPE_KINDS, ChangeRow, Estimate, Range, format_number,
                            load_estimate, newest_round, parse_number, parse_range, round_of)
from .knowledge_checks import collect_ids, is_no_data, is_placeholder, table_rows
from .results import CheckResult, CheckStatus

MAX_ITEM_HOURS = Decimal(80)
# Proposed hours of two modes look like a hidden factor when this many items keep their ratio this close to its median.
MIN_RATIO_ITEMS = 4
RATIO_SPREAD = Decimal("0.25")
MIN_REASON_WORDS = 3
_QUESTION_RE = re.compile(r"\bQ-\d+\b")
_FEEDBACK_RE = re.compile(r"\bFB-\d+\b")
_REQUIREMENT_RE = re.compile(r"\b(?:REQ|NFR|MVP)-\d+\b")
_REQUIREMENTS = (("functional", "REQ"), ("non-functional", "NFR"))


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _at(est: Estimate, line: int | None = None) -> str:
    return f"{est.path}:{line}" if line else str(est.path)


def _fail(check_id: str, est: Estimate, message: str, line: int | None = None) -> CheckResult:
    return CheckResult(check_id, CheckStatus.FAILED, message, _at(est, line))


def _verdict(check_id: str, found: list[CheckResult], ok_message: str, est: Estimate) -> list[CheckResult]:
    return found or [CheckResult(check_id, CheckStatus.PASSED, ok_message, _at(est))]


def _range_problem(text: str) -> str | None:
    """Why `text` is not an ordered range of hours; None when it is one."""
    try:
        value = parse_range(text)
    except ValueError:
        return f"'{text}' is not a range 'low / likely / high' of hours"
    return None if value.ordered else f"'{text}' must satisfy 0 <= low <= likely <= high"


# --- range -------------------------------------------------------------------------------------------

def _check_range(est: Estimate, root: Path) -> list[CheckResult]:
    check_id = "estimate.range"
    found: list[CheckResult] = []

    def fail(line: int, message: str) -> None:
        found.append(_fail(check_id, est, message, line))

    def listed(line: int, label: str, value: str, allowed: tuple[str, ...]) -> None:
        if _bare(value) not in allowed:
            fail(line, f"{label} '{value}' must be one of {' | '.join(allowed)}")

    if est.basis not in BASIS_VALUES:
        line = next((r.line for r in table_rows(est.path, "context") if _bare(r.cells[0]).lower() == "basis"), None)
        found.append(_fail(check_id, est, f"Basis '{est.context['Basis']}' must be one of {' | '.join(BASIS_VALUES)}",
                           line))
    defined: set[str] | None = None
    items = {_bare(i.id) for i in est.items}
    for item in est.items:
        listed(item.line, f"{item.id}: Kind", item.kind, KINDS)
        listed(item.line, f"{item.id}: Release", item.release, RELEASES)
        if est.past_work:
            if _bare(item.release) in RELEASES and _bare(item.release) != "first":
                fail(item.line, f"{item.id}: Release must be 'first' in past work")
            if _bare(item.kind) == "maintenance":
                fail(item.line, f"{item.id}: yearly work is not part of past work")
    pairs: set[tuple[str, str]] = set()
    for row in est.effort:
        role, item_id = _bare(row.role), _bare(row.item)
        name = f"{role} / {item_id}"
        if not is_hour_code(role, root):
            fail(row.line, f"{name}: Role must be a ROLE- or STK- id or a known specialisation code")
        if item_id not in items:
            fail(row.line, f"{name}: '{item_id}' is not a work item of this file")
        if (role, item_id) in pairs:
            fail(row.line, f"{name}: this pair of role and work item appears more than once")
        pairs.add((role, item_id))
        for column, text in (("Proposed", row.proposed), ("Confirmed", row.confirmed)):
            if column == "Confirmed" and not text.strip():
                continue
            problem = _range_problem(text)
            if problem:
                fail(row.line, f"{name}: {column} {problem}")
    estimated = {item_id for _role, item_id in pairs}
    for item in est.items:
        if _bare(item.id) not in estimated:
            fail(item.line, f"{item.id}: no effort row")
    for cost in est.costs:
        listed(cost.line, f"{cost.id}: Kind", cost.kind, COST_KINDS)
        listed(cost.line, f"{cost.id}: Release", cost.release, RELEASES)
        if est.past_work and _bare(cost.kind) == "yearly":
            fail(cost.line, f"{cost.id}: a yearly cost is not part of past work")
        cells = (cost.low, cost.likely, cost.high)
        if all(is_no_data(_bare(c)) for c in cells):
            cited = _QUESTION_RE.findall(" ".join((*cells, cost.name, cost.source)))
            if defined is None:
                defined = set(collect_ids(root / "knowledge"))
            if not cited or any(q not in defined for q in cited):
                fail(cost.line, f"{cost.id}: 'no data' needs a Q- id that is defined in knowledge/")
            continue
        amount: Range | None = cost.amount()
        if amount is None or not amount.ordered:
            fail(cost.line, f"{cost.id}: Low, Likely and High must be numbers with 0 <= low <= likely <= high, "
                            "or 'no data' in all three")
    for entry in est.feedback:
        listed(entry.line, f"{entry.id}: Outcome", entry.outcome, OUTCOMES)
    return _verdict(check_id, found, "every range, cost and listed value is valid", est)


# --- scenarios ---------------------------------------------------------------------------------------

def _check_scenarios(est: Estimate, root: Path) -> list[CheckResult]:
    check_id = "estimate.scenarios"
    if not est.scenario_rows and not any(cost.scenarios for cost in est.costs):
        return []
    found = [_fail(check_id, est, message, line) for line, message in structure_problems(est, root)]
    found += [_fail(check_id, est, f"scenario '{scenario.name}' is incomplete: no row for {code} / {item}")
              for scenario in scenarios(est) for item, code in missing_rows(est, scenario.name)]
    found += [_fail(check_id, est, f"{_bare(row.role)} / {_bare(row.item)}: no scenario uses this row", row.line)
              for row in unused_rows(est)]
    return _verdict(check_id, found, "every scenario has its rows", est)


# --- reason, source ----------------------------------------------------------------------------------

def _check_reason(est: Estimate, root: Path) -> list[CheckResult]:
    check_id = "estimate.reason"
    found = [_fail(check_id, est, f"{_bare(r.role)} / {_bare(r.item)}: give a reason of at least "
                                  f"{MIN_REASON_WORDS} words", r.line)
             for r in est.effort
             if sum(any(c.isalnum() for c in word) for word in r.reason.split()) < MIN_REASON_WORDS]
    return _verdict(check_id, found, "every effort row has a reason", est)


def _check_source(est: Estimate, root: Path) -> list[CheckResult]:
    check_id = "estimate.source"
    found = [_fail(check_id, est, f"{row.id}: Source is empty", row.line)
             for row in [*est.items, *est.costs] if not any(c.isalnum() for c in row.source)]
    return _verdict(check_id, found, "every item and cost has a source", est)


# --- confirmed ---------------------------------------------------------------------------------------

def _check_confirmed(est: Estimate, root: Path) -> list[CheckResult]:
    check_id = "estimate.confirmed"
    if not est.effort:
        return [CheckResult(check_id, CheckStatus.SKIPPED, "no effort rows yet", _at(est))]
    found: list[CheckResult] = []
    by: Counter[str] = Counter()
    unchanged = corrected = 0
    for row in est.effort:
        name = f"{_bare(row.role)} / {_bare(row.item)}"
        status, person = _bare(row.status), _bare(row.by)
        if status == "proposed":
            found.append(CheckResult(check_id, CheckStatus.UNVERIFIED,
                                     f"{name}: hours are proposed, not confirmed by a person", _at(est, row.line)))
            continue
        if status != "confirmed":
            found.append(_fail(check_id, est, f"{name}: Status '{row.status}' must be proposed or confirmed",
                               row.line))
            continue
        confirmed = row.hours()
        if confirmed is None:
            found.append(_fail(check_id, est, f"{name}: confirmed without a confirmed range", row.line))
        if not is_known(person, root):
            found.append(_fail(check_id, est, f"{name}: Confirmed by must be exactly one ROLE- or STK- id or a known "
                                              "specialisation code", row.line))
        by[person] += 1
        try:
            same = confirmed == parse_range(row.proposed)
        except ValueError:  # `estimate.range` reports it
            continue
        unchanged += same
        corrected += not same
    people = ", ".join(f"{person} ({count})" for person, count in sorted(by.items()))
    total = len(est.effort)
    return _verdict(check_id, found,
                    f"{total} ranges confirmed: {unchanged} as proposed, {corrected} corrected; by {people}",
                    est)


# --- coverage ----------------------------------------------------------------------------------------

def _cell(row, name: str) -> str:
    header = [_bare(h).lower() for h in (row.header or [])]
    index = header.index(name) if name in header else -1
    return _bare(row.cells[index]) if 0 <= index < len(row.cells) else ""


def _required_requirements(path: Path) -> set[str]:
    return {_bare(row.cells[0])
            for section, prefix in _REQUIREMENTS for row in table_rows(path, section)
            if re.fullmatch(rf"{prefix}-\d+", _bare(row.cells[0])) and not is_placeholder(row)
            and _cell(row, "priority").lower() != "wont"}


def _later_capabilities(product: Path) -> set[str]:
    if not product.is_file():
        return set()
    return {_bare(row.cells[0]) for row in table_rows(product, "first-version")
            if re.fullmatch(r"MVP-\d+", _bare(row.cells[0])) and not is_placeholder(row)
            and _cell(row, "release") == "later"}


def _check_coverage(est: Estimate, root: Path) -> list[CheckResult]:
    check_id = "estimate.coverage"
    number = round_of(est.path)
    if number is not None and number < newest_round(est.path.parent):
        return [CheckResult(check_id, CheckStatus.SKIPPED, "only the newest round is checked for coverage",
                            _at(est))]
    found: list[CheckResult] = []

    def fail(message: str, line: int | None = None) -> None:
        found.append(_fail(check_id, est, message, line))

    requirements = root / "knowledge" / "analysis" / "requirements.md"
    known = not est.past_work and requirements.is_file()
    if not est.past_work and not known:
        fail("knowledge/analysis/requirements.md is missing; write it with /analyst:requirements-spec")
    later = set() if est.past_work else _later_capabilities(root / "knowledge" / "product.md")
    required = (_required_requirements(requirements) if known else set()) | later

    covered: set[str] = set()
    for item in est.items:
        covers = [_bare(c) for c in item.covers]
        covered.update(covers)
        if est.past_work:
            if covers != [DONE]:
                fail(f"{item.id}: Covers must be '{DONE}' in past work", item.line)
            continue
        if not covers:
            fail(f"{item.id}: Covers is empty", item.line)
        for ref in covers:
            if ref == WHOLE_SCOPE:
                if _bare(item.kind) not in WHOLE_SCOPE_KINDS:
                    fail(f"{item.id}: 'scope' is allowed only for {', '.join(WHOLE_SCOPE_KINDS)}", item.line)
            elif ref not in required and (known or not ref.startswith(("REQ-", "NFR-"))):
                fail(f"{item.id}: Covers '{ref}' is not an in-scope requirement, a later capability or 'scope'",
                     item.line)
        if later.intersection(covers) and _bare(item.release) != "later":
            fail(f"{item.id}: covers a later capability, so its Release must be 'later'", item.line)

    left_out: set[str] = set()
    for row in est.not_estimated:
        ref = _bare(row.requirement)
        left_out.add(ref)
        if not _bare(row.reason):
            fail(f"{ref}: listed in not-estimated without a reason", row.line)
        if ref in covered:
            fail(f"{ref}: both covered by an item and listed in not-estimated", row.line)
    for ref in sorted(required - covered - left_out):
        fail(f"{ref}: neither covered by a work item nor listed in not-estimated")

    items_cells = {row.line: _cell(row, "items") for row in table_rows(est.path, "coverage")}
    seen: set[str] = set()
    for row in est.coverage:
        kind = _bare(row.kind)
        if kind not in KINDS:
            fail(f"'{kind}' is not a kind of work", row.line)
            continue
        if kind in seen:
            fail(f"{kind}: listed more than once in the coverage table", row.line)
        seen.add(kind)
        expected = sorted(_bare(i.id) for i in est.items if _bare(i.kind) == kind)
        none = items_cells.get(row.line, "").lower() == "none"
        if none and not _bare(row.reason):
            fail(f"{kind}: 'none' needs a reason", row.line)
        if sorted(_bare(i) for i in row.items) != expected or (not expected and not none):
            fail(f"{kind}: Items must be {', '.join(expected) or 'none'}", row.line)
    for kind in KINDS:
        if kind not in seen:
            fail(f"{kind}: has no row in the coverage table")
    if "covered" in est.art.meta and not est.past_work:
        for ref in sorted(changed_requirements(est, root)):
            fail(f"{ref}: changed since the hours were confirmed; run /estimate:revise")
    passed = "every kind of work is covered" if est.past_work else "every requirement and kind of work is covered"
    return _verdict(check_id, found, passed, est)


# --- item size ---------------------------------------------------------------------------------------

def _check_item_size(est: Estimate, root: Path) -> list[CheckResult]:
    check_id = "estimate.item-size"
    found = []
    effort = view(est).effort  # the main scenario: the others price the same work again
    for item in est.items:
        ranges = [r.hours() for r in effort if _bare(r.item) == _bare(item.id)]
        likely = sum((r.likely for r in ranges if r is not None), Decimal(0))
        if likely > MAX_ITEM_HOURS:
            found.append(CheckResult(check_id, CheckStatus.UNVERIFIED,
                                     f"{item.id}: {format_number(likely)} likely hours, above "
                                     f"{format_number(MAX_ITEM_HOURS)}; consider splitting", _at(est, item.line)))
    return _verdict(check_id, found, f"no item is above {format_number(MAX_ITEM_HOURS)} likely hours", est)


# --- mode-ratio --------------------------------------------------------------------------------------

def _check_mode_ratio(est: Estimate, root: Path) -> list[CheckResult]:
    """Whether the proposed hours of one mode look like those of another times a factor. Advice only.

    A row that a person confirmed is left out: its hours are that person's answer."""
    check_id = "estimate.mode-ratio"
    likely: dict[str, dict[str, dict[str, Decimal]]] = {}  # specialisation -> mode -> item -> likely hours
    for row in est.effort:
        hours = row.hours()
        if not _bare(row.role).startswith("SPEC-") or _bare(row.status) != "proposed" or not hours or not hours.likely:
            continue
        base, mode = split_code(_bare(row.role))
        likely.setdefault(base, {}).setdefault(mode, {})[_bare(row.item)] = hours.likely
    found, compared = [], False
    for base, modes in likely.items():
        for (first, one), (second, other) in combinations(sorted(modes.items()), 2):
            ratios = [other[item] / one[item] for item in one if item in other]
            if len(ratios) < MIN_RATIO_ITEMS:
                continue
            compared = True
            middle = median(ratios)
            if all(abs(ratio - middle) <= middle * RATIO_SPREAD for ratio in ratios):
                found.append(CheckResult(
                    check_id, CheckStatus.UNVERIFIED,
                    f"{base}: in {len(ratios)} items the likely hours of the modes "
                    f"{CELL_OF_MODE[first]} and {CELL_OF_MODE[second]} keep almost the same ratio; "
                    "argue each range from what a person does in that mode", _at(est)))
    return _verdict(check_id, found, "the hours of two modes keep no fixed ratio", est) if compared else []


# --- totals ------------------------------------------------------------------------------------------

def _check_totals(est: Estimate, root: Path) -> list[CheckResult]:
    check_id = "estimate.totals"
    try:
        expected = hour_totals(est)
    except ValueError as exc:  # `estimate.range` fails for it
        return [CheckResult(check_id, CheckStatus.SKIPPED, str(exc), _at(est))]
    found: list[CheckResult] = []

    def fail(scope: str, hours: str, problem: str, line: int | None = None) -> None:
        found.append(_fail(check_id, est, f"{scope} / {hours}: {problem}; run `estimate.py totals`", line))

    rows: dict[tuple[str, str], list] = {}
    for row in est.totals:
        rows.setdefault((_bare(row.scope), _bare(row.hours)), []).append(row)
    for scope, hours, value in expected:
        same = rows.pop((scope, hours), [])
        if len(same) != 1:
            fail(scope, hours, "has more than one row" if same else "has no row", same[1].line if same else None)
            continue
        try:
            written = Range(*(parse_number(_bare(c)) for c in (same[0].low, same[0].likely, same[0].high)))
        except ValueError:
            written = None
        if written != value:
            fail(scope, hours, f"the totals table must say {value.text()}", same[0].line)
    for (scope, hours), extra in rows.items():
        fail(scope, hours, "is not a row of the totals", extra[0].line)
    order = [(scope, hours) for scope, hours, _ in expected]
    if not found and [(_bare(r.scope), _bare(r.hours)) for r in est.totals] != order:
        fail(*order[0], "the rows of the totals table are out of order", est.totals[0].line)
    return _verdict(check_id, found, "the hour totals match the effort rows", est)


# --- changes -----------------------------------------------------------------------------------------

def _cause_problem(cause: str, outcomes: dict[str, str], changed: set[str] | None) -> str | None:
    """Why `cause` does not explain a change; None when it does. `changed` is None when ids are not compared."""
    if not cause.strip():
        return "has no cause"
    cited = _FEEDBACK_RE.findall(cause)
    for ref in cited:
        if ref not in outcomes:
            return f"cites {ref}, which is not a feedback row of this file"
        if outcomes[ref] != "accepted":
            return f"cites {ref}, whose outcome is not 'accepted'"
    if cited:
        return None
    refs = _REQUIREMENT_RE.findall(cause)
    if refs and (changed is None or changed.intersection(refs)):
        return None
    words = _REQUIREMENT_RE.sub(" ", cause).split()
    if sum(any(c.isalnum() for c in word) for word in words) >= MIN_REASON_WORDS:
        return None
    return (f"the cause must be an accepted FB- id, a changed requirement or a text of at least "
            f"{MIN_REASON_WORDS} words")


def _check_changes(est: Estimate, root: Path) -> list[CheckResult]:
    check_id = "estimate.changes"

    def status(value: CheckStatus, message: str) -> list[CheckResult]:
        return [CheckResult(check_id, value, message, _at(est))]

    number = round_of(est.path) or 0
    if number < 2:
        return status(CheckStatus.SKIPPED, "the first round has nothing to compare with")
    source = previous_round(est.path)
    if source is None:
        return status(CheckStatus.UNVERIFIED, f"the file of round {number - 1} is missing")
    old = load_estimate(source)
    if isinstance(old, CheckResult):
        return status(CheckStatus.UNVERIFIED, f"{source.name} cannot be read: {old.message}")
    try:
        expected = compute_changes(old, est)
    except ValueError as exc:
        return status(CheckStatus.UNVERIFIED, str(exc))

    def key(row: ChangeRow) -> tuple[str, str, str, str]:
        return _bare(row.change), _bare(row.item), _bare(row.difference), _bare(row.unit)

    if [key(r) for r in est.changes] != [key(r) for r in expected]:
        line = est.changes[0].line if est.changes else None
        return [_fail(check_id, est, "the changes table is not up to date; run estimate.py changes", line)]
    outcomes = {_bare(f.id): _bare(f.outcome) for f in est.feedback}
    changed = set(changed_requirements(old, root)) if number >= newest_round(est.path.parent) else None
    found: list[CheckResult] = []
    for row in est.changes:
        if _bare(row.change) == TOTAL:
            continue
        problem = _cause_problem(row.cause, outcomes, changed)
        if problem:
            found.append(_fail(check_id, est, f"{_bare(row.item)}: {problem}", row.line))
    return _verdict(check_id, found, "every change has a cause", est)


# --- entry point -------------------------------------------------------------------------------------

ESTIMATE_CHECKS: tuple[Callable[[Estimate, Path], list[CheckResult]], ...] = (
    _check_range,
    _check_scenarios,
    _check_reason,
    _check_source,
    _check_confirmed,
    _check_coverage,
    _check_item_size,
    _check_mode_ratio,
    _check_totals,
    _check_changes,
)


def check_estimate_artifact(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    """All checks of one parsed estimate or cost case. Other artifact types yield no results."""
    name = art.meta.get("artifact")
    atype = ESTIMATE_ARTIFACTS.get(name) if isinstance(name, str) else None
    if atype is None:
        return []
    root = Path(root)
    sections = list(atype.sections)
    if (round_of(art.path) or 0) >= 2:
        sections += ROUND_SECTIONS[atype.name]
    results = required_sections(art, sections)
    results += check_inputs(art, root)
    leaks = check_no_rates(art, root)
    frozen = check_frozen(art)
    if atype.name != "estimate":
        # A cost case lists `estimate.` checks only when they found something.
        quiet = (CheckStatus.PASSED, CheckStatus.SKIPPED)
        return results + [r for r in leaks + frozen if r.status not in quiet] + check_source(art)
    results += leaks + frozen  # before the tables are read: a file with a broken table can leak or be changed too
    est = load_estimate(art.path)
    if isinstance(est, CheckResult):
        return results + [est]
    for check in ESTIMATE_CHECKS:
        results += check(est, root)
    return results
