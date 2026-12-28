"""Deterministic checks over a project's knowledge/ directory.

Definitions: an ID in the first column of a table row. Every other occurrence of an ID
(prose, other columns, files under specs/ and openspec/) is a reference. Fenced code blocks
and frontmatter are ignored. Markdown emphasis, code ticks and link syntax around a
first-cell ID are stripped before matching. A few tables start with an ID defined elsewhere
(`REFERENCE_TABLES`): their first column is a reference, not a definition.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Iterable

from .artifact import Artifact, SECTION_RE, parse_artifact, required_sections, validate_metadata
from .estimate_paths import is_estimate_path, newest_round, round_of
from .markdown_scan import FenceTracker
from .results import CheckResult, CheckStatus
from . import offer_paths, rfp_paths
from .templates_spec import TEMPLATE_SECTIONS
from .textutil import fold_diacritics

ID_PREFIXES = ("TERM", "RULE", "PROC", "ROLE", "ADR", "PRI", "SYS", "SRC", "DISC", "Q", "A",
               "INT", "STK", "US", "AC", "REQ", "NFR", "GOAL", "OUT", "CNT", "CMP", "IF", "IMP", "TD", "MOD", "EP", "PROB", "THM", "GAP", "SES",
               "BND", "ACT", "MVP", "FLAG", "FEA", "WI", "COST", "FB", "LQ", "LA", "WL", "PART", "CRIT", "TQ", "REL")
ID_RE = re.compile(r"\b(" + "|".join(ID_PREFIXES) + r")-\d+\b")
_FILE_ID_RE = re.compile(r"^((?:" + "|".join(ID_PREFIXES) + r")-\d+)(?:-.*)?$")
SOURCE_SECTIONS = ("glossary", "business-rules", "processes")
REFERENCE_DIRS = ("specs", "openspec")
LAYER_FILES = ("product", "domain", "architecture")
# (`<folder>/<file name>`, section) of tables whose first column cites an ID defined elsewhere (`<folder>/*`: every
# file of the folder): domain `relations` starts with `From` (a glossary TERM-), `data-flows` with `Integration` (an
# IF- of the `integrations` table), a solution concept's `relations` with `From` (a CNT- or ACT- of the concept), an
# interface spec's `participants` with `Id` (a SYS- of the architecture, a ROLE- of the domain or an ACT- of a concept),
# the consequence flag register's `decisions` with `Flag` and `coverage` with the change or artifact (a FLAG- of `flags`),
# a reference review's `decisions` with `Feature` (a FEA- of its `features` table, cited here, not defined).
REFERENCE_TABLES = frozenset({("knowledge/domain.md", "relations"), ("architecture/as-is.md", "data-flows"),
                              ("concepts/*", "relations"), ("interfaces/*", "participants"),
                              ("analysis/flags.md", "decisions"), ("analysis/flags.md", "coverage"),
                              ("references/*", "decisions"),
                              # a legal case and its briefs cite LQ- ids in the first column
                              ("legal/*", "provisions"), ("legal/*", "options"),
                              ("briefs/*", "questions"), ("briefs/*", "facts"),
                              # a release plan cites requirements (REQ-, NFR-) in the first column
                              ("releases/*", "trace")})
# In an estimate or cost case file only these sections define ids; every other first column is a reference.
ESTIMATE_DEFINING_SECTIONS = frozenset({"work-items", "other-costs", "feedback", "open-questions"})
# Outside knowledge/estimates/ text such as `WI-12` is often a ticket number of another system, not a reference.
_ESTIMATE_REF_PREFIXES = ("WI-", "COST-", "FB-")
# In a request only these sections define ids: its requirements and its own estimate are cited, not defined.
REQUEST_DEFINING_SECTIONS = frozenset({"parts", "terms", "criteria", "open-questions"})
# Outside knowledge/rfps/ text such as `PART-12` is often a part number of another system, not a reference.
_REQUEST_REF_PREFIXES = ("PART-", "CRIT-", "TQ-")
# In an offer only its open questions define ids: its `treatments` cite costs, roles and work items.
OFFER_DEFINING_SECTIONS = frozenset({"open-questions"})
_CELL_SPLIT_RE = re.compile(r"(?<!\\)\|")
_SEPARATOR_CELL_RE = re.compile(r"^:?-{2,}:?$")
_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_MD_FILE_TOKEN_RE = re.compile(r"[\w./\-]+\.md(?![\w.-])")


@dataclass
class _Row:
    path: Path
    line: int
    cells: list[str]
    section: str | None
    header: list[str] | None


TableRow = _Row  # public name for callers that read table rows (gates)

PLACEHOLDER_PREFIX = "Example:"

# The honest unknown: a cell that starts with `no data` / `brak danych`, optionally followed by a reference
# to the open question that asks for the value (`no data (Q-007)`).
NO_DATA_RE = re.compile(r"^\s*(no data|brak danych)\b", re.IGNORECASE)


def is_no_data(text: str) -> bool:
    """True when `text` is the honest unknown (`no data` / `brak danych`, possibly citing a question)."""
    return bool(NO_DATA_RE.match(text))


def is_placeholder(row: _Row) -> bool:
    """A template placeholder row: the cell after the ID, or the one after that (a goals row has `Problem`
    first and the name second), starts with `Example:` (ignoring `*` and backtick emphasis). Such rows
    illustrate a table; they never stand for a real role, term, rule, process or goal."""
    return any(re.sub(r"[*`]", "", c).strip().startswith(PLACEHOLDER_PREFIX) for c in row.cells[1:3])


@dataclass
class _Scan:
    rows: list[_Row]                       # every table row whose first cell is an ID
    refs: list[tuple[str, Path, int]]      # (id, path, line) of non-definition occurrences


def _result(check_id: str, status: CheckStatus, message: str, location: str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, location)


def _split_row(line: str) -> list[str]:
    parts = _CELL_SPLIT_RE.split(line.strip())
    if parts and not parts[0].strip():
        parts = parts[1:]
    if parts and not parts[-1].strip():
        parts = parts[:-1]
    return [p.strip().replace("\\|", "|") for p in parts]


def _plain(cell: str) -> str:
    """Cell text without link syntax, emphasis and code ticks."""
    return re.sub(r"[*_`]", "", _LINK_RE.sub(lambda m: m.group(1), cell)).strip()


def _body_start(lines: list[str]) -> int:
    """Index of the first line after a frontmatter block (0 when there is none)."""
    if lines and lines[0].lstrip("\ufeff").strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return i + 1
    return 0


def _scan_file(path: Path, definitions: bool, include_all: bool = False) -> tuple[list[_Row], list[tuple[str, Path, int]]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return [], []
    estimate = is_estimate_path(path)
    in_estimates = ("knowledge", "estimates") in zip(path.parts, path.parts[1:])
    request = rfp_paths.is_request_path(path)
    in_requests = ("knowledge", "rfps") in zip(path.parts, path.parts[1:])
    offer = offer_paths.is_offer_path(path)
    # In a work log only the entries define ids, and `WL-` outside that folder is not a reference.
    work_log = ("knowledge", "work-log") in zip(path.parts, path.parts[1:])
    rows: list[_Row] = []
    refs: list[tuple[str, Path, int]] = []
    fence = FenceTracker()
    section: str | None = None
    header: list[str] | None = None
    in_table = False
    for idx in range(_body_start(lines), len(lines)):
        text = lines[idx]
        number = idx + 1
        if fence.skip(text):
            continue
        marker = SECTION_RE.search(text)
        if marker:
            section = marker.group(1)
        if not text.lstrip().startswith("|"):
            in_table = False
            header = None
            texts = [text]
        else:
            cells = _split_row(text)
            if all(_SEPARATOR_CELL_RE.match(c) for c in cells if c) and cells:
                continue
            if not in_table:
                in_table = True
                header = cells
                texts = cells
            elif (definitions and cells and ID_RE.fullmatch(_plain(cells[0]))
                  and not (section == "sources" and path.parent.name == "research")
                  and not (section == "closed" and path.parent.name == "gaps")
                  and not (estimate and section not in ESTIMATE_DEFINING_SECTIONS)
                  and not (work_log and section != "entries")
                  and not (request and section not in REQUEST_DEFINING_SECTIONS)
                  and not (offer and section not in OFFER_DEFINING_SECTIONS)
                  and not {(f"{path.parent.name}/{path.name}", section),
                           (f"{path.parent.name}/*", section)} & REFERENCE_TABLES):
                rows.append(_Row(path, number, [_plain(cells[0]), *cells[1:]], section, header))
                texts = cells[1:]
            elif include_all and cells:
                # a referencing id in an estimate reads the same as a defining one: without markup
                first = _plain(cells[0])
                if (estimate or request or offer) and ID_RE.fullmatch(first):
                    rows.append(_Row(path, number, [first, *cells[1:]], section, header))
                else:
                    rows.append(_Row(path, number, cells, section, header))
                texts = cells
            else:
                texts = cells
        for chunk in texts:
            for m in ID_RE.finditer(chunk):
                if ((in_estimates or offer or not m.group(0).startswith(_ESTIMATE_REF_PREFIXES))
                        and (in_requests or not m.group(0).startswith(_REQUEST_REF_PREFIXES))
                        and (work_log or not m.group(0).startswith("WL-"))):
                    refs.append((m.group(0), path, number))
    return rows, refs


def _md_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.rglob("*.md") if p.is_file())


def _scan(knowledge_dir: Path, reference_dirs: Iterable[Path] = ()) -> _Scan:
    rows: list[_Row] = []
    refs: list[tuple[str, Path, int]] = []
    for path in _md_files(Path(knowledge_dir)):
        r, f = _scan_file(path, definitions=True)
        rows += r
        refs += f
    for directory in reference_dirs:
        for path in _md_files(Path(directory)):
            refs += _scan_file(path, definitions=False)[1]
    return _Scan(rows, refs)


def table_rows(target: Path, section: str) -> list[TableRow]:
    """Every table body row of one section (e.g. 'business-rules'), with or without an ID, in a file or
    every .md under a directory. Header and separator rows are not rows."""
    target = Path(target)
    paths = _md_files(target) if target.is_dir() else [target]
    return [row for path in paths for row in _scan_file(path, definitions=True, include_all=True)[0]
            if row.section == section]


def collect_ids(knowledge_dir: Path) -> dict[str, list[tuple[Path, int]]]:
    """Definitions: ID -> [(file, line)] for IDs in the first column of table rows."""
    found: dict[str, list[tuple[Path, int]]] = {}
    for row in _scan(knowledge_dir).rows:
        found.setdefault(row.cells[0], []).append((row.path, row.line))
    return found


def _loc(path: Path, line: int | None = None) -> str:
    return f"{path}:{line}" if line else str(path)


def _repeat_in_one_file(rows: list[_Row]) -> list[_Row]:
    """The definitions of the first file that defines the id more than once, else none."""
    by_file: dict[Path, list[_Row]] = {}
    for r in rows:
        by_file.setdefault(r.path, []).append(r)
    return next((same for same in by_file.values() if len(same) > 1), [])


def check_unique_ids(knowledge_dir: Path) -> list[CheckResult]:
    seen: dict[str, list[_Row]] = {}
    for row in _scan(knowledge_dir).rows:
        seen.setdefault(row.cells[0], []).append(row)
    results = []
    for id_, rows in sorted(seen.items()):
        if any(id_.startswith(prefix) and all(r.path.parent.name == folder for r in rows)
               for prefix, folder in (("GAP-", "gaps"), ("FEA-", "references"))):
            # a gap keeps its id across passes and a feature its id across reviews:
            # only a repeat inside one file is a duplicate
            rows = _repeat_in_one_file(rows)
        elif (id_.startswith(("WI-", "COST-", "FB-", "Q-")) and all(is_estimate_path(r.path) for r in rows)
              and len({r.path.parent for r in rows}) == 1):
            # the rounds of one estimate keep their ids
            rows = _repeat_in_one_file(rows)
        elif (id_.startswith((*_REQUEST_REF_PREFIXES, "Q-")) and all(rfp_paths.is_request_path(r.path) for r in rows)
              and len({r.path.parent for r in rows}) == 1):
            # the rounds of one request keep their ids
            rows = _repeat_in_one_file(rows)
        elif (id_.startswith("Q-") and all(offer_paths.is_offer_path(r.path) for r in rows)
              and len({r.path.parent for r in rows}) == 1):
            # the versions of one offer keep their questions
            rows = _repeat_in_one_file(rows)
        if len(rows) > 1:
            results.append(_result(
                "knowledge.id-unique", CheckStatus.FAILED,
                f"{id_} is defined {len(rows)} times (also at "
                + ", ".join(f"{r.path.name}:{r.line}" for r in rows[1:]) + ")",
                _loc(rows[0].path, rows[0].line)))
    return results or [_result("knowledge.id-unique", CheckStatus.PASSED,
                               "no ID is defined more than once", str(knowledge_dir))]


def file_defined_ids(knowledge_dir: Path) -> set[str]:
    """IDs defined by a file name: `<ID>.md` or `<ID>-<anything>.md` (e.g. INT-001-plan.md).

    Used for the dead-reference check only; several files may share one ID (plan and transcript)."""
    found = set()
    for path in _md_files(Path(knowledge_dir)):
        m = _FILE_ID_RE.match(path.stem)
        if m:
            found.add(m.group(1))
    return found


def _newest_offer(folder: Path) -> int:
    return max(offer_paths.offer_files(folder), default=0)


def check_dead_refs(knowledge_dir: Path, reference_dirs: Iterable[Path] = ()) -> list[CheckResult]:
    scan = _scan(knowledge_dir, reference_dirs)
    newest: dict[Path, int] = {}

    def superseded(path: Path) -> bool:
        """An earlier round or version is history: it may cite what has since been removed."""
        if is_estimate_path(path):
            number, last = round_of(path), newest_round
        elif rfp_paths.is_request_path(path):
            number, last = rfp_paths.round_of(path), rfp_paths.newest_round
        elif offer_paths.is_offer_path(path):
            number, last = offer_paths.offer_round(path), _newest_offer
        else:
            return False
        if number is None:
            return False
        if path.parent not in newest:
            newest[path.parent] = last(path.parent)
        return number < newest[path.parent]

    defined = {row.cells[0] for row in scan.rows} | file_defined_ids(knowledge_dir)
    results: list[CheckResult] = []
    reported: set[tuple[str, Path, int]] = set()
    for id_, path, line in scan.refs:
        if id_ in defined or (id_, path, line) in reported or superseded(path):
            continue
        reported.add((id_, path, line))
        results.append(_result("knowledge.dead-ref", CheckStatus.FAILED,
                               f"{id_} is referenced but never defined", _loc(path, line)))
    return results or [_result("knowledge.dead-ref", CheckStatus.PASSED,
                               f"{len(scan.refs)} references, all resolve", str(knowledge_dir))]


def normalize_term(name: str) -> str:
    """Lower case, no diacritics (including Polish l-stroke), no punctuation, single spaces."""
    text = re.sub(r"[^\w\s]|_", " ", fold_diacritics(name).lower())
    return " ".join(text.split())


def check_duplicate_terms(knowledge_dir: Path) -> list[CheckResult]:
    groups: dict[str, list[_Row]] = {}
    for row in _scan(knowledge_dir).rows:
        if row.cells[0].startswith("TERM-") and len(row.cells) > 1:
            key = normalize_term(row.cells[1])
            if key:
                groups.setdefault(key, []).append(row)
    results = [
        _result("knowledge.term-duplicate", CheckStatus.FAILED,
                f"term '{key}' is defined by " + ", ".join(f"{r.cells[0]} ({r.path.name}:{r.line})" for r in rows),
                _loc(rows[0].path, rows[0].line))
        for key, rows in sorted(groups.items()) if len(rows) > 1
    ]
    return results or [_result("knowledge.term-duplicate", CheckStatus.PASSED,
                               f"{len(groups)} terms, no duplicates", str(knowledge_dir))]


def check_sources(knowledge_dir: Path) -> list[CheckResult]:
    results: list[CheckResult] = []
    tables: dict[tuple[Path, str | None, int], list[_Row]] = {}
    for row in _scan(knowledge_dir).rows:
        if row.section in SOURCE_SECTIONS and row.header is not None:
            key = (row.path, row.section, id(row.header))
            tables.setdefault(key, []).append(row)
    for (path, section, _), rows in tables.items():
        header = [h.strip().lower() for h in rows[0].header or []]
        if "source" not in header:
            results.append(_result("knowledge.source", CheckStatus.FAILED,
                                   f"table in '{section}' has no Source column", _loc(path, rows[0].line)))
            continue
        col = header.index("source")
        bad = [r for r in rows if len(r.cells) <= col or not r.cells[col].strip()]
        for r in bad:
            results.append(_result("knowledge.source", CheckStatus.FAILED,
                                   f"{r.cells[0]} has no source (write a source or ASSUMPTION)",
                                   _loc(r.path, r.line)))
        if not bad:
            results.append(_result("knowledge.source", CheckStatus.PASSED,
                                   f"all rows in '{section}' have a source", _loc(path)))
    return results or [_result("knowledge.source", CheckStatus.SKIPPED,
                               "no glossary, business-rules or processes tables found", str(knowledge_dir))]


def _as_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _artifacts(knowledge_dir: Path) -> list[tuple[str, Artifact | CheckResult]]:
    found = []
    for name in LAYER_FILES:
        path = Path(knowledge_dir) / f"{name}.md"
        if path.is_file():
            found.append((name, parse_artifact(path)))
    return found


def check_review_due(knowledge_dir: Path, today: date) -> list[CheckResult]:
    results: list[CheckResult] = []
    for name, art in _artifacts(knowledge_dir):
        if isinstance(art, CheckResult):
            continue  # parse errors are reported by lint_knowledge
        due = _as_date(art.meta.get("review_by"))
        if due is None:
            results.append(_result("knowledge.review-due", CheckStatus.ERROR,
                                   "review_by is not a valid date (YYYY-MM-DD)", str(art.path)))
        elif due < today:
            results.append(_result("knowledge.review-due", CheckStatus.FAILED,
                                   f"review overdue: review_by {due.isoformat()} is before {today.isoformat()}",
                                   str(art.path)))
        else:
            results.append(_result("knowledge.review-due", CheckStatus.PASSED,
                                   f"review_by {due.isoformat()} not reached", str(art.path)))
    return results or [_result("knowledge.review-due", CheckStatus.SKIPPED,
                               "no layer files to check", str(knowledge_dir))]


def check_orphans(knowledge_dir: Path) -> list[CheckResult]:
    """Every .md in knowledge/ except index.md itself must be named in index.md.

    Named means a whole path token (link target, table cell or plain text), never a substring.
    """
    kdir = Path(knowledge_dir)
    index = kdir / "index.md"
    try:
        index_text = index.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return [_result("knowledge.orphan", CheckStatus.FAILED, "index.md is missing or unreadable", str(index))]
    tokens = {t.replace("\\", "/").removeprefix("./") for t in _MD_FILE_TOKEN_RE.findall(index_text)}
    results = []
    for path in _md_files(kdir):
        rel = path.relative_to(kdir).as_posix()
        if rel == "index.md":
            continue
        if rel not in tokens:
            results.append(_result("knowledge.orphan", CheckStatus.FAILED,
                                   f"{rel} is not listed in index.md", str(path)))
    return results or [_result("knowledge.orphan", CheckStatus.PASSED,
                               "every knowledge file is listed in index.md", str(index))]


def check_goal_use(knowledge_dir: Path) -> list[CheckResult]:
    """Every goal in product.md (section `goals`) is cited by some other knowledge file, usually a story.

    An unused goal is `unverified`, not failed: the stories for it may not be written yet.
    """
    kdir = Path(knowledge_dir)
    product = kdir / "product.md"
    goals = [r for r in table_rows(product, "goals") if not is_placeholder(r)] if product.is_file() else []
    if not goals:
        return [_result("knowledge.goal-unused", CheckStatus.SKIPPED, "product.md defines no goals", str(product))]
    texts = []
    for path in _md_files(kdir):
        if path.resolve() != product.resolve():
            try:
                texts.append(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                continue
    corpus = "\n".join(texts)
    results = [_result("knowledge.goal-unused", CheckStatus.UNVERIFIED,
                       f"{gid} is not cited by any story or requirement yet", f"{product}:{row.line}")
               for row in goals for gid in [row.cells[0].strip()]
               if not re.search(rf"\b{re.escape(gid)}\b", corpus)]
    return results or [_result("knowledge.goal-unused", CheckStatus.PASSED,
                               "every goal is cited", str(product))]


def problem_ids(knowledge_dir: Path) -> list[str]:
    """Real `PROB-` ids defined in `knowledge/analysis/problems/*.md` (section `problems`, first cell),
    placeholder rows excluded; sorted and de-duplicated."""
    folder = Path(knowledge_dir) / "analysis" / "problems"
    if not folder.is_dir():
        return []
    found: set[str] = set()
    for path in sorted(folder.glob("*.md")):
        for row in table_rows(path, "problems"):
            cell = _plain(row.cells[0]) if row.cells else ""
            if re.fullmatch(r"PROB-\d+", cell) and not is_placeholder(row):
                found.add(cell)
    return sorted(found)


def theme_ids(knowledge_dir: Path) -> list[str]:
    """Real `THM-` ids defined in `knowledge/analysis/research/*.md` (section `themes`, first cell),
    placeholder rows excluded; sorted and de-duplicated."""
    folder = Path(knowledge_dir) / "analysis" / "research"
    if not folder.is_dir():
        return []
    found: set[str] = set()
    for path in sorted(folder.glob("*.md")):
        for row in table_rows(path, "themes"):
            cell = _plain(row.cells[0]) if row.cells else ""
            if re.fullmatch(r"THM-\d+", cell) and not is_placeholder(row):
                found.add(cell)
    return sorted(found)


def check_goal_problem(knowledge_dir: Path) -> list[CheckResult]:
    """Every goal in product.md cites, in its `Problem` column, a `PROB-` defined in a problem-frame file.

    A missing id is `failed` (one result per id); an empty cell or `no data` is `unverified`. A goals table
    without a `Problem` column (template before 1.3.0) is `skipped`.
    """
    check_id = "knowledge.goal-problem"
    kdir = Path(knowledge_dir)
    product = kdir / "product.md"
    goals = [r for r in table_rows(product, "goals") if not is_placeholder(r)] if product.is_file() else []
    if not goals:
        return [_result(check_id, CheckStatus.SKIPPED, "product.md defines no goals", str(product))]
    header = [h.strip().lower() for h in (goals[0].header or [])]
    if "problem" not in header:
        return [_result(check_id, CheckStatus.SKIPPED,
                        "goals table has no 'Problem' column (template before 1.3.0)", str(product))]
    col = header.index("problem")
    defined = set(problem_ids(kdir))
    results: list[CheckResult] = []
    for row in goals:
        gid = _plain(row.cells[0])
        where = f"{product}:{row.line}"
        cell = _plain(row.cells[col]) if col < len(row.cells) else ""
        if not cell or is_no_data(cell):
            results.append(_result(check_id, CheckStatus.UNVERIFIED,
                                   f"{gid} names no problem yet (Problem is empty or 'no data')", where))
            continue
        cited = re.findall(r"PROB-\d+", cell)
        if not cited:
            results.append(_result(check_id, CheckStatus.FAILED,
                                   f"{gid} cites no PROB- id in its Problem column", where))
        for pid in dict.fromkeys(cited):
            if pid not in defined:
                results.append(_result(check_id, CheckStatus.FAILED,
                                       f"{gid} cites {pid}, which no problem-frame file defines", where))
    return results or [_result(check_id, CheckStatus.PASSED,
                               "every goal cites a defined problem", str(product))]


def check_exclusions(knowledge_dir: Path) -> list[CheckResult]:
    """Every scope exclusion (`OUT-NNN` in product.md, section `not-the-product`) names who decided it and a
    source. A section still written as a bullet list (template before 0.3.1) is `skipped`."""
    product = Path(knowledge_dir) / "product.md"
    rows = [r for r in table_rows(product, "not-the-product") if not is_placeholder(r)] if product.is_file() else []
    rows = [r for r in rows if re.fullmatch(r"OUT-\d+", r.cells[0].strip())]
    if not rows:
        return [_result("knowledge.exclusion-source", CheckStatus.SKIPPED,
                        "product.md has no OUT- exclusions (a list or an empty section)", str(product))]
    bad = []
    for row in rows:
        header = [h.strip().lower() for h in (row.header or [])]
        missing = [name for name in ("decided by", "source")
                   if name not in header or header.index(name) >= len(row.cells)
                   or not row.cells[header.index(name)].strip()]
        if missing:
            bad.append(_result("knowledge.exclusion-source", CheckStatus.FAILED,
                               f"{row.cells[0].strip()}: {' and '.join(missing)} is empty; an exclusion needs "
                               "who decided it and a source", f"{product}:{row.line}"))
    return bad or [_result("knowledge.exclusion-source", CheckStatus.PASSED,
                           "every exclusion names who decided it and a source", str(product))]



FIRST_VERSION_CHECK = "knowledge.first-version-source"


def _first_version_rows(knowledge_dir: Path) -> list[tuple[Path, TableRow]]:
    """`MVP-` rows of product.md#first-version and of every problem file's proposed-first-version."""
    kdir = Path(knowledge_dir)
    found = []
    product = kdir / "product.md"
    sources = [(product, "first-version")] if product.is_file() else []
    folder = kdir / "analysis" / "problems"
    sources += [(p, "proposed-first-version") for p in (sorted(folder.glob("*.md")) if folder.is_dir() else [])]
    for path, section in sources:
        for row in table_rows(path, section):
            rid = row.cells[0].strip().strip("`") if row.cells else ""
            if rid.startswith("MVP-") and rid != "MVP-NNN" and not is_placeholder(row):
                found.append((path, row))
    return found


