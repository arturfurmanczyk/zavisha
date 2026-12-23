"""B1 checks of a reference review: analysis.feature-certainty and analysis.reference-decision.

Does not import `analysis_checks` (which imports this module).
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from .artifact import Artifact
from .knowledge_checks import is_no_data, is_placeholder, table_rows
from .quotes import (SOURCE_REF_RE, _block, _window, picture_page_exists, source_kind, source_text)
from .reference_reviews import (CERTAINTIES, DECISIONS, FEA_RE, SHOWS, SOURCE_ID_RE, Review, _read, families_of,
                                family_rounds, governing_decision, load_reviews, reference_source_ids,
                                review_files, unreadable_reviews)
from .results import CheckResult, CheckStatus

CERTAINTY_ID = "analysis.feature-certainty"
DECISION_ID = "analysis.reference-decision"
_FEA_FULL_RE = re.compile(r"FEA-\d+")
_USER_RE = re.compile(r"(?i)(?<![\w-])user\s+(\d{4}-\d{2}-\d{2})(?![\w-])")
_ASSUMPTION_RE = re.compile(r"ASSUMPTION")


def _clean(text: str) -> str:
    return re.sub(r"[*`]", "", text).strip()


def _cell(row, name: str) -> str:
    header = [_clean(h).lower() for h in (row.header or [])]
    if name.lower() not in header:
        return ""
    i = header.index(name.lower())
    return _clean(row.cells[i]) if i < len(row.cells) else ""


def _loc(path: Path, line: int | None = None) -> str:
    return f"{path}:{line}" if line else str(path)


def _fail(check_id: str, message: str, location: str, status: CheckStatus = CheckStatus.FAILED) -> CheckResult:
    return CheckResult(check_id, status, message, location)


def _verdict(check_id: str, found: list[CheckResult], ok: str, path: Path) -> list[CheckResult]:
    return found or [CheckResult(check_id, CheckStatus.PASSED, ok, str(path))]


def _label(m: re.Match) -> str:
    out = m.group("id")
    if m.group("kind"):
        out += f"#{m.group('kind')}-{m.group('name')}"
    elif m.group("time"):
        out += f"@{m.group('time')}"
    return out


def _is_picture_page(m: re.Match, root: Path) -> bool:
    return m.group("kind") == "page" and source_kind(m.group("id"), root) == "picture"


def _problem(m: re.Match, root: Path, cache: dict) -> str | None:
    """Why the reference does not resolve (None: it does)."""
    sid, kind, name, when = m.group("id"), m.group("kind"), m.group("name"), m.group("time")
    label = _label(m)
    if _is_picture_page(m, root):
        return None if picture_page_exists(sid, str(name), root) else f"{label}: no image for page {name}"
    if sid not in cache:
        cache[sid] = source_text(sid, root)
    text, problem = cache[sid]
    if text is None:
        return f"{label}: {problem}"
    if kind and _block(text, kind, name) is None:
        return f"{label}: source has no {kind} '{name}' marker"
    if when and not _window(text, when):
        return f"{label}: no transcript segment at {when}"
    return None


def _has_quote(m: re.Match) -> bool:
    return any(m.group(g) for g in ("q1", "q2", "q3"))


def _names(questions: list[str], fea: str) -> bool:
    return any(re.search(rf"(?<![\w-]){re.escape(fea)}(?!\w)", q) for q in questions)


def _decision_of(review: Review, fea: str) -> str:
    values = {d.decision for d in review.decisions if d.feature == fea}
    return next(iter(values)) if len(values) == 1 else ""


def _source_exists(sid: str, root: Path) -> bool:
    if source_kind(sid, root) == "picture":
        return picture_page_exists(sid, "1", root)
    return source_text(sid, root)[0] is not None


def _certainty(mine: Review, reviews: list[Review], root: Path, questions: list[str]) -> list[CheckResult]:
    path = mine.path
    if not mine.features:
        return [CheckResult(CERTAINTY_ID, CheckStatus.SKIPPED, "no features yet", str(path))]
    found: list[CheckResult] = []
    shows = {}
    for row in table_rows(path, "sources"):
        cell = _clean(row.cells[0]) if row.cells else ""
        if not SOURCE_ID_RE.search(cell):
            found.append(_fail(CERTAINTY_ID, f"'{cell}' in sources names no S-NNN or INT-NNN", _loc(path, row.line)))
    for s in mine.sources:
        where = _loc(path, s.line)
        if shows.setdefault(s.id, s.shows) != s.shows:
            found.append(_fail(CERTAINTY_ID, f"{s.id} is listed twice with different Shows", where))
        if s.shows not in SHOWS:
            found.append(_fail(CERTAINTY_ID, f"{s.id}: Shows '{s.shows}' must be one of {' | '.join(SHOWS)}", where))
        if not _source_exists(s.id, root):
            found.append(_fail(CERTAINTY_ID, f"{s.id}: the source does not exist", where))
    cache: dict = {}
    seen_ids: set[str] = set()
    for f in mine.features:
        where = _loc(path, f.line)
        if f.id in seen_ids:
            found.append(_fail(CERTAINTY_ID, f"{f.id} is defined twice in this file", where))
        seen_ids.add(f.id)
        for other in families_of(reviews, f.id):
            if other != mine.family:
                files = sorted({r.path.name for r in family_rounds(reviews, other)
                                if any(x.id == f.id for x in r.features)})
                found.append(_fail(CERTAINTY_ID,
                                   f"{f.id} is also defined in {', '.join(files)}; name the earlier round in "
                                   "`context` or take a new id", where))
        if f.certainty not in CERTAINTIES:
            found.append(_fail(CERTAINTY_ID,
                               f"{f.id}: Certainty '{f.certainty}' must be one of {' | '.join(CERTAINTIES)}", where))
            continue
        refs = list(SOURCE_REF_RE.finditer(f.source))
        if f.certainty == "guess":
            if f.source.strip():
                found.append(_fail(CERTAINTY_ID, f"{f.id}: a guess has no source; leave Source empty", where))
            if not _names(questions, f.id):
                found.append(_fail(CERTAINTY_ID,
                                   f"{f.id}: a guess needs an open question that names {f.id}", where))
            continue
        if not refs:
            found.append(_fail(CERTAINTY_ID,
                               f"{f.id}: {f.certainty} needs a source reference (S-NNN or INT-NNN)", where))
            continue
        for m in refs:
            if m.group("id") not in shows:
                found.append(_fail(CERTAINTY_ID,
                                   f"{f.id}: {m.group('id')} is not listed in the sources table", where))
            problem = _problem(m, root, cache)
            if problem:
                found.append(_fail(CERTAINTY_ID, f"{f.id}: {problem}", where))
            elif not _has_quote(m) and not _is_picture_page(m, root):
                found.append(_fail(CERTAINTY_ID,
                                   f"{f.id}: {_label(m)}: a text source needs a verbatim quote", where))
        cited = {m.group("id") for m in refs if m.group("id") in shows}
        if f.certainty == "seen" and cited and not any(shows[i] == "product" for i in cited):
            found.append(_fail(CERTAINTY_ID,
                               f"{f.id}: seen needs a source that shows the product (Shows: product)", where))
        if f.certainty == "described":
            wrong = sorted(i for i in cited if shows[i] != "description")
            if wrong:
                found.append(_fail(CERTAINTY_ID,
                                   f"{f.id}: described cites {', '.join(wrong)}, which shows the product; "
                                   "the feature is seen", where))
    return _verdict(CERTAINTY_ID, found, "every feature has the certainty its sources support", path)


def _is_real_date(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _user_dates_elsewhere(art: Artifact, path: Path) -> list[CheckResult]:
    found = []
    msg = "'{}': user YYYY-MM-DD is accepted only in the Source column of decisions"
    for section in ("sources", "features", "missing", "open-questions", "decisions"):
        for row in table_rows(path, section):
            header = [_clean(h).lower() for h in (row.header or [])]
            skip = header.index("source") if section == "decisions" and "source" in header else None
            for i, cell in enumerate(row.cells):
                if i == skip:
                    continue
                for m in _USER_RE.finditer(_clean(cell)):
                    found.append(_fail(DECISION_ID, msg.format(m.group(0)), _loc(path, row.line)))
    for section in ("context", "flow"):
        for m in _USER_RE.finditer(_clean(art.sections.get(section, ""))):
            found.append(_fail(DECISION_ID, msg.format(m.group(0)), str(path)))
    return found


def _decisions(mine: Review, art: Artifact, root: Path, reviews: list[Review],
               questions: list[str]) -> list[CheckResult]:
    path = mine.path
    raw = [r for r in table_rows(path, "decisions") if r.cells]
    if not mine.features and not raw:
        return [CheckResult(DECISION_ID, CheckStatus.SKIPPED, "no features yet", str(path))]
    found: list[CheckResult] = []
    ids = {f.id for f in mine.features}
    for fea in sorted(ids):
        rows = [d for d in mine.decisions if d.feature == fea]
        first = next((f.line for f in mine.features if f.id == fea), None)
        if not rows:
            found.append(_fail(DECISION_ID, f"{fea}: no row in decisions", _loc(path, first)))
        elif len(rows) > 1:
            found.append(_fail(DECISION_ID, f"{fea}: {len(rows)} rows in decisions; exactly one", _loc(path, rows[1].line)))
    for row in raw:
        cell = _clean(row.cells[0])
        if cell not in ids:
            found.append(_fail(DECISION_ID, f"'{cell}' is not a FEA- of this file's features", _loc(path, row.line)))
    earlier = {s.id for r in family_rounds(reviews, mine.family) if r.round < mine.round for s in r.sources}
    own = {s.id for s in mine.sources}
    cache: dict = {}
    for d in mine.decisions:
        where = _loc(path, d.line)
        for m in _USER_RE.finditer(d.source):
            if not _is_real_date(m.group(1)):
                found.append(_fail(DECISION_ID, f"{d.feature}: '{m.group(1)}' is not a real date", where))
        if d.decision not in DECISIONS:
            found.append(_fail(DECISION_ID,
                               f"{d.feature}: Decision '{d.decision}' must be one of {' | '.join(DECISIONS)}", where))
        elif d.decision == "pending":
            found.append(_fail(DECISION_ID, f"{d.feature}: no decision yet", where, CheckStatus.UNVERIFIED))
        elif d.decision == "unknown":
            if not _names(questions, d.feature):
                found.append(_fail(DECISION_ID,
                                   f"{d.feature}: unknown needs an open question that names {d.feature}", where))
        else:
            found += _decision_source(d, root, own | earlier, cache, where)
    found += _user_dates_elsewhere(art, path)
    found += _newer_draft(mine, reviews)
    return _verdict(DECISION_ID, found, "every feature has one valid decision", path)


def _decision_source(d, root: Path, vendor: set[str], cache: dict, where: str) -> list[CheckResult]:
    found = []
    if not d.why or is_no_data(d.why):
        found.append(_fail(DECISION_ID, f"{d.feature}: Why is empty; say why the client decided so", where))
    refs = list(SOURCE_REF_RE.finditer(d.source))
    dates = [m.group(1) for m in _USER_RE.finditer(d.source)]
    resolved = False
    for m in refs:
        problem = _problem(m, root, cache)
        if problem:
            found.append(_fail(DECISION_ID, f"{d.feature}: {problem}", where))
        else:
            resolved = True
        if m.group("id") in vendor:
            found.append(_fail(DECISION_ID,
                               f"{d.feature}: {m.group('id')} is a source of the reference review; the vendor's "
                               "page cannot decide for the client", where))
    if _ASSUMPTION_RE.search(d.source):
        found.append(_fail(DECISION_ID, f"{d.feature}: ASSUMPTION is not a decision source", where))
    if not resolved and not any(_is_real_date(x) for x in dates):
        found.append(_fail(DECISION_ID,
                           f"{d.feature}: Source must be an S-/INT- reference or 'user YYYY-MM-DD'", where))
    return found


def _newer_draft(mine: Review, reviews: list[Review]) -> list[CheckResult]:
    if mine.approved:
        return []
    found = []
    for f in mine.features:
        holders = [r for r in family_rounds(reviews, mine.family)
                   if r.approved and r.round < mine.round and any(x.id == f.id for x in r.features)]
        if not holders:
            continue
        other = max(holders, key=lambda r: r.round)
        x, y = _decision_of(mine, f.id), _decision_of(other, f.id)
        if x and y and x != y:
            row = next((d.line for d in mine.decisions if d.feature == f.id), None)
            found.append(_fail(DECISION_ID,
                               f"{f.id}: {mine.path.name} says {x}, approved {other.path.name} says {y}; "
                               "a human approves the newer round before it counts",
                               _loc(mine.path, row), CheckStatus.UNVERIFIED))
    return found


AS_SOURCE_ID = "analysis.reference-as-source"
_ROW_USER_RE = re.compile(r"(?i)(?<![\w-])user\s+\d{4}-\d{2}-\d{2}")
_ARTIFACT_SECTIONS = {
    "user-stories": ("stories", "acceptance-criteria"),
    "requirements-spec": ("functional", "non-functional"),
    "problem-frame": ("problems", "proposed-goals", "proposed-first-version"),
}
_LAYER_SECTIONS = {"product": ("goals", "first-version"), "domain": ("business-rules",)}


def _fea_problems(reviews: list[Review], fea: str) -> list[tuple[str, bool]]:
    """(problem, is a failure) of one cited FEA-."""
    families = families_of(reviews, fea)
    if not families:
        return [(f"{fea} is defined in no reference review", True)]
    gov = governing_decision(reviews, fea)
    if gov is None:
        return [(f"{fea} is defined in two review families ({', '.join(families)})", True)]
    if gov.newer:
        newer = ", ".join(f"{p.name} says {d or 'no decision'}" for p, d in gov.newer)
        return [(f"{fea}: {gov.path.name} says {gov.decision or 'no decision'}, but newer {newer}; "
                 "a human approves the newer round before it counts", False)]
    if gov.decision not in ("want", "change"):
        return [(f"{fea}: the decision is '{gov.decision}' in {gov.path.name}", True)]
    if not gov.approved:
        return [(f"{fea}: no approved round: the draft {gov.path.name} says {gov.decision}", False)]
    return []


def _row_problems(row, reviews: list[Review], known: set[str], has_files: bool) -> list[tuple[str, bool]]:
    text = " ".join(row.cells)
    sources = sorted({m.group(0) for m in SOURCE_ID_RE.finditer(text)} & known)
    feas = list(dict.fromkeys(m.group(0) for m in FEA_RE.finditer(text)))
    found: list[tuple[str, bool]] = []
    if sources and not feas:
        word = "source" if len(sources) == 1 else "sources"
        found.append((f"cites reference {word} {', '.join(sources)}; cite the FEA- the client decided on", True))
    for fea in feas:
        found += _fea_problems(reviews, fea)
    if has_files:
        for name in ("Source", "Evidence"):
            if _ROW_USER_RE.search(_cell(row, name)):
                found.append((f"{name} 'user YYYY-MM-DD' belongs only to the decisions of a reference review", True))
    return found


def _rows_of(path: Path, sections: tuple[str, ...]) -> list:
    return [r for s in sections for r in table_rows(path, s) if not is_placeholder(r)]


def _reference_rows(targets: list[tuple[Path, tuple[str, ...]]], root: Path) -> list[CheckResult]:
    kdir = Path(root) / "knowledge"
    files = review_files(kdir)
    loaded = [(path, _rows_of(path, sections)) for path, sections in targets]
    if not files and not any(FEA_RE.search(" ".join(r.cells)) for _, rows in loaded for r in rows):
        return []
    reviews = load_reviews(kdir)
    known = reference_source_ids(reviews)
    results = [CheckResult(AS_SOURCE_ID, CheckStatus.UNVERIFIED,
                           f"{p.name} cannot be read; its sources are not known", str(p))
               for p in unreadable_reviews(kdir)]
    for path, rows in loaded:
        bad = 0
        for row in rows:
            problems = _row_problems(row, reviews, known, bool(files))
            if not problems:
                continue
            bad += 1
            status = CheckStatus.FAILED if any(f for _, f in problems) else CheckStatus.UNVERIFIED
            results.append(CheckResult(AS_SOURCE_ID, status, "; ".join(m for m, _ in problems),
                                       _loc(path, row.line)))
        if not bad:
            results.append(CheckResult(AS_SOURCE_ID, CheckStatus.PASSED,
                                       "no row rests on a reference source alone", str(path)))
    return results


def reference_rows(art: Artifact, root: Path) -> list[CheckResult]:
    sections = _ARTIFACT_SECTIONS.get(art.meta.get("artifact"))
    return _reference_rows([(art.path, sections)], root) if sections else []


def layer_reference_rows(path: Path, root: Path) -> list[CheckResult]:
    path = Path(path)
    sections = _LAYER_SECTIONS.get(path.stem)
    if not sections or not path.is_file():
        return []
    return _reference_rows([(path, sections)], root)


def knowledge_reference_rows(root: Path) -> list[CheckResult]:
    targets = [(p, _LAYER_SECTIONS[n]) for n in ("product", "domain")
               if (p := Path(root) / "knowledge" / f"{n}.md").is_file()]
    return _reference_rows(targets, root) if targets else []


def check_reference_review(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    root = Path(root)
    path = art.path
    reviews = load_reviews(root / "knowledge")
    mine = next((r for r in reviews if r.path.resolve() == path.resolve()), None)
    if mine is None:
        mine = _read(path, art)
        reviews = [mine]
    questions = [" ".join(r.cells) for r in table_rows(path, "open-questions")]
    results = []
    for row in table_rows(path, "features"):
        cell = _clean(row.cells[0]) if row.cells else ""
        if not _FEA_FULL_RE.fullmatch(cell):
            results.append(_fail("analysis.id", f"'{cell}' is not a valid FEA-NNN ID", _loc(path, row.line)))
    results += _certainty(mine, reviews, root, questions)
    results += _decisions(mine, art, root, reviews, questions)
    return results
