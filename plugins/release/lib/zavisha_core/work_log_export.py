"""Write the Word file and the Excel workbook of the report of one period to `exports/estimates/work-log/<period>/`.

All or nothing: a refusal or a failure leaves no new file and no changed old file. No rate or amount goes into a
message.
"""
from __future__ import annotations

import io
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from typing import Callable

from .config import project_language
from .estimate_export import (_DEFAULT_DRAFT_PREFIX, _DRAFT_PREFIX, EXPORT_ID, EXPORTS_REL, KINDS, _File, _refusal,
                              _Refused, _replace_all, _targets, _temporary)
from .estimate_leaks import CHECK_ID as NO_RATES_ID
from .estimate_rates import RATES_REL, RateSet, load_rates
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded
from .work_log_checks import check_work_log
from .work_log_docx import build_document
from .work_log_report import Report, report_data
from .work_log_spec import WorkLog, load_all, log_files, log_path, parse_period
from .work_log_xlsx import build_workbook, check_report_workbook

_STOPPING_IDS = frozenset({"work-log.format", "work-log.entries", "work-log.settings", "work-log.periods",
                           "work-log.totals", "work-log.frozen", NO_RATES_ID})
_HOURS_ID = "work-log.hours"
_HOLDS_RATES = "it holds the client's rates"


def _result(status: CheckStatus, message: str, location: Path) -> CheckResult:
    return CheckResult(EXPORT_ID, status, message, str(location))


def _check_log(root: Path, log: WorkLog, lang: str) -> list[CheckResult]:
    """Raises when a check stops the export; returns what could not be verified."""
    found = list(dict.fromkeys(check_work_log(log.art, root, lang)))
    stopping = [r for r in found
                if r.check_id in _STOPPING_IDS and r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]
    if log.closed:  # hours that are not known are allowed in a draft only
        stopping += [r for r in found if r.check_id == _HOURS_ID and r.status is CheckStatus.UNVERIFIED]
    if stopping:
        raise _refusal("the checks of the work log did not pass", log.path, found=stopping)
    return [r for r in found if r.check_id in (NO_RATES_ID, _HOURS_ID) and r.status is CheckStatus.UNVERIFIED]


def _rates_of(root: Path, log: WorkLog) -> RateSet | None:
    """The rate set of a log that shows amounts; None for a log that shows none."""
    if not log.settings.amounts:
        return None
    if not (root / RATES_REL).is_file():
        raise _refusal(f"the work log shows amounts and there is no {RATES_REL}", log.path)
    sets = load_rates(root)
    if isinstance(sets, CheckResult):
        raise _refusal("the rates file cannot be used", sets.location, found=[sets])
    rates = sets.get(log.settings.rate_set)
    if rates is None:
        raise _refusal("the rates file has no set with the name given in the work log", log.path)
    return rates


def _reason(exc: Exception) -> str:
    # The builders promise a ValueError without a rate or an amount; any other text may hold one.
    return str(exc) if type(exc) is ValueError else type(exc).__name__


def _content(file: _File, report: Report, lang: str) -> bytes:
    build = build_document if file.kind == "docx" else build_workbook
    try:
        buffer = io.BytesIO()
        build(report, lang).save(buffer)
    except Exception as exc:
        raise _refusal(f"the file cannot be built: {_reason(exc)}", file.target) from None
    return buffer.getvalue()


