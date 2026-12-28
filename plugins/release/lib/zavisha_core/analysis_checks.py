"""Deterministic B1 checks of analysis artifacts (see analysis_spec for the eight types).

`check_artifact` runs the required sections, the quote check, the `inputs` check and the checks of the
artifact's type. Table cells are read by header name. A row whose ID cell does not match its prefix
(for example the template placeholder `US-NNN`) fails `analysis.id` and is otherwise checked like any
row, so a fresh template reports failures until it is filled in; it never raises.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

from . import bpmn
from .analysis_spec import artifact_type
from .artifact import Artifact, parse_artifact, required_sections
from .diagram_host import section_current
from .gates import _language, _terms_in
from .gaps import (GapRow, default_assumptions, gap_passes, one_source_themes, open_questions, pass_closed,
                   pass_gaps, pass_sessions, user_assumptions)
from .knowledge_checks import (NO_DATA_RE, collect_ids, is_no_data, is_placeholder, legal_rows_of, normalize_term,
                               problem_ids, table_rows, theme_ids)
from .quotes import (SOURCE_REF_RE, check_quotes, parse_time, picture_page_exists, SOURCE_KINDS, source_kind, source_text,
                     transcript_findings, transcript_sources)
from .reference_checks import check_reference_review, reference_rows
from .results import CheckResult, CheckStatus

PRIORITIES = ("must", "should", "could", "wont")
KINDS = ("relation", "observation", "conclusion", "proposal")
RACI_VALUES = frozenset({"R", "A", "C", "I", "R/A", ""})
FINDING_TOLERANCE_S = 5
_TIME_RE = re.compile(r"^\d{1,2}:\d{2}:\d{2}$")
_STAMP_RE = re.compile(r"^\s*\[(\d{1,2}:\d{2}:\d{2})\]", re.MULTILINE)


def _r(check_id: str, status: CheckStatus, message: str, location: object = None) -> CheckResult:
    return CheckResult(check_id, status, message, str(location) if location is not None else None)


def _plain(text: str) -> str:
    """Cell text without simple Markdown emphasis (`**x**`, `*x*`, backticks)."""
    return re.sub(r"[*`]", "", text).strip()


def _loc(row) -> str:
    return f"{row.path}:{row.line}"


def _cell(row, name: str) -> str:
    """Cell under the header `name` (case-insensitive); empty when the column or the cell is missing."""
    header = [h.strip().lower() for h in (row.header or [])]
    key = name.lower()
    if key in header and header.index(key) < len(row.cells):
        return row.cells[header.index(key)].strip()
    return ""


def _verdict(check_id: str, failures: list[CheckResult], ok_message: str, path: Path) -> list[CheckResult]:
    return failures or [_r(check_id, CheckStatus.PASSED, ok_message, path)]


def _id_checks(rows: list, prefix: str) -> list[CheckResult]:
    return [_r("analysis.id", CheckStatus.FAILED, f"'{row.cells[0]}' is not a valid {prefix}-NNN ID", _loc(row))
            for row in rows if not re.fullmatch(rf"{prefix}-\d+", row.cells[0].strip())]


def _priority(rows: list, path: Path) -> list[CheckResult]:
    bad = [_r("analysis.priority", CheckStatus.FAILED,
              f"priority '{_cell(r, 'Priority')}' must be one of {' | '.join(PRIORITIES)}", _loc(r))
           for r in rows if _cell(r, "Priority").lower() not in PRIORITIES]
    return _verdict("analysis.priority", bad, "priorities valid", path)


def _source(rows: list, path: Path) -> list[CheckResult]:
    bad = [_r("analysis.source", CheckStatus.FAILED,
              "Source is empty; give a source reference or ASSUMPTION", _loc(r))
           for r in rows if not _cell(r, "Source")]
    return _verdict("analysis.source", bad, "every row has a source", path)


def _terms(items: list[tuple[object, str]], lang: str, path: Path) -> list[CheckResult]:
    """Unverifiable words in cells; `items` are (row, text). The location of a finding is the row's line."""
    used, note = _language(lang)
    results = _terms_in([(row.line, text) for row, text in items], used, path)
    return results + [note] if note else results


def _numbers(text: str, prefix: str) -> list[str]:
    return re.findall(rf"\b{prefix}-\d+\b", text)


# --- inputs ------------------------------------------------------------------------------------------

def check_inputs(art: Artifact, root: Path) -> list[CheckResult]:
    declared = art.meta.get("inputs", [])
    if declared is None:
        declared = []
    if not isinstance(declared, list):
        return [_r("analysis.inputs", CheckStatus.FAILED, "inputs must be a list of paths", art.path)]
    results: list[CheckResult] = []
    for item in declared:
        name = str(item)
        found = next((p for p in (root / name, root / "knowledge" / name) if p.is_file()), None)
        if found is None:
            results.append(_r("analysis.inputs", CheckStatus.FAILED, f"input '{name}' does not exist", art.path))
            continue
        parsed = parse_artifact(found) if found.suffix == ".md" else None
        if isinstance(parsed, Artifact) and parsed.meta.get("status") == "draft":
            results.append(_r("analysis.inputs", CheckStatus.UNVERIFIED,
                              f"input {found.name} is a draft; do not present its content as confirmed", art.path))
    return results or [_r("analysis.inputs", CheckStatus.PASSED, f"{len(declared)} input(s) present", art.path)]


# --- user-stories ------------------------------------------------------------------------------------

def role_rows(domain: Path) -> list:
    """Rows of the `roles` table of `domain` that define a real role (template `Example:` rows left out)."""
    return [r for r in table_rows(domain, "roles") if not is_placeholder(r)]


def _roles(root: Path) -> tuple[set[str], set[str]] | None:
    domain = root / "knowledge" / "domain.md"
    if not domain.is_file():
        return None
    rows = role_rows(domain)
    names = {normalize_term(_plain(r.cells[1])) for r in rows if len(r.cells) > 1}
    return {_plain(r.cells[0]) for r in rows}, names - {""}


def _story_roles(stories: list, root: Path, path: Path) -> list[CheckResult]:
    known = _roles(root)
    if known is None:
        return [_r("analysis.story-role", CheckStatus.UNVERIFIED,
                   "knowledge/domain.md not found; roles cannot be verified", path)]
    ids, names = known
    bad = []
    for row in stories:
        role = _plain(_cell(row, "As a"))
        ok = role in ids if re.fullmatch(r"ROLE-\d+", role) else normalize_term(role) in names
        if not ok:
            bad.append(_r("analysis.story-role", CheckStatus.FAILED,
                          f"role '{role}' is not a role in knowledge/domain.md", _loc(row)))
    return _verdict("analysis.story-role", bad, "every story role is defined in domain.md", path)


EPIC_CHECK_IDS = ("analysis.epic-defined", "analysis.epic-stories", "analysis.epic-goal",
                  "analysis.epic-consistency")


def _epics_module():
    from . import epics  # epics imports this module's helpers, so import it late
    return epics


def _epic_rows(path: Path) -> list:
    """Rows of the `epics` table that define a real epic (the `EP-NNN` placeholder is not one)."""
    real = {e.line for e in _epics_module().load_epics(path)}
    return [r for r in table_rows(path, "epics") if r.line in real]


def _definitions(art: Artifact, root: Path) -> dict[str, list]:
    """Epics by id from every user-stories file in knowledge/; a file outside it counts for itself only."""
    epics = _epics_module()
    found = epics.knowledge_epics(root)
    mine = {e.line for group in found.values() for e in group if e.path.resolve() == art.path.resolve()}
    for epic in epics.load_epics(art.path):
        if epic.line not in mine:
            found.setdefault(epic.id, []).append(epic)
    return found


def _cited_anywhere(art: Artifact, root: Path) -> set[str]:
    """Epic ids cited by stories of this file and of the other user-stories files in knowledge/."""
    epics = _epics_module()
    folder = root / "knowledge" / "analysis" / "user-stories"
    files = {art.path.resolve(): art.path}
    for other in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        files.setdefault(other.resolve(), other)
    return {eid for p in files.values() for row in table_rows(p, "stories") for eid in epics.story_epic_ids(row)}


