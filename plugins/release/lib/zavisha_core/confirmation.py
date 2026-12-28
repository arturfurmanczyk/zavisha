"""Confirmation sheet after an interview: what was noted, what the interviewee is asked to confirm, and
what is still open. Built from the findings of an interview transcript, deterministic, no model.

- `relation` and `observation` findings: what we noted;
- `conclusion` and `proposal` findings: the analyst's reading, which the interviewee confirms or corrects;
- open questions of the transcript and open `DISC-` rows of `knowledge/domain.md` that cite the interview.

The `Speaker` column is left out, so the sheet carries no name even where a transcript does. The sheet is
printed only; sending it is a human's decision.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import i18n
from .knowledge_checks import is_placeholder, table_rows

NOTED = ("relation", "observation")
TO_CONFIRM = ("conclusion", "proposal")
_INT_RE = re.compile(r"\bINT-\d+\b")
_FINDING_RE = re.compile(r"^F-\d+$")


def _col(row, name: str) -> str:
    header = [h.strip().lower() for h in (row.header or [])]
    i = header.index(name) if name in header else -1
    return row.cells[i].strip() if 0 <= i < len(row.cells) else ""


def interview_id(path: Path) -> str:
    m = _INT_RE.search(Path(path).name)
    return m.group(0) if m else Path(path).stem


def render(path: Path, root: Path | None, lang: str, i18n_dir: Path) -> str:
    """The sheet as Markdown. Raises ValueError when the file has no findings table."""
    path = Path(path)
    findings = [r for r in table_rows(path, "findings") if _FINDING_RE.match(r.cells[0].strip())]
    if not re.search(r"<!--\s*section:\s*findings\s*-->", path.read_text(encoding="utf-8")):
        raise ValueError(f"{path.name} has no findings section; is it an interview transcript?")
    t = {k: i18n.term(k, lang, i18n_dir)
         for k in ("confirm_title", "confirm_intro", "confirm_noted", "confirm_check", "confirm_open", "confirm_none")}
    iid = interview_id(path)

    def item(row) -> str:
        time = _col(row, "time")
        return f"- {row.cells[0].strip()}" + (f" ({time})" if time else "") + f": {_col(row, 'finding')}"

    noted = [item(r) for r in findings if _col(r, "kind").lower() in NOTED]
    check = [item(r) for r in findings if _col(r, "kind").lower() in TO_CONFIRM]
    open_items = [f"- {r.cells[0].strip()}: {_col(r, 'question')}" for r in table_rows(path, "open-questions")
                  if re.match(r"^Q-\d+$", r.cells[0].strip()) and _col(r, "status").lower() != "closed"]
    domain = Path(root) / "knowledge" / "domain.md" if root else None
    if domain is not None and domain.is_file():
        open_items += [f"- {r.cells[0].strip()}: {_col(r, 'what differs')}"
                       for r in table_rows(domain, "discrepancies")
                       if not is_placeholder(r) and _col(r, "status").lower() == "open"
                       and iid in " ".join(r.cells)]
    lines = [f"# {t['confirm_title']}: {iid}", "", t["confirm_intro"]]
    for title, items in ((t["confirm_noted"], noted), (t["confirm_check"], check), (t["confirm_open"], open_items)):
        lines += ["", f"## {title}", ""] + (items or [f"- {t['confirm_none']}"])
    return "\n".join(lines) + "\n"
