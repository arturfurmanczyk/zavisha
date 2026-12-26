"""Create a work log from its template, and change the entries and settings of an open one.

A change is all or nothing: with any problem no byte of the file changes."""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from .analysis_spec import _add_to_index, _ensure_knowledge_file, _set_meta, _write
from .config import project_language
from .diagram_table_write import _ending, _locate, _row_text
from .estimate_new import _INDEX, _cell, _prepare
from .estimate_people import PERSON_ID_RE
from .estimate_spec import _bare, format_number
from .estimate_tables import edit_row, write_text
from .i18n import localize_template
from .knowledge_checks import ID_RE, _split_row
from .results import CheckResult, CheckStatus
from .work_log_calc import pool_lines, pool_state, write_totals
from .work_log_checks import NAMED_SET, _entry_problems
from .work_log_spec import (FIELDS, Entry, Period, WorkLog, load_all, load_work_log, log_files, log_path,
                            named_by_estimate, parse_currency, parse_period, parse_pool, parse_step, parse_warn,
                            parse_yes_no)

_CHECK_ID = "work-log.create"
_EDIT_ID = "work-log.edit"
_POOL_ID = "work-log.pool"

MAX_ENTRIES = 12
_MAX_WORK = 200
MARKET_SET = ("this set holds rates taken from the market, which are not the prices agreed with the client; name "
              "another set, or confirm that it is meant for the client")
_CLOSED = "this period is closed; add a correction to the next period"
_WL_RE = re.compile(r"WL-([0-9]+)")
_HASH_RE = re.compile(r"(?<![0-9A-Za-z])(?=[0-9a-fA-F]*[0-9])(?=[0-9a-fA-F]*[a-fA-F])[0-9a-fA-F]{7,40}(?![0-9A-Za-z])")
_RECORDED_RE = re.compile(r"(?<![0-9a-z])[0-9a-f]{7,40}(?![0-9a-z])")
# entry key -> table column
_COLUMNS = {"date": "Date", "work": "Work", "spec": "Specialisation", "hours": "Hours", "billed": "Billed",
            "corrects": "Corrects", "earlier": "Earlier", "evidence": "Evidence"}
_EDITABLE = ("date", "work", "spec", "hours", "billed", "evidence")
_OPTIONS = ("billed", "corrects", "earlier")
# setting key -> (field of the settings table, parser)
_SETTINGS = {"pool": ("Pool hours", parse_pool), "warn": ("Warn at", parse_warn), "step": ("Step", parse_step),
             "carry_over": ("Carry over", parse_yes_no), "currency": ("Currency", parse_currency),
             "amounts": ("Amounts in report", parse_yes_no), "rate_set": ("Rate set", str)}


def _text(value: object) -> str | None:
    """A setting given as text or as its typed value, as the text of its cell; None stays None."""
    if value is None:
        return None
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, Decimal):
        return format_number(value)
    if isinstance(value, (tuple, list)):
        return ", ".join(_text(v) or "" for v in value)
    return str(value).strip()