def _epic_checks(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    """Epic checks; without any epic in the file every one is SKIPPED (epics are optional)."""
    epics = _epics_module()
    path = art.path
    if not epics.uses_epics(path):
        return [_r(check_id, CheckStatus.SKIPPED, "no epics in this file", path) for check_id in EPIC_CHECK_IDS]
    stories = table_rows(path, "stories")
    mine = epics.load_epics(path)
    defined = _definitions(art, root)
    failed = []
    for row in stories:
        ids = epics.story_epic_ids(row)
        if len(ids) > 1:
            failed.append(_r("analysis.epic-defined", CheckStatus.FAILED,
                             f"{row.cells[0]} cites {', '.join(ids)}: one epic per story", _loc(row)))
        if epics.bad_epic_cell(row):
            failed.append(_r("analysis.epic-defined", CheckStatus.FAILED,
                             f"{row.cells[0]}: Epic must be an EP-NNN id or empty", _loc(row)))
        for eid in ids:
            if eid not in defined:
                failed.append(_r("analysis.epic-defined", CheckStatus.FAILED,
                                 f"{row.cells[0]} cites {eid}, which no user-stories file in knowledge/ "
                                 "defines", _loc(row)))
            elif len(defined[eid]) > 1 and eid not in {e.id for e in mine}:
                failed.append(_r("analysis.epic-defined", CheckStatus.FAILED,
                                 f"{row.cells[0]} cites {eid}, which is defined {len(defined[eid])} times: "
                                 + ", ".join(sorted({e.path.name for e in defined[eid]})), _loc(row)))
    for eid in sorted({e.id for e in mine}):
        where = defined[eid]
        if len(where) > 1:
            failed.append(_r("analysis.epic-defined", CheckStatus.FAILED,
                             f"{eid} is defined {len(where)} times: "
                             + ", ".join(f"{e.path.name}:{e.line}" for e in where),
                             f"{path}:{next(e.line for e in mine if e.id == eid)}"))
    results = _verdict("analysis.epic-defined", failed, "every cited epic is defined once", path)
    cited = _cited_anywhere(art, root)
    unused = [_r("analysis.epic-stories", CheckStatus.UNVERIFIED,
                 f"{e.id} has no story yet; add one or confirm it comes later", f"{e.path}:{e.line}")
              for e in mine if e.id not in cited]
    results += _verdict("analysis.epic-stories", unused, "every epic has a story", path)
    results += _goal_checks(_epic_rows(path), root, path, "analysis.epic-goal", empty_is_open=True)
    results += _epic_consistency(stories, defined, path)
    return results


def _goal_ids(text: str) -> set[str]:
    return set(_GOAL_RE.findall(text))


def _epic_consistency(stories: list, defined: dict[str, list], path: Path) -> list[CheckResult]:
    """A story whose Goal differs from its epic's, or a must story in a could/wont epic: a human decides."""
    epics = _epics_module()
    found = []
    for row in stories:
        ids = epics.story_epic_ids(row)
        if len(ids) != 1 or len(defined.get(ids[0], [])) != 1:
            continue  # no epic, an unresolved or a duplicated one: epic-defined reports it
        epic = defined[ids[0]][0]
        goal = _plain(_cell(row, "Goal"))
        if goal and epic.goal and (_goal_ids(goal) or {goal}) != (_goal_ids(epic.goal) or {epic.goal}):
            found.append(_r("analysis.epic-consistency", CheckStatus.UNVERIFIED,
                            f"{row.cells[0]} serves {goal} but its epic {epic.id} serves {epic.goal}; "
                            "a human confirms which goal is right", _loc(row)))
        if _cell(row, "Priority").lower() == "must" and epic.priority.lower() in ("could", "wont"):
            found.append(_r("analysis.epic-consistency", CheckStatus.UNVERIFIED,
                            f"{row.cells[0]} is must but its epic {epic.id} is {epic.priority.lower()}; "
                            "a human confirms the priority", _loc(row)))
    return _verdict("analysis.epic-consistency", found, "stories agree with their epics", path)


def _user_stories(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    path = art.path
    stories, criteria = table_rows(path, "stories"), table_rows(path, "acceptance-criteria")
    results = _id_checks(stories, "US") + _id_checks(criteria, "AC")
    epic_rows = _epic_rows(path)  # real rows only: the EP-NNN placeholder is not checked
    results += _id_checks(epic_rows, "EP")
    results += _story_roles(stories, root, path)
    covered = {s for c in criteria for s in _numbers(_cell(c, "Story"), "US")}
    missing = [_r("analysis.story-criteria", CheckStatus.FAILED,
                  f"story {s.cells[0]} has no acceptance criterion", _loc(s))
               for s in stories if s.cells[0].strip() not in covered]
    results += _verdict("analysis.story-criteria", missing, "every story has an acceptance criterion", path)
    gwt = [_r("analysis.criterion-gwt", CheckStatus.FAILED, f"{c.cells[0]}: {name} is empty", _loc(c))
           for c in criteria for name in ("Given", "When", "Then") if not _cell(c, name)]
    results += _verdict("analysis.criterion-gwt", gwt, "every criterion has Given, When and Then", path)
    results += _path_checks(stories, criteria, path)
    results += _goal_checks(stories, root, path, "analysis.story-goal", empty_is_open=True)
    results += _priority(stories + epic_rows, path)
    results += _source(stories + criteria + epic_rows, path)
    results += _epic_checks(art, root, lang)
    items = [(s, _cell(s, n)) for s in stories for n in ("I want", "So that")]
    items += [(e, _cell(e, n)) for e in epic_rows for n in ("Epic", "Outcome")]
    items += [(c, _cell(c, n)) for c in criteria for n in ("Given", "When", "Then")]
    return results + _terms(items, lang, path)


CRITERION_PATHS = ("happy", "alternative", "negative")


def _question_texts(path: Path) -> list[str]:
    """Text of every row of the `open-questions` section (without its ID cell)."""
    return [" ".join(r.cells[1:]) for r in table_rows(path, "open-questions")]


def _names_id(questions: list[str], item_id: str) -> bool:
    """True when an open question names `item_id` (the honest unknown for a missing value)."""
    return any(re.search(rf"\b{re.escape(item_id)}\b", q) for q in questions)


def _has_column(rows: list, column: str) -> bool:
    return any(column in [h.strip().lower() for h in (r.header or [])] for r in rows)


def _path_checks(stories: list, criteria: list, path: Path) -> list[CheckResult]:
    """Path of each criterion (happy, alternative, negative) and a negative path for every must story.

    A must story without a negative criterion is `unverified` when an open question names the story (the
    honest unknown), `failed` otherwise. There is no N/A: the third state is the question. The `Path`
    column arrived after 0.3.0; a table without it gets `skipped`.
    """
    if criteria and not _has_column(criteria, "path"):
        note = "the acceptance-criteria table has no 'Path' column (template before 0.3.1)"
        return [_r("analysis.criterion-path", CheckStatus.SKIPPED, note, path),
                _r("analysis.story-negative", CheckStatus.SKIPPED, note, path)]
    bad = [_r("analysis.criterion-path", CheckStatus.FAILED,
              f"{c.cells[0]}: Path '{_cell(c, 'Path')}' must be one of {' | '.join(CRITERION_PATHS)}", _loc(c))
           for c in criteria if _plain(_cell(c, "Path")).lower() not in CRITERION_PATHS]
    results = _verdict("analysis.criterion-path", bad, "every criterion has a valid Path", path)
    negative = {s for c in criteria if _plain(_cell(c, "Path")).lower() == "negative"
                for s in _numbers(_cell(c, "Story"), "US")}
    questions = _question_texts(path)
    found = []
    for s in stories:
        sid = s.cells[0].strip()
        if _cell(s, "Priority").lower() != "must" or sid in negative:
            continue
        if _names_id(questions, sid):
            found.append(_r("analysis.story-negative", CheckStatus.UNVERIFIED,
                            f"{sid}: negative path not described yet, an open question names the story; "
                            "a human confirms what happens when it fails", _loc(s)))
        else:
            found.append(_r("analysis.story-negative", CheckStatus.FAILED,
                            f"{sid}: a must story needs a negative criterion, or an open question that names "
                            f"{sid} and asks what happens when it fails", _loc(s)))
    return results + _verdict("analysis.story-negative", found, "every must story has a negative path", path)


_GOAL_RE = re.compile(r"\bGOAL-\d+\b")


def _goal_checks(rows: list, root: Path, path: Path, check_id: str, empty_is_open: bool) -> list[CheckResult]:
    """Cited GOAL-NNN ids are real goals of knowledge/product.md (the template's `Example:` row is not). An
    empty Goal cell is `unverified` when `empty_is_open`, else left to other checks. A table without the
    `Goal` column gets `skipped`."""
    if rows and not _has_column(rows, "goal"):
        return [_r(check_id, CheckStatus.SKIPPED, "the table has no 'Goal' column (template before 0.3.1)", path)]
    product = root / "knowledge" / "product.md"
    defined = ({r.cells[0].strip() for r in table_rows(product, "goals") if not is_placeholder(r)}
               if product.is_file() else set())
    found = []
    for row in rows:
        cell = _cell(row, "Goal")
        cited = _GOAL_RE.findall(cell)
        missing = [g for g in cited if g not in defined]
        if missing:
            found.append(_r(check_id, CheckStatus.FAILED,
                            f"{row.cells[0]} cites {', '.join(missing)}, which is not a goal in knowledge/ "
                            "(product.md, goals)", _loc(row)))
        elif cell and not cited and cell.lower() not in ("no data", "brak danych"):
            found.append(_r(check_id, CheckStatus.FAILED,
                            f"{row.cells[0]}: Goal must be a GOAL-NNN id or empty", _loc(row)))
        elif empty_is_open and not cited:
            found.append(_r(check_id, CheckStatus.UNVERIFIED,
                            f"{row.cells[0]}: no business goal cited; link a GOAL-NNN or ask why the story is "
                            "needed", _loc(row)))
    return _verdict(check_id, found, "every cited goal exists", path)


def _orphans(functional: list, path: Path) -> list[CheckResult]:
    """A functional requirement with neither a story nor a goal traces to nothing (`failed`). Before 0.3.1
    the table had no `Goal` column and a source alone was enough, so such tables get `skipped`."""
    if functional and not _has_column(functional, "goal"):
        return [_r("analysis.req-orphan", CheckStatus.SKIPPED,
                   "the functional table has no 'Goal' column (template before 0.3.1)", path)]
    bad = [_r("analysis.req-orphan", CheckStatus.FAILED,
              f"{r.cells[0]} traces to no story and no goal; cite a US-NNN or a GOAL-NNN", _loc(r))
           for r in functional
           if not _numbers(_cell(r, "Stories"), "US") and not _GOAL_RE.search(_cell(r, "Goal"))]
    return _verdict("analysis.req-orphan", bad, "every requirement traces to a story or a goal", path)


# A number with a unit of time, a share or a volume ("2 s", "99.9%", "500 users", "10 req/s", "5 MB") in a
# functional requirement usually is a quality threshold that belongs in the NFR table. Units are English and
# Polish; the stems cover inflected Polish forms (sekund, sekundy, minut, godziny, użytkowników).
_THRESHOLD_RE = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:%|(?:ms|s|sek\w*|seconds?|sekund\w*|min\w*|h|hours?|godz\w*|"
    r"users?|użytkownik\w*|requests?|zapyta\w*|req/s|rps|tps|transakcj\w*|transactions?|"
    r"[kmgt]b|[kmgt]b/s)(?![\w/]))", re.IGNORECASE)


def _req_thresholds(functional: list, path: Path) -> list[CheckResult]:
    """A functional requirement with a quality threshold and no NFR- reference is `unverified`: a hint for
    a human, since a number with a unit may also be a business rule (a refund within 14 days)."""
    found = []
    for row in functional:
        text = _REF_RE.sub(" ", _cell(row, "Requirement"))
        match = _THRESHOLD_RE.search(text)
        if match and not _numbers(" ".join(row.cells), "NFR"):
            found.append(_r("analysis.req-threshold", CheckStatus.UNVERIFIED,
                            f"{row.cells[0]}: '{match.group(0)}' looks like a quality threshold in a functional "
                            "requirement; move it to an NFR row (and cite that NFR- id here) or confirm it is a "
                            "business rule", _loc(row)))
    return _verdict("analysis.req-threshold", found, "no quality threshold in functional requirements", path)


# --- requirements-spec -------------------------------------------------------------------------------

def _requirements(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    path = art.path
    functional, nonfunctional = table_rows(path, "functional"), table_rows(path, "non-functional")
    results = _id_checks(functional, "REQ") + _id_checks(nonfunctional, "NFR")
    results += _priority(functional, path)
    results += _source(functional + nonfunctional, path)
    defined = set(collect_ids(root / "knowledge"))
    missing = [_r("analysis.req-stories", CheckStatus.FAILED,
                  f"{row.cells[0]} cites {s}, which is not defined in knowledge/", _loc(row))
               for row in functional for s in _numbers(_cell(row, "Stories"), "US") if s not in defined]
    results += _verdict("analysis.req-stories", missing, "every cited story exists", path)
    results += _orphans(functional, path)
    results += _req_thresholds(functional, path)
    results += _goal_checks(functional, root, path, "analysis.req-goal", empty_is_open=False)
    results += _nfr_checks(nonfunctional, root, path)
    return results + _terms([(r, _cell(r, "Requirement")) for r in functional + nonfunctional], lang, path)


# Quality characteristics of ISO/IEC 25010:2023 (plus the 2011 names usability and portability), English and
# Polish; "functional suitability" is left out on purpose: a functional need belongs in the REQ table.
# Anything else is written as `other: <name>`.
NFR_CATEGORIES = frozenset({
    "performance", "performance efficiency", "compatibility", "interaction capability", "usability",
    "reliability", "security", "maintainability", "flexibility", "portability", "safety",
    "wydajność", "kompatybilność", "zdolność interakcji", "użyteczność", "niezawodność", "bezpieczeństwo",
    "utrzymywalność", "elastyczność", "przenośność", "bezpieczeństwo użytkowania",
})
NFR_VERIFICATION = frozenset({"test", "measurement", "audit", "review", "external"})
_NO_DATA_RE = NO_DATA_RE
# A reference (S-004#page-2, INT-001@00:12:40, Q-004, REQ-001) is not a threshold: drop it before looking
# for a number followed by a unit (a percent sign or a word: s, ms, users, użytkowników, days).
_REF_RE = re.compile(r"\b[A-Z]{1,6}-\d+(?:[#@][^\s|\"„”]*)?")
_MEASURE_RE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:%|[^\W\d_]+)")
_APPLIES_RE = re.compile(r"^(?:REQ|US|PROC)-\d+$")


def _measurable(measure: str) -> bool:
    return bool(_MEASURE_RE.search(_REF_RE.sub(" ", measure)))


def _nfr_checks(rows: list, root: Path, path: Path) -> list[CheckResult]:
    """Measure, honest "no data", scope (Applies to), verification method and quality category of NFR rows.

    `Applies to` and `Verification` arrived after 0.3.0: a table without the column gets `skipped`, so
    specifications written with the old template keep passing.
    """
    defined = set(collect_ids(root / "knowledge"))
    questions = {r.cells[0].strip(): " ".join(r.cells[1:]) for r in table_rows(path, "open-questions")}
    unmeasured, nodata, applies, verification, category = [], [], [], [], []
    for row in rows:
        nid, measure = row.cells[0].strip(), _cell(row, "Measure")
        if _NO_DATA_RE.match(measure):
            cited = _numbers(" ".join(row.cells), "Q")
            asking = [q for q, text in questions.items() if re.search(rf"\b{re.escape(nid)}\b", text)]
            missing = [q for q in cited if q not in questions and q not in defined]
            if missing:
                nodata.append(_r("analysis.nodata-question", CheckStatus.FAILED,
                                 f"{nid}: cites {', '.join(missing)}, which is not an open question", _loc(row)))
            elif cited or asking:
                nodata.append(_r("analysis.nodata-question", CheckStatus.UNVERIFIED,
                                 f"{nid}: threshold unknown, open question {', '.join(cited or asking)}; "
                                 "a human provides the value", _loc(row)))
            else:
                nodata.append(_r("analysis.nodata-question", CheckStatus.FAILED,
                                 f"{nid}: 'no data' needs an open question that names {nid} or is cited in "
                                 "the row", _loc(row)))
        elif not _measurable(measure):
            unmeasured.append(_r("analysis.nfr-measurable", CheckStatus.FAILED,
                                 f"{nid}: state a measurable threshold in Measure (a number with a unit, "
                                 "outside references), or 'no data' with an open question", _loc(row)))
        header = [h.strip().lower() for h in (row.header or [])]
        if "applies to" in header:
            ids = [t.strip() for t in re.split(r"[,;\s]+", _cell(row, "Applies to")) if t.strip()]
            bad = [t for t in ids if t.lower() != "system" and (not _APPLIES_RE.match(t) or t not in defined)]
            if not ids or bad:
                applies.append(_r("analysis.nfr-applies", CheckStatus.FAILED,
                                  f"{nid}: Applies to must name existing REQ-, US- or PROC- ids or 'system'"
                                  + (f" (not found: {', '.join(bad)})" if bad else ""), _loc(row)))
        if "verification" in header and _cell(row, "Verification").lower() not in NFR_VERIFICATION:
            verification.append(_r("analysis.nfr-verification", CheckStatus.FAILED,
                                   f"{nid}: Verification must be one of {', '.join(sorted(NFR_VERIFICATION))}",
                                   _loc(row)))
        cat = _plain(_cell(row, "Category")).lower()
        if cat not in NFR_CATEGORIES and not re.fullmatch(r"other:\s*\S.*", cat):
            category.append(_r("analysis.nfr-category", CheckStatus.UNVERIFIED,
                               f"{nid}: category '{cat}' is not a quality characteristic of ISO/IEC 25010; "
                               "use one or write 'other: <name>'", _loc(row)))
    def has(column: str) -> bool:
        return _has_column(rows, column)

    results =_verdict("analysis.nfr-measurable", unmeasured, "every stated threshold is a number with a unit", path)
    if nodata:
        results += nodata
    for check_id, found, column in (("analysis.nfr-applies", applies, "applies to"),
                                    ("analysis.nfr-verification", verification, "verification")):
        if rows and not has(column):
            results.append(_r(check_id, CheckStatus.SKIPPED,
                              f"the non-functional table has no '{column}' column (template before 0.3.1)", path))
        else:
            results += _verdict(check_id, found, f"every non-functional requirement has '{column}'", path)
    return results + _verdict("analysis.nfr-category", category, "every category is a known quality characteristic",
                              path)


# --- stakeholders ------------------------------------------------------------------------------------

def _stakeholders(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    path = art.path
    known = set(collect_ids(root / "knowledge")) | {r.cells[0].strip() for r in table_rows(path, "stakeholders")}
    bad: list[CheckResult] = []
    rows = table_rows(path, "raci")
    columns = [_plain(h) for h in rows[0].header[1:]] if rows and rows[0].header else []
    for name in columns:
        if not re.fullmatch(r"STK-\d+", name.strip()) or name.strip() not in known:
            bad.append(_r("analysis.raci", CheckStatus.FAILED,
                          f"RACI column '{name}' is not an existing STK- stakeholder", path))
    for row in rows:
        cells = [_plain(c).upper() for c in row.cells[1:]]
        invalid = sorted({c for c in cells if c not in RACI_VALUES})
        if invalid:
            bad.append(_r("analysis.raci", CheckStatus.FAILED,
                          f"'{row.cells[0]}': invalid RACI value(s) {', '.join(invalid)}", _loc(row)))
        accountable = sum(c in ("A", "R/A") for c in cells)
        responsible = sum(c in ("R", "R/A") for c in cells)
        if accountable != 1 or responsible < 1:
            bad.append(_r("analysis.raci", CheckStatus.FAILED,
                          f"'{row.cells[0]}': needs exactly one A and at least one R "
                          f"(found {accountable} A, {responsible} R)", _loc(row)))
    if not rows:
        bad.append(_r("analysis.raci", CheckStatus.FAILED, "the raci section has no rows", path))
    return _verdict("analysis.raci", bad, "every RACI row has one A and at least one R", path)


# --- interviews --------------------------------------------------------------------------------------

def _transcript(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    path = art.path
    text = art.sections.get("transcript", "")
    stamps = [parse_time(m.group(1)) for m in _STAMP_RE.finditer(text)]
    if not stamps:
        results = [_r("analysis.timestamps", CheckStatus.FAILED, "the transcript has no [hh:mm:ss] timestamps", path)]
    elif any(b < a for a, b in zip(stamps, stamps[1:])):
        results = [_r("analysis.timestamps", CheckStatus.FAILED, "transcript timestamps are not in order", path)]
    else:
        results = [_r("analysis.timestamps", CheckStatus.PASSED, f"{len(stamps)} timestamps in order", path)]
    rows = table_rows(path, "findings")
    kinds = [_r("analysis.kind", CheckStatus.FAILED,
                f"Kind '{_cell(r, 'Kind')}' must be one of {' | '.join(KINDS)}", _loc(r))
             for r in rows if _cell(r, "Kind").lower() not in KINDS]
    results += _verdict("analysis.kind", kinds, "every finding has a valid Kind", path)
    times = []
    for r in rows:
        value = _cell(r, "Time")
        if not _TIME_RE.match(value):
            times.append(_r("analysis.finding-time", CheckStatus.FAILED,
                            f"Time '{value}' is not hh:mm:ss", _loc(r)))
        elif not any(abs(parse_time(value) - s) <= FINDING_TOLERANCE_S for s in stamps):
            times.append(_r("analysis.finding-time", CheckStatus.FAILED,
                            f"no transcript timestamp within {FINDING_TOLERANCE_S} s of {value}", _loc(r)))
    return results + _verdict("analysis.finding-time", times, "every finding time exists in the transcript", path)


def _goal_ids(section: str) -> set[str]:
    ids: set[str] = set()
    count = 0
    for line in section.splitlines():
        m = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$", line)
        if not m:
            continue
        count += 1
        label = re.match(r"^\*{0,2}G(\d+)\b", m.group(1))
        ids.add(f"G{int(label.group(1))}" if label else f"G{count}")
    return ids


_SES_RE = re.compile(r"(?<![\w-])SES-\d+")
SESSION_FORMATS = ("interview", "group-interview", "workshop")
_CLOSE_FORMATS = ("interview", "group-interview", "workshop")


def _plan_session(art: Artifact, root: Path) -> list[CheckResult]:
    """A plan that names a `SES-` session must cover that session's gaps and participants."""
    path = art.path
    goals_text = art.sections.get("goals", "")
    cited = list(dict.fromkeys(_SES_RE.findall(goals_text)))
    if not cited:
        return [_r("analysis.plan-session", CheckStatus.SKIPPED, "the plan is not built from a session", path)]
    sessions: dict = {}
    for p in gap_passes(root / "knowledge"):
        sessions.update(pass_sessions(p))
    goal_gaps = set(re.findall(r"(?<![\w-])GAP-\d+", goals_text))
    listed = set(re.findall(r"(?<![\w-])(?:STK|ROLE)-\d+", art.sections.get("participants", "")))
    found = []
    for sid in cited:
        ses = sessions.get(sid)
        if ses is None:
            found.append(_r("analysis.plan-session", CheckStatus.FAILED,
                            f"{sid} is not a session in any gaps file", path))
            continue
        if ses.format == "workshop":
            found.append(_r("analysis.plan-session", CheckStatus.FAILED,
                            f"{sid} is a workshop: a workshop is a proposal, plan it outside Zavisha "
                            "or as a group interview session", path))
            continue
        missing = [g for g in ses.gaps if g not in goal_gaps]
        if missing:
            found.append(_r("analysis.plan-session", CheckStatus.FAILED,
                            f"{sid}: no goal cites {', '.join(missing)}", path))
        absent = [x for x in ses.participants if x not in listed]
        if absent:
            found.append(_r("analysis.plan-session", CheckStatus.FAILED,
                            f"{sid}: participants do not list {', '.join(absent)}", path))
    return _verdict("analysis.plan-session", found, "the plan covers its session's gaps and participants", path)


def _plan(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    path = art.path
    goals = _goal_ids(art.sections.get("goals", ""))
    bad = []
    for row in table_rows(path, "questions"):
        cited = re.findall(r"\bG\d+\b", _cell(row, "Goal").upper())
        if not cited or any(g not in goals for g in cited):
            bad.append(_r("analysis.question-goal", CheckStatus.FAILED,
                          f"question {row.cells[0]} must cite a goal from the goals section "
                          f"({', '.join(sorted(goals)) or 'none defined'})", _loc(row)))
    return (_verdict("analysis.question-goal", bad, "every question cites a goal", path)
            + _plan_session(art, root))


def _process_model(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    steps, results = bpmn.parse_flow(art.path)
    results += bpmn.validate_flow(steps)
    if any(r.status is CheckStatus.FAILED for r in results):
        return results + [_r("analysis.bpmn-sync", CheckStatus.SKIPPED,
                             "flow is invalid; the BPMN file was not compared", art.path)]
    pid = bpmn.process_id(art.path, art.meta)
    if pid is None:
        return results + [_r("analysis.bpmn-sync", CheckStatus.FAILED,
                             "no PROC-NNN id in frontmatter `id` or file name", art.path)]
    target = art.path.parent / f"{pid}.bpmn"
    fix = f"run process_model.py {art.path.name} to regenerate it"
    if not target.is_file():
        return results + [_r("analysis.bpmn-sync", CheckStatus.FAILED, f"{target.name} is missing; {fix}", art.path)]
    try:
        current = target.read_bytes().decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError:
        current = None
    if current != bpmn.expected_xml(art.path, root, steps, pid):
        return results + [_r("analysis.bpmn-sync", CheckStatus.FAILED,
                             f"{target.name} differs from the flow table; {fix}", target)]
    return results + [_r("analysis.bpmn-sync", CheckStatus.PASSED, f"{target.name} matches the flow table", target)]


# --- problem-frame -----------------------------------------------------------------------------------

def _real_rows(path: Path, section: str, prefix: str) -> list:
    """Rows of `section` whose first cell is `PREFIX-<digits>`; template placeholders (`PROB-NNN`) are left out."""
    return [r for r in table_rows(path, section)
            if re.fullmatch(rf"{prefix}-\d+", _plain(r.cells[0])) and not is_placeholder(r)]


def _problem_frame(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    path = art.path
    problems = _real_rows(path, "problems", "PROB")
    goals = _real_rows(path, "proposed-goals", "GOAL")
    if not problems:
        results = [_r(c, CheckStatus.SKIPPED, "no problems yet", path)
                   for c in ("analysis.problem-evidence", "analysis.problem-cost", "analysis.problem-role")]
    else:
        results = (_problem_evidence(problems, root, path) + _problem_cost(problems, root, path)
                   + _problem_role(problems, root, path))
    return results + _proposed_goal_problem(goals, {_plain(p.cells[0]) for p in problems}, path)


def _problem_evidence(problems: list, root: Path, path: Path) -> list[CheckResult]:
    """Every problem cites at least one source (S-NNN or INT-NNN) or research theme (THM-NNN), and every cited one exists."""
    found: dict[str, tuple[str | None, str]] = {}
    themes: set[str] | None = None
    bad = []
    for p in problems:
        pid = _plain(p.cells[0])
        evidence = _cell(p, "Evidence")
        ids = list(dict.fromkeys(m.group("id") for m in SOURCE_REF_RE.finditer(evidence)))
        cited = list(dict.fromkeys(re.findall(r"(?<![\w-])THM-\d+", evidence)))
        if not ids and not cited:
            bad.append(_r("analysis.problem-evidence", CheckStatus.FAILED,
                          f"{pid}: Evidence must cite a source (S-NNN, INT-NNN) or a theme (THM-NNN); "
                          f"ASSUMPTION is not evidence", _loc(p)))
        for tid in cited:
            if themes is None:
                themes = set(theme_ids(root / "knowledge"))
            if tid not in themes:
                bad.append(_r("analysis.problem-evidence", CheckStatus.FAILED,
                              f"{pid}: Evidence cites {tid}, which no research round defines", _loc(p)))
        for sid in ids:
            if sid not in found:
                found[sid] = source_text(sid, root)
            text, problem = found[sid]
            if text is None:
                bad.append(_r("analysis.problem-evidence", CheckStatus.FAILED,
                              f"{pid}: Evidence cites {sid}, which does not exist ({problem})", _loc(p)))
    return _verdict("analysis.problem-evidence", bad, "every problem cites an existing source or theme", path)


def _open_question_ids(path: Path, root: Path) -> set[str]:
    """IDs of this file's open questions plus every ID defined in the knowledge (a question asked elsewhere)."""
    return {r.cells[0].strip() for r in table_rows(path, "open-questions")} | set(collect_ids(root / "knowledge"))


def _problem_cost(problems: list, root: Path, path: Path) -> list[CheckResult]:
    questions = _question_texts(path)
    known: set[str] | None = None
    found = []
    for p in problems:
        pid, cost = _plain(p.cells[0]), _plain(_cell(p, "Cost"))
        if not cost:
            found.append(_r("analysis.problem-cost", CheckStatus.FAILED,
                            f"{pid}: Cost is empty; state it or write `no data` and ask an open question "
                            f"that names {pid}", _loc(p)))
        elif is_no_data(cost):
            cited = list(dict.fromkeys(_numbers(" ".join(p.cells), "Q")))
            if cited and known is None:
                known = _open_question_ids(path, root)
            missing = [q for q in cited if q not in (known or set())]
            if missing:
                found.append(_r("analysis.problem-cost", CheckStatus.FAILED,
                                f"{pid}: cites {', '.join(missing)}, which is not an open question", _loc(p)))
            elif cited or _names_id(questions, pid):
                found.append(_r("analysis.problem-cost", CheckStatus.UNVERIFIED,
                                f"{pid}: cost unknown, an open question asks for it; a human supplies it",
                                _loc(p)))
            else:
                found.append(_r("analysis.problem-cost", CheckStatus.FAILED,
                                f"{pid}: cost is `no data` without an open question that names {pid} or is "
                                "cited in the row", _loc(p)))
    return _verdict("analysis.problem-cost", found, "every problem states its cost", path)


def _problem_role(problems: list, root: Path, path: Path) -> list[CheckResult]:
    """`Who` is `no data` or a comma-separated list of roles; each is a defined ROLE- id or a known role name."""
    known = _roles(root)
    if known is None:
        return [_r("analysis.problem-role", CheckStatus.UNVERIFIED,
                   "knowledge/domain.md not found; roles cannot be verified", path)]
    ids, names = known
    found = []
    for p in problems:
        who = _plain(_cell(p, "Who"))
        if is_no_data(who):
            found.append(_r("analysis.problem-role", CheckStatus.UNVERIFIED,
                            f"{p.cells[0]}: who has the problem is unknown", _loc(p)))
            continue
        items = [w.strip() for w in re.split(r"[,;]", who)]
        bad = [w for w in items
               if not (w in ids if re.fullmatch(r"ROLE-\d+", w) else w and normalize_term(w) in names)]
        if bad or not who:
            found.append(_r("analysis.problem-role", CheckStatus.FAILED,
                            f"{p.cells[0]}: '{', '.join(bad) or who}' is not a role in knowledge/domain.md",
                            _loc(p)))
    return _verdict("analysis.problem-role", found, "every problem names a known role", path)


def _proposed_goal_problem(goals: list, problem_ids: set[str], path: Path) -> list[CheckResult]:
    bad = []
    for g in goals:
        cited = re.findall(r"PROB-\d+", _cell(g, "Problem"))
        missing = [c for c in cited if c not in problem_ids]
        if missing or not cited:
            bad.append(_r("analysis.proposed-goal-problem", CheckStatus.FAILED,
                          f"{g.cells[0]}: Problem must cite a PROB-NNN of this file"
                          + (f"; {', '.join(missing)} is not one" if missing else ""), _loc(g)))
    return _verdict("analysis.proposed-goal-problem", bad, "every proposed goal cites a problem of this file", path)


# --- research-synthesis ------------------------------------------------------------------------------

_BREADTH_RE = re.compile(r"^\s*(\d+)\s+(?:of|z)\s+(\d+)\s*(?::\s*(.*?))?\s*$", re.IGNORECASE | re.DOTALL)
_KIND_WORDS = (  # singular/plural English and Polish forms of the five source kinds
    ("interview", re.compile(r"interviews?|wywiad\w*")),
    ("document", re.compile(r"documents?|dokument\w*")),
    ("recording", re.compile(r"recordings?|nagra\w*")),
    ("data", re.compile(r"data|dan\w*")),
    ("picture", re.compile(r"pictures?|obraz\w*")),
)
_THM_REF_RE = re.compile(r"(?<![\w-])THM-\d+")


def parse_breadth(text: str) -> tuple[int, int, dict[str, int]] | None:
    """`<n> of <N>: <k> <kind>, ...` (Polish `z`) as `(n, N, {kind: k})`; None when it cannot be parsed
    (a kind word that matches no known stem, a malformed item). Zero counts are dropped."""
    m = _BREADTH_RE.match(_plain(text))
    if not m:
        return None
    kinds: dict[str, int] = {}
    for item in (m.group(3) or "").split(","):
        item = item.strip()
        if not item:
            continue
        parts = re.fullmatch(r"(\d+)\s+(\S+)", item)
        if not parts:
            return None
        word = parts.group(2).lower()
        kind = next((name for name, rx in _KIND_WORDS if rx.fullmatch(word)), None)
        if kind is None:
            return None
        kinds[kind] = kinds.get(kind, 0) + int(parts.group(1))
    return int(m.group(1)), int(m.group(2)), {k: v for k, v in kinds.items() if v}


def _refs(cell: str) -> list[tuple[str, str | None, str | None, bool]]:
    """Distinct `(id, kind, name, quoted)` source references of a cell, in order (`kind`/`name`: page/sheet/slide;
    `quoted`: a verbatim quote follows the reference)."""
    seen = dict.fromkeys((m.group("id"), m.group("kind"), m.group("name"),
                          any(m.group(g) for g in ("q1", "q2", "q3"))) for m in SOURCE_REF_RE.finditer(cell))
    return list(seen)


def _label(ref: tuple) -> str:
    return ref[0] + (f"#{ref[1]}-{ref[2]}" if ref[1] else "")


def _is_picture_ref(ref: tuple, root: Path) -> bool:
    return ref[1] == "page" and source_kind(ref[0], root) == "picture"


def _ref_missing(ref: tuple, root: Path) -> str | None:
    """Why the reference does not resolve (None: it does). A page of a picture source is an image file."""
    sid, _, name, _ = ref
    if _is_picture_ref(ref, root):
        return None if picture_page_exists(sid, str(name), root) else f"{sid} has no image for page {name}"
    text, problem = source_text(sid, root)
    return problem if text is None else None


def _research_synthesis(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    path = art.path
    sources = _real_rows(path, "sources", "(?:S|INT)")
    themes = _real_rows(path, "themes", "THM")
    if sources:
        results = _source_kinds(sources, root, path) + _source_duplicates(sources, root, path)
    else:
        results = [_r(c, CheckStatus.SKIPPED, "no sources yet", path)
                   for c in ("analysis.source-kind", "analysis.source-duplicate")]
    if not themes:
        return results + [_r(c, CheckStatus.SKIPPED, "no themes yet", path)
                          for c in ("analysis.theme-evidence", "analysis.theme-breadth",
                                    "analysis.theme-not-conclusion")]
    listed = {_plain(s.cells[0]): s for s in sources}
    results += _theme_evidence(themes, set(listed), root, path)
    results += _theme_breadth(themes, listed, len(sources), root, path)
    results += _theme_not_conclusion(themes, root, path)
    return results


def _source_kinds(sources: list, root: Path, path: Path) -> list[CheckResult]:
    found = []
    for s in sources:
        sid, given = _plain(s.cells[0]), _plain(_cell(s, "Kind")).lower()
        derived = source_kind(sid, root)
        if given not in SOURCE_KINDS:
            found.append(_r("analysis.source-kind", CheckStatus.FAILED,
                            f"{sid}: Kind '{given}' is not one of {', '.join(SOURCE_KINDS)}", _loc(s)))
        elif derived is None:
            found.append(_r("analysis.source-kind", CheckStatus.UNVERIFIED,
                            f"{sid}: no entry in sources/manifest.yml, so its kind cannot be derived", _loc(s)))
        elif given != derived:
            found.append(_r("analysis.source-kind", CheckStatus.FAILED,
                            f"{sid}: Kind is '{given}' but the source is a {derived}", _loc(s)))
    return _verdict("analysis.source-kind", found, "every source has the kind derived from the manifest", path)


def _source_duplicates(sources: list, root: Path, path: Path) -> list[CheckResult]:
    ids = {_plain(s.cells[0]) for s in sources}
    found = []
    seen: set[str] = set()
    for s in sources:
        sid = _plain(s.cells[0])
        if sid in seen:
            found.append(_r("analysis.source-duplicate", CheckStatus.FAILED,
                            f"{sid} is listed more than once; N counts rows", _loc(s)))
        seen.add(sid)
        if not sid.startswith("INT-"):
            continue
        recorded = transcript_sources(sid, root)
        if not recorded:
            found.append(_r("analysis.source-duplicate", CheckStatus.UNVERIFIED,
                            f"{sid}: its transcript names no `sources` (or is missing), so a duplicate "
                            "recording cannot be ruled out", _loc(s)))
            continue
        for dup in (x for x in recorded if x in ids):
            found.append(_r("analysis.source-duplicate", CheckStatus.FAILED,
                            f"{dup} is the recording of {sid}; list it once, as {sid}", _loc(s)))
    return _verdict("analysis.source-duplicate", found, "no recording is listed twice", path)


def _theme_evidence(themes: list, listed: set[str], root: Path, path: Path) -> list[CheckResult]:
    known_themes: set[str] | None = None
    own = {_plain(t.cells[0]) for t in themes}
    cache: dict[tuple, str | None] = {}
    found = []
    for t in themes:
        tid = _plain(t.cells[0])
        evidence, against = _refs(_cell(t, "Evidence")), _refs(_cell(t, "Against"))
        problems = []
        if not evidence:
            problems.append("Evidence must cite a source (S-NNN or INT-NNN)")
        for part, refs in (("Evidence", evidence), ("Against", against)):
            for ref in refs:
                if ref[0] not in listed:
                    problems.append(f"{part} cites {ref[0]}, which is not in the sources table")
                    continue
                if ref not in cache:
                    cache[ref] = _ref_missing(ref, root)
                if cache[ref]:
                    problems.append(f"{part} cites {ref[0]}, which does not resolve ({cache[ref]})")
                elif not ref[3] and not _is_picture_ref(ref, root):
                    problems.append(f"{_label(ref)}: a text source needs a verbatim quote")
        for part in ("Evidence", "Against"):
            for thm in dict.fromkeys(_THM_REF_RE.findall(SOURCE_REF_RE.sub(" ", _cell(t, part)))):
                if known_themes is None:
                    known_themes = set(theme_ids(root / "knowledge")) - own
                if thm in own:
                    problems.append(f"{part} cites {thm}, a theme of this file; only an earlier round's theme counts")
                elif thm not in known_themes:
                    problems.append(f"{part} cites {thm}, which is not a theme in knowledge/analysis/research")
        found += [_r("analysis.theme-evidence", CheckStatus.FAILED, f"{tid}: {p}", _loc(t)) for p in problems]
        if not problems and evidence and all(_is_picture_ref(r, root) for r in evidence):
            found.append(_r("analysis.theme-evidence", CheckStatus.UNVERIFIED,
                            f"{tid}: no text evidence, only pictures; a human judges the theme", _loc(t)))
    return _verdict("analysis.theme-evidence", found, "every theme cites existing, listed sources", path)


def _theme_breadth(themes: list, listed: dict, total: int, root: Path, path: Path) -> list[CheckResult]:
    found = []
    for t in themes:
        tid = _plain(t.cells[0])
        parsed = parse_breadth(_cell(t, "Breadth"))
        if parsed is None:
            found.append(_r("analysis.theme-breadth", CheckStatus.FAILED,
                            f"{tid}: Breadth must read '<n> of <N>: <k> <kind>, ...' with known kinds",
                            _loc(t)))
            continue
        ids = list(dict.fromkeys(ref[0] for ref in _refs(_cell(t, "Evidence"))))  # THM- references are not sources
        derived: dict[str, int] = {}
        for sid in ids:
            kind = source_kind(sid, root) or (_plain(_cell(listed[sid], "Kind")).lower() if sid in listed else "?")
            derived[kind] = derived.get(kind, 0) + 1
        n, big_n, kinds = parsed
        wrong = []
        if n != len(ids):
            wrong.append(f"n is {n} but Evidence cites {len(ids)} distinct source(s)")
        if big_n != total:
            wrong.append(f"N is {big_n} but the sources table has {total} row(s)")
        if kinds != derived:
            wrong.append(f"kind counts {kinds or 'none'} differ from the cited sources {derived or 'none'}")
        if wrong:
            found.append(_r("analysis.theme-breadth", CheckStatus.FAILED, f"{tid}: " + "; ".join(wrong), _loc(t)))
        elif not ids:
            found.append(_r("analysis.theme-breadth", CheckStatus.FAILED, f"{tid}: no source cited", _loc(t)))
        elif len(ids) == 1:
            found.append(_r("analysis.theme-breadth", CheckStatus.UNVERIFIED,
                            f"{tid}: seen in one source", _loc(t)))
    return _verdict("analysis.theme-breadth", found, "every breadth matches its evidence and the sources table",
                    path)


def _theme_not_conclusion(themes: list, root: Path, path: Path) -> list[CheckResult]:
    """An interview reference `INT-NNN@hh:mm:ss` must point at the interviewee's words: a `relation`/`observation`
    finding whose speaker is not the analyst or the interviewer. A reference without a time cannot be checked
    (it could quote the analyst's conclusion): unverified."""
    found, checked = [], 0
    findings: dict[str, list[tuple[int, str, str]] | None] = {}
    for t in themes:
        tid = _plain(t.cells[0])
        for part in ("Evidence", "Against"):
            refs = dict.fromkeys((m.group("id"), m.group("time")) for m in SOURCE_REF_RE.finditer(_cell(t, part))
                                 if m.group("id").startswith("INT-"))
            for sid, when in refs:
                checked += 1
                if not when:
                    found.append(_r("analysis.theme-not-conclusion", CheckStatus.UNVERIFIED,
                                    f"{tid}: {part} {sid}: cite the time of the interviewee's finding "
                                    f"({sid}@hh:mm:ss)", _loc(t)))
                    continue
                if sid not in findings:
                    findings[sid] = transcript_findings(sid, root)
                if findings[sid] is None:
                    found.append(_r("analysis.theme-not-conclusion", CheckStatus.UNVERIFIED,
                                    f"{tid}: {part} cites {sid}@{when}, but {sid} has no transcript", _loc(t)))
                    continue
                at = parse_time(when)
                near = [(k, sp) for s, k, sp in findings[sid] if abs(s - at) <= FINDING_TOLERANCE_S]
                if not near:
                    found.append(_r("analysis.theme-not-conclusion", CheckStatus.UNVERIFIED,
                                    f"{tid}: {part} cites {sid}@{when}, but no finding sits within "
                                    f"{FINDING_TOLERANCE_S} s of it", _loc(t)))
                elif not any(_plain(k).lower() in ("relation", "observation")
                             and _plain(sp).lower() not in ("analyst", "interviewer") for k, sp in near):
                    found.append(_r("analysis.theme-not-conclusion", CheckStatus.FAILED,
                                    f"{tid}: {part} cites {sid}@{when}, where only the analyst's or interviewer's "
                                    "words or a conclusion stand; cite the interviewee's own relation", _loc(t)))
    if not checked:
        return [_r("analysis.theme-not-conclusion", CheckStatus.SKIPPED,
                   "no interview reference to check", path)]
    return _verdict("analysis.theme-not-conclusion", found,
                    "every timed interview reference points at the interviewee's words", path)


# --- gaps --------------------------------------------------------------------------------------------

GAP_KINDS = ("belief", "default", "question", "thin", "vague")
_NONE_YET_RE = re.compile(r"none\s+yet", re.IGNORECASE)


def _earlier_passes(art: Artifact, root: Path) -> list[Path]:
    """Gap passes ordered before this file (all other passes when this file is not among them)."""
    passes = gap_passes(root / "knowledge")
    mine = art.path.resolve()
    index = next((i for i, p in enumerate(passes) if p.resolve() == mine), None)
    return [p for p in passes if p.resolve() != mine] if index is None else passes[:index]


def _earlier_state(earlier: list[Path]) -> tuple[dict[str, GapRow], set[str], set[str]]:
    """(gap id -> its row in the latest earlier pass that lists it, ids still open after the earlier passes,
    ids closed in any earlier pass)."""
    latest: dict[str, GapRow] = {}
    open_ids: set[str] = set()
    closed_ids: set[str] = set()
    for p in earlier:
        gaps = pass_gaps(p)
        closed = set(pass_closed(p))
        latest.update(gaps)
        open_ids |= set(gaps)
        open_ids -= closed
        closed_ids |= closed
    return latest, open_ids, closed_ids


def _same(a: str, b: str) -> bool:
    return " ".join(_plain(a).split()) == " ".join(_plain(b).split())


def _theme_breadths(root: Path) -> dict[str, int | None]:
    """`THM-` id -> number of sources of its Breadth (None when unparseable)."""
    found: dict[str, int | None] = {}
    folder = root / "knowledge" / "analysis" / "research"
    for path in sorted(folder.glob("*.md")) if folder.is_dir() else []:
        for row in _real_rows(path, "themes", "THM"):
            parsed = parse_breadth(_cell(row, "Breadth"))
            found.setdefault(_plain(row.cells[0]), parsed[0] if parsed else None)
    return found


def _source_ref_problems(cell: str, root: Path) -> list[str]:
    """Problems with the text/picture references of `cell`: unresolved, or a text source without a quote."""
    problems = []
    for ref in _refs(cell):
        missing = _ref_missing(ref, root)
        if missing:
            problems.append(f"{_label(ref)} does not resolve ({missing})")
        elif not ref[3] and not _is_picture_ref(ref, root):
            problems.append(f"{_label(ref)}: a text source needs a verbatim quote")
    return problems


class _Gone(str):
    """A From problem reported UNVERIFIED: a carried gap whose origin no longer exists (a human decides)."""


_MOOT = ("no longer exists in knowledge/; carry the gap and tell the user, or close it with evidence; "
         "a human decides whether it is moot")


def _gap_from_problem(row: GapRow, root: Path, ctx: dict, carried: GapRow | None) -> str | None:
    kind, cell = row.kind.lower(), row.from_ref
    text = _plain(cell)
    if kind not in GAP_KINDS:
        return f"Kind '{row.kind}' is not one of {', '.join(GAP_KINDS)}"
    if not text:
        return "From is empty"
    plain = SOURCE_REF_RE.sub(" ", text)
    ids = re.findall(r"(?<![\w-])[A-Z]+-\d+", plain)
    if kind == "belief":
        wrong = [i for i in ids if not re.fullmatch(r"(?:GOAL|PROB)-\d+", i)]
        if wrong or not ids:
            return f"a belief gap cites a GOAL- or PROB-, not '{text}'"
        missing = [i for i in ids if i not in ctx["goals"] | ctx["problems"]]
        if missing and carried:
            return _Gone(f"{', '.join(missing)} {_MOOT}")
        return f"{', '.join(missing)} is not a goal or problem in knowledge/" if missing else None
    if kind == "default":
        ok = re.fullmatch(r"A-\d+", text) is not None
        if not ok:
            return f"a default gap cites an A- row, not '{text}'"
        if text in ctx["user_a"]:
            return f"{text} was answered by the user; only a default answer is a gap"
        return None if text in ctx["default_a"] else f"{text} is not an A- row with a default origin"
    if kind == "question":
        if re.fullmatch(r"Q-\d+", text) is None:
            return f"a question gap cites a Q-, not '{text}'"
        known = ctx["open_q"] | (ctx["defined"] if carried else set())
        return None if text in known else f"{text} is not an open question"
    if kind == "thin":
        if re.fullmatch(r"THM-\d+", text) is None:
            return f"a thin gap cites a THM-, not '{text}'"
        known = ctx["thin"] | (set(ctx["breadths"]) if carried else set())
        if text not in known and carried:
            return _Gone(f"{text} {_MOOT}")
        return None if text in known else f"{text} is not a theme of one source"
    # vague: an A- answered by the user, or a quoted S-/INT- reference
    if re.fullmatch(r"A-\d+", text):
        return None if text in ctx["user_a"] else f"{text} is not an A- answered by the user"
    if not _refs(cell):
        return f"a vague gap cites an A- answered by the user or a quoted S-/INT- reference, not '{text}'"
    problems = _source_ref_problems(cell, root)
    return "; ".join(problems) if problems else None


def _proposed_goal_ids(kdir: Path) -> set[str]:
    """`GOAL-` ids proposed in a problem file's `proposed-goals` (problem-frame writes them there when
    product.md is approved); a belief may rest on them."""
    folder = kdir / "analysis" / "problems"
    return {_plain(r.cells[0]) for path in (sorted(folder.glob("*.md")) if folder.is_dir() else [])
            for r in _real_rows(path, "proposed-goals", "GOAL")}


def _gap_from(rows: dict[str, GapRow], latest: dict[str, GapRow], root: Path, path: Path) -> list[CheckResult]:
    kdir = root / "knowledge"
    product = kdir / "product.md"
    breadths = _theme_breadths(root)
    ctx = {
        "goals": ({_plain(r.cells[0]) for r in table_rows(product, "goals") if not is_placeholder(r)}
                  if product.is_file() else set()) | _proposed_goal_ids(kdir),
        "problems": set(problem_ids(kdir)),
        "default_a": set(default_assumptions(kdir)),
        "user_a": set(user_assumptions(kdir)),
        "open_q": set(open_questions(kdir)),
        "defined": set(collect_ids(kdir)),
        "thin": set(one_source_themes(kdir)),
        "breadths": breadths,
    }
    found = []
    for gid, row in rows.items():
        where = f"{path}:{row.line}"
        before = latest.get(gid)
        problem = _gap_from_problem(row, root, ctx, before)
        if isinstance(problem, _Gone):
            found.append(_r("analysis.gap-from", CheckStatus.UNVERIFIED, f"{gid}: {problem}", where))
        elif problem:
            found.append(_r("analysis.gap-from", CheckStatus.FAILED, f"{gid}: {problem}", where))
        if before and not (_same(before.kind, row.kind) and _same(before.from_ref, row.from_ref)):
            found.append(_r("analysis.gap-from", CheckStatus.FAILED,
                            f"{gid} was '{_plain(before.kind)}' from '{_plain(before.from_ref)}' in an earlier "
                            "pass; a gap keeps its Kind and From", where))
        affects = _plain(row.affects)
        if not affects:
            found.append(_r("analysis.gap-from", CheckStatus.FAILED,
                            f"{gid}: Affects is empty; name what it changes or write 'none yet'", where))
        elif _NONE_YET_RE.fullmatch(affects):
            found.append(_r("analysis.gap-from", CheckStatus.UNVERIFIED,
                            f"{gid}: affects nothing yet; a human judges whether it matters", where))
    return _verdict("analysis.gap-from", found, "every gap has a Kind, a resolving From and what it affects", path)


def _gap_owner(rows: dict[str, GapRow], root: Path, path: Path) -> list[CheckResult]:
    kdir = root / "knowledge"
    stakeholders: set[str] = set()
    for f in sorted(kdir.rglob("stakeholders.md")) if kdir.is_dir() else []:
        stakeholders |= {_plain(r.cells[0]) for r in _real_rows(f, "stakeholders", "STK") if not is_placeholder(r)}
    domain = kdir / "domain.md"
    roles = {_plain(r.cells[0]) for r in role_rows(domain)} if domain.is_file() else set()
    found = []
    for gid, row in rows.items():
        where = f"{path}:{row.line}"
        if not row.owners:
            found.append(_r("analysis.gap-owner", CheckStatus.FAILED,
                            f"{gid}: name who can close it (STK-, ROLE- or unknown)", where))
        for owner in row.owners:
            if owner.lower() == "unknown":
                found.append(_r("analysis.gap-owner", CheckStatus.UNVERIFIED,
                                f"{gid}: nobody is named who can close it", where))
            elif re.fullmatch(r"STK-\d+", owner):
                if owner not in stakeholders:
                    found.append(_r("analysis.gap-owner", CheckStatus.FAILED,
                                    f"{gid}: {owner} is not a stakeholder in stakeholders.md", where))
            elif re.fullmatch(r"ROLE-\d+", owner):
                if owner not in roles:
                    found.append(_r("analysis.gap-owner", CheckStatus.FAILED,
                                    f"{gid}: {owner} is not a role in domain.md", where))
            else:
                found.append(_r("analysis.gap-owner", CheckStatus.FAILED,
                                f"{gid}: '{owner}' is not an STK-, a ROLE- or 'unknown'", where))
    return _verdict("analysis.gap-owner", found, "every gap names a known stakeholder or role", path)


def _gap_closed(art: Artifact, open_ids: set[str], root: Path) -> list[CheckResult]:
    path = art.path
    rows = [r for r in table_rows(path, "closed") if r.cells and re.fullmatch(r"GAP-\d+", _plain(r.cells[0]))]
    if not rows:
        return [_r("analysis.gap-closed", CheckStatus.SKIPPED, "no gap closed in this pass", path)]
    breadths = _theme_breadths(root)
    found = []
    for row in rows:
        gid, where = _plain(row.cells[0]), _loc(row)
        evidence = row.cells[2] if len(row.cells) > 2 else ""
        if gid not in open_ids:
            found.append(_r("analysis.gap-closed", CheckStatus.FAILED,
                            f"{gid} is not open in an earlier pass", where))
        problems = _source_ref_problems(evidence, root)
        good = [ref for ref in _refs(evidence) if not _ref_missing(ref, root) and (ref[3] or _is_picture_ref(ref, root))]
        for thm in dict.fromkeys(_THM_REF_RE.findall(SOURCE_REF_RE.sub(" ", evidence))):
            if breadths.get(thm) is None:
                problems.append(f"{thm} is not a theme with a readable breadth")
            elif breadths[thm] < 2:
                problems.append(f"{thm} is seen in one source; that is not evidence")
            else:
                good.append(thm)
        if not good and not problems:
            problems.append("cites no evidence: a quoted source reference, a picture page or a THM- of "
                            "more than one source (an A- or Q- is not evidence)")
        found += [_r("analysis.gap-closed", CheckStatus.FAILED, f"{gid}: {p}", where) for p in problems]
    return _verdict("analysis.gap-closed", found, "every closed gap cites evidence that resolves", path)


def _gap_coverage(art: Artifact, rows: dict[str, GapRow], latest: dict[str, GapRow], open_ids: set[str],
                  closed_ids: set[str], root: Path) -> list[CheckResult]:
    """No gap goes missing: every default `A-`, open `Q-`, one-source `THM-` and gap still open after the
    earlier passes is a gap's `From` here, was closed (here or earlier), or (a gap id) is carried or closed here."""
    path, kdir = art.path, root / "knowledge"
    closed_here = set(pass_closed(path))
    demanded = (set(default_assumptions(kdir)) | set(open_questions(kdir)) | set(one_source_themes(kdir))
                | open_ids)
    if not demanded and not rows:
        return [_r("analysis.gap-coverage", CheckStatus.SKIPPED, "nothing to cover yet", path)]
    known = {**latest, **rows}
    covered = set(rows) | closed_here
    for gid in rows:
        covered |= set(re.findall(r"(?<![\w-])[A-Z]+-\d+", SOURCE_REF_RE.sub(" ", _plain(rows[gid].from_ref))))
    for gid in closed_ids | closed_here:
        if gid in known:
            covered |= set(re.findall(r"(?<![\w-])[A-Z]+-\d+", SOURCE_REF_RE.sub(" ", _plain(known[gid].from_ref))))
    missing = sorted(demanded - covered, key=lambda i: (i.split("-")[0], int(i.split("-")[1])))
    if missing:
        return [_r("analysis.gap-coverage", CheckStatus.FAILED,
                   f"not covered by any gap: {', '.join(missing)}", path)]
    return [_r("analysis.gap-coverage", CheckStatus.PASSED, "every gap source is covered or closed", path)]


def _session_gaps(art: Artifact, rows: dict[str, GapRow]) -> list[CheckResult]:
    path = art.path
    sessions = pass_sessions(path)
    closed_here = set(pass_closed(path))
    if not sessions and not rows:
        return [_r("analysis.session-gaps", CheckStatus.SKIPPED, "no sessions yet", path)]
    found = []
    in_sessions: set[str] = set()
    for sid, ses in sessions.items():
        where = f"{path}:{ses.line}"
        if ses.format not in SESSION_FORMATS:
            found.append(_r("analysis.session-gaps", CheckStatus.FAILED,
                            f"{sid}: format must be one of {', '.join(SESSION_FORMATS)}", where))
        elif ses.format == "interview" and len(ses.participants) != 1:
            found.append(_r("analysis.session-gaps", CheckStatus.FAILED,
                            f"{sid}: an interview has exactly one participant", where))
        elif ses.format != "interview" and len(ses.participants) < 2:
            found.append(_r("analysis.session-gaps", CheckStatus.FAILED,
                            f"{sid}: a {ses.format} has at least two participants", where))
        if not ses.gaps:
            found.append(_r("analysis.session-gaps", CheckStatus.FAILED, f"{sid}: lists no gaps", where))
        for gid in ses.gaps:
            in_sessions.add(gid)
            if gid not in rows or gid in closed_here:
                found.append(_r("analysis.session-gaps", CheckStatus.FAILED,
                                f"{sid}: {gid} is not an open gap of this file", where))
    for gid, row in rows.items():
        if gid in in_sessions or gid in closed_here:
            continue
        how = _plain(row.how).lower()
        if not any(how.startswith(f) for f in _CLOSE_FORMATS):
            continue
        if not [o for o in row.owners if o.lower() != "unknown"]:
            continue
        found.append(_r("analysis.session-gaps", CheckStatus.FAILED,
                        f"{gid}: to be closed in a conversation and owned, but in no session",
                        f"{path}:{row.line}"))
    return _verdict("analysis.session-gaps", found, "every session has a valid format, size and open gaps", path)


def _gaps(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    path = art.path
    rows = pass_gaps(path)
    earlier = _earlier_passes(art, root)
    latest, open_ids, closed_ids = _earlier_state(earlier)
    if rows:
        results = (_gap_from(rows, latest, root, path) + _gap_owner(rows, root, path))
    else:
        results = [_r(c, CheckStatus.SKIPPED, "no gaps yet", path) for c in ("analysis.gap-from", "analysis.gap-owner")]
    return (results + _gap_coverage(art, rows, latest, open_ids, closed_ids, root)
            + _gap_closed(art, open_ids, root) + _session_gaps(art, rows))


def _flags(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    from .flag_checks import check_register
    return check_register(root)


def _legal_case(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    from .legal_checks import check_case
    return check_case(art, root, lang)


def _legal_brief(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    from .legal_brief import check_brief
    return check_brief(art, root, lang)


def _release_plan(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    from .release_checks import check_file
    return check_file(art.path)


def _legal_rows(art: Artifact, root: Path) -> list[CheckResult]:
    """legal.law-as-source and legal.decision over the tables of a rule or requirement artifact."""
    from .legal_checks import ARTIFACT_SECTIONS
    sections = ARTIFACT_SECTIONS.get(art.meta.get("artifact"))
    return legal_rows_of([(art.path, sections)], root) if sections else []


_TYPE_CHECKS: dict[str, Callable[[Artifact, Path, str], list[CheckResult]]] = {
    "flags": _flags,
    "legal-case": _legal_case,
    "legal-brief": _legal_brief,
    "release-plan": _release_plan,
    "user-stories": _user_stories,
    "requirements-spec": _requirements,
    "stakeholders": _stakeholders,
    "interview-transcript": _transcript,
    "interview-plan": _plan,
    "process-model": _process_model,
    "problem-frame": _problem_frame,
    "research-synthesis": _research_synthesis,
    "gaps": _gaps,
    "reference-review": check_reference_review,
}


def check_artifact(art: Artifact, root: Path, lang: str, diagram_section: bool = True) -> list[CheckResult]:
    """All analysis checks of one parsed artifact. Unknown types yield no results. A host of a generated diagram
    also gets `diagram.section-current` (read-only, so B1 sees it); `diagram_section` False leaves it out for the
    check script, which reports it after drawing (`diagram_host.checked_and_drawn`)."""
    atype = artifact_type(art)
    if atype is None:
        return []
    root = Path(root)
    results = required_sections(art, list(atype.sections))
    results += check_quotes(art.path, root)
    results += check_inputs(art, root)
    extra = _TYPE_CHECKS.get(atype.name)
    results += extra(art, root, lang) if extra else []
    results += reference_rows(art, root)
    results += _legal_rows(art, root)
    if diagram_section:
        results += section_current(art, root)
    return results
