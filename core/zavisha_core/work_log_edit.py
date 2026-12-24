"""Create a work log from its template."""
from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path

from .analysis_spec import _add_to_index, _ensure_knowledge_file, _set_meta, _write
from .config import project_language
from .estimate_new import _INDEX, _cell, _prepare
from .estimate_people import PERSON_ID_RE
from .estimate_spec import format_number
from .i18n import localize_template
from .results import CheckResult, CheckStatus
from .work_log_spec import (FIELDS, Period, load_work_log, log_files, log_path, parse_currency, parse_period,
                            parse_pool, parse_step, parse_warn, parse_yes_no)

_CHECK_ID = "work-log.create"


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
