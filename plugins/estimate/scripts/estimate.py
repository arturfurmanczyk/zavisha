# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "openpyxl>=3.1.5", "python-docx>=1.2.0"]
# ///
"""Every command of the estimate skills: uv run --script estimate.py COMMAND [options] [--root PATH]

Commands: new, status, confirm, totals, check, rates set, rates status, use-rates, feedback add, feedback set, revise,
changes, cost-case, export, specialisations list, specialisations add, effort set, effort replace, effort remove,
scenario list, scenario set, scenario remove, scenario main, scenario cost, traces, cover, drop, market add,
market remove, market list, market show, market accept. A command works on the newest round unless it takes --round.
Who does the work is a ROLE-, STK- or SPEC- id.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. No output holds a rate of rates.yml;
`market list` shows the published figures of market-rates.yml with their sources.
Exit codes: 0 ok, 1 failed, 2 error or unverified.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core.artifact import parse_artifact  # noqa: E402
from zavisha_core.config import project_language  # noqa: E402
from zavisha_core.estimate_calc import hour_totals, write_totals  # noqa: E402
from zavisha_core.estimate_changes import write_changes  # noqa: E402
from zavisha_core.estimate_checks import check_estimate_artifact  # noqa: E402
from zavisha_core.estimate_confirm import confirm, waiting_rows  # noqa: E402
from zavisha_core.estimate_cost_case import refresh  # noqa: E402
from zavisha_core.estimate_digest import is_frozen  # noqa: E402
from zavisha_core.estimate_effort_edit import (drop_item, remove_role, replace_role,  # noqa: E402
                                               set_hours, set_last_commit)
from zavisha_core.estimate_market import (FIELDS, LEVELS, MARKET_CHECK, MARKET_REL, Group,  # noqa: E402
                                          Observation, add_observation, group_for, groups, load_market,
                                          remove_observation, set_shown, shown)
from zavisha_core.estimate_market import set_hours as set_market_hours  # noqa: E402
from zavisha_core.estimate_market_accept import accept_rates, mark_replaced  # noqa: E402
from zavisha_core.estimate_new import create_cost_case, create_estimate  # noqa: E402
from zavisha_core.estimate_people import (CATALOG, HOUR_ID_RE, PERSON_ID_RE, SPEC_ID,  # noqa: E402
                                          add_specialisation, specialisations, split_code)
from zavisha_core.estimate_rates import (AMOUNTS, RATES_REL, RateSet, load_rates, protected_path,  # noqa: E402
                                         rate_of, set_rates)
from zavisha_core.estimate_rounds import add_feedback, next_round, set_outcome, store_covered  # noqa: E402
from zavisha_core.estimate_scenario_edit import (promote_scenario, remove_scenario,  # noqa: E402
                                                 set_cost_scenarios, set_scenario)
from zavisha_core.estimate_scenarios import (CELL_OF_MODE, MODE_OF_CELL, missing_rows, scenarios,  # noqa: E402
                                             unused_rows, view)
from zavisha_core.estimate_spec import (DEFAULT_RUNNING_YEARS, OUTCOMES, PAST_WORK, Estimate,  # noqa: E402
                                        format_number, load_estimate, parse_range, round_files)
from zavisha_core.estimate_tables import edit_row, write_text  # noqa: E402
from zavisha_core.knowledge_checks import is_no_data, table_rows  # noqa: E402
from zavisha_core.offer_secrets import offer_rate_sets  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.spec_engine import slugify  # noqa: E402
from zavisha_core.work_log_spec import closed_billed, closed_rate_sets  # noqa: E402
from zavisha_core.work_traces import collect, format_traces, resolve_commit  # noqa: E402

TEMPLATES = PLUGIN / "templates" / "estimate"
EXPORT_KINDS = ("docx", "xlsx")
_SET_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_CURRENCY_RE = re.compile(r"[A-Z]{3}")
_LANG_RE = re.compile(r"[a-z]{2}")
_ITEM_RE = re.compile(r"WI-[0-9]+")
_CHANGED_RE = re.compile(r"(?:WI|COST)-[0-9]+|scenario:[^=|]{1,30}")
_COST_RE = re.compile(r"COST-[0-9]+")
_FEEDBACK_RE = re.compile(r"FB-[0-9]+")
_COMMIT_RE = re.compile(r"none|[0-9a-f]{4,40}")


class _Problem(Exception):
    """The command cannot run. The message must not repeat a value that may be a rate."""

    def __init__(self, message: str, status: CheckStatus = CheckStatus.FAILED) -> None:
        super().__init__(message)
        self.status = status


class _Parser(argparse.ArgumentParser):
    """A wrong argument is reported without its value: it may be a rate typed in the wrong place."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> None:
        if message.startswith("the following arguments are required") or message.endswith("expected one argument"):
            safe = message
        elif ": invalid " in message:
            safe = f"{message.split(': invalid ')[0]}: invalid value"
        else:
            safe = "unknown or wrong arguments"
        raise _Problem(f"{safe}; see `{self.prog} --help`", CheckStatus.ERROR)


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _info(check_id: str, message: str, location: Path | None = None,
          status: CheckStatus = CheckStatus.PASSED) -> CheckResult:
    return CheckResult(check_id, status, message, None if location is None else str(location))