def check_first_version(knowledge_dir: Path) -> list[CheckResult]:
    """Every first-version decision (`MVP-NNN` in product.md#first-version or a problem file's
    proposed-first-version) has a unique id, `Release` exactly `first` or `later`, a `Decided by` that is a
    `ROLE-` or `STK-` id, and a source that is not only `ASSUMPTION`. No rows: `skipped`."""
    rows = _first_version_rows(knowledge_dir)
    if not rows:
        return [_result(FIRST_VERSION_CHECK, CheckStatus.SKIPPED,
                        "no MVP- rows in product.md#first-version or in proposals", str(knowledge_dir))]
    bad, seen = [], {}
    for path, row in rows:
        header = [h.strip().lower() for h in (row.header or [])]

        def cell(name: str) -> str:
            i = header.index(name) if name in header else -1
            return row.cells[i].strip().strip("`").strip() if 0 <= i < len(row.cells) else ""

        rid = row.cells[0].strip().strip("`")
        problems = []
        if not re.fullmatch(r"MVP-\d+", rid):
            problems.append("the id is not MVP-NNN")
        elif rid in seen:
            problems.append(f"the id is also defined in {seen[rid]}")
        else:
            seen[rid] = path.name
        if cell("release") not in ("first", "later"):
            problems.append("Release must be exactly `first` or `later`")
        if not re.fullmatch(r"(?:ROLE|STK)-\d+", cell("decided by")):
            problems.append("Decided by must be a ROLE- or STK- id")
        source = cell("source")
        if not source or re.fullmatch(r"`?ASSUMPTION`?", source):
            problems.append("Source must cite where the decision was made, not only ASSUMPTION")
        if problems:
            bad.append(_result(FIRST_VERSION_CHECK, CheckStatus.FAILED,
                               f"{rid}: {'; '.join(problems)}", f"{path}:{row.line}"))
    return bad or [_result(FIRST_VERSION_CHECK, CheckStatus.PASSED,
                           "every first-version decision names its release, decider and source", str(knowledge_dir))]


