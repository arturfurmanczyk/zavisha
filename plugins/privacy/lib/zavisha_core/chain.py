"""Question budget and assumptions register for one analysis chain (knowledge/analysis/assumptions.md).

Only this module writes and counts chain questions. The register keeps its template layout: a new row is
appended to the end of its section's table, a status change touches one cell, the rest of the file is kept
byte for byte. Placeholder rows of the template (first cell not shaped like an ID, e.g. `Q-NNN`) are removed
when the first real row is appended to that table.
"""
from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path
from typing import Literal

from .analysis_spec import ARTIFACTS, _read, _set_meta, create_artifact, next_id
from .knowledge_checks import ID_RE, table_rows
from .results import CheckResult, CheckStatus

QUESTION_BUDGET = 5
DEFAULT_ORIGIN = "default (question_mode: defaults)"
_CHAIN_RE = re.compile(r"^CH-(\d+)$")
_SECTION_FMT = "<!-- section: {} -->"


def _result(check_id: str, status: CheckStatus, message: str, location: Path | str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, str(location) if location is not None else None)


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
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, path)


def _cell(text: str) -> str:
    """User text for a table cell: newlines become spaces, pipes are escaped."""
    return re.sub(r"\s*\n\s*", " ", text.replace("\r", "")).strip().replace("|", "\\|")


def _ensure(root: Path, now: date, templates_dir: Path | None = None) -> Path:
    path = _path(root)
    if not path.is_file():
        create_artifact(root, "assumptions", templates_dir or _templates_dir(), now)
        _atomic_write(path, _set_meta(_read(path), {"chain": "CH-001", "chain_started": now.isoformat()}))
    return path


def current_chain(root: Path, templates_dir: Path | None = None) -> str:
    path = _ensure(Path(root), date.today(), templates_dir)
    head = _read(path).partition("\n---\n")[0]
    m = re.search(r"(?m)^chain:\s*(CH-\d+)\s*$", head)
    return m.group(1) if m else "CH-001"


def new_chain(root: Path, now: date, templates_dir: Path | None = None) -> str:
    root = Path(root)
    path = _ensure(root, now, templates_dir)
    number = int(_CHAIN_RE.match(current_chain(root, templates_dir)).group(1)) + 1  # type: ignore[union-attr]
    chain = f"CH-{number:03d}"
    _atomic_write(path, _set_meta(_read(path), {"chain": chain, "chain_started": now.isoformat()}))
    return chain


def _rows(root: Path, section: str, prefix: str):
    path = _path(root)
    if not path.is_file():
        return []
    return [r for r in table_rows(path, section)
            if re.fullmatch(rf"{prefix}-\d+", r.cells[0]) and len(r.cells) >= 6]


def asked(root: Path, chain: str | None = None) -> int:
    chain = chain or current_chain(root)
    return sum(1 for r in _rows(Path(root), "questions", "Q")
               if r.cells[4] == chain and r.cells[5] != "withdrawn")


def _table_span(lines: list[str], section: str) -> tuple[int, int] | None:
    """Line range [start, end) of the first table after the section marker."""
    marker = _SECTION_FMT.format(section)
    try:
        i = next(n for n, line in enumerate(lines) if line.strip() == marker)
    except StopIteration:
        return None
    while i < len(lines) and not lines[i].lstrip().startswith("|"):
        if lines[i].startswith("<!-- section:") and lines[i].strip() != marker:
            return None
        i += 1
    if i >= len(lines):
        return None
    j = i
    while j < len(lines) and lines[j].lstrip().startswith("|"):
        j += 1
    return i, j


def _first_cell(line: str) -> str:
    parts = line.strip().strip("|").split("|", 1)
    return parts[0].strip()


def _append_row(path: Path, section: str, cells: list[str]) -> CheckResult | None:
    lines = _read(path).split("\n")
    span = _table_span(lines, section)
    if span is None:
        return _result("chain.register", CheckStatus.ERROR, f"section '{section}' has no table", path)
    start, end = span
    keep = lines[start:end]
    header, rest = keep[:2], keep[2:]
    rest = [ln for ln in rest if ID_RE.fullmatch(_first_cell(ln))]  # drop template placeholder rows
    row = "| " + " | ".join(cells) + " |"
    lines[start:end] = header + rest + [row]
    _atomic_write(path, "\n".join(lines))
    return None


def _set_status(path: Path, qid: str, status: str) -> None:
    lines = _read(path).split("\n")
    span = _table_span(lines, "questions")
    assert span is not None
    for n in range(*span):
        if _first_cell(lines[n]) == qid:
            line = lines[n].rstrip()
            end = line.rfind("|")
            prev = line.rfind("|", 0, end)
            while prev > 0 and line[prev - 1] == "\\":
                prev = line.rfind("|", 0, prev)
            lines[n] = f"{line[:prev + 1]} {status} |"
            break
    _atomic_write(path, "\n".join(lines))


def ask(root: Path, skill: str, question: str, default: str, now: date,
        templates_dir: Path | None = None) -> tuple[str | None, CheckResult]:
    root = Path(root)
    path = _ensure(root, now, templates_dir)
    chain = current_chain(root, templates_dir)
    used = asked(root, chain)
    if used >= QUESTION_BUDGET:
        return None, _result("chain.budget", CheckStatus.FAILED,
                             f"question budget for chain {chain} used ({used}/{QUESTION_BUDGET}): use defaults, "
                             "record them as assumptions, or start a new chain with the user's consent", path)
    qid = next_id(root / "knowledge", "Q")
    err = _append_row(path, "questions",
                      [qid, _cell(question), _cell(default), _cell(skill), chain, "open"])
    if err:
        return None, err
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
    rows = [r for r in _rows(root, "questions", "Q") if r.cells[0] == qid]
    if not rows:
        return "", _result("chain.answer", CheckStatus.FAILED, f"question {qid} not found", path)
    if rows[0].cells[5] != "open":
        return "", _result("chain.answer", CheckStatus.FAILED,
                           f"question {qid} is {rows[0].cells[5]}, not open", path)
    aid = next_id(root / "knowledge", "A")
    err = _append_row(path, "assumptions", [aid, _cell(answer), DEFAULT_ORIGIN if origin == "default" else "user",
                                            _cell(impact), rows[0].cells[4], "unverified"])
    if err:
        return "", err
    _set_status(path, qid, "answered")
    return aid, _result("chain.answer", CheckStatus.PASSED, f"{qid} answered; recorded as {aid}", path)
