"""User stories: read the `stories` and `acceptance-criteria` tables, render them for review and turn the
criteria into OpenSpec scenarios. Nothing here writes a file."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import i18n
from .knowledge_checks import table_rows
from .results import CheckResult, CheckStatus

_ROLE_ID_RE = re.compile(r"ROLE-\d+")
_SHORT_LEN = 60


@dataclass
class Criterion:
    id: str
    given: str
    when: str
    then: str
    source: str


@dataclass
class Story:
    id: str
    role: str
    want: str
    so_that: str
    priority: str
    source: str
    criteria: list[Criterion] = field(default_factory=list)


def _cell(row, name: str) -> str:
    header = [h.strip().lower() for h in (row.header or [])]
    key = name.lower()
    if key in header and header.index(key) < len(row.cells):
        return row.cells[header.index(key)].strip()
    return ""


def _plain(text: str) -> str:
    return re.sub(r"[*`]", "", text).strip()


def _find_domain(path: Path) -> Path | None:
    for parent in Path(path).resolve().parents:
        candidate = parent / "knowledge" / "domain.md"
        if candidate.is_file():
            return candidate
    return None


def _result(check_id: str, status: CheckStatus, message: str, location: object = None) -> CheckResult:
    return CheckResult(check_id, status, message, str(location) if location is not None else None)


def load_stories(path: Path) -> tuple[list[Story], list[CheckResult]]:
    """Stories with their criteria. A `ROLE-NNN` in `As a` becomes the Role cell of the `roles` table of
    knowledge/domain.md (found above the file); an unknown id is kept and reported."""
    path = Path(path)
    results: list[CheckResult] = []
    domain = _find_domain(path)
    roles = ({_plain(r.cells[0]): _plain(r.cells[1]) for r in table_rows(domain, "roles") if len(r.cells) > 1}
             if domain else None)
    criteria_rows = table_rows(path, "acceptance-criteria")
    stories: list[Story] = []
    for row in table_rows(path, "stories"):
        role = _plain(_cell(row, "As a"))
        if _ROLE_ID_RE.fullmatch(role):
            if roles is None:
                results.append(_result("stories.role", CheckStatus.UNVERIFIED,
                                       f"{role}: knowledge/domain.md not found; the role name cannot be resolved",
                                       f"{row.path}:{row.line}"))
            elif role in roles:
                role = roles[role]
            else:
                results.append(_result("stories.role", CheckStatus.FAILED,
                                       f"{role} is not a role in knowledge/domain.md", f"{row.path}:{row.line}"))
        sid = row.cells[0].strip()
        story = Story(sid, role, _cell(row, "I want"), _cell(row, "So that"),
                      _cell(row, "Priority"), _cell(row, "Source"))
        for c in criteria_rows:
            if sid in re.findall(r"US-\d+", _cell(c, "Story")):
                story.criteria.append(Criterion(c.cells[0].strip(), _cell(c, "Given"), _cell(c, "When"),
                                                _cell(c, "Then"), _cell(c, "Source")))
        stories.append(story)
    if not results:
        results.append(_result("stories.load", CheckStatus.PASSED, f"{len(stories)} stories read", path))
    return stories, results


def _sentence(text: str) -> str:
    return text.rstrip(" .")


def render(stories: list[Story], lang: str, i18n_dir: Path) -> str:
    """Review view: `As a <role>, I want <want>, so that <so_that>.` and the Given/When/Then list."""
    t = {k: i18n.term(k, lang, i18n_dir) for k in ("as_a", "i_want", "so_that", "given", "when", "then")}
    comma = "" if lang == "pl" else ","  # Polish: "Jako X chcę ..., aby ..."
    blocks: list[str] = []
    for s in stories:
        lines = [f"### {s.id} ({s.priority})", "",
                 f"{t['as_a']} {s.role}{comma} {t['i_want']} {s.want}, {t['so_that'].lower()} "
                 f"{_sentence(s.so_that)}."]
        if s.criteria:
            lines.append("")
        for c in s.criteria:
            lines += [f"- {c.id}",
                      f"  - {t['given']} {c.given}",
                      f"  - {t['when']} {c.when}",
                      f"  - {t['then']} {c.then}"]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def _short(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= _SHORT_LEN:
        return text
    cut = text[:_SHORT_LEN].rsplit(" ", 1)[0]
    return cut or text[:_SHORT_LEN]


def to_scenarios(stories: list[Story], ids: list[str]) -> str:
    """OpenSpec scenario blocks for the criteria of the given story ids. Raises ValueError for an unknown id."""
    by_id = {s.id: s for s in stories}
    unknown = [i for i in ids if i not in by_id]
    if unknown:
        raise ValueError(f"unknown story id(s): {', '.join(unknown)}")
    blocks = []
    for sid in ids:
        for c in by_id[sid].criteria:
            blocks.append("\n".join([f"#### Scenario: {c.id} {_short(c.then)}",
                                     f"- **GIVEN** {c.given}",
                                     f"- **WHEN** {c.when}",
                                     f"- **THEN** {c.then}"]))
    return "\n\n".join(blocks) + ("\n" if blocks else "")