def create_log(root: Path, period: str, templates_dir: Path, now: date, *, currency: str, owner: str,
               pool: Decimal | str | None = None, warn: Sequence[Decimal] | str | None = None,
               step: Decimal | str | None = None, carry_over: bool | str | None = None) -> list[CheckResult]:
    """Create the work log of one period. `pool` is a number or `none`; a setting that is None is taken from the
    newest earlier log."""
    root, templates_dir = Path(root), Path(templates_dir)

    def refused(message: str, location: Path = root) -> list[CheckResult]:
        return [CheckResult(_CHECK_ID, CheckStatus.FAILED, message, str(location))]

    try:
        wanted = parse_period(period)
    except ValueError as exc:
        return refused(f"bad period: {exc}")
    path = log_path(root, wanted.name)
    given = {"Pool hours": (_text(pool), parse_pool), "Warn at": (_text(warn), parse_warn),
             "Step": (_text(step), parse_step), "Carry over": (_text(carry_over), parse_yes_no)}
    try:
        parse_currency(currency)
        for value, parse in given.values():
            if value is not None:
                parse(value)
    except ValueError as exc:
        return refused(str(exc), path)
    if not PERSON_ID_RE.fullmatch(owner):
        return refused("the owner must be a ROLE-, STK- or SPEC- id", path)
    if path.exists():
        return refused(f"{path.name} already exists; refusing to overwrite", path)
    logs: list[tuple[Period, Path]] = log_files(root)
    for other, other_path in logs:
        if other.start <= wanted.end and other.end >= wanted.start:
            return refused(f"the period overlaps the work log {other.name}", other_path)

    values = {name: value for name, (value, _parse) in given.items()}
    earlier = [p for other, p in logs if other.start < wanted.start]
    if earlier and None in values.values():
        previous = load_work_log(earlier[-1])
        if isinstance(previous, CheckResult):
            return [previous]
        settings = previous.settings
        carried = {"Pool hours": "none" if settings.pool is None else _text(settings.pool),
                   "Warn at": _text(settings.warn), "Step": _text(settings.step),
                   "Carry over": _text(settings.carry_over)}
        values = {name: carried[name] if value is None else value for name, value in values.items()}
    if values["Pool hours"] is None:
        return refused("state the pool in hours, or none", path)
    defaults = {"Warn at": "70, 90", "Step": "0.25", "Carry over": "no"}
    values = {name: defaults[name] if value is None else value for name, value in values.items()}
    # written in one form, whatever form the value was given in
    pool_value = parse_pool(values["Pool hours"])
    values["Pool hours"] = "none" if pool_value is None else format_number(pool_value)
    values["Warn at"] = ", ".join(format_number(v) for v in parse_warn(values["Warn at"]))
    values["Step"] = format_number(parse_step(values["Step"]))
    values.update({"Period": wanted.name, "Currency": currency, "Amounts in report": "no", "Rate set": "",
                   "Client rates confirmed": "", "Last commit covered": "none"})

    text = _prepare(root, "work-log", templates_dir, now, ())
    if text is None:
        return refused("template work-log.md not found", path)
    text = _set_meta(text, {"owner": owner})
    for field in FIELDS:
        row = f"| {field} | {_cell(values[field])} |"
        text = re.sub(rf"(?m)^\| {re.escape(field)} \|.*$", lambda _m, r=row: r, text, count=1)
    return _save(root, path, text, templates_dir, now)


def parse_entry(text: str) -> dict[str, str]:
    """`DATE|SPEC|HOURS|WORK|EVIDENCE[|billed=no][|corrects=WL-001][|earlier=yes]`. ValueError when the form is wrong;
    the message does not repeat the text."""
    parts = [part.strip() for part in text.split("|")]
    if len(parts) < 5:
        raise ValueError("an entry is DATE|SPEC|HOURS|WORK|EVIDENCE, then optional billed=, corrects=, earlier=")
    entry = dict(zip(("date", "spec", "hours", "work", "evidence"), parts))
    entry.update({"billed": "yes", "corrects": "", "earlier": ""})
    seen: set[str] = set()
    for part in parts[5:]:
        name, separator, value = part.partition("=")
        name = name.strip()
        if not separator or name not in _OPTIONS or name in seen:
            raise ValueError("after EVIDENCE only billed=, corrects= and earlier= may follow, each once "
                             "(WORK and EVIDENCE hold no '|')")
        seen.add(name)
        entry[name] = value.strip()
    return entry


def _refused(message: str, location: Path) -> CheckResult:
    return CheckResult(_EDIT_ID, CheckStatus.FAILED, message, str(location))


def _open_log(root: Path, period: str) -> tuple[WorkLog, list[WorkLog]] | CheckResult:
    """(the open log of the period, every other log)."""
    try:
        name = parse_period(period).name
    except ValueError as exc:
        return _refused(f"bad period: {exc}", root)
    path = log_path(root, name)
    if not path.is_file():
        return _refused("there is no work log for this period", path)
    log = load_work_log(path)
    if isinstance(log, CheckResult):
        return log
    if log.closed:
        return _refused(_CLOSED, path)
    logs = load_all(root)
    if isinstance(logs, CheckResult):
        return logs
    return log, [other for other in logs if other.period.name != name]


def _has_control(text: str) -> bool:
    return any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in text)


def _text_problems(values: dict[str, str]) -> list[str]:
    """What new or changed text of an entry may not hold, beyond the rules of the check."""
    problems = []
    for key, value in values.items():
        if _has_control(value):
            problems.append(f"{_COLUMNS[key]} holds a control character")
        elif "<!--" in value:
            problems.append(f"{_COLUMNS[key]} holds a comment mark")
    work = values.get("work", "")
    if len(work) > _MAX_WORK:
        problems.append(f"Work has more than {_MAX_WORK} characters")
    if "|" in work:
        problems.append("Work holds '|'")
    if ID_RE.search(work) or "SPEC-" in work:
        problems.append("Work holds an id or a SPEC- code")
    if _HASH_RE.search(work):
        problems.append("Work holds a commit hash")
    hours = values.get("hours", "")
    if hours != _bare(hours):
        problems.append("Hours must be a plain number or empty")
    return problems


