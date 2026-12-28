"""Optional epics (EP-NNN) above user stories: read the `epics` table and the `Epic` cell of story rows.
Nothing here writes a file."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .analysis_checks import _cell, _plain
from .knowledge_checks import is_placeholder, table_rows

EP_PLACEHOLDER = "EP-NNN"
_EP_ID_RE = re.compile(r"\bEP-\d+\b")


@dataclass
class Epic:
    id: str
    name: str
    outcome: str
    goal: str
    priority: str
    source: str
    path: Path
    line: int


def load_epics(path: Path) -> list[Epic]:
    """Real rows of the `epics` section; the `EP-NNN` placeholder and `Example:` rows are skipped."""
    epics: list[Epic] = []
    for row in table_rows(Path(path), "epics"):
        eid = _plain(row.cells[0]) if row.cells else ""
        if not eid or eid == EP_PLACEHOLDER or is_placeholder(row):
            continue
        epics.append(Epic(eid, _plain(_cell(row, "Epic")), _plain(_cell(row, "Outcome")),
                          _plain(_cell(row, "Goal")), _plain(_cell(row, "Priority")),
                          _plain(_cell(row, "Source")), row.path, row.line))
    return epics


def story_epic_ids(row) -> list[str]:
    """`EP-\\d+` ids in the row's `Epic` cell (the `EP-NNN` placeholder is not an id)."""
    return _EP_ID_RE.findall(_plain(_cell(row, "Epic")))


def bad_epic_cell(row) -> bool:
    """True when the `Epic` cell holds text that is neither empty, the `EP-NNN` placeholder nor `EP-` ids
    (a name, a lowercase id, `EP-001a`): it must not be ignored silently."""
    text = _plain(_cell(row, "Epic"))
    if not text or text == EP_PLACEHOLDER:
        return False
    return bool(re.search(r"[A-Za-z0-9]", _EP_ID_RE.sub("", text)))


def uses_epics(path: Path) -> bool:
    """True when the file has a real epic row, or any story row has a real `EP-` id or a badly filled
    `Epic` cell (empty cells and the `EP-NNN` placeholder do not count)."""
    path = Path(path)
    return bool(load_epics(path)) or any(story_epic_ids(r) or bad_epic_cell(r)
                                         for r in table_rows(path, "stories"))


def knowledge_epics(root: Path) -> dict[str, list[Epic]]:
    """Every epic in `knowledge/analysis/user-stories/*.md` (drafts included), keyed by id."""
    found: dict[str, list[Epic]] = {}
    folder = Path(root) / "knowledge" / "analysis" / "user-stories"
    for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        for epic in load_epics(path):
            found.setdefault(epic.id, []).append(epic)
    return found