def legal_rows_of(targets: list[tuple[Path, tuple[str, ...]]], root: Path) -> list[CheckResult]:
    """`legal_checks.legal_rows` for the gate. A project without a legal case gets no row only because its flag
    register cannot be read: `flags.register` reports that."""
    from .legal_checks import legal_rows  # legal_checks imports this module
    rows = legal_rows(targets, root)
    if (Path(root) / "knowledge" / "analysis" / "legal").is_dir():
        return rows
    rest = [r for r in rows if not r.message.startswith("the reasons cannot be read")]
    if len(rest) < len(rows) and all(r.status is CheckStatus.PASSED for r in rest):
        return []
    return rest


def layer_legal_rows(path: Path, root: Path) -> list[CheckResult]:
    """The legal rows of one layer file."""
    from .legal_checks import LAYER_SECTIONS
    path = Path(path)
    sections = LAYER_SECTIONS.get(path.stem)
    if not sections or not path.is_file():
        return []
    return legal_rows_of([(path, sections)], root)


def knowledge_legal_rows(root: Path) -> list[CheckResult]:
    """The legal rows of the layer files and of the reasons in the flag register."""
    from .legal_checks import LAYER_SECTIONS
    targets = [(p, sections) for name, sections in LAYER_SECTIONS.items()
               if (p := Path(root) / "knowledge" / f"{name}.md").is_file()]
    return legal_rows_of(targets, root)


