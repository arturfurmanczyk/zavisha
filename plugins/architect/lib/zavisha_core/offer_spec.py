"""Offer files: the artifact type, one version read into typed rows, and the estimate it rests on."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .analysis_spec import ArtifactType
from .artifact import Artifact, parse_artifact
from .estimate_scenarios import scenarios, view
from .estimate_spec import (PRIVATE_CALCULATION, Estimate, _bare, _MissingColumn, _records, _split_list,
                            load_estimate)
from .offer_paths import is_offer_path, offer_files, offer_round
from .results import CheckResult, CheckStatus

OFFERS_REL = "knowledge/offers"
# `changes` is required only from version 2.
OFFER_TYPE = ArtifactType("offer", "product", "offers/{slug}/offer-r{round}.md",
                          ("context", "need", "stages", "scope", "price", "client-part", "excluded", "assumptions",
                           "terms", "treatments", "open-questions"), None)
SETTLEMENTS = ("fixed-price", "time-and-material")
STAGE_KINDS = ("once", "yearly")
COST_TREATMENTS = ("included", "passed-on", "client-pays", "internal")
ROLE_TREATMENTS = ("ours", "client")
LEFT_OUT = "left-out"  # a work item, and the text of a term
AI_ANSWERS = ("yes", "no", "not used in this scenario")
CONTEXT_FIELDS = ("Title", "Scenario", "Settlement", "Currency", "Amounts", "Rate set", "Client rates confirmed",
                  "Offer date", "Valid until", "AI")


@dataclass(frozen=True)
class Stage:
    number: str
    name: str
    kind: str
    line: int


@dataclass(frozen=True)
class Result:
    stage: str
    text: str
    covers: tuple[str, ...]
    line: int


@dataclass(frozen=True)
class TermRow:
    topic: str
    text: str
    line: int


@dataclass(frozen=True)
class Treatment:
    item: str
    treatment: str
    stage: str
    reason: str
    line: int


@dataclass
class Offer:
    path: Path
    art: Artifact
    context: dict[str, str]
    stages: list[Stage]
    results: list[Result]
    terms: list[TermRow]
    treatments: list[Treatment]

    @property
    def round(self) -> int:
        """The version from the file name; 0 when the name carries none."""
        return offer_round(self.path) or 0

    @property
    def settlement(self) -> str:
        return _bare(self.context.get("Settlement", "")).lower()

    @property
    def estimate_path(self) -> Path:
        """The estimate named in the frontmatter; `load_offer` has made sure that it lies in the project."""
        return (_root_of(self.path) / str(self.art.meta.get("estimate", ""))).resolve()


def _root_of(path: Path) -> Path:
    """The project of `<root>/knowledge/offers/<slug>/offer-rN.md`."""
    return Path(path).resolve().parents[3]


def _error(message: str, location: str) -> CheckResult:
    return CheckResult("offer.format", CheckStatus.ERROR, message, location)


def _context(path: Path) -> tuple[dict[str, str], dict[str, int]]:
    names = {name.lower(): name for name in CONTEXT_FIELDS}
    context: dict[str, str] = {}
    lines: dict[str, int] = {}
    for (field, value), line in _records(path, "context", ("Field", "Value")):
        name = names.get(_bare(field).lower())
        if name is not None and name not in context:
            context[name], lines[name] = value, line
    return context, lines


def _covers(cell: str) -> tuple[str, ...]:
    bare = _bare(cell)
    return () if bare.lower() == "none" else tuple(_bare(name) for name in _split_list(bare) if _bare(name))


def load_offer(path: Path) -> Offer | CheckResult:
    """Read one offer version. Bad content gives a CheckResult, never an exception."""
    path = Path(path)
    if not is_offer_path(path.resolve()):
        return _error("an offer is a file knowledge/offers/<slug>/offer-rN.md", str(path))
    art = parse_artifact(path)
    if isinstance(art, CheckResult):
        return _error(art.message, art.location)
    if art.meta.get("artifact") != "offer":
        return _error(f"artifact is '{art.meta.get('artifact')}', not 'offer'", str(path))
    estimate = art.meta.get("estimate")
    root = _root_of(path)
    if (not isinstance(estimate, str) or not estimate.strip()
            or not (root / estimate).resolve().is_relative_to(root)):
        return _error("'estimate' in the frontmatter must name a file inside the project", str(path))
    try:
        context, lines = _context(path)
        offer = Offer(
            path=path,
            art=art,
            context=context,
            stages=[
                Stage(_bare(c[0]), c[1], _bare(c[2]).lower(), line)
                for c, line in _records(path, "stages", ("Stage", "Name", "Kind"))
            ],
            results=[
                Result(_bare(c[0]), c[1], _covers(c[2]), line)
                for c, line in _records(path, "scope", ("Stage", "Result", "Covers"))
            ],
            terms=[
                TermRow(_bare(c[0]).lower(), c[1], line)
                for c, line in _records(path, "terms", ("Topic", "Text"))
            ],
            treatments=[
                Treatment(_bare(c[0]), _bare(c[1]).lower(), _bare(c[2]), c[3], line)
                for c, line in _records(path, "treatments", ("Item", "Treatment", "Stage", "Reason"), ("Item",))
            ],
        )
    except _MissingColumn as exc:
        return _error(str(exc), f"{path}:{exc.line}")
    if offer.settlement and offer.settlement not in SETTLEMENTS:
        return _error(f"Settlement must be one of {' | '.join(SETTLEMENTS)}", f"{path}:{lines['Settlement']}")
    return offer


def all_offers(root: Path) -> list[Offer | CheckResult]:
    """Every offer version of the project, by slug and version number."""
    folder = Path(root) / OFFERS_REL
    if not folder.is_dir():
        return []
    return [load_offer(path) for slug in sorted(folder.iterdir()) for path in offer_files(slug).values()]


def source_estimate(offer: Offer) -> Estimate | CheckResult:
    """The estimate of the offer, with the rows and costs of its scenario only."""
    path = offer.estimate_path

    def refused(message: str) -> CheckResult:
        return CheckResult("offer.source", CheckStatus.FAILED, message, str(offer.path))

    if not path.is_file():
        return refused("the estimate of this offer does not exist")
    est = load_estimate(path)
    if isinstance(est, CheckResult):
        return refused(f"{path.name} cannot be read: {est.message}")
    if est.past_work:
        return refused(PRIVATE_CALCULATION)
    name = _bare(offer.context.get("Scenario", ""))
    if not name and len(scenarios(est)) > 1:
        return refused("the estimate has several scenarios and the offer names none")
    try:
        return view(est, name or None)
    except ValueError as exc:
        return refused(str(exc))
