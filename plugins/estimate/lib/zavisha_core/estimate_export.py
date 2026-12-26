"""Write the Word file of a cost case and the Excel workbook of an estimate to `exports/estimates/<slug>/`.

All or nothing: a refusal or a failure leaves no new file and no changed old file. No rate or amount goes into a
message.
"""
from __future__ import annotations

import datetime as dt
import io
import os
import re
import shutil
import tempfile
from collections.abc import Iterable
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from . import estimate_checks as checks
from .artifact import Artifact, parse_artifact
from .config import project_language
from .estimate_changes import previous_round
from .estimate_cost_case import check_source
from .estimate_digest import check_frozen
from .estimate_docx import build_document
from .estimate_leaks import CHECK_ID as NO_RATES_ID
from .estimate_leaks import check_no_rates
from .estimate_market import MARKET_REL, Market, load_market
from .estimate_market_xlsx import needs_country
from .estimate_money import _check_rates
from .estimate_people import split_code
from .estimate_rates import RATES_REL, RateSet, load_rates, protected_path, rate_of
from .estimate_scenarios import missing_rows, structure_problems
from .estimate_spec import PRIVATE_CALCULATION, Estimate, load_estimate
from .estimate_xlsx import build_workbook
from .estimate_xlsx_check import check_workbook
from .i18n import text
from .knowledge_checks import is_no_data
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded

EXPORT_ID = "estimate.export"
_SCENARIOS_ID = "estimate.scenarios"
EXPORTS_REL = "exports/estimates"
KINDS = ("docx", "xlsx")
_NAMES = {"docx": "cost-case-r{round}.docx", "xlsx": "estimate-r{round}.xlsx"}
_DRAFT_PREFIX = {"pl": "ROBOCZE-"}
_DEFAULT_DRAFT_PREFIX = "DRAFT-"
_SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]*")
_CONFIDENTIAL = "it holds rates and is confidential"

Previous = tuple[Estimate, RateSet | None]


class _Refused(Exception):
    """Nothing is exported; `results` say why."""

    def __init__(self, results: list[CheckResult]) -> None:
        super().__init__("not exported")
        self.results = results


@dataclass(frozen=True)
class _File:
    kind: str
    target: Path
    draft: bool


def _result(status: CheckStatus, message: str, location: Path | str | None = None) -> CheckResult:
    return CheckResult(EXPORT_ID, status, message, None if location is None else str(location))


def _refusal(message: str, location: Path | str | None = None, status: CheckStatus = CheckStatus.FAILED,
             found: Iterable[CheckResult] = ()) -> _Refused:
    return _Refused([*found, _result(status, f"{message}; nothing was exported", location)])


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _approved(art: Artifact) -> bool:
    return str(art.meta.get("status", "")).strip() == "approved"


# --- the sources and their checks ---------------------------------------------------------------------

def _read(path: Path, load: Callable, sources: dict[Path, bytes]) -> Estimate | Artifact:
    """The loaded file; its bytes go into `sources`, so that a later change of the file is noticed."""
    if not path.is_file():
        raise _refusal(f"there is no {path.name}", path)
    sources[path] = path.read_bytes()
    loaded = load(path)
    if isinstance(loaded, CheckResult):
        raise _refusal(f"{path.name} cannot be read", path, found=[loaded])
    return loaded


def _check_sources(root: Path, est: Estimate, case: Artifact | None) -> list[CheckResult]:
    """Raises when a check stops the export; returns what could not be verified about rates in `knowledge/`."""
    found = (check_frozen(est.art) + checks._check_range(est, root) + checks._check_totals(est, root)
             + check_no_rates(est.art, root))
    found += [CheckResult(_SCENARIOS_ID, CheckStatus.FAILED, message,
                          f"{est.path}:{line}" if line else str(est.path))
              for line, message in structure_problems(est, root)]
    if _approved(est.art):  # an approved label on proposed hours is not believed
        found += [replace(r, status=CheckStatus.FAILED) if r.status is CheckStatus.UNVERIFIED else r
                  for r in checks._check_confirmed(est, root)]
    if case is not None:
        # `unverified` of `check_source` means a draft estimate: the document is then a draft too.
        found += check_frozen(case) + check_no_rates(case, root) + check_source(case)
    stopping = [r for r in dict.fromkeys(found) if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]
    if stopping:
        raise _refusal("the checks of the source files did not pass", est.path if case is None else case.path,
                       found=stopping)
    return [r for r in dict.fromkeys(found) if r.check_id == NO_RATES_ID and r.status is CheckStatus.UNVERIFIED]