def _clean(values: dict[str, str]) -> dict[str, str]:
    """The text of the cells: `hours` as given with `.` as the decimal mark, never rounded."""
    cells = {key: value.strip() for key, value in values.items()}
    if "hours" in cells:
        cells["hours"] = cells["hours"].replace(",", ".")
    for key in ("date", "spec", "billed", "corrects", "earlier"):
        if key in cells:
            cells[key] = _bare(cells[key])
    return cells


def _rules(entry: Entry, log: WorkLog, others: list[WorkLog], root: Path) -> list[str]:
    """The rules of the check `work-log.entries`."""
    corrects = _bare(entry.corrects)
    if corrects and not _WL_RE.fullmatch(corrects):  # the shared rules would repeat the text
        return ["Corrects must be a WL- id"]
    return _entry_problems(entry, log, others, root)


def _next_number(logs: list[WorkLog]) -> int:
    numbers = [int(m.group(1)) for log in logs for e in log.entries if (m := _WL_RE.fullmatch(e.id))]
    return max(numbers, default=0) + 1


def _is_template_row(line: str) -> bool:
    cells = _split_row(_ending(line)[0])
    first = _bare(cells[0]) if cells else ""
    return first.startswith("<") or first.endswith("-NNN")


def _append_rows(text: str, rows: list[dict[str, str]]) -> str:
    """`text` with `rows` after the last row of the entries table and its template rows removed."""
    lines = text.splitlines(keepends=True)
    table = _locate(lines, ("entries",))["entries"]
    newline = _ending(lines[table.first])[1] or "\n"
    dropped = {i for i in table.body if _is_template_row(lines[i])}
    head = [line for i, line in enumerate(lines[:table.last + 1]) if i not in dropped]
    last_ending = _ending(lines[table.last])[1]
    if not _ending(head[-1])[1]:
        head[-1] += newline
    block = newline.join(_row_text(table.header, row) for row in rows) + last_ending
    return "".join(head) + block + "".join(lines[table.last + 1:])


def _apply(root: Path, path: Path, text: str, message: str) -> list[CheckResult]:
    """Write the changed text and its totals; the original bytes come back when the totals cannot be written."""
    original = path.read_bytes()
    done = False
    try:
        write_text(path, text)
        failed = [r for r in write_totals(path) if r.status is not CheckStatus.PASSED]
        if failed:
            return [_refused(r.message, path) for r in failed]
        log = load_work_log(path)
        logs = load_all(root)
        for loaded in (log, logs):
            if isinstance(loaded, CheckResult):
                return [loaded]
        lines = pool_lines(pool_state(log, logs))
        done = True
    finally:
        if not done:
            write_text(path, original.decode("utf-8"))
    return [CheckResult(_EDIT_ID, CheckStatus.PASSED, message, str(path)),
            *(CheckResult(_POOL_ID, CheckStatus.PASSED, line, str(path)) for line in lines)]


def add_entries(root: Path, period: str, entries: list[dict[str, str]]) -> list[CheckResult]:
    """Append up to `MAX_ENTRIES` entries with new ids."""
    root = Path(root)
    opened = _open_log(root, period)
    if isinstance(opened, CheckResult):
        return [opened]
    log, others = opened
    if not entries:
        return [_refused("no entries are given", log.path)]
    if len(entries) > MAX_ENTRIES:
        return [_refused(f"at most {MAX_ENTRIES} entries are added at once", log.path)]

    number = _next_number([log, *others])
    found: list[CheckResult] = []
    cells: list[dict[str, str]] = []
    new: list[Entry] = []
    for position, given in enumerate(entries, start=1):
        if set(given) - set(_COLUMNS):
            found.append(_refused(f"entry {position}: unknown field", log.path))
            continue
        values = _clean({**dict.fromkeys(_COLUMNS, ""), "billed": "yes", **given})
        found += [_refused(f"entry {position}: {problem}", log.path) for problem in _text_problems(values)]
        ident = f"WL-{number + position - 1:03d}"
        cells.append({"ID": ident, **{_COLUMNS[key]: value for key, value in values.items()}})
        new.append(Entry(ident, **values, line=position))
    # every new entry is there while each is checked: two corrections count together
    candidate = replace(log, entries=[*log.entries, *new])
    for entry in new:
        found += [_refused(f"entry {entry.line}: {problem}", log.path)
                  for problem in _rules(entry, candidate, others, root)]
    if found:
        return found
    text = _append_rows(log.path.read_bytes().decode("utf-8"), cells)
    return _apply(root, log.path, text, f"added {', '.join(e.id for e in new)}")


