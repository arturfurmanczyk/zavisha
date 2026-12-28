"""Estimate files: artifact types, numbers, and one round read into typed rows."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from .analysis_spec import ArtifactType
from .artifact import SECTION_RE, Artifact, parse_artifact
from .estimate_paths import is_estimate_path, newest_round, round_files, round_of  # noqa: F401 (read from here too)
from .knowledge_checks import _SEPARATOR_CELL_RE, _body_start, _split_row, table_rows
from .markdown_scan import FenceTracker
from .results import CheckResult, CheckStatus

ESTIMATE_ARTIFACTS: dict[str, ArtifactType] = {t.name: t for t in (
    ArtifactType("estimate", "product", "estimates/{slug}/estimate-r{round}.md",
                 ("context", "work-items", "effort", "other-costs", "coverage", "not-estimated", "totals",
                  "open-questions"), None),
    ArtifactType("cost-case", "product", "estimates/{slug}/cost-case-r{round}.md",
                 ("decision", "problem", "cost-options", "included", "range-drivers", "assumptions-risks",
                  "open-questions"), None),
)}
# Sections required only from round 2.
ROUND_SECTIONS = {"estimate": ("feedback", "changes"), "cost-case": ("round-changes",)}

KINDS = ("build", "integration", "data-migration", "testing", "security", "deployment", "training",
         "business-time", "management", "maintenance")
RELEASES = ("first", "later")
COST_KINDS = ("one-off", "yearly")
OUTCOMES = ("accepted", "rejected", "open")
WHOLE_SCOPE = "scope"
WHOLE_SCOPE_KINDS = tuple(k for k in KINDS if k not in ("build", "integration", "data-migration"))
CONTEXT_FIELDS = ("Estimated", "Round", "Currency", "Amounts", "Running years", "Hours per day", "Way of working",
                  "Rate set")
DEFAULT_RUNNING_YEARS = 3
PAST_WORK = "past work"
BASIS_VALUES = ("requirements", PAST_WORK)
BASIS_FIELDS = ("Basis", "Covered", "Last commit")
DONE = "done"
PRIVATE_CALCULATION = ("this estimate of past work is a private calculation: it has no cost case, no further round "
                       "and no approval")

# Spaces (plain, no-break, narrow no-break) are accepted only between digits of the whole part.
_NUMBER_RE = re.compile(r"-?[0-9]+(?:[ \u00a0\u202f][0-9]+)*(?:[.,][0-9]+)?")
_SPACES_RE = re.compile(r"[ \u00a0\u202f]")


def parse_number(text: str) -> Decimal:
    """A number with `.` or `,` as the decimal mark. A leading `-` is kept, so that a check can name it."""
    value = text.strip()
    if not _NUMBER_RE.fullmatch(value):
        raise ValueError(f"not a number: '{text}'")
    return Decimal(_SPACES_RE.sub("", value).replace(",", "."))


def format_number(value: Decimal) -> str:
    """No exponent, no trailing zeros, `.` as the decimal mark."""
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


@dataclass(frozen=True)
class Range:
    low: Decimal
    likely: Decimal
    high: Decimal

    @property
    def ordered(self) -> bool:
        return 0 <= self.low <= self.likely <= self.high

    def text(self) -> str:
        return " / ".join(format_number(v) for v in (self.low, self.likely, self.high))

    def __add__(self, other: Range) -> Range:
        return Range(self.low + other.low, self.likely + other.likely, self.high + other.high)


def parse_range(text: str) -> Range:
    """`low / likely / high`: exactly three numbers."""
    parts = text.split("/")
    if len(parts) != 3:
        raise ValueError(f"not a range of three numbers: '{text}'")
    return Range(*(parse_number(p) for p in parts))


@dataclass(frozen=True)
class WorkItem:
    id: str
    name: str
    kind: str
    release: str
    covers: tuple[str, ...]
    source: str
    line: int


@dataclass(frozen=True)
class Effort:
    role: str
    item: str
    proposed: str
    reason: str
    confirmed: str
    status: str
    by: str
    line: int

    def hours(self) -> Range | None:
        """The confirmed range when the status is `confirmed`, else the proposed one."""
        try:
            return parse_range(self.confirmed if _bare(self.status) == "confirmed" else self.proposed)
        except ValueError:
            return None


@dataclass(frozen=True)
class Cost:
    id: str
    name: str
    kind: str
    release: str
    low: str
    likely: str
    high: str
    source: str
    line: int
    scenarios: tuple[str, ...] = ()  # empty: all scenarios

    def amount(self) -> Range | None:
        try:
            return Range(parse_number(self.low), parse_number(self.likely), parse_number(self.high))
        except ValueError:
            return None


@dataclass(frozen=True)
class Coverage:
    kind: str
    items: tuple[str, ...]
    reason: str
    line: int


@dataclass(frozen=True)
class NotEstimated:
    requirement: str
    reason: str
    line: int


@dataclass(frozen=True)
class Feedback:
    id: str
    text: str
    role: str
    outcome: str
    reason: str
    line: int


@dataclass(frozen=True)
class ChangeRow:
    change: str
    item: str
    difference: str
    unit: str
    cause: str
    line: int


@dataclass(frozen=True)
class TotalsRow:
    scope: str
    hours: str
    low: str
    likely: str
    high: str
    line: int


@dataclass(frozen=True)
class ScenarioRow:
    scenario: str
    specialisation: str
    mode: str
    line: int


@dataclass
class Estimate:
    path: Path
    art: Artifact
    context: dict[str, str]
    items: list[WorkItem]
    effort: list[Effort]
    costs: list[Cost]
    coverage: list[Coverage]
    not_estimated: list[NotEstimated]
    feedback: list[Feedback]
    changes: list[ChangeRow]
    totals: list[TotalsRow]
    scenario_rows: list[ScenarioRow] = field(default_factory=list)

    @property
    def round(self) -> int:
        """The round from the file name; 0 when the name carries none."""
        return round_of(self.path) or 0

    @property
    def running_years(self) -> int:
        text = self.context.get("Running years", "").strip()
        try:
            years = int(text) if re.fullmatch(r"[0-9]+", text) else 0
        except ValueError:  # more digits than int() accepts
            years = 0
        return years if years > 0 else DEFAULT_RUNNING_YEARS

    @property
    def currency(self) -> str:
        return self.context.get("Currency", "")

    @property
    def rate_set(self) -> str:
        return self.context.get("Rate set", "")

    @property
    def basis(self) -> str:
        return _bare(self.context.get("Basis", "")).lower() or "requirements"

    @property
    def past_work(self) -> bool:
        return self.basis == PAST_WORK


class _MissingColumn(Exception):
    def __init__(self, section: str, column: str, line: int) -> None:
        super().__init__(f"table in section '{section}' has no column '{column}'")
        self.line = line


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _split_list(cell: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in cell.split(",") if part.strip())


def _records(path: Path, section: str, columns: tuple[str, ...],
             ids: tuple[str, ...] = ()) -> list[tuple[list[str], int]]:
    """Data rows of one section as (cells in the order of `columns`, line). Template rows are left out; `ids` names
    the columns, besides the first cell, where an id ending in `-NNN` marks such a row."""
    # A table with no body rows gives no `table_rows`, so every header is checked on its own.
    for header, line in _headers(path, section):
        _positions(header, line, section, columns)
    records = []
    for row in table_rows(path, section):
        positions = _positions(row.header or [], row.line, section, columns)
        cells = [row.cells[i] if i < len(row.cells) else "" for i in positions]
        first = _bare(row.cells[0])
        marks = [first] + [_bare(cells[columns.index(name)]) for name in ids]
        if first.startswith("<") or any(m.endswith("-NNN") for m in marks):
            continue
        records.append((cells, row.line))
    return records


def _headers(path: Path, section: str) -> list[tuple[list[str], int]]:
    """(cells, line) of the header row of every table in one section, found the way `table_rows` finds tables."""
    lines = path.read_text(encoding="utf-8").splitlines()
    fence = FenceTracker()
    headers: list[tuple[list[str], int]] = []
    current: str | None = None
    in_table = False
    for idx in range(_body_start(lines), len(lines)):
        text = lines[idx]
        if fence.skip(text):
            continue
        marker = SECTION_RE.search(text)
        if marker:
            current = marker.group(1)
        if not text.lstrip().startswith("|"):
            in_table = False
            continue
        cells = _split_row(text)
        if in_table or (cells and all(_SEPARATOR_CELL_RE.match(c) for c in cells if c)):
            continue
        in_table = True
        if current == section:
            headers.append((cells, idx + 1))
    return headers


def _positions(cells: list[str], line: int, section: str, columns: tuple[str, ...]) -> list[int]:
    header = [_bare(h).lower() for h in cells]
    for name in columns:
        if name.lower() not in header:
            raise _MissingColumn(section, name, line)
    return [header.index(name.lower()) for name in columns]


def _context(path: Path) -> dict[str, str]:
    names = {name.lower(): name for name in CONTEXT_FIELDS + BASIS_FIELDS}
    context: dict[str, str] = {}
    for (field, value), _line in _records(path, "context", ("Field", "Value")):
        name = names.get(_bare(field).lower())
        if name is not None:
            context.setdefault(name, value)
    return context


def _cost_scenarios(path: Path) -> dict[int, tuple[str, ...]]:
    """line -> scenario names of the rows of `other-costs`; the column `Scenarios` is optional."""
    found: dict[int, tuple[str, ...]] = {}
    for row in table_rows(path, "other-costs"):
        header = [_bare(h).lower() for h in row.header or []]
        if "scenarios" in header:
            index = header.index("scenarios")
            cell = row.cells[index] if index < len(row.cells) else ""
            found[row.line] = tuple(_bare(name) for name in _split_list(cell) if _bare(name))
    return found


def _costs(path: Path) -> list[Cost]:
    records = _records(path, "other-costs", ("ID", "Cost", "Kind", "Release", "Low", "Likely", "High", "Source"),
                       ("ID",))
    names = _cost_scenarios(path)
    return [Cost(*c, line=line, scenarios=names.get(line, ())) for c, line in records]


def load_estimate(path: Path) -> Estimate | CheckResult:
    """Read one estimate round. Bad content gives a CheckResult, never an exception."""
    path = Path(path)
    art = parse_artifact(path)
    if isinstance(art, CheckResult):
        return art
    if art.meta.get("artifact") != "estimate":
        return CheckResult("estimate.type", CheckStatus.ERROR,
                           f"artifact is '{art.meta.get('artifact')}', not 'estimate'", str(path))
    try:
        return Estimate(
            path=path,
            art=art,
            context=_context(path),
            items=[
                WorkItem(c[0], c[1], c[2], c[3], _split_list(c[4]), c[5], line)
                for c, line in _records(path, "work-items",
                                        ("ID", "Work item", "Kind", "Release", "Covers", "Source"), ("ID",))
            ],
            effort=[
                Effort(*c, line=line)
                for c, line in _records(path, "effort", ("Role", "Work item", "Proposed", "Reason", "Confirmed",
                                                         "Status", "Confirmed by"), ("Role", "Work item"))
            ],
            costs=_costs(path),
            coverage=[
                Coverage(c[0], () if _bare(c[1]).lower() == "none" else _split_list(c[1]), c[2], line)
                for c, line in _records(path, "coverage", ("Kind", "Items", "Reason"))
            ],
            not_estimated=[
                NotEstimated(*c, line=line)
                for c, line in _records(path, "not-estimated", ("Requirement", "Reason"), ("Requirement",))
            ],
            feedback=[
                Feedback(*c, line=line)
                for c, line in _records(path, "feedback", ("ID", "Feedback", "Role", "Outcome", "Reason"), ("ID",))
            ],
            changes=[
                ChangeRow(*c, line=line)
                for c, line in _records(path, "changes", ("Change", "Item", "Difference", "Unit", "Cause"),
                                        ("Item",))
            ],
            totals=[
                TotalsRow(*c, line=line)
                for c, line in _records(path, "totals", ("Scope", "Hours", "Low", "Likely", "High"))
            ],
            scenario_rows=[
                ScenarioRow(_bare(c[0]), _bare(c[1]), _bare(c[2]).lower(), line)
                for c, line in _records(path, "scenarios", ("Scenario", "Specialisation", "Mode"))
            ],
        )
    except _MissingColumn as exc:
        return CheckResult("estimate.format", CheckStatus.ERROR, str(exc), f"{path}:{exc.line}")