def _rates_of(root: Path, est: Estimate, notes: list[CheckResult]) -> RateSet | None:
    """The rate set named in the context of the estimate; None, with a note, without a name or a rates file."""
    name = _bare(est.rate_set)
    if not any(c.isalnum() for c in name) or name.startswith("<") or is_no_data(name):
        missing = "the context names no rate set"
    elif not (root / RATES_REL).exists():
        missing = f"there is no {RATES_REL}"
    else:
        sets = load_rates(root)
        if isinstance(sets, CheckResult):
            raise _refusal("the rates file cannot be used", sets.location, found=[sets])
        rates = sets.get(name)
        if rates is None:
            raise _refusal("the rates file has no set with the name given in the context", est.path)
        try:
            _check_rates(est, rates)
        except ValueError as exc:  # names the set only
            raise _refusal(str(exc), est.path) from None
        return rates
    notes.append(_result(CheckStatus.UNVERIFIED, f"{missing}, so money computed from the rates of round {est.round} "
                                                 "is 'no data'", est.path))
    return None


def _previous(root: Path, est: Estimate, notes: list[CheckResult], sources: dict[Path, bytes]) -> Previous | None:
    path = previous_round(est.path)
    if path is None:
        return None
    old = _read(path, load_estimate, sources)
    problems = [r for r in check_frozen(old.art) if r.status is CheckStatus.FAILED]
    if problems:
        raise _refusal("the round before cannot be trusted for the comparison", path, found=problems)
    return old, _rates_of(root, old, notes)


def _market_of(root: Path, sources: dict[Path, bytes]) -> Market:
    """The market rates of the project, for the workbook only; a malformed file stops the export."""
    path = root / MARKET_REL
    if path.is_file():
        sources[path] = path.read_bytes()
    market = load_market(root)
    if isinstance(market, CheckResult):
        raise _refusal("the market rates file cannot be used", market.location, found=[market])
    return market


def _at_general_rate(est: Estimate, rates: RateSet | None) -> list[str]:
    """The effort codes with a mode that have no own rate and are priced with the one of their base code."""
    if rates is None:
        return []
    codes = {_bare(row.role) for row in est.effort}
    return sorted(code for code in codes
                  if split_code(code)[1] and rates.rates.get(code) is None and rate_of(rates, code) is not None)


# --- targets and content ------------------------------------------------------------------------------

def _targets(root: Path, slug: str, wanted: list[_File], overwrite: bool, run: Callable) -> None:
    """Raises unless git ignores every target, none goes through a link and an old file may be replaced."""
    folder = f"{EXPORTS_REL}/{slug}/"
    for rel in (folder, *(f"{folder}{f.target.name}" for f in wanted)):
        guard = protected_path(root, rel, run)  # refuses a path that goes through a link, so it stays in the folder
        if guard.status is not CheckStatus.PASSED:
            raise _refusal("the target is not safe to write", root / rel, found=[guard])
    for file in wanted:
        if file.target.exists() and not file.target.is_file():
            raise _refusal("the target exists and is not a file", file.target)
    existing = [] if overwrite else [f.target for f in wanted if f.target.exists()]
    if existing:
        raise _Refused([_exists(path) for path in existing])


def _exists(path: Path) -> CheckResult:
    return _result(CheckStatus.UNVERIFIED, "already exists; ask the user", path)


def _mark_draft(workbook, words: str) -> None:
    """The words on the first sheet, in a cell that the summary leaves empty, and in the header of every page."""
    from openpyxl.styles import Font

    cell = workbook.worksheets[0]["C1"]
    cell.value = words
    cell.font = Font(bold=True, size=14)
    for sheet in workbook.worksheets:
        sheet.oddHeader.center.text = words