def _one_entry(log: WorkLog, entry_id: str) -> Entry | CheckResult:
    same = [e for e in log.entries if e.id == entry_id]
    if len(same) != 1:
        return _refused("this id is in more than one row" if same else "there is no entry with this id in this period",
                        log.path)
    return same[0]


def edit_entry(root: Path, period: str, entry_id: str, changes: dict[str, str]) -> list[CheckResult]:
    """Change the named cells of one entry."""
    root = Path(root)
    opened = _open_log(root, period)
    if isinstance(opened, CheckResult):
        return [opened]
    log, others = opened
    entry = _one_entry(log, entry_id)
    if isinstance(entry, CheckResult):
        return [entry]
    if not changes or set(changes) - set(_EDITABLE):
        return [_refused(f"name what to change: {', '.join(_EDITABLE)}", log.path)]
    values = _clean(changes)
    changed = replace(entry, **values)
    candidate = replace(log, entries=[changed if e is entry else e for e in log.entries])
    problems = _text_problems(values) + _rules(changed, candidate, others, root)
    if problems:
        return [_refused(f"{entry.id}: {problem}", log.path) for problem in problems]
    text = edit_row(log.path.read_bytes().decode("utf-8"), "entries", entry.line,
                    {_COLUMNS[key]: value for key, value in values.items()})
    return _apply(root, log.path, text, f"changed {entry.id}")


def remove_entry(root: Path, period: str, entry_id: str) -> list[CheckResult]:
    """Delete the line of one entry."""
    root = Path(root)
    opened = _open_log(root, period)
    if isinstance(opened, CheckResult):
        return [opened]
    log, others = opened
    entry = _one_entry(log, entry_id)
    if isinstance(entry, CheckResult):
        return [entry]
    ref = _bare(entry.corrects)
    if ref and (entry.value() or 0) > 0:
        rest = [e for each in [log, *others] for e in each.entries
                if e.line != entry.line or each is not log]
        related = [e for e in rest if e.id == ref or _bare(e.corrects) == ref]
        if sum((e.value() or Decimal(0) for e in related), Decimal(0)) < 0:
            return [_refused(f"without {entry.id} the entry {ref} and its corrections are below zero", log.path)]
    lines = log.path.read_bytes().decode("utf-8").splitlines(keepends=True)
    del lines[entry.line - 1]
    return _apply(root, log.path, "".join(lines), f"removed {entry.id}")


def _rate_problem(root: Path, log: WorkLog, values: dict[str, str], client_confirmed: bool) -> CheckResult | None:
    """Why the log cannot have the rate set it would get; None when it can, and then `values` also has the cells that
    follow from it. No message repeats the given name: it may be a rate typed in the wrong place."""
    from .estimate_market import load_market  # late: they import the gates
    from .estimate_market_accept import taken_into
    from .estimate_rates import load_rates

    if values.get("Amounts in report") == "no":
        if "Rate set" in values or client_confirmed:
            return _refused("a report without amounts has no rate set", log.path)
        values.update({"Rate set": "", "Client rates confirmed": ""})
        return None
    name = values.get("Rate set", log.settings.rate_set)
    chosen = client_confirmed or "Amounts in report" in values or "Rate set" in values
    if not chosen and not (name and "Currency" in values):
        return None
    if not name:
        return _refused("name the rate set that is meant for the client", log.path)
    sets = load_rates(root)
    if isinstance(sets, CheckResult):
        return sets
    if name not in sets:
        return _refused("there is no rate set with this name", log.path)
    if sets[name].currency != values.get("Currency", log.settings.currency):
        return _refused("the currency of the rate set differs from the one of the work log", log.path)
    if not chosen:
        return None
    kept = log.settings.client_confirmed and name == log.settings.rate_set
    # A set that is named again is asked about again.
    if client_confirmed or not kept or "Rate set" in values:
        market = load_market(root)
        if isinstance(market, CheckResult):  # nobody can tell whether the set holds market rates
            return market
        reasons = [MARKET_SET] if taken_into(market, name) else []
        reasons += [NAMED_SET] if not client_confirmed and named_by_estimate(root, name) else []
        if reasons and not client_confirmed:
            return _refused("; ".join(reasons), log.path)
    values["Client rates confirmed"] = "yes" if client_confirmed or kept else ""
    return None


