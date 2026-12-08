"""Publish units: approved stories and requirements as canonical, self-contained Markdown.

Nothing here writes a file or talks to a tracker. A unit's identity (US-/REQ-/NFR- id) lives in its own
field, never in the title; the body names its source by file name and id, never by a local path."""
from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from . import epics as epics_mod
from . import i18n, stories
from .analysis_checks import _cell
from .artifact import Artifact, parse_artifact
from .knowledge_checks import is_placeholder, table_rows
from .results import CheckResult, CheckStatus

TITLE_LIMIT = 120
_ROLE_ID_RE = re.compile(r"ROLE-\d+")
_SOURCE_ID_RE = re.compile(r"\bS-\d+(?:#[\w.-]+)?")


@dataclass
class Unit:
    id: str
    kind: Literal["story", "requirement"]
    title: str
    body: str
    source: str  # path relative to the project root (ledger key); never part of the body
    problems: tuple[str, ...] = ()  # reasons the unit must not be published (Task 4 blocks it)


def short_title(text: str, limit: int = TITLE_LIMIT) -> str:
    """One-line title of at most `limit` characters, cut on a word boundary."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip()
    return cut or text[:limit]


def canonical_sha(unit: Unit) -> str:
    """SHA-256 of `title + "\\n\\n" + body` with LF line ends and no trailing whitespace on a line."""
    text = (unit.title + "\n\n" + unit.body).replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _r(check_id: str, status: CheckStatus, message: str, location: object = None) -> CheckResult:
    return CheckResult(check_id, status, message, str(location) if location is not None else None)


def _labels(lang: str, i18n_dir: Path) -> dict[str, str]:
    keys = ("as_a", "i_want", "so_that", "given", "when", "then", "source", "publish.priority",
            "publish.epic", "publish.acceptance_criteria", "publish.linked_stories", "publish.verification",
            "publish.category", "publish.measure", "publish.applies_to")
    return {k: i18n.term(k, lang, i18n_dir) for k in keys}


def _source_line(label: str, path: Path, unit_id: str, cell: str) -> str:
    refs = _SOURCE_ID_RE.findall(cell)
    return f"**{label}:** {path.name} ({', '.join([unit_id, *refs])})"


def _story_body(s: stories.Story, t: dict[str, str], path: Path,
                epic: epics_mod.Epic | None = None) -> str:
    lines = [f"**{t['as_a']}** {s.role}, **{t['i_want']}** {s.want.rstrip(' .')}, **{t['so_that'].lower()}** "
             f"{s.so_that.rstrip(' .')}.", "",
             f"**{t['publish.priority']}:** {s.priority}", ""]
    if epic is not None:
        lines += [f"**{t['publish.epic']}:** {epic.id} {epic.name}".rstrip(), ""]
    if s.criteria:
        lines += [f"## {t['publish.acceptance_criteria']}", ""]
        lines += [f"- **{c.id}** **{t['given']}** {c.given} **{t['when']}** {c.when} **{t['then']}** {c.then}"
                  for c in s.criteria]
        lines.append("")
    lines.append(_source_line(t["source"], path, s.id, s.source))
    return "\n".join(lines) + "\n"


def _placeholder_text(text: str) -> bool:
    """A template cell left as it came: `<requirement>` or `Example: ...`."""
    plain = re.sub(r"[*`]", "", text).strip()
    return plain.startswith("Example:") or re.fullmatch(r"<[^<>]*>", plain) is not None


def _story_problems(s: stories.Story) -> tuple[str, ...]:
    problems = []
    if _ROLE_ID_RE.fullmatch(s.role):
        problems.append(f"unresolved role {s.role}")
    if any(_placeholder_text(v) for v in (s.role, s.want, s.so_that)):
        problems.append("placeholder row")
    return tuple(problems)


def _requirement_unit(row, root: Path, path: Path, t: dict[str, str]) -> Unit | None:
    rid = row.cells[0].strip()
    text = _cell(row, "Requirement")
    if not rid or not text:
        return None
    nfr = rid.startswith("NFR-")
    fields: list[tuple[str, str]] = []
    if nfr:
        fields = [("publish.category", _cell(row, "Category")), ("publish.measure", _cell(row, "Measure")),
                  ("publish.applies_to", _cell(row, "Applies to"))]
    else:
        fields = [("publish.priority", _cell(row, "Priority")),
                  ("publish.linked_stories", _cell(row, "Stories"))]
    fields.append(("publish.verification", _cell(row, "Verification")))
    lines = [text, ""]
    for key, value in fields:
        if value:
            lines += [f"**{t[key]}:** {value}", ""]
    lines += [_source_line(t["source"], path, rid, _cell(row, "Source"))]
    problems = ("placeholder row",) if is_placeholder(row) or _placeholder_text(text) else ()
    return Unit(rid, "requirement", short_title(text), "\n".join(lines) + "\n",
                path.relative_to(root).as_posix(), problems)


def _approved(path: Path, root: Path, results: list[CheckResult]) -> Artifact | None:
    art = parse_artifact(path)
    if isinstance(art, CheckResult):
        results.append(art)
        return None
    if art.meta.get("status") != "approved":
        results.append(_r("publish.unit.draft", CheckStatus.SKIPPED,
                          f"{path.name} is not approved (status: {art.meta.get('status')}); not published",
                          path.relative_to(root).as_posix()))
        return None
    return art


def _mark_duplicates(units: list[Unit]) -> list[Unit]:
    """Every unit whose id another unit shares gets the problem `duplicate unit id (<files>)`, so all copies are
    blocked: the tracker identity must name exactly one local unit."""
    sources: dict[str, set[str]] = defaultdict(set)
    counts: dict[str, int] = defaultdict(int)
    for u in units:
        sources[u.id].add(u.source)
        counts[u.id] += 1
    out = []
    for u in units:
        if counts[u.id] > 1:
            u = replace(u, problems=(*u.problems, f"duplicate unit id ({', '.join(sorted(sources[u.id]))})"))
        out.append(u)
    return out


def load_units(root: Path, lang: str, i18n_dir: Path, *,
               content_lang: str | None = None) -> tuple[list[Unit], list[CheckResult]]:
    """Units from approved `knowledge/analysis/user-stories/*.md` and `knowledge/analysis/requirements.md`.

    `lang` is the publish language (labels only); the content is never translated. Each unapproved file
    gives one `publish.unit.draft` row (skipped). When `content_lang` differs from `lang`, one
    `publish.language` row (unverified) says the labels and the content are in different languages."""
    root = Path(root)
    results: list[CheckResult] = []
    try:
        t = _labels(lang, i18n_dir)
    except KeyError as exc:
        return [], [_r("publish.labels", CheckStatus.ERROR, f"cannot read publish labels: {exc}")]
    units: list[Unit] = []
    analysis = root / "knowledge" / "analysis"
    approved_files = [p for p in sorted((analysis / "user-stories").glob("*.md"))
                      if _approved(p, root, results) is not None]
    approved_epics: dict[str, epics_mod.Epic] = {}
    known_epics = epics_mod.knowledge_epics(root)  # drafts included
    for path in approved_files:
        for epic in epics_mod.load_epics(path):
            approved_epics.setdefault(epic.id, epic)
    for path in approved_files:
        found, load_results = stories.load_stories(path, root)
        results += [r for r in load_results if r.status != CheckStatus.PASSED]
        rel = path.relative_to(root).as_posix()
        for s in found:
            problems = _story_problems(s)
            epic = approved_epics.get(s.epic) if s.epic else None
            if s.epic and epic is None:
                why = "is not approved" if s.epic in known_epics else "is not defined"
                problems = (*problems, f"epic {s.epic} {why}")
            units.append(Unit(s.id, "story", short_title(s.want), _story_body(s, t, path, epic), rel, problems))
            if "placeholder row" in problems:
                results.append(_r("publish.unit.placeholder", CheckStatus.FAILED,
                                  f"{s.id} is a template placeholder row; not publishable", rel))
    req_path = analysis / "requirements.md"
    if req_path.is_file() and _approved(req_path, root, results) is not None:
        for section in ("functional", "non-functional"):
            for row in table_rows(req_path, section):
                unit = _requirement_unit(row, root, req_path, t)
                if unit is not None:
                    units.append(unit)
                    if unit.problems:
                        results.append(_r("publish.unit.placeholder", CheckStatus.FAILED,
                                          f"{unit.id} is a template placeholder row; not publishable",
                                          unit.source))
    units = _mark_duplicates(units)
    if content_lang is not None and content_lang != lang:
        results.append(_r("publish.language", CheckStatus.UNVERIFIED,
                          f"labels are in '{lang}' but the content is in '{content_lang}'; "
                          "the content is not translated"))
    if units:
        results.append(_r("publish.units", CheckStatus.PASSED, f"{len(units)} publish unit(s) loaded"))
    return units, results
