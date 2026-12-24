"""Collection helpers for the `gaps` artifact (knowledge/analysis/gaps/*.md): passes, gaps, closures and the
sources a pass collects from (default assumptions, open questions, one-source themes)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .artifact import parse_artifact
from .knowledge_checks import _md_files, _plain, is_placeholder, table_rows


@dataclass
class GapRow:
    id: str
    kind: str
    from_ref: str
    affects: str
    owners: list[str]
    how: str
    line: int


def _real_rows(path: Path, section: str, prefix: str) -> list:
    """Rows of `section` whose first cell is `PREFIX-<digits>`; template placeholders (`GAP-NNN`) are left out."""
    return [r for r in table_rows(path, section)
            if r.cells and re.fullmatch(rf"{prefix}-\d+", _plain(r.cells[0])) and not is_placeholder(r)]


def _cell(row, index: int) -> str:
    return row.cells[index].strip() if index < len(row.cells) else ""


def gap_passes(knowledge_dir: Path) -> list[Path]:
    """Files of `analysis/gaps/*.md` ordered by front matter `date`, then file name."""
    folder = Path(knowledge_dir) / "analysis" / "gaps"
    if not folder.is_dir():
        return []

    def key(path: Path) -> tuple[str, str]:
        try:
            meta = getattr(parse_artifact(path), "meta", None)
        except Exception:  # an unreadable pass sorts by name; its own checks report the problem
            meta = None
        return (str(meta.get("date", "")) if isinstance(meta, dict) else "", path.name)

    return sorted((p for p in folder.glob("*.md") if p.is_file()), key=key)


def pass_gaps(path: Path) -> dict[str, GapRow]:
    """Gaps of one pass (section `gaps`), keyed by id; placeholders excluded."""
    found: dict[str, GapRow] = {}
    for row in _real_rows(path, "gaps", "GAP"):
        gid = _plain(row.cells[0])
        owners = [o.strip() for o in re.split(r"[,;]", _plain(_cell(row, 5))) if o.strip()]
        found.setdefault(gid, GapRow(gid, _plain(_cell(row, 2)), _cell(row, 3), _cell(row, 4),
                                     owners, _cell(row, 6), row.line))
    return found


@dataclass
class SessionRow:
    id: str
    format: str
    participants: list[str]
    gaps: list[str]
    line: int


def pass_sessions(path: Path) -> dict[str, SessionRow]:
    """Sessions of one pass (section `sessions`), keyed by id; placeholders excluded."""
    found: dict[str, SessionRow] = {}
    for row in _real_rows(path, "sessions", "SES"):
        sid = _plain(row.cells[0])
        participants = re.findall(r"(?<![\w-])(?:STK|ROLE)-\d+", _plain(_cell(row, 3)))
        gaps = re.findall(r"(?<![\w-])GAP-\d+", _plain(_cell(row, 4)))
        found.setdefault(sid, SessionRow(sid, _plain(_cell(row, 2)).lower(), participants, gaps, row.line))
    return found


def pass_closed(path: Path) -> dict[str, str]:
    """Gap id -> evidence cell for the rows of section `closed`."""
    closed: dict[str, str] = {}
    for row in table_rows(path, "closed"):
        gid = _plain(row.cells[0]) if row.cells else ""
        if re.fullmatch(r"GAP-\d+", gid):
            closed.setdefault(gid, _cell(row, 2))
    return closed


def _assumptions_by_origin(knowledge_dir: Path, origin: str) -> list[str]:
    path = Path(knowledge_dir) / "analysis" / "assumptions.md"
    if not path.is_file():
        return []
    return [_plain(r.cells[0]) for r in _real_rows(path, "assumptions", "A")
            if _plain(_cell(r, 2)).lower().startswith(origin)]


def default_assumptions(knowledge_dir: Path) -> list[str]:
    """`A-` ids of the register whose Origin starts with `default`."""
    return _assumptions_by_origin(knowledge_dir, "default")


def user_assumptions(knowledge_dir: Path) -> list[str]:
    """`A-` ids of the register whose Origin starts with `user`."""
    return _assumptions_by_origin(knowledge_dir, "user")


def _open_ids(path: Path, section: str) -> set[str]:
    found = set()
    for row in _real_rows(path, section, "Q"):
        header = [h.strip().lower() for h in (row.header or [])]
        status = _cell(row, header.index("status")) if "status" in header else (row.cells[-1] if row.cells else "")
        if _plain(status).lower() == "open":
            found.add(_plain(row.cells[0]))
    return found


def open_questions(knowledge_dir: Path) -> list[str]:
    """`Q-` ids with status `open` in every `open-questions` section under knowledge/ and in
    `assumptions.md#questions`, excluding the gap files themselves."""
    kdir = Path(knowledge_dir)
    found: set[str] = set()
    for path in _md_files(kdir):
        if path.parent.name == "gaps" and path.parent.parent.name == "analysis":
            continue
        found |= _open_ids(path, "open-questions")
        if path.name == "assumptions.md":
            found |= _open_ids(path, "questions")
    return sorted(found)


def one_source_themes(knowledge_dir: Path) -> list[str]:
    """`THM-` ids whose breadth is one source."""
    from .analysis_checks import parse_breadth  # imported here: analysis_checks will import this module
    folder = Path(knowledge_dir) / "analysis" / "research"
    if not folder.is_dir():
        return []
    found: set[str] = set()
    for path in sorted(folder.glob("*.md")):
        for row in _real_rows(path, "themes", "THM"):
            parsed = parse_breadth(_cell(row, 2))
            if parsed and parsed[0] == 1:
                found.add(_plain(row.cells[0]))
    return sorted(found)
