"""User stories: read the `stories` and `acceptance-criteria` tables, render them for review and turn the
criteria into OpenSpec scenarios. Nothing here writes a file."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import i18n
from .analysis_checks import _cell, _plain, _r as _result, role_rows
from .epics import Epic, story_epic_ids
from .knowledge_checks import normalize_term, table_rows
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
    path: str = ""


@dataclass
class Story:
    id: str
    role: str
    want: str
    so_that: str
    priority: str
    source: str
    criteria: list[Criterion] = field(default_factory=list)
    epic: str = ""


def _infer_root(path: Path) -> Path | None:
    """Project root from `<root>/knowledge/...`; None when the file is not under a knowledge/ folder."""
    parts = Path(path).resolve().parents
    return next((p.parent for p in parts if p.name == "knowledge"), None)


def load_stories(path: Path, root: Path | None = None) -> tuple[list[Story], list[CheckResult]]:
    """Stories with their criteria. A `ROLE-NNN` in `As a` becomes the Role cell of the `roles` table of
    `<root>/knowledge/domain.md` (the root the gate uses; inferred from the file path when omitted); an
    unknown id or role name (template `Example:` rows are not roles) is kept and reported, as the gate
    does. A file that is not UTF-8 is an `error` with no stories. An AC row citing no known story is
    reported as `stories.criterion-story`."""
    path = Path(path)
    try:
        path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [], [_result("stories.load", CheckStatus.ERROR,
                            f"cannot read the stories file as UTF-8 ({type(exc).__name__})", path)]
    results: list[CheckResult] = []
    root = Path(root) if root is not None else _infer_root(path)
    domain = root / "knowledge" / "domain.md" if root is not None else None
    if domain is not None and not domain.is_file():
        domain = None
    roles = ({_plain(r.cells[0]): _plain(r.cells[1]) for r in role_rows(domain) if len(r.cells) > 1}
             if domain else None)
    names = {normalize_term(n) for n in roles.values()} - {""} if roles is not None else set()
    criteria_rows = table_rows(path, "acceptance-criteria")
    stories: list[Story] = []
    for row in table_rows(path, "stories"):
        sid = row.cells[0].strip()
        role = _plain(_cell(row, "As a"))
        if _ROLE_ID_RE.fullmatch(role):
            if roles is None:
                results.append(_result("stories.role", CheckStatus.UNVERIFIED,
                                       f"{sid}: {role}: knowledge/domain.md not found; the role name cannot be resolved",
                                       f"{row.path}:{row.line}"))
            elif role in roles:
                role = roles[role]
            else:
                results.append(_result("stories.role", CheckStatus.FAILED,
                                       f"{sid}: {role} is not a role in knowledge/domain.md", f"{row.path}:{row.line}"))
        elif roles is None:
            results.append(_result("stories.role", CheckStatus.UNVERIFIED,
                                   f"{sid}: {role or '(empty)'}: knowledge/domain.md not found; the role cannot be verified",
                                   f"{row.path}:{row.line}"))
        elif normalize_term(role) not in names:
            results.append(_result("stories.role", CheckStatus.FAILED,
                                   f"{sid}: role '{role}' is not a role in knowledge/domain.md", f"{row.path}:{row.line}"))
        story = Story(sid, role, _cell(row, "I want"), _cell(row, "So that"),
                      _cell(row, "Priority"), _cell(row, "Source"))
        story.epic = next(iter(story_epic_ids(row)), "")
        for c in criteria_rows:
            if sid in re.findall(r"US-\d+", _cell(c, "Story")):
                story.criteria.append(Criterion(c.cells[0].strip(), _cell(c, "Given"), _cell(c, "When"),
                                                _cell(c, "Then"), _cell(c, "Source"),
                                                _plain(_cell(c, "Path")).lower()))
        stories.append(story)
    known = {s.id for s in stories}
    for c in criteria_rows:
        cited = re.findall(r"US-\d+", _cell(c, "Story"))
        if not any(i in known for i in cited):
            results.append(_result("stories.criterion-story", CheckStatus.FAILED,
                                   f"{c.cells[0].strip()} cites no existing story ('{_cell(c, 'Story')}')",
                                   f"{c.path}:{c.line}"))
    if not results:
        results.append(_result("stories.load", CheckStatus.PASSED, f"{len(stories)} stories read", path))
    return stories, results


def _sentence(text: str) -> str:
    return text.rstrip(" .")


def _story_block(s: Story, t: dict[str, str], comma: str) -> str:
    lines = [f"### {s.id} ({s.priority})", "",
             f"{t['as_a']} {s.role}{comma} {t['i_want']} {s.want}, {t['so_that'].lower()} "
             f"{_sentence(s.so_that)}."]
    if s.criteria:
        lines.append("")
    for c in s.criteria:
        lines += [f"- {c.id}" + (f" ({c.path})" if c.path else ""),
                  f"  - {t['given']} {c.given}",
                  f"  - {t['when']} {c.when}",
                  f"  - {t['then']} {c.then}"]
    return "\n".join(lines)


def render(stories: list[Story], lang: str, i18n_dir: Path, epics: list[Epic] | None = None) -> str:
    """Review view: `As a <role>, I want <want>, so that <so_that>.` and the Given/When/Then list.
    When a story cites an epic the stories are grouped under `## EP-NNN <name> (<priority>)` headings: epics in
    the order of `epics`, cited ids missing from it after them in id order, then `## No epic`."""
    t = {k: i18n.term(k, lang, i18n_dir) for k in ("as_a", "i_want", "so_that", "given", "when", "then")}
    comma = "" if lang == "pl" else ","  # Polish: "Jako X chcę ..., aby ..."
    if not any(s.epic for s in stories):
        blocks = [_story_block(s, t, comma) for s in stories]
        return "\n\n".join(blocks) + ("\n" if blocks else "")
    t.update({k: i18n.term(k, lang, i18n_dir) for k in ("no_epic", "outcome")})
    by_id = {e.id: e for e in epics or []}
    order = [e.id for e in epics or []]
    order += sorted({s.epic for s in stories if s.epic} - set(order))
    sections: list[str] = []
    for eid in dict.fromkeys(order):
        members = [s for s in stories if s.epic == eid]
        if not members:
            continue
        e = by_id.get(eid)
        head = [f"## {eid}" + (f" {e.name}" if e and e.name else "") + (f" ({e.priority})" if e and e.priority else "")]
        if e and e.outcome:
            head += ["", f"{t['outcome']}: {e.outcome}"]
        sections.append("\n".join(head))
        sections += [_story_block(s, t, comma) for s in members]
    loose = [s for s in stories if not s.epic]
    if loose:
        sections.append(f"## {t['no_epic']}")
        sections += [_story_block(s, t, comma) for s in loose]
    return "\n\n".join(sections) + "\n"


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
    seen: set[str] = set()
    for sid in dict.fromkeys(ids):
        for c in by_id[sid].criteria:
            if c.id in seen:
                continue
            seen.add(c.id)
            blocks.append("\n".join([f"#### Scenario: {c.id} {_short(c.then)}",
                                     f"- **GIVEN** {c.given}",
                                     f"- **WHEN** {c.when}",
                                     f"- **THEN** {c.then}"]))
    return "\n\n".join(blocks) + ("\n" if blocks else "")
