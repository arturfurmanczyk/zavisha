"""Question budget and assumptions register for one analysis chain (knowledge/analysis/assumptions.md).

Only this module writes and counts chain questions. The register keeps its template layout: a new row is
appended to the end of its section's table, a status change touches one cell, the rest of the file is kept
byte for byte. Placeholder rows of the template (first cell literally `Q-NNN` / `A-NNN`) are removed when the
first real row is appended to that table. A malformed register is an error, never silently skipped.
"""
from __future__ import annotations

import os
import re
import tempfile
from datetime import date
from pathlib import Path
from typing import Literal

from .analysis_spec import ARTIFACTS, _read, _result, _set_meta, create_artifact, next_id
from .knowledge_checks import _split_row
from .results import CheckResult, CheckStatus

QUESTION_BUDGET = 5
DEFAULT_ORIGIN = "default (question_mode: defaults)"
_CHAIN_VALUE_RE = re.compile(r"^CH-(\d{3,})$")
_COLUMNS = 6


class RegisterError(Exception):
    """The register file is unusable; carries the `chain.register` error result."""

    def __init__(self, message: str, location: Path | str | None = None) -> None:
        super().__init__(message)
        self.result = _result("chain.register", CheckStatus.ERROR, message, location)


def _templates_dir() -> Path:
    """templates/analysis next to the vendored lib/ (plugin) or in plugins/analyst (repo checkout)."""
    here = Path(__file__).resolve()
    for candidate in (here.parents[2] / "templates" / "analysis",
                      here.parents[2] / "plugins" / "analyst" / "templates" / "analysis"):
        if candidate.is_dir():
            return candidate
    return here.parents[2] / "templates" / "analysis"


def _path(root: Path) -> Path:
    return Path(root) / "knowledge" / ARTIFACTS["assumptions"].path_pattern


def _atomic_write(path: Path, text: str) -> None:
    fd = tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False)
    try:
        with fd:
            fd.write(text.encode("utf-8"))
        os.replace(fd.name, path)
    except BaseException:
        Path(fd.name).unlink(missing_ok=True)
        raise


def _cell(text: str) -> str:
    """User text for a table cell: newlines become spaces, pipes are escaped."""
    return re.sub(r"\s*\n\s*", " ", text.replace("\r", "")).strip().replace("|", "\\|")


def _ensure(root: Path, now: date, templates_dir: Path | None = None) -> Path:
    path = _path(root)
    if not path.is_file():
        _, results = create_artifact(root, "assumptions", templates_dir or _templates_dir(), now)
        bad = [r for r in results if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]
        if bad or not path.is_file():
            why = "; ".join(r.message for r in bad) or "the file was not created"
            raise RegisterError(f"cannot create the assumptions register: {why}", path)
        _atomic_write(path, _set_meta(_read(path), {"chain": "CH-001", "chain_started": now.isoformat()}))
    return path


def _chain_of(text: str, path: Path) -> str:
    head = text.partition("\n---\n")[0]
    m = re.search(r"(?m)^chain:[ \t]*(.*?)[ \t]*$", head)
    if not m or not _CHAIN_VALUE_RE.match(m.group(1)):
        raise RegisterError("frontmatter 'chain' is missing or malformed (expected CH-NNN)", path)
    return m.group(1)


def current_chain(root: Path, templates_dir: Path | None = None, now: date | None = None) -> str:
    path = _ensure(Path(root), now or date.today(), templates_dir)
    return _chain_of(_read(path), path)


def new_chain(root: Path, now: date, templates_dir: Path | None = None) -> str:
    root = Path(root)
    path = _ensure(root, now, templates_dir)
    text = _read(path)
    number = int(_CHAIN_VALUE_RE.match(_chain_of(text, path)).group(1)) + 1  # type: ignore[union-attr]
    chain = f"CH-{number:03d}"
    _atomic_write(path, _set_meta(text, {"chain": chain, "chain_started": now.isoformat()}))
    return chain


def _table_span(lines: list[str], section: str, path: Path) -> tuple[int, int]:
    """Line range [start, end) of the first table after the section marker."""
    marker = f"<!-- section: {section} -->"
    try:
        i = next(n for n, line in enumerate(lines) if line.strip() == marker)
    except StopIteration:
        raise RegisterError(f"section '{section}' not found", path) from None
    i += 1
    while i < len(lines) and not lines[i].lstrip().startswith("|"):
        if lines[i].startswith("<!-- section:"):
            break
        i += 1
    if i >= len(lines) or not lines[i].lstrip().startswith("|"):
        raise RegisterError(f"section '{section}' has no table", path)
    j = i
    while j < len(lines) and lines[j].lstrip().startswith("|"):
        j += 1
    if j - i < 2:
        raise RegisterError(f"table in section '{section}' has no header/separator (line {i + 1})", path)
    return i, j