# --- files ---------------------------------------------------------------------------------------------

def _folder(root: Path, slug: str) -> Path:
    name = slugify(slug)
    folder = root / "knowledge" / "estimates" / name
    if not name or not round_files(folder):
        raise _Problem("there is no estimate with this slug; create it with `new`")
    return folder


def _round_path(root: Path, slug: str, number: int | None = None) -> tuple[int, Path]:
    """(round, estimate file) of round `number`, or of the newest one."""
    rounds = round_files(_folder(root, slug))
    wanted = max(rounds) if number is None else number
    if wanted not in rounds:
        raise _Problem("the estimate has no such round")
    return wanted, rounds[wanted]


def _loaded(path: Path) -> Estimate:
    est = load_estimate(path)
    if isinstance(est, CheckResult):
        raise _Problem(est.message, est.status)
    return est


def _all_rounds(root: Path) -> list[Estimate]:
    """Every round of every estimate. A round that cannot be read stops the command: it may be a frozen one."""
    base = root / "knowledge" / "estimates"
    folders = sorted(p for p in base.iterdir() if p.is_dir()) if base.is_dir() else []
    found = []
    for folder in folders:
        for path in round_files(folder).values():
            est = load_estimate(path)
            if isinstance(est, CheckResult):
                raise _Problem(f"{folder.name}/{path.name} cannot be read: {est.message}", est.status)
            found.append(est)
    return found


# --- commands ------------------------------------------------------------------------------------------

