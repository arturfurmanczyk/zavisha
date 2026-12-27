"""Write several finished files, all of them or none, and prepare what goes out: empty properties, the mark of a draft.

The same rules as for the export of an estimate, whose private helpers are used: git ignores every target, no path goes
through a link, an existing file is replaced only when the user agreed, each file is checked before anything is
replaced, and a failure puts everything back. `docx` and `openpyxl` are imported only inside the functions.
"""
from __future__ import annotations

import os
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path

from .estimate_export import _refusal, _Refused, _replace_all, _temporary
from .estimate_rates import protected_path
from .legal_export import _clear_properties
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded

WRITE_ID = "export.files"
Check = Callable[[Path], list[CheckResult]]


@dataclass(frozen=True)
class NewFile:
    target: Path
    data: bytes = field(repr=False)


# --- writing -------------------------------------------------------------------------------------------

def _result(status: CheckStatus, message: str, location: Path) -> CheckResult:
    return CheckResult(WRITE_ID, status, message, str(location))


def _guard(root: Path, files: list[NewFile], overwrite: bool, run: Callable) -> list[NewFile]:
    """The files with full targets; raises unless every one is safe to write."""
    if not files:
        raise _refusal("no file was given")
    guarded = []
    for file in files:
        target = Path(file.target)
        if target.is_absolute():
            for base in (root, root.resolve()):
                with suppress(ValueError):
                    target = target.relative_to(base)
                    break
            else:
                raise _refusal("the target is not inside the project", file.target)
        rel = target.as_posix()
        for each in (f"{target.parent.as_posix()}/", rel):  # refuses `..` and a path that goes through a link
            guard = protected_path(root, each, run)
            if guard.status is not CheckStatus.PASSED:
                raise _refusal("the target is not safe to write", root / rel, found=[guard])
        guarded.append(NewFile(root.resolve() / target, file.data))
    if len({os.path.normcase(str(f.target)).casefold() for f in guarded}) != len(guarded):
        raise _refusal("two files have the same target", guarded[0].target)
    for file in guarded:
        if file.target.exists() and not file.target.is_file():
            raise _refusal("the target exists and is not a file", file.target)
    existing = [] if overwrite else [f.target for f in guarded if f.target.exists()]
    if existing:
        raise _Refused([_result(CheckStatus.UNVERIFIED, "already exists; ask the user", path) for path in existing])
    return guarded


def _checked(new: list[tuple[Path, Path]], check: Check) -> None:
    """Every file is checked, so that the user sees all problems at once; any result that did not pass stops."""
    problems = []
    for path, target in new:
        for r in check(path):
            if r.status is not CheckStatus.PASSED:
                place = r.location if r.location and str(path) not in r.location else None
                problems.append(replace(r, location=f"{target.name}: {place}" if place else str(target)))
    if problems:
        raise _refusal("the finished files did not pass their check", new[0][1].parent, found=problems)


def _write(files: list[NewFile], overwrite: bool, check: Check, sources: dict[Path, bytes]) -> None:
    folders = list(dict.fromkeys(f.target.parent for f in files))
    made = sorted({p for folder in folders for p in (folder, *folder.parents) if not p.exists()},
                  key=lambda p: len(p.parts), reverse=True)
    temporary: list[Path] = []
    finished = False
    try:
        new: list[tuple[Path, Path]] = []
        current = folders[0]
        try:
            for file in files:
                current = file.target.parent
                current.mkdir(parents=True, exist_ok=True)
                new.append((_temporary(file.target, temporary), file.target))
                new[-1][0].write_bytes(file.data)
        except OSError as exc:
            raise _refusal(f"the folder cannot be written ({type(exc).__name__})", current,
                           CheckStatus.ERROR) from None
        _checked(new, check)
        for file, (path, target) in zip(files, new):
            if path.read_bytes() != file.data:  # what goes out is what was checked
                raise _refusal("the file changed while it was checked", target)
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


def write_files(root: Path, files: list[NewFile], overwrite: bool, check: Check, sources: dict[Path, bytes],
                run: Callable = run_bounded) -> list[CheckResult]:
    """Write all files or none; one `passed` result per file, or what stopped them.

    The targets may lie in different folders of the project; missing folders are made. `check` gets each finished file
    under a temporary name with the suffix of its target, before anything is replaced; any result that did not pass
    stops. `sources` are the files the content was made from, as they were read."""
    try:
        guarded = _guard(Path(root), list(files), overwrite, run)
        _write(guarded, overwrite, check, sources)
    except _Refused as exc:
        return [replace(r, check_id=WRITE_ID) if r.check_id == "estimate.export" else r for r in exc.results]
    except Exception as exc:  # fail closed; the text of the exception may hold a rate
        return [CheckResult(WRITE_ID, CheckStatus.ERROR,
                            f"the export could not finish ({type(exc).__name__}); nothing was exported")]
    return [_result(CheckStatus.PASSED, f"{file.target.name} is written", file.target) for file in guarded]


# --- properties ----------------------------------------------------------------------------------------

def clear_word_properties(document) -> None:
    """No author, company, comment, custom property, preview or day of printing."""
    _clear_properties(document)  # with the extended properties, which hold the company
    relations = document.part.package.rels
    for key in [k for k, r in relations.items() if r.reltype.endswith("/custom-properties")]:
        del relations[key]
    core = document.core_properties
    core.revision = 1
    for element in [e for e in core._element if e.tag.endswith("}lastPrinted")]:
        core._element.remove(element)


def clear_excel_properties(workbook) -> None:
    """No creator, company, description or custom property; `openpyxl` writes no company of its own."""
    from openpyxl.packaging.core import DocumentProperties
    from openpyxl.packaging.custom import CustomPropertyList

    workbook.properties = DocumentProperties(creator=None)
    workbook.custom_doc_props = CustomPropertyList()


# --- the mark of a draft -------------------------------------------------------------------------------

def mark_draft_word(document, words: str) -> None:
    """The words at the top of every header that is in use; what a letterhead has there stays below."""
    even = document.settings.odd_and_even_pages_header_footer
    marked = []
    for number, section in enumerate(document.sections):
        used = [("header", True), ("first_page_header", section.different_first_page_header_footer),
                ("even_page_header", even)]
        for name, shown in used:
            header = getattr(section, name)
            if not shown or (number and header.is_linked_to_previous
                             and any(done == name for done in marked)):
                continue
            paragraphs = header.paragraphs  # makes the header when there is none
            if len(paragraphs) == 1 and not paragraphs[0].text and len(header._element) == 1 and len(
                    paragraphs[0]._p) == 0:
                paragraph = paragraphs[0]
            else:
                paragraph = header.add_paragraph()
                header._element.insert(0, paragraph._p)
            paragraph.add_run(words).bold = True
            marked.append(name)


def mark_draft_excel(workbook, words: str) -> None:
    """The words in the first row of the first sheet, in the first empty cell from C on, and in the header of every
    printed page."""
    from openpyxl.styles import Font

    first = workbook.worksheets[0]
    column = 3
    while first.cell(1, column).value is not None or any(
            merged.min_row <= 1 <= merged.max_row and merged.min_col <= column <= merged.max_col
            for merged in first.merged_cells.ranges):
        column += 1
    cell = first.cell(1, column, words)
    cell.font = Font(bold=True, size=14)
    for sheet in workbook.worksheets:
        for header in (sheet.oddHeader, sheet.evenHeader, sheet.firstHeader):
            header.center.text = words.replace("&", "&&")  # a single `&` starts a code there
