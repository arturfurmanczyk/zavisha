"""Request for proposal files: one round read into typed rows, and the code of the offer form made from it."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .analysis_spec import ArtifactType
from .artifact import Artifact, parse_artifact
from .canonical_json import arguments_sha
from .estimate_spec import DEFAULT_RUNNING_YEARS, _bare, _MissingColumn, _records, _split_list
from .legal_brief import Term
from .results import CheckResult, CheckStatus
from .rfp_paths import is_request_path, round_files, round_of  # noqa: F401 (read from here too)

RFP_REL = "knowledge/rfps"
# `changes` is required only from round 2.
RFP_TYPE = ArtifactType("rfp", "product", "rfps/{slug}/rfp-r{round}.md",
                        ("context", "background", "scope", "parts", "requirements", "our-side", "terms", "criteria",
                         "work-mapping", "confidential", "open-questions"), None)
PAYMENTS = ("one-off", "yearly")
CONTEXT_FIELDS = ("Subject", "Round", "Currency", "Amounts", "Answer by", "Valid for days", "Running years",
                  "Estimate")
_ESTIMATE_RE = re.compile(r"(\S+) +r([1-9][0-9]{0,5})")
_WEIGHT_RE = re.compile(r"[0-9]{1,4}")


@dataclass(frozen=True)
class Part:
    id: str
    name: str
    includes: str
    payment: str
    release: str
    covers: tuple[str, ...]
    line: int


@dataclass(frozen=True)
class Requirement:
    id: str
    text: str
    priority: str
    measure: str
    line: int


@dataclass(frozen=True)
class Side:
    subject: str
    where: str
    reason: str
    line: int


@dataclass(frozen=True)
class TermQuestion:
    id: str
    question: str
    condition: str
    line: int


@dataclass(frozen=True)
class Criterion:
    id: str
    name: str
    weight: int | None
    shown: bool
    line: int


@dataclass(frozen=True)
class Mapped:
    part: str
    items: tuple[str, ...]
    costs: tuple[str, ...]
    line: int


@dataclass
class Request:
    path: Path
    art: Artifact
    context: dict[str, str]
    parts: list[Part]
    requirements: list[Requirement]
    sides: list[Side]
    terms: list[TermQuestion]
    criteria: list[Criterion]
    mapped: list[Mapped]
    names: list[Term]

    @property
    def round(self) -> int:
        """The round from the file name; 0 when the name carries none."""
        return round_of(self.path) or 0

    @property
    def currency(self) -> str:
        return _bare(self.context.get("Currency", ""))

    @property
    def amounts(self) -> str:
        return _bare(self.context.get("Amounts", "")).lower() or "net"

    @property
    def running_years(self) -> int:
        text = _bare(self.context.get("Running years", ""))
        years = int(text) if re.fullmatch(r"[0-9]{1,4}", text) else 0
        return years or DEFAULT_RUNNING_YEARS

    @property
    def estimate(self) -> tuple[str, int] | None:
        """`<slug> r<round>` of the own estimate; None for `none` or anything else."""
        match = _ESTIMATE_RE.fullmatch(_bare(self.context.get("Estimate", "")))
        return (match.group(1), int(match.group(2))) if match else None


class _BadCell(Exception):
    def __init__(self, message: str, line: int) -> None:
        super().__init__(message)
        self.line = line


def _ids(cell: str) -> tuple[str, ...]:
    bare = _bare(cell)
    return () if bare.lower() == "none" else tuple(_bare(name) for name in _split_list(bare) if _bare(name))


def _criterion(cells: list[str], line: int) -> Criterion:
    number, name, weight, shown = cells
    weight, shown = _bare(weight), _bare(shown).lower()
    if weight and not _WEIGHT_RE.fullmatch(weight):
        raise _BadCell(f"{_bare(number)}: Weight must be a whole number or empty", line)
    if shown not in ("", "yes", "no"):
        raise _BadCell(f"{_bare(number)}: Shown to firms must be `yes` or `no`", line)
    return Criterion(_bare(number), name, int(weight) if weight else None, shown == "yes", line)


def _context(path: Path) -> dict[str, str]:
    names = {name.lower(): name for name in CONTEXT_FIELDS}
    context: dict[str, str] = {}
    for (field, value), _line in _records(path, "context", ("Field", "Value")):
        name = names.get(_bare(field).lower())
        if name is not None:
            context.setdefault(name, value)
    return context


def load_request(path: Path) -> Request | CheckResult:
    """Read one request round. Bad content gives a CheckResult, never an exception."""
    path = Path(path)
    art = parse_artifact(path)
    if isinstance(art, CheckResult):
        return art
    if art.meta.get("artifact") != "rfp":
        return CheckResult("rfp.type", CheckStatus.ERROR, f"artifact is '{art.meta.get('artifact')}', not 'rfp'",
                           str(path))
    try:
        return Request(
            path=path,
            art=art,
            context=_context(path),
            parts=[
                Part(_bare(c[0]), c[1], c[2], _bare(c[3]).lower(), _bare(c[4]).lower(), _ids(c[5]), line)
                for c, line in _records(path, "parts",
                                        ("ID", "Part", "What it includes", "Payment", "Release", "Covers"), ("ID",))
            ],
            requirements=[
                Requirement(_bare(c[0]), c[1], _bare(c[2]).lower(), c[3], line)
                for c, line in _records(path, "requirements", ("ID", "Requirement", "Priority", "Measure"), ("ID",))
            ],
            sides=[
                Side(_bare(c[0]), _bare(c[1]), c[2], line)
                for c, line in _records(path, "our-side", ("Subject", "Where", "Reason"))
            ],
            terms=[
                TermQuestion(_bare(c[0]), c[1], c[2], line)
                for c, line in _records(path, "terms", ("ID", "Question", "Our condition"), ("ID",))
            ],
            criteria=[
                _criterion(c, line)
                for c, line in _records(path, "criteria", ("ID", "Criterion", "Weight", "Shown to firms"), ("ID",))
            ],
            mapped=[
                Mapped(_bare(c[0]), _ids(c[1]), _ids(c[2]), line)
                for c, line in _records(path, "work-mapping", ("Part", "Work items", "Costs"), ("Part",))
            ],
            names=[
                Term(*c) for c, _line in _records(path, "confidential", ("Term", "Kind", "Decision", "Replace with"))
            ],
        )
    except (_MissingColumn, _BadCell) as exc:
        return CheckResult("rfp.format", CheckStatus.ERROR, str(exc), f"{path}:{exc.line}")


def request_files(root: Path, slug: str) -> dict[int, Path]:
    """The request files of one slug by round number, sorted."""
    return round_files(Path(root) / RFP_REL / slug)


def form_code(request: Request) -> str:
    """12 hex digits over what a firm is asked: round, currency, net or gross, running years, parts, requirements and
    term questions. Never over names, slug or estimate, so the code says nothing about the project."""
    return arguments_sha({
        "round": request.round,
        "currency": request.currency,
        "amounts": request.amounts,
        "running_years": request.running_years,
        "parts": [[p.id, p.name, p.includes, p.payment, p.release, list(p.covers)] for p in request.parts],
        "requirements": [[r.id, r.text, r.priority, r.measure] for r in request.requirements],
        "terms": [[t.id, t.question, t.condition] for t in request.terms],
    })[:12]