def _content(file: _File, est: Estimate, case: Artifact | None, rates: RateSet | None, previous: Previous | None,
             lang: str, market: Market | None, today: dt.date) -> bytes:
    try:
        if file.kind == "docx":
            built = build_document(case, est, rates, lang, previous=previous, draft=file.draft)
        else:
            built = build_workbook(est, rates, lang, previous=previous, market=market, today=today)
            if file.draft:
                _mark_draft(built, text("estimate.xlsx.past_draft" if est.past_work else "estimate.docx.draft", lang))
        buffer = io.BytesIO()
        built.save(buffer)
    except Exception as exc:
        # The builders promise a ValueError without a rate or an amount; any other text may hold one.
        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
        raise _refusal(f"the file cannot be built: {reason}", file.target) from None
    return buffer.getvalue()


# --- writing ------------------------------------------------------------------------------------------

def _temporary(target: Path, temporary: list[Path]) -> Path:
    handle, name = tempfile.mkstemp(dir=target.parent, prefix="~export-", suffix=target.suffix)
    os.close(handle)
    temporary.append(Path(name))
    return temporary[-1]


def _put_back(replaced: list[Path], backups: dict[Path, Path], temporary: list[Path]) -> list[str]:
    """Undo the replacements; returns what could not be undone. A backup that is still needed is kept."""
    lost = []
    for target in reversed(replaced):
        backup = backups.get(target)
        try:
            if backup is None:
                target.unlink()
            else:
                os.replace(backup, target)
        except OSError:
            if backup is None:
                lost.append(f"the new {target.name} could not be removed")
            else:
                temporary.remove(backup)
                lost.append(f"{target.name} was replaced and its earlier version is in {backup.name}")
    return lost


def _replace_all(new: list[tuple[Path, Path]], overwrite: bool, temporary: list[Path]) -> None:
    """Put every (temporary file, target) in place, or leave every target as it was."""
    backups: dict[Path, Path] = {}
    replaced: list[Path] = []
    current = new[0][1]
    try:
        for _, current in new:
            if current.exists():
                if not overwrite:  # it appeared while the files were built
                    raise _Refused([_exists(current)])
                backups[current] = _temporary(current, temporary)
                shutil.copyfile(current, backups[current])
                times = current.stat()
                os.utime(backups[current], ns=(times.st_atime_ns, times.st_mtime_ns))
        for source, current in new:
            os.replace(source, current)
            replaced.append(current)
    except BaseException as exc:
        lost = _put_back(replaced, backups, temporary)
        if lost:
            raise _Refused([_result(CheckStatus.ERROR, f"the export failed and could not be undone: {'; '.join(lost)}",
                                    current.parent)]) from None
        if isinstance(exc, PermissionError):
            raise _refusal(f"{current.name} is open in another program, such as Excel or Word: close it and export "
                           "again", current) from None
        if isinstance(exc, OSError):
            raise _refusal(f"{current.name} cannot be written ({type(exc).__name__})", current,
                           CheckStatus.ERROR) from None
        raise


def _write(contents: list[tuple[_File, bytes]], est: Estimate, rates: RateSet | None, overwrite: bool,
           sources: dict[Path, bytes], market: Market | None, today: dt.date) -> None:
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
                problems = [replace(r, location=str(target)) for r in check_workbook(path, est, rates, market, today)
                            if r.status is not CheckStatus.PASSED]
                if problems:
                    raise _refusal("the workbook does not give the totals of the program", target, found=problems)
        for path, data in sources.items():
            if path.read_bytes() != data:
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


def _older_names(file: _File, round_number: int, lang: str) -> str:
    """What to add to the message of a written file when the same file under its other name (draft or final) is
    still there; "" without one. The older file is not opened: a person may have typed rates into it."""
    name = _NAMES[file.kind].format(round=round_number)
    other = name if file.draft else _DRAFT_PREFIX.get(lang, _DEFAULT_DRAFT_PREFIX) + name
    if not file.target.with_name(other).is_file():
        return ""
    return f"; {file.target.name} is the current file; {other} is older and stays, it may hold rates typed by hand"