def _body(lines: list[str], section: str, prefix: str, path: Path) -> tuple[int, int, list[tuple[int, list[str]]]]:
    """(start, end, valid rows as (line index, cells)); placeholder rows are skipped, malformed ones raise."""
    start, end = _table_span(lines, section, path)
    rows: list[tuple[int, list[str]]] = []
    for n in range(start + 2, end):
        cells = _split_row(lines[n])
        if cells and cells[0] == f"{prefix}-NNN":
            continue
        if len(cells) != _COLUMNS or not re.fullmatch(rf"{prefix}-\d+", cells[0]):
            raise RegisterError(f"malformed row in section '{section}' at line {n + 1} "
                                f"(expected {_COLUMNS} cells and a {prefix}-NNN id)", path)
        rows.append((n, cells))
    return start, end, rows


def _lines(path: Path) -> list[str]:
    return _read(path).split("\n")


def _asked_in(lines: list[str], chain: str, path: Path) -> int:
    return sum(1 for _, c in _body(lines, "questions", "Q", path)[2] if c[4] == chain and c[5] != "withdrawn")


def asked(root: Path, chain: str | None = None) -> int:
    """Questions of the chain not withdrawn. Raises RegisterError on a malformed register."""
    path = _ensure(Path(root), date.today())
    text = _read(path)
    return _asked_in(text.split("\n"), chain or _chain_of(text, path), path)


def _append_row(lines: list[str], section: str, prefix: str, cells: list[str], path: Path) -> None:
    start, end, _ = _body(lines, section, prefix, path)
    kept = [ln for ln in lines[start + 2:end] if _split_row(ln)[:1] != [f"{prefix}-NNN"]]
    lines[start + 2:end] = kept + ["| " + " | ".join(cells) + " |"]


def _set_status(lines: list[str], qid: str, status: str, path: Path) -> None:
    for n, cells in _body(lines, "questions", "Q", path)[2]:
        if cells[0] == qid:
            line = lines[n].rstrip()
            end = line.rfind("|")
            prev = line.rfind("|", 0, end)
            while prev > 0 and line[prev - 1] == "\\":
                prev = line.rfind("|", 0, prev)
            lines[n] = f"{line[:prev + 1]} {status} |"
            return
    raise RegisterError(f"question {qid} not found", path)


def ask(root: Path, skill: str, question: str, default: str, now: date,
        templates_dir: Path | None = None) -> tuple[str | None, CheckResult]:
    root = Path(root)
    path = _ensure(root, now, templates_dir)
    try:
        text = _read(path)
        chain = _chain_of(text, path)
        lines = text.split("\n")
        used = _asked_in(lines, chain, path)
        if used >= QUESTION_BUDGET:
            return None, _result("chain.budget", CheckStatus.FAILED,
                                 f"question budget for chain {chain} used ({used}/{QUESTION_BUDGET}): use defaults, "
                                 "record them as assumptions, or start a new chain with the user's consent", path)
        qid = next_id(root / "knowledge", "Q")
        _append_row(lines, "questions", "Q", [qid, _cell(question), _cell(default), _cell(skill), chain, "open"], path)
    except RegisterError as exc:
        return None, exc.result
    _atomic_write(path, "\n".join(lines))
    return qid, _result("chain.ask", CheckStatus.PASSED,
                        f"{qid} recorded in chain {chain} ({used + 1}/{QUESTION_BUDGET})", path)


def answer(root: Path, qid: str, answer: str, origin: Literal["user", "default"], impact: str, now: date,
           templates_dir: Path | None = None) -> tuple[str, CheckResult]:
    root = Path(root)
    path = _ensure(root, now, templates_dir)
    if origin not in ("user", "default"):
        return "", _result("chain.origin", CheckStatus.FAILED, f"origin must be 'user' or 'default', got '{origin}'", path)
    if origin == "default" and re.search(r"\d", answer):
        return "", _result("chain.default-number", CheckStatus.FAILED,
                           "a default answer must not introduce a number or a business fact; "
                           "record 'no data' instead", path)
    try:
        lines = _lines(path)
        found = [c for _, c in _body(lines, "questions", "Q", path)[2] if c[0] == qid]
        if not found:
            return "", _result("chain.answer", CheckStatus.FAILED, f"question {qid} not found", path)
        if found[0][5] != "open":
            return "", _result("chain.answer", CheckStatus.FAILED, f"question {qid} is {found[0][5]}, not open", path)
        aid = next_id(root / "knowledge", "A")
        origin_cell = f"user ({qid})" if origin == "user" else f"default (question_mode: defaults; {qid})"
        _append_row(lines, "assumptions", "A",
                    [aid, _cell(answer), origin_cell, _cell(impact), found[0][4], "unverified"], path)
        _set_status(lines, qid, "answered", path)
    except RegisterError as exc:
        return "", exc.result
    _atomic_write(path, "\n".join(lines))
    return aid, _result("chain.answer", CheckStatus.PASSED, f"{qid} answered; recorded as {aid}", path)