def _write(contents: list[tuple[_File, bytes]], report: Report, overwrite: bool, sources: dict[Path, bytes]) -> None:
    folder = contents[0][0].target.parent
    made = [path for path in (folder, *folder.parents) if not path.exists()]
    temporary: list[Path] = []
    finished = False
    try:
        new: list[tuple[Path, Path]] = []
        try:
            folder.mkdir(parents=True, exist_ok=True)
            for file, data in contents:
                new.append((_temporary(file.target, temporary), file.target))
                new[-1][0].write_bytes(data)
        except OSError as exc:
            raise _refusal(f"the folder cannot be written ({type(exc).__name__})", folder,
                           CheckStatus.ERROR) from None
        for (file, _), (path, target) in zip(contents, new):
            if file.kind == "xlsx":
                problems = [replace(r, location=str(target)) for r in check_report_workbook(path, report)
                            if r.status is not CheckStatus.PASSED]
                if problems:
                    raise _refusal("the workbook does not give the totals of the program", target, found=problems)
        for path, data in sources.items():
            if not path.is_file() or path.read_bytes() != data:
                raise _refusal(f"{path.name} changed during the export; run it again", path)
        _replace_all(new, overwrite, temporary)
        finished = True
    finally:
        for path in temporary:
            with suppress(OSError):
                path.unlink(missing_ok=True)
        if not finished:
            for path in made:
                with suppress(OSError):
                    path.rmdir()


def _export(root: Path, period: str, kinds: tuple[str, ...], overwrite: bool, include_not_billed: bool,
            run: Callable) -> list[CheckResult]:
    try:
        name = parse_period(period).name
    except (TypeError, ValueError):
        raise _refusal("a period is YYYY-MM or YYYY-MM-DD--YYYY-MM-DD") from None
    if not kinds or any(kind not in KINDS for kind in kinds):
        raise _refusal(f"the kinds of files are {' and '.join(KINDS)}")

    root = root.resolve()
    source = log_path(root, name)
    if not source.is_file():
        raise _refusal("there is no work log for this period", source)
    # Read before loading, so that a later change of a file is noticed. The other logs give carry-over and corrections.
    sources = {path: path.read_bytes() for _period, path in log_files(root)}
    if (root / RATES_REL).is_file():
        sources[root / RATES_REL] = (root / RATES_REL).read_bytes()
    logs = load_all(root)
    if isinstance(logs, CheckResult):
        raise _refusal("a work log cannot be read", logs.location, found=[logs])
    log = next(each for each in logs if each.period.name == name)

    lang = project_language(root)
    notes = _check_log(root, log, lang)
    rates = _rates_of(root, log)
    try:
        report = report_data(root, log, [each for each in logs if each is not log], rates, lang, include_not_billed)
    except Exception as exc:
        raise _refusal(f"the report cannot be made: {_reason(exc)}", log.path) from None

    draft = not log.closed
    prefix = _DRAFT_PREFIX.get(lang, _DEFAULT_DRAFT_PREFIX) if draft else ""
    folder = root / EXPORTS_REL / "work-log" / name
    files = [_File(kind, folder / f"{prefix}work-report-{name}.{kind}", draft) for kind in KINDS if kind in kinds]
    _targets(root, f"work-log/{name}", files, overwrite, run)
    contents = [(file, _content(file, report, lang)) for file in files]
    _write(contents, report, overwrite, sources)

    if report.missing:
        notes.append(_result(CheckStatus.UNVERIFIED,
                             f"no rate for {', '.join(report.missing)}, so the amount is 'no data'", log.path))
    written = []
    for file in files:
        message = f"{file.target.name} is written" + (" as a draft, the period is not closed" if draft else "")
        if file.kind == "xlsx" and report.amounts:
            message += f"; {_HOLDS_RATES}"
        written.append(_result(CheckStatus.PASSED, message, file.target))
    return notes + written


def export_report(root: Path, period: str, kinds: tuple[str, ...] = KINDS, overwrite: bool = False,
                  include_not_billed: bool = False, run: Callable = run_bounded) -> list[CheckResult]:
    """Write the report of one period, all files or none.

    The name of a file of a log that is not closed starts with `DRAFT-` (Polish: `ROBOCZE-`). An existing file is
    replaced only with `overwrite`."""
    try:
        return _export(Path(root), period, tuple(kinds), overwrite, include_not_billed, run)
    except _Refused as exc:
        return exc.results
    except Exception as exc:  # fail closed; the text of the exception may hold a rate
        return [CheckResult(EXPORT_ID, CheckStatus.ERROR,
                            f"the export could not finish ({type(exc).__name__}); nothing was exported")]
