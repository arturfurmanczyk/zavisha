"""Read-only view of reference reviews (analysis/references/*.md): every round, and which decision governs a feature."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .artifact import Artifact, parse_artifact
from .knowledge_checks import is_placeholder, table_rows

DECISIONS = ("pending", "want", "change", "reject", "unknown")
SHOWS = ("product", "description")
CERTAINTIES = ("seen", "described", "guess")
SOURCE_ID_RE = re.compile(r"(?<![\w-])(?:S|INT)-\d+")
FEA_RE = re.compile(r"(?<![\w-])FEA-\d+")

_FEA_FULL_RE = re.compile(r"FEA-\d+")
_ROUND_RE = re.compile(r"^(?P<base>.+)-(?P<n>[2-9]|[1-9]\d+)$")


@dataclass(frozen=True)
class Feature:
    id: str
    name: str
    certainty: str
    source: str
    line: int


@dataclass(frozen=True)
class ReferenceSource:
    id: str
    shows: str
    checked: str
    line: int


@dataclass(frozen=True)
class DecisionRow:
    feature: str
    question: str
    decision: str
    why: str
    source: str
    line: int


@dataclass(frozen=True)
class Review:
    path: Path
    family: str
    round: int
    approved: bool
    features: tuple[Feature, ...]
    sources: tuple[ReferenceSource, ...]
    decisions: tuple[DecisionRow, ...]


@dataclass(frozen=True)
class Governing:
    decision: str
    path: Path
    approved: bool
    newer: tuple[tuple[Path, str], ...]


def _clean(text: str) -> str:
    return re.sub(r"[*`]", "", text).strip()


def _cell(row, name: str) -> str:
    header = [_clean(h).lower() for h in (row.header or [])]
    if name.lower() not in header:
        return ""
    i = header.index(name.lower())
    return _clean(row.cells[i]) if i < len(row.cells) else ""


def review_files(knowledge_dir: Path) -> list[Path]:
    folder = Path(knowledge_dir) / "analysis" / "references"
    if not folder.is_dir():
        return []
    return sorted((p for p in folder.glob("*.md") if p.is_file()), key=lambda p: p.name)


def _context_names(art: Artifact, name: str) -> bool:
    text = art.sections.get("context", "")
    return bool(re.search(rf"(?<![\w-]){re.escape(name)}(?!\w|-|\.\w)", text))


def _family_round(path: Path, art: Artifact) -> tuple[str, int]:
    stem = path.stem
    m = _ROUND_RE.match(stem)
    if m:
        base, n = m.group("base"), int(m.group("n"))
        if (path.parent / f"{base}.md").exists():
            names = [f"{base}.md"] + [f"{base}-{k}.md" for k in range(2, n)]
            if any(_context_names(art, name) for name in names):
                return base, n
    return stem, 1


def _read(path: Path, art: Artifact) -> Review:
    features = []
    for row in table_rows(path, "features"):
        if not row.cells or not _FEA_FULL_RE.fullmatch(_clean(row.cells[0])) or is_placeholder(row):
            continue
        features.append(Feature(_clean(row.cells[0]), _cell(row, "Feature"), _cell(row, "Certainty").lower(),
                                _cell(row, "Source"), row.line))
    sources = []
    for row in table_rows(path, "sources"):
        m = SOURCE_ID_RE.search(_clean(row.cells[0])) if row.cells else None
        if not m or is_placeholder(row):
            continue
        sources.append(ReferenceSource(m.group(0), _cell(row, "Shows").lower(), _cell(row, "Checked"), row.line))
    decisions = []
    for row in table_rows(path, "decisions"):
        if not row.cells or not _FEA_FULL_RE.fullmatch(_clean(row.cells[0])) or is_placeholder(row):
            continue
        decisions.append(DecisionRow(_clean(row.cells[0]), _cell(row, "Question"), _cell(row, "Decision").lower(),
                                     _cell(row, "Why"), _cell(row, "Source"), row.line))
    family, rnd = _family_round(path, art)
    return Review(path, family, rnd, art.meta.get("status") == "approved",
                  tuple(features), tuple(sources), tuple(decisions))


def load_reviews(knowledge_dir: Path) -> list[Review]:
    reviews = []
    for path in review_files(knowledge_dir):
        art = parse_artifact(path)
        if isinstance(art, Artifact):
            reviews.append(_read(path, art))
    return sorted(reviews, key=lambda r: (r.family, r.round))


def unreadable_reviews(knowledge_dir: Path) -> list[Path]:
    return [p for p in review_files(knowledge_dir) if not isinstance(parse_artifact(p), Artifact)]


def reference_source_ids(reviews: list[Review]) -> set[str]:
    return {s.id for r in reviews for s in r.sources}


def families_of(reviews: list[Review], fea: str) -> list[str]:
    return sorted({r.family for r in reviews if any(f.id == fea for f in r.features)})


def family_rounds(reviews: list[Review], family: str) -> list[Review]:
    return sorted((r for r in reviews if r.family == family), key=lambda r: r.round)


def _decision_of(review: Review, fea: str) -> str:
    values = {d.decision for d in review.decisions if d.feature == fea}
    if len(values) == 1:
        value = next(iter(values))
        if value in DECISIONS:
            return value
    return ""


def governing_decision(reviews: list[Review], fea: str) -> Governing | None:
    holders = [r for r in reviews if any(f.id == fea for f in r.features)]
    if not holders or len({r.family for r in holders}) > 1:
        return None
    approved = [r for r in holders if r.approved]
    chosen = max(approved or holders, key=lambda r: r.round)
    decision = _decision_of(chosen, fea)
    newer: tuple[tuple[Path, str], ...] = ()
    if chosen.approved:
        newer = tuple((r.path, _decision_of(r, fea))
                      for r in sorted(holders, key=lambda r: r.round)
                      if not r.approved and r.round > chosen.round and _decision_of(r, fea) != decision)
    return Governing(decision, chosen.path, chosen.approved, newer)