# --- entry point --------------------------------------------------------------------------------------

def _export(root: Path, slug: str, round_number: int, kinds: tuple[str, ...], overwrite: bool,
            run: Callable) -> list[CheckResult]:
    if not isinstance(slug, str) or not _SLUG_RE.fullmatch(slug):
        raise _refusal("the slug may hold only small letters, digits and '-', and does not start with '-'")
    if type(round_number) is not int or round_number < 1:
        raise _refusal("the round must be a whole number from 1")
    if not kinds or any(kind not in KINDS for kind in kinds):
        raise _refusal(f"the kinds of files are {' and '.join(KINDS)}")

    root = root.resolve()
    source = root / "knowledge" / "estimates" / slug
    sources: dict[Path, bytes] = {}
    est = _read(source / f"estimate-r{round_number}.md", load_estimate, sources)
    if est.past_work and "docx" in kinds:
        raise _refusal(PRIVATE_CALCULATION, est.path)
    case = None
    if "docx" in kinds:
        case = _read(source / f"cost-case-r{round_number}.md", parse_artifact, sources)
        if case.meta.get("artifact") != "cost-case":
            raise _refusal(f"{case.path.name} is not a cost case", case.path)
    notes = _check_sources(root, est, case)
    rates = _rates_of(root, est, notes)
    previous = _previous(root, est, notes, sources)
    market = _market_of(root, sources) if "xlsx" in kinds else None
    today = dt.date.today()

    lang = project_language(root)
    incomplete = bool(missing_rows(est))
    why = "hours are not all confirmed" if est.past_work else "not approved"
    reasons: dict[str, str] = {}  # kind -> why the file is a draft
    files = []
    for kind in (k for k in KINDS if k in kinds):
        if est.past_work:  # never approved: the hours decide, not the status of the file
            draft = any(_bare(row.status) != "confirmed" for row in est.effort)
        else:
            draft = not _approved(est.art) or (kind == "docx" and not _approved(case))
        if draft or incomplete:
            reasons[kind] = why if draft else "rows are missing"
            draft = True
        prefix = _DRAFT_PREFIX.get(lang, _DEFAULT_DRAFT_PREFIX) if draft else ""
        name = prefix + _NAMES[kind].format(round=round_number)
        files.append(_File(kind, root / EXPORTS_REL / slug / name, draft))
    _targets(root, slug, files, overwrite, run)
    contents = [(file, _content(file, est, case, rates, previous, lang, market, today)) for file in files]
    _write(contents, est, rates, overwrite, sources, market, today)

    written = []
    general = _at_general_rate(est, rates)
    for file in files:
        message = f"{file.target.name} is written" + (f" as a draft, {reasons[file.kind]}" if file.draft else "")
        if file.kind == "xlsx":
            message += f"; {_CONFIDENTIAL}"
            if general:
                message += f"; general rate used for: {', '.join(general)}"
            if needs_country(est, market):
                message += "; no sheet of market rates: a country must be chosen first (`market show`)"
        message += _older_names(file, round_number, lang)
        written.append(_result(CheckStatus.PASSED, message, file.target))
    return notes + written


def export(root: Path, slug: str, round_number: int, kinds: tuple[str, ...] = KINDS, overwrite: bool = False,
           run: Callable = run_bounded) -> list[CheckResult]:
    """`estimate.export`: write the files of one round, all of them or none.

    The name of a file made from a source that is not approved starts with `DRAFT-` (Polish: `ROBOCZE-`). An existing
    file is replaced only with `overwrite`. Past work gives the workbook only, a draft while hours are proposed.
    A file is also a draft while a scenario misses hour rows; a broken scenario table stops the export."""
    try:
        return _export(Path(root), slug, round_number, tuple(kinds), overwrite, run)
    except _Refused as exc:
        return exc.results
    except Exception as exc:  # fail closed; the text of the exception may hold a rate
        return [_result(CheckStatus.ERROR, f"the export could not finish ({type(exc).__name__}); nothing was exported")]
