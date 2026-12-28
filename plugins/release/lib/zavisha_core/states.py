"""Lifecycle (state machine) of a domain object: the optional `states` section of `knowledge/domain.md`.

Table `From | Event | To | Object | Rule | Source`. The first transition of an object has `From` = `-`; a
state that ends the lifecycle carries `(final)` in `To`. Checks:

- `domain.state-term`: `Object` is a `TERM-` id of the glossary (not a template `Example:` row);
- `domain.state-reachable`: every state of an object is reachable from its initial state;
- `domain.state-exit`: a state that is not final has a way out. A dead end is `unverified` when an open
  question in domain.md names the state (an honest unknown), `failed` otherwise; a final state with an exit
  fails too;
- `domain.state-source`: every transition has a source.

A transition the sources do not describe is never added to close a gap: the gap becomes a question.
`Object` is not the first column on purpose: the first column of a knowledge table defines an ID.
"""
from __future__ import annotations

import re
from collections import deque
from pathlib import Path

from .knowledge_checks import is_placeholder, table_rows
from .results import CheckResult, CheckStatus

CHECK_IDS = ("domain.state-term", "domain.state-reachable", "domain.state-exit", "domain.state-source")
_FINAL_RE = re.compile(r"\(\s*(?:final|końcowy|koncowy)\s*\)", re.IGNORECASE)
_TERM_RE = re.compile(r"^TERM-\d+$")
_START = {"-", "–", "—", ""}


def _col(row, name: str) -> str:
    header = [h.strip().lower() for h in (row.header or [])]
    i = header.index(name) if name in header else -1
    return row.cells[i].strip() if 0 <= i < len(row.cells) else ""


def _plain(text: str) -> str:
    return re.sub(r"[*`]", "", text).strip()


def glossary_ids(domain: Path) -> set[str]:
    """First-column ids of the glossary table of `domain` (markup taken off, template `Example:` rows left out);
    empty without the file. The one reader of the glossary for `domain.state-term` and `diagram.glossary-term`."""
    if not Path(domain).is_file():
        return set()
    return {_plain(r.cells[0]) for r in table_rows(domain, "glossary") if r.cells and not is_placeholder(r)}


def _state(text: str) -> str:
    return " ".join(_FINAL_RE.sub("", _plain(text)).split()).lower()


def question_texts(path: Path, open_only: bool = False) -> list[str]:
    """Lower-case text of each real row of the `open-questions` section of `path`: its `Question` cell, or every
    cell after the ID in a table without that column (`Owner` and `Status` are no question text, so a state named
    `open` or `tbd` is not named by them); `open_only` keeps only rows whose `Status` is `open` (a table without a
    `Status` column counts as open)."""
    texts = []
    for r in table_rows(Path(path), "open-questions"):
        if is_placeholder(r):
            continue
        header = [h.strip().lower() for h in (r.header or [])]
        if open_only and "status" in header and _plain(_col(r, "status")).lower() != "open":
            continue
        texts.append((_col(r, "question") if "question" in header else " ".join(r.cells[1:])).lower())
    return texts


def names_state(state: str, questions: list[str]) -> bool:
    """True when one of the (lower-case) question texts names `state` as a whole word."""
    s = state.strip().lower()
    return bool(s) and any(re.search(rf"(?<!\w){re.escape(s)}(?!\w)", q) for q in questions)


def _r(check_id: str, status: CheckStatus, message: str, location: object) -> CheckResult:
    return CheckResult(check_id, status, message, str(location))


def check_states(domain: Path) -> list[CheckResult]:
    domain = Path(domain)
    rows = [r for r in table_rows(domain, "states") if not is_placeholder(r)] if domain.is_file() else []
    if not rows:
        return [_r(i, CheckStatus.SKIPPED, "domain.md describes no object lifecycle (section states)", domain)
                for i in CHECK_IDS]
    terms = glossary_ids(domain)
    questions = question_texts(domain)

    def loc(row) -> str:
        return f"{row.path}:{row.line}"

    term_bad, source_bad, reach_bad, exit_bad = [], [], [], []
    by_object: dict[str, list] = {}
    for row in rows:
        obj = _plain(_col(row, "object"))
        by_object.setdefault(obj, []).append(row)
        if not _TERM_RE.match(obj) or obj not in terms:
            term_bad.append(_r("domain.state-term", CheckStatus.FAILED,
                               f"Object '{obj}' must be a TERM- id from the glossary", loc(row)))
        if not _col(row, "source"):
            source_bad.append(_r("domain.state-source", CheckStatus.FAILED,
                                 f"transition '{_col(row, 'from')}' -> '{_col(row, 'to')}' of {obj} has no source",
                                 loc(row)))
    for obj, transitions in by_object.items():
        edges: dict[str, set[str]] = {}
        first_row: dict[str, object] = {}
        finals: set[str] = set()
        initial: set[str] = set()
        for row in transitions:
            src, dst = _state(_col(row, "from")), _state(_col(row, "to"))
            if _FINAL_RE.search(_col(row, "to")):
                finals.add(dst)
            for name in (src, dst):
                if name not in _START:
                    first_row.setdefault(name, row)
            if src in _START:
                initial.add(dst)
            else:
                edges.setdefault(src, set()).add(dst)
        if not initial:
            reach_bad.append(_r("domain.state-reachable", CheckStatus.FAILED,
                                f"{obj}: no initial transition (a row with From '-')", loc(transitions[0])))
        seen, queue = set(initial), deque(initial)
        while queue:
            for nxt in edges.get(queue.popleft(), ()):
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)
        if initial:
            reach_bad += [_r("domain.state-reachable", CheckStatus.FAILED,
                             f"{obj}: state '{s}' cannot be reached from the initial state", loc(first_row[s]))
                          for s in first_row if s not in seen]
        for s, row in first_row.items():
            if s in finals and edges.get(s):
                exit_bad.append(_r("domain.state-exit", CheckStatus.FAILED,
                                   f"{obj}: final state '{s}' has an exit; drop '(final)' or the exit", loc(row)))
            elif s not in finals and not edges.get(s):
                if names_state(s, questions):
                    exit_bad.append(_r("domain.state-exit", CheckStatus.UNVERIFIED,
                                       f"{obj}: state '{s}' has no exit yet, an open question names it; "
                                       "a human confirms what happens next", loc(row)))
                else:
                    exit_bad.append(_r("domain.state-exit", CheckStatus.FAILED,
                                       f"{obj}: state '{s}' has no exit and is not final; mark it '(final)' if "
                                       "a source says so, or add an open question that names the state",
                                       loc(row)))

    def verdict(check_id: str, found: list[CheckResult], ok: str) -> list[CheckResult]:
        return found or [_r(check_id, CheckStatus.PASSED, ok, domain)]

    return (verdict("domain.state-term", term_bad, "every lifecycle object is a glossary term")
            + verdict("domain.state-reachable", reach_bad, "every state is reachable from the initial state")
            + verdict("domain.state-exit", exit_bad, "every state that is not final has an exit")
            + verdict("domain.state-source", source_bad, "every transition has a source"))