def change_settings(root: Path, period: str, changes: dict[str, str], *,
                    client_confirmed: bool = False) -> list[CheckResult]:
    """Change pool, warn, step, carry_over, currency, amounts or rate_set of one log. `client_confirmed`: the user says
    that the rate set is meant for the client."""
    root = Path(root)
    opened = _open_log(root, period)
    if isinstance(opened, CheckResult):
        return [opened]
    log, _others = opened
    if not (changes or client_confirmed) or set(changes) - set(_SETTINGS):
        return [_refused(f"name what to change: {', '.join(_SETTINGS)}", log.path)]

    values: dict[str, str] = {}
    found: list[CheckResult] = []
    for key, given in changes.items():
        field, parse = _SETTINGS[key]
        value = _text(given) or ""
        try:
            parsed = parse(value)
        except ValueError as exc:
            found.append(_refused(str(exc), log.path))
            continue
        if key == "pool":
            value = "none" if parsed is None else format_number(parsed)
        elif key == "warn":
            value = ", ".join(format_number(v) for v in parsed)
        elif key == "step":
            value = format_number(parsed)
            found += [_refused(f"{e.id}: the hours are not a multiple of the new step", log.path)
                      for e in log.entries
                      if _bare(e.hours) and (e.value() is None or e.value() % parsed != 0)]
        values[field] = value
    if found:
        return found
    problem = _rate_problem(root, log, values, client_confirmed)
    if problem is not None:
        return [problem]

    text = log.path.read_bytes().decode("utf-8")
    lines = text.splitlines(keepends=True)
    rows = {_bare(_split_row(_ending(lines[i])[0])[0]).lower(): i + 1
            for i in _locate(lines, ("settings",))["settings"].body}
    for field, value in values.items():
        text = edit_row(text, "settings", rows[field.lower()], {"Value": value})
    return _apply(root, log.path, text, f"changed: {', '.join(values)}")


def recorded_hashes(logs: Sequence[WorkLog]) -> set[str]:
    """Every commit hash named in an Evidence cell, in lower case."""
    return {found for log in logs for entry in log.entries for found in _RECORDED_RE.findall(entry.evidence.lower())}


def set_last_commit(root: Path, period: str, commit: str) -> list[CheckResult]:
    """Write `Last commit covered` of an open log."""
    root = Path(root)
    opened = _open_log(root, period)
    if isinstance(opened, CheckResult):
        return [opened]
    log, _others = opened
    if not re.fullmatch(r"[0-9a-f]{4,40}", commit):
        return [_refused("the commit must be a hash", log.path)]
    text = log.path.read_bytes().decode("utf-8")
    lines = text.splitlines(keepends=True)
    row = next(i + 1 for i in _locate(lines, ("settings",))["settings"].body
               if _bare(_split_row(_ending(lines[i])[0])[0]).lower() == "last commit covered")
    write_text(log.path, edit_row(text, "settings", row, {"Value": commit}))
    return [CheckResult(_EDIT_ID, CheckStatus.PASSED, f"last commit covered: {commit}", str(log.path))]


def _save(root: Path, path: Path, text: str, templates_dir: Path, now: date) -> list[CheckResult]:
    """Write the file and list it in knowledge/index.md, which is created first when it is missing."""
    source = templates_dir.parent / "knowledge"
    index = root / "knowledge" / "index.md"
    if not index.is_file() and not (source / "index.md").is_file():
        _write(index, localize_template(_INDEX, project_language(root)))
        results = [CheckResult("analysis.knowledge", CheckStatus.PASSED, "created knowledge/index.md", str(index))]
    else:
        results = _ensure_knowledge_file(root, "index.md", source, now)
    if any(r.status is CheckStatus.FAILED for r in results):
        return results
    rel = path.relative_to(root / "knowledge").as_posix()
    _write(path, text)
    results.append(CheckResult(_CHECK_ID, CheckStatus.PASSED, f"created knowledge/{rel}", str(path)))
    results.append(_add_to_index(index, rel, "product", "work-log"))
    return results