def lint_knowledge(root: Path, today: date) -> list[CheckResult]:
    root = Path(root)
    kdir = root / "knowledge"
    if not kdir.is_dir():
        return [_result("knowledge.dir", CheckStatus.ERROR, "knowledge/ directory not found", str(kdir))]
    results: list[CheckResult] = []
    for name in LAYER_FILES:
        path = kdir / f"{name}.md"
        if not path.is_file():
            results.append(_result("knowledge.file", CheckStatus.SKIPPED, f"{name}.md not present", str(path)))
            continue
        art = parse_artifact(path)
        if isinstance(art, CheckResult):
            results.append(art)
            continue
        results += validate_metadata(art)
        results += required_sections(art, TEMPLATE_SECTIONS[name])
    results += check_unique_ids(kdir)
    results += check_dead_refs(kdir, [root / d for d in REFERENCE_DIRS])
    results += check_duplicate_terms(kdir)
    results += check_sources(kdir)
    results += check_review_due(kdir, today)
    results += check_orphans(kdir)
    results += check_goal_use(kdir)
    results += check_goal_problem(kdir)
    results += check_exclusions(kdir)
    results += check_first_version(kdir)
    from .states import check_states  # states imports this module
    results += check_states(kdir / "domain.md")
    from .standards import check_standards_coverage
    results += check_standards_coverage(kdir / "architecture.md")
    from .reference_checks import knowledge_reference_rows  # reference_checks imports this module
    results += knowledge_reference_rows(root)
    results += knowledge_legal_rows(root)
    return results