def _new(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, results = create_estimate(root, args.slug, TEMPLATES, date.today(), estimated=args.estimated,
                                 currency=args.currency, amounts=args.amounts, running_years=args.years,
                                 hours_per_day=args.hours_per_day, way_of_working=args.way_of_working,
                                 basis=PAST_WORK if args.basis else "", covered=args.covered,
                                 last_commit=args.last_commit or "")
    return results


def _status(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    number, path = _round_path(root, args.slug)
    est = _loaded(path)
    sent = est.art.meta.get("sent")
    statuses = [_bare(row.status) for row in est.effort]
    feedback = [_bare(f.id) for f in est.feedback if _bare(f.outcome) == "open"]
    folder = root / "exports" / "estimates" / path.parent.name
    exported = sorted(p.name for p in folder.iterdir()
                      if p.is_file() and not p.name.startswith(("~", "."))) if folder.is_dir() else []
    lines = (
        f"newest round: {number}",
        f"status: {est.art.meta.get('status', '')}",
        f"sent: {f'yes, {sent}' if sent else 'no'}",
        f"rows: {statuses.count('proposed')} proposed, {statuses.count('confirmed')} confirmed",
        f"open feedback: {', '.join(feedback) or 'none'}",
        f"exported files: {', '.join(exported) or 'none'}",
    )
    if est.past_work:
        lines += (
            f"basis: {PAST_WORK}",
            f"covered: {est.context.get('Covered', '')}",
            f"last commit: {est.context.get('Last commit', '')}",
        )
    return [_info("estimate.status", line, path) for line in lines]


def _confirm(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    rows = []
    for position, entry in enumerate(args.rows.split(",") if args.rows else [], start=1):
        role, colon, item = entry.strip().partition(":")
        if not (colon and HOUR_ID_RE.fullmatch(role.strip()) and _ITEM_RE.fullmatch(item.strip())):
            raise _Problem(f"--rows: entry {position} must be ID:WI-NNN, where ID is a ROLE-, STK- or SPEC- id")
        rows.append((role.strip(), item.strip()))
    if args.hours is not None:  # checked here: the core repeats a wrong range in its message
        try:
            ordered = parse_range(args.hours).ordered
        except ValueError:
            ordered = False
        if not ordered:
            raise _Problem("--hours must be 'low / likely / high' with 0 <= low <= likely <= high")
    _, path = _round_path(root, args.slug)
    if args.items is not None:
        if args.hours is not None:
            raise _Problem("--hours needs --rows with one row")
        items = [item.strip() for item in args.items.split(",")]
        if not all(_ITEM_RE.fullmatch(item) for item in items):
            raise _Problem("--items must be WI-NNN,WI-NNN")
        rows = waiting_rows(_loaded(path), items)
        without = [item for item in dict.fromkeys(items) if item not in {i for _, i in rows}]
        if without:
            raise _Problem(f"no row waits for an answer in: {', '.join(without)}")
    return confirm(path, rows, args.by, args.hours)


def _totals(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug)
    results = write_totals(path)
    if any(r.status is not CheckStatus.PASSED for r in results) or _loaded(path).past_work:
        return results
    return results + store_covered(path, root)


def _check(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    number, path = _round_path(root, args.slug, args.round)
    lang = project_language(root)
    results: list[CheckResult] = []
    case = path.parent / f"cost-case-r{number}.md"
    for file in (path, case):
        if file == case and not case.is_file():
            continue
        art = parse_artifact(file)
        if isinstance(art, CheckResult):
            results.append(art)
            continue
        found = check_estimate_artifact(art, root, lang)
        if not found:
            found = [_info("estimate.type", "the file is not an estimate or a cost case", file, CheckStatus.FAILED)]
        results += found
    return results


def _used_sets(root: Path) -> frozenset[str] | CheckResult:
    """The rate sets that approved or sent rounds and offers and closed work logs used. An unreadable file stops the
    command: it may be one of them. Every command that writes rates needs this and `_filled_in_later`."""
    closed = closed_rate_sets(root)
    if isinstance(closed, CheckResult):
        return closed
    offered = offer_rate_sets(root)
    if isinstance(offered, CheckResult):
        return offered
    return closed | offered | {_bare(est.rate_set) for est in _all_rounds(root) if is_frozen(est.art)}


def _filled_in_later(root: Path, set_name: str, values: dict[str, str]) -> list[CheckResult]:
    """Refusals of new rates that a closed work log was reported without: `set_rates` would fill them in, and a later
    export would differ from the report that was sent."""
    billed = closed_billed(root, set_name)
    if isinstance(billed, CheckResult):
        return [billed]
    sets = load_rates(root)
    if isinstance(sets, CheckResult) or set_name not in sets:  # `set_rates` reports both
        return []
    known = sets[set_name].rates
    return [_info("estimate.rates", f"set '{set_name}': the rate of {code} cannot be filled in: a closed period "
                                    "already uses this set; use a new set", root / RATES_REL, CheckStatus.FAILED)
            for code, rate in values.items()
            if code in billed and known.get(code) is None and not is_no_data(rate)]


def _rates_set(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    values: dict[str, str] = {}
    for position, entry in enumerate(args.values, start=1):
        role, equals, rate = entry.partition("=")
        if not equals:
            raise _Problem(f"entry {position} must be ID=rate, where ID is a ROLE-, STK- or SPEC- id")
        if role in values:
            raise _Problem(f"entry {position} repeats a role")
        values[role] = rate
    used = _used_sets(root)
    if isinstance(used, CheckResult):
        return [used]
    refused = _filled_in_later(root, args.set_name, values)
    if refused:
        return refused
    before = load_rates(root)
    results = set_rates(root, args.set_name, values, date.today(), args.currency, args.amounts, used_sets=used)
    after = load_rates(root)
    if any(r.status is not CheckStatus.PASSED for r in results) or isinstance(after, CheckResult):
        return results
    old = before[args.set_name].rates if args.set_name in before else {}
    new = after[args.set_name].rates
    return results + mark_replaced(root, args.set_name, [code for code in values if new.get(code) != old.get(code)])


def _rates_status(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    sets = load_rates(root)
    if isinstance(sets, CheckResult):
        return [sets]
    roles = {_bare(row.role) for est in _all_rounds(root) for row in est.effort}
    roles |= {role for rates in sets.values() for role in rates.rates}
    roles = {role for role in roles if HOUR_ID_RE.fullmatch(role)}

    def line(label: str, rates: RateSet | None) -> CheckResult:
        known = {role for role in roles if rate_of(rates, role) is not None}
        general = sorted(role for role in known if rates.rates.get(role) is None)  # only a code with a mode
        note = f"; general rate used for: {', '.join(general)}" if general else ""
        return _info("estimate.rates", f"{label}: with a rate: {', '.join(sorted(known)) or 'none'}; "
                                       f"without a rate: {', '.join(sorted(roles - known)) or 'none'}{note}",
                     root / RATES_REL)

    if not sets:
        return [line("no rate set", None)]
    return [line(f"set '{name}'", rates) for name, rates in sets.items()]


def _use_rates(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    name = args.set_name
    if not _SET_RE.fullmatch(name):
        raise _Problem("a set name has 1 to 40 small letters, digits and '-', and does not start with '-'")
    sets = load_rates(root)
    if isinstance(sets, CheckResult):
        return [sets]
    if (root / RATES_REL).exists() and name not in sets:
        raise _Problem("there is no rate set with this name; add it with `rates set`")
    _, path = _round_path(root, args.slug)
    if is_frozen(_loaded(path).art):
        raise _Problem("the estimate is approved or sent and is not changed")
    row = next((r for r in table_rows(path, "context") if _bare(r.cells[0]).lower() == "rate set"), None)
    if row is None:
        raise _Problem("the context table has no 'Rate set' row")
    try:
        content = edit_row(path.read_bytes().decode("utf-8"), "context", row.line, {"Value": name})
    except ValueError as exc:
        raise _Problem(str(exc)) from None
    write_text(path, content)
    return [_info("estimate.use-rates", f"the context names the rate set '{name}'", path)]


def _feedback_add(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug)
    return add_feedback(path, args.text, args.role, args.outcome, args.reason)


def _feedback_set(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug)
    return set_outcome(path, args.id, args.outcome, args.reason)


def _revise(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _folder(root, args.slug)
    path, results = next_round(root, args.slug, datetime.now(), TEMPLATES, sent=args.sent == "yes")
    if any(r.status in (CheckStatus.FAILED, CheckStatus.ERROR) for r in results):
        return results
    return results + [_info("estimate.status", f"the newest round is {path.name}", path)]


def _changes(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    causes: dict[str, str] = {}
    for position, entry in enumerate(args.cause, start=1):
        key, equals, cause = entry.partition("=")
        if not (equals and _CHANGED_RE.fullmatch(key.strip()) and cause.strip()):
            raise _Problem(f"--cause: entry {position} must be ID=cause")
        causes[key.strip()] = cause.strip()
    _, path = _round_path(root, args.slug)
    return write_changes(path, causes)


def _cost_case(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    number, path = _round_path(root, args.slug)
    case = path.parent / f"cost-case-r{number}.md"
    results: list[CheckResult] = []
    if not case.exists():
        _, results = create_cost_case(root, path.parent.name, number, TEMPLATES, date.today())
        if any(r.status is CheckStatus.FAILED for r in results):
            return results
    return results + refresh(case)


def _export(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    from zavisha_core.estimate_export import export  # here: only this command writes Word and Excel

    number, path = _round_path(root, args.slug, args.round)
    if args.only:
        kinds = (args.only,)
    else:
        est = load_estimate(path)  # a file that cannot be read is reported by `export`
        kinds = ("xlsx",) if isinstance(est, Estimate) and est.past_work else EXPORT_KINDS
    return export(root, path.parent.name, number, kinds, args.overwrite)


def _specialisations_list(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    built_in = {entry[0] for entry in CATALOG}
    names = specialisations(root, args.lang or project_language(root))
    return [_info("estimate.specialisations", f"{code}: {name} ({'built-in' if code in built_in else 'project'})")
            for code, name in names.items()]


def _specialisations_add(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return add_specialisation(root, args.code, args.name)


def _effort_set(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug)
    return set_hours(path, args.item, args.role, args.proposed, args.reason)


def _effort_replace(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug)
    return replace_role(path, args.items, args.source, args.target)


def _effort_remove(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug)
    return remove_role(path, args.items, args.role)


def _modes(entries: list[str]) -> dict[str, str]:
    """`SPEC-developer=ai` entries as {code: cell}. A wrong entry is reported by its place, never by its text."""
    modes: dict[str, str] = {}
    for position, entry in enumerate(entries, start=1):
        code, equals, mode = entry.partition("=")
        if not equals or not re.fullmatch(SPEC_ID, code) or code in modes:
            raise _Problem(f"--mode: entry {position} must be SPEC-code=mode")
        if mode not in MODE_OF_CELL:
            raise _Problem(f"--mode: entry {position} must be SPEC-code=mode, where mode is without-ai, ai or native")
        modes[code] = mode
    return modes


def _hours_of(est: Estimate) -> str:
    """The hours of everything as low / likely / high; business and yearly hours only when there are any."""
    try:
        found = {hours: value for scope, hours, value in hour_totals(est) if scope == "all"}
    except ValueError:
        return "hours cannot be read"
    shown = [f"{label} {' / '.join(format_number(n) for n in (v.low, v.likely, v.high))} h"
             for label, v in (("hours", found["own"]), ("business time", found["business"]),
                              ("per year", found["yearly"])) if v.high or label == "hours"]
    return ", ".join(shown)


def _scenario_list(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug)
    est = _loaded(path)
    found = scenarios(est)
    if not found:
        return [_info("estimate.scenario", "no scenarios", path)]
    results = []
    for number, scenario in enumerate(found):
        name = scenario.name + (" (main)" if number == 0 else "")
        modes = ", ".join(f"{base} {CELL_OF_MODE[mode]}" for base, mode in scenario.modes.items())
        missing = ", ".join(f"{code} / {item}" for item, code in missing_rows(est, scenario.name))
        hours = "" if missing else f"; {_hours_of(view(est, scenario.name))}"
        results.append(_info("estimate.scenario", f"{name}: {modes}; missing rows: {missing or 'none'}{hours}", path))
    unused = ", ".join(f"{_bare(row.role)} / {_bare(row.item)}" for row in unused_rows(est))
    if unused:
        results.append(_info("estimate.scenario", f"rows no scenario uses: {unused}", path))
    return results


def _scenario_set(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    modes = _modes(args.mode)
    _, path = _round_path(root, args.slug)
    return set_scenario(path, args.name, modes, preview=args.preview, remove_confirmed=args.remove_confirmed)


def _scenario_remove(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug)
    return remove_scenario(path, args.name, preview=args.preview, remove_confirmed=args.remove_confirmed)


def _scenario_main(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug)
    return promote_scenario(path, args.name)


def _scenario_cost(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug)
    names = [] if args.names == "all" else [name.strip() for name in args.names.split(",")]
    return set_cost_scenarios(path, args.cost, names)


def _not_set_up(root: Path) -> str | None:
    """Why the project is not ready for past work; git history is read only after this gives None."""
    if not (root / ".zavisha" / "config.yml").is_file():
        return "the project is not set up; run `/zavisha:init`"
    for rel in (RATES_REL, "exports/estimates/"):
        found = protected_path(root, rel)
        if found.status is not CheckStatus.PASSED:
            return f"{rel}: {found.message}"
    return None


def _traces(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    problem = _not_set_up(root)
    if problem:
        return [_info("estimate.traces", problem, status=CheckStatus.FAILED)]
    found = collect(root, since_commit=args.since_commit, start=args.start, end=args.end, path=args.path)
    if isinstance(found, CheckResult):
        return [found]
    return [_info("estimate.traces", line) for line in format_traces(found)]


def _cover(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug)
    commit = resolve_commit(root, args.last_commit)
    if commit is None:
        raise _Problem("this commit is not in the history")
    return set_last_commit(path, commit)


def _drop(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug)
    return drop_item(path, args.item, args.reason)


# --- market rates --------------------------------------------------------------------------------------

def _market_add(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    values = {name: getattr(args, name) for name in FIELDS}
    return add_observation(root, values, date.today(), replace=args.replace)


def _market_remove(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return remove_observation(root, args.id)


def _market_show(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return set_shown(root, args.kind, args.country)


def _figures(low, typical, high) -> str:
    return ", ".join(f"{label} {format_number(number)}" for label, number in
                     (("lowest", low), ("typical", typical), ("highest", high)) if number is not None)


def _group_lines(group: Group, stands_for: list[str]) -> list[str]:
    head = f"{group.code}, {group.kind}, {group.currency} {group.amounts}, {group.country}: "
    if group.typical is None:
        head += f"no data, {group.publishers} of the 3 publishers that are needed"
    else:
        head += (f"{_figures(group.lowest, group.typical, group.highest)}, mean {format_number(group.mean)} per hour; "
                 f"{group.publishers} publishers")
    head += f"; oldest {group.oldest}" if group.oldest else ""
    if stands_for:
        head += f"; also stands for {', '.join(stands_for)}, which has no group of its own here"

    def source(seen: Observation, reason: str = "") -> str:
        figures = ", ".join(f"{label} {format_number(number)}" for label, number in
                            (("low", seen.low), ("typical", seen.typical), ("high", seen.high)) if number is not None)
        return (f"{seen.id}: {f'not counted: {reason}; ' if reason else ''}{figures} per {seen.per}; {seen.publisher} "
                f"({seen.source_type}), {seen.url}, {seen.place}; published {seen.published}, "
                f"read {seen.read.isoformat()}")

    return [head, *group.remarks, *(source(seen) for seen in group.used),
            *(source(seen, reason) for seen, reason in group.unused)]


def _market_list(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    """The published figures. The rates file is not read here, so none of its rates can be shown."""
    codes = None
    if args.slug is not None:
        rows = _loaded(_round_path(root, args.slug)[1]).effort
        codes = sorted({code for row in rows if HOUR_ID_RE.fullmatch(code := _bare(row.role))})
    if args.hours_per_day is not None or args.hours_per_month is not None:
        kept = set_market_hours(root, args.hours_per_day, args.hours_per_month)
        if any(r.status is not CheckStatus.PASSED for r in kept):
            return kept
    market = load_market(root)
    if isinstance(market, CheckResult):
        return [market]
    path = root / MARKET_REL
    found = groups(market, date.today())
    codes = sorted({group.code for group in found}) if codes is None else codes
    wanted = {name for code in codes for name in (code, split_code(code)[0])}
    kind, country = shown(market)
    hours = ", ".join(f"{format_number(number)} hours per {unit}" for unit, number in
                      (("day", market.hours_per_day), ("month", market.hours_per_month)) if number is not None)
    results = [_info(MARKET_CHECK, f"shown: {kind}, {country or 'no country chosen'}; {hours or 'no hours given'}",
                     path)]
    if not market.observations:
        results.append(_info(MARKET_CHECK, "no observations", path))
    for group in found:
        if group.code not in wanted:
            continue
        stands_for = [code for code in codes if code != group.code and group_for(
            found, code, group.kind, group.currency, group.amounts, group.country) is group]
        results += [_info(MARKET_CHECK, line) for line in _group_lines(group, stands_for)]
    for code in codes:
        if not any(group.code in (code, split_code(code)[0]) and group.kind == kind
                   and country in (None, group.country) for group in found):
            results.append(_info(MARKET_CHECK, f"{code}, {kind}{f', {country}' if country else ''}: no data, "
                                               "no observation of this kind and country"))
    return results


def _market_accept(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    used = _used_sets(root)
    if isinstance(used, CheckResult):
        return [used]
    return accept_rates(root, args.set_name, args.level, [code.strip() for code in args.codes.split(",")],
                        date.today(), used_sets=used, filled_in_later=_filled_in_later, kind=args.kind,
                        country=args.country)


# --- arguments -----------------------------------------------------------------------------------------

def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise ValueError("not above zero")
    return value


def _matching(pattern: re.Pattern[str]):
    """An argument type: the core repeats a wrong value of these arguments, so it is refused before it gets there."""
    def check(text: str) -> str:
        if not pattern.fullmatch(text):
            raise ValueError("wrong form")
        return text
    return check


def _items(text: str) -> list[str]:
    """`WI-001,WI-002` as a list; the core refuses a repeated item."""
    check = _matching(_ITEM_RE)
    return [check(entry.strip()) for entry in text.split(",")]


def _parser() -> _Parser:
    parser = _Parser(prog="estimate.py", description="Effort estimates, cost cases and their rounds.")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(group, name: str, run, slug: bool = True) -> argparse.ArgumentParser:
        sub = group.add_parser(name)
        sub.set_defaults(run=run)
        sub.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
        if slug:
            sub.add_argument("--slug", required=True)
        return sub

    new = command(commands, "new", _new)
    new.add_argument("--estimated", required=True)
    new.add_argument("--currency", type=_matching(_CURRENCY_RE), required=True)
    new.add_argument("--amounts", choices=AMOUNTS, default="net")
    new.add_argument("--years", type=_positive, default=DEFAULT_RUNNING_YEARS)
    new.add_argument("--hours-per-day", type=_positive, default=8)
    new.add_argument("--way-of-working", default="")
    new.add_argument("--basis", choices=("past-work",), default=None)
    new.add_argument("--covered", default="")
    new.add_argument("--last-commit", type=_matching(_COMMIT_RE), default=None)  # argparse would check a "" default

    traced = command(commands, "traces", _traces, slug=False)
    traced.add_argument("--since-commit", default=None)
    traced.add_argument("--from", dest="start", default=None, help="YYYY-MM-DD")
    traced.add_argument("--to", dest="end", default=None, help="YYYY-MM-DD")
    traced.add_argument("--path", default=None)
    command(commands, "cover", _cover).add_argument("--last-commit", required=True)
    dropping = command(commands, "drop", _drop)
    dropping.add_argument("--item", type=_matching(_ITEM_RE), required=True)
    dropping.add_argument("--reason", required=True)

    command(commands, "status", _status)
    confirmed = command(commands, "confirm", _confirm)
    chosen = confirmed.add_mutually_exclusive_group(required=True)
    chosen.add_argument("--rows", help="ROLE-001:WI-001,SPEC-developer:WI-001 (ROLE-, STK- or SPEC- ids)")
    chosen.add_argument("--items", help="WI-001,WI-002: every proposed row of these items, in every scenario")
    confirmed.add_argument("--by", type=_matching(PERSON_ID_RE), required=True, help="ROLE-, STK- or SPEC- id")
    confirmed.add_argument("--hours", default=None, help="own 'low / likely / high' for one row")
    command(commands, "totals", _totals)
    command(commands, "check", _check).add_argument("--round", type=_positive, default=None)

    rates = commands.add_parser("rates").add_subparsers(dest="rates_command", required=True)
    setting = command(rates, "set", _rates_set, slug=False)
    setting.add_argument("--set", dest="set_name", required=True)
    setting.add_argument("--currency", default=None)
    setting.add_argument("--amounts", choices=AMOUNTS, default=None)
    setting.add_argument("values", nargs="*", metavar="ID=rate", help="ID is a ROLE-, STK- or SPEC- id")
    command(rates, "status", _rates_status, slug=False)

    special = commands.add_parser("specialisations").add_subparsers(dest="specialisations_command", required=True)
    command(special, "list", _specialisations_list, slug=False).add_argument("--lang", type=_matching(_LANG_RE),
                                                                             default=None)
    own = command(special, "add", _specialisations_add, slug=False)
    own.add_argument("--code", required=True, help="SPEC- id")
    own.add_argument("--name", required=True)

    effort = commands.add_parser("effort").add_subparsers(dest="effort_command", required=True)
    proposing = command(effort, "set", _effort_set)
    proposing.add_argument("--item", type=_matching(_ITEM_RE), required=True)
    proposing.add_argument("--role", type=_matching(HOUR_ID_RE), required=True, help="ROLE-, STK- or SPEC- id")
    proposing.add_argument("--proposed", required=True, help="'low / likely / high'")
    proposing.add_argument("--reason", required=True)
    replacing = command(effort, "replace", _effort_replace)
    replacing.add_argument("--items", type=_items, required=True, help="WI-001,WI-002")
    replacing.add_argument("--from", dest="source", type=_matching(HOUR_ID_RE), required=True)
    replacing.add_argument("--to", dest="target", type=_matching(HOUR_ID_RE), required=True)
    removing = command(effort, "remove", _effort_remove)
    removing.add_argument("--items", type=_items, required=True, help="WI-001,WI-002")
    removing.add_argument("--role", type=_matching(HOUR_ID_RE), required=True, help="ROLE-, STK- or SPEC- id")

    scenario_group = commands.add_parser("scenario").add_subparsers(dest="scenario_command", required=True)
    command(scenario_group, "list", _scenario_list)
    setting_scenario = command(scenario_group, "set", _scenario_set)
    setting_scenario.add_argument("--name", required=True)
    setting_scenario.add_argument("--mode", nargs="+", action="extend", default=[], metavar="SPEC-code=mode",
                                  help="SPEC- code without ending = without-ai, ai or native")
    setting_scenario.add_argument("--preview", action="store_true")
    setting_scenario.add_argument("--remove-confirmed", action="store_true")
    removing_scenario = command(scenario_group, "remove", _scenario_remove)
    removing_scenario.add_argument("--name", required=True)
    removing_scenario.add_argument("--preview", action="store_true")
    removing_scenario.add_argument("--remove-confirmed", action="store_true")
    making_main = command(scenario_group, "main", _scenario_main)
    making_main.add_argument("--name", required=True)
    costed = command(scenario_group, "cost", _scenario_cost)
    costed.add_argument("--cost", type=_matching(_COST_RE), required=True, help="COST-NNN")
    costed.add_argument("--names", required=True, help="scenario names separated by commas, or all")

    command(commands, "use-rates", _use_rates).add_argument("--set", dest="set_name", required=True)

    market = commands.add_parser("market").add_subparsers(dest="market_command", required=True)
    observing = command(market, "add", _market_add, slug=False)  # the core names every missing or wrong field
    for name in FIELDS:
        observing.add_argument(f"--{name.replace('_', '-')}", default="")
    observing.add_argument("--replace", action="store_true", help="in place of the one of the same publisher")
    command(market, "remove", _market_remove, slug=False).add_argument("--id", required=True, help="MR-NNN")
    listing = command(market, "list", _market_list, slug=False)
    listing.add_argument("--slug", default=None, help="only the codes of the newest round of this estimate")
    listing.add_argument("--hours-per-day", default=None, help="kept in the file")
    listing.add_argument("--hours-per-month", default=None, help="kept in the file")
    showing = command(market, "show", _market_show, slug=False)
    showing.add_argument("--kind", required=True)
    showing.add_argument("--country", required=True, help="two capital letters")
    accepting = command(market, "accept", _market_accept, slug=False)
    accepting.add_argument("--set", dest="set_name", required=True)
    accepting.add_argument("--level", required=True, help=", ".join(LEVELS))
    accepting.add_argument("--codes", required=True, help="SPEC-code,SPEC-code")
    accepting.add_argument("--kind", default=None, help="default: the shown kind, when it is client-price")
    accepting.add_argument("--country", default=None, help="default: the shown country")

    feedback = commands.add_parser("feedback").add_subparsers(dest="feedback_command", required=True)
    added = command(feedback, "add", _feedback_add)
    added.add_argument("--text", required=True)
    added.add_argument("--role", required=True, help="ROLE-, STK- or SPEC- id")
    changed = command(feedback, "set", _feedback_set)
    changed.add_argument("--id", type=_matching(_FEEDBACK_RE), required=True)
    for sub in (added, changed):
        sub.add_argument("--outcome", choices=OUTCOMES, required=True)
        sub.add_argument("--reason", default="")

    command(commands, "revise", _revise).add_argument("--sent", choices=("yes", "no"), required=True)
    command(commands, "changes", _changes).add_argument("--cause", nargs="+", action="extend", default=[],
                                                        metavar="ID=cause")
    command(commands, "cost-case", _cost_case)
    exported = command(commands, "export", _export)
    exported.add_argument("--round", type=_positive, default=None)
    exported.add_argument("--only", choices=EXPORT_KINDS, default=None)
    exported.add_argument("--overwrite", action="store_true")
    return parser


def _run(argv: list[str] | None) -> list[CheckResult]:
    try:
        args = _parser().parse_args(argv)
        root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve()
        if not root.is_dir():
            raise _Problem("the project root is not a folder", CheckStatus.ERROR)
        return args.run(root, args)
    except _Problem as exc:
        return [CheckResult("estimate.command", exc.status, str(exc))]
    except Exception as exc:  # never a traceback; the text of the exception may hold a rate, so only its type is named
        return [CheckResult("estimate.command", CheckStatus.ERROR,
                            f"the command could not finish ({type(exc).__name__})")]


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    results = _run(argv)
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
