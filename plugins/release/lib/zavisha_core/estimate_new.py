"""Create the estimate and the cost case files from their templates."""
from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from .analysis_spec import REVIEW_DAYS, _add_to_index, _ensure_knowledge_file, _read, _set_meta, _write
from .artifact import SECTION_RE
from .config import project_language
from .estimate_spec import (BASIS_FIELDS, BASIS_VALUES, CONTEXT_FIELDS, DEFAULT_RUNNING_YEARS, ESTIMATE_ARTIFACTS,
                            PAST_WORK, PRIVATE_CALCULATION, ROUND_SECTIONS, Estimate, format_number, load_estimate,
                            round_files)
from .i18n import localize_template
from .results import CheckResult, CheckStatus
from .spec_engine import slugify

_CURRENCY_RE = re.compile(r"[A-Z]{3}")
_COMMIT_RE = re.compile(r"none|[0-9a-f]{4,40}")
# Used when there is no knowledge template folder: the estimate plugin ships none. The texts are those of the
# other plugins' index.md, so `localize_template` has their translations.
_INDEX = """# Knowledge index

One line per knowledge file: what it holds and who owns it. Agents may propose entries; a human approves them.

| File | Layer | What it holds | Owner |
|------|-------|---------------|-------|
"""


def _refused(check_id: str, message: str, path: Path) -> tuple[Path, list[CheckResult]]:
    return path, [CheckResult(check_id, CheckStatus.FAILED, message, str(path))]


def _cell(value: object) -> str:
    """A user's value as one table cell: `|` escaped, line breaks replaced by a space."""
    text = format_number(value) if isinstance(value, Decimal) else str(value)
    return " ".join(text.splitlines()).replace("|", "\\|")


def _without_sections(text: str, sections: tuple[str, ...]) -> str:
    """`text` without each of `sections`: from its marker up to the next marker or the end."""
    kept: list[str] = []
    skipping = False
    for line in text.splitlines(keepends=True):
        marker = SECTION_RE.search(line)
        if marker:
            skipping = marker.group(1) in sections
        if not skipping:
            kept.append(line)
    return "".join(kept)


def _fill_context(text: str, values: dict[str, str]) -> str:
    for field in CONTEXT_FIELDS:
        row = f"| {field} | {values[field]} |"
        text = re.sub(rf"(?m)^\| {re.escape(field)} \|.*$", lambda _m, r=row: r, text, count=1)
    return text


def _add_basis(text: str, values: tuple[str, ...]) -> str:
    """`text` with the rows of BASIS_FIELDS after the `Rate set` row."""
    rows = "".join(f"\n| {field} | {_cell(value)} |" for field, value in zip(BASIS_FIELDS, values))
    return re.sub(r"(?m)^\| Rate set \|.*$", lambda m: m.group(0) + rows, text, count=1)


def _prepare(root: Path, type_name: str, templates_dir: Path, now: date, drop: tuple[str, ...]) -> str | None:
    """The localised template with its dates set and the `drop` sections left out; None when it is not there."""
    template = templates_dir / f"{type_name}.md"
    if not template.is_file():
        return None
    text = localize_template(_without_sections(_read(template), drop), project_language(root))
    return _set_meta(text, {"date": now.isoformat(), "review_by": (now + timedelta(days=REVIEW_DAYS)).isoformat()})


def _save(root: Path, path: Path, text: str, type_name: str, check_id: str, templates_dir: Path, now: date,
          knowledge_templates: Path | None) -> tuple[Path, list[CheckResult]]:
    """Write the file and list it in knowledge/index.md, which is created first when it is missing."""
    source = Path(knowledge_templates) if knowledge_templates else templates_dir.parent / "knowledge"
    index = root / "knowledge" / "index.md"
    if knowledge_templates is None and not index.is_file() and not (source / "index.md").is_file():
        _write(index, localize_template(_INDEX, project_language(root)))
        results = [CheckResult("analysis.knowledge", CheckStatus.PASSED, "created knowledge/index.md", str(index))]
    else:
        results = _ensure_knowledge_file(root, "index.md", source, now)
    if any(r.status is CheckStatus.FAILED for r in results):
        return path, results
    rel = path.relative_to(root / "knowledge").as_posix()
    _write(path, text)
    results.append(CheckResult(check_id, CheckStatus.PASSED, f"created knowledge/{rel}", str(path)))
    results.append(_add_to_index(root / "knowledge" / "index.md", rel, ESTIMATE_ARTIFACTS[type_name].layer, type_name))
    return path, results


def create_estimate(root: Path, slug: str, templates_dir: Path, now: date, *, estimated: str, currency: str,
                    amounts: str = "net", running_years: int = DEFAULT_RUNNING_YEARS, hours_per_day: int = 8,
                    way_of_working: str = "", basis: str = "", covered: str = "", last_commit: str = "",
                    knowledge_templates: Path | None = None) -> tuple[Path, list[CheckResult]]:
    """Create round 1 of an estimate with its context filled in. Refused when any round of the slug exists."""
    root, templates_dir = Path(root), Path(templates_dir)
    name = slugify(slug)
    if not name:
        return _refused("estimate.create", f"'{slug}' gives an empty slug", root)
    if name == "work-log":  # `exports/estimates/work-log/` holds the reports of the work logs
        return _refused("estimate.create", "this name is taken by the work reports", root)
    if name == "rfp":  # `exports/estimates/rfp/` holds the files of the requests for proposal
        return _refused("estimate.create", "this name is taken by the requests for proposal", root)
    if name == "offer":  # `exports/estimates/offer/` holds the files of the offers to clients
        return _refused("estimate.create", "this name is taken by the offers", root)
    path = root / "knowledge" / ESTIMATE_ARTIFACTS["estimate"].path_pattern.format(slug=name, round=1)
    if not _CURRENCY_RE.fullmatch(currency):
        return _refused("estimate.create", f"currency '{currency}' is not three capital letters", path)
    if basis and basis not in BASIS_VALUES:
        return _refused("estimate.create", f"basis '{basis}' must be one of {' | '.join(BASIS_VALUES)}", path)
    if basis == PAST_WORK and not covered.strip():
        return _refused("estimate.create", "an estimate of past work must say what is covered", path)
    if last_commit and not _COMMIT_RE.fullmatch(last_commit):
        return _refused("estimate.create", f"last commit '{last_commit}' must be 'none' or 4 to 40 of 0-9 and a-f",
                        path)
    if round_files(path.parent) or path.exists():
        return _refused("estimate.create", f"an estimate '{name}' already exists; refusing to overwrite", path)
    text = _prepare(root, "estimate", templates_dir, now, ROUND_SECTIONS["estimate"])
    if text is None:
        return _refused("estimate.create", "template estimate.md not found", path)
    values = (estimated, 1, currency, amounts, running_years, hours_per_day, way_of_working, "")
    text = _fill_context(text, {field: _cell(value) for field, value in zip(CONTEXT_FIELDS, values)})
    if basis == PAST_WORK:
        text = _add_basis(text, (basis, covered, last_commit or "none"))
    return _save(root, path, text, "estimate", "estimate.create", templates_dir, now, knowledge_templates)


def create_cost_case(root: Path, slug: str, round_number: int, templates_dir: Path, now: date,
                     knowledge_templates: Path | None = None) -> tuple[Path, list[CheckResult]]:
    """Create the cost case of one estimate round. Refused without that estimate or over an existing file."""
    root, templates_dir = Path(root), Path(templates_dir)
    name = slugify(slug)
    if not name:
        return _refused("cost-case.create", f"'{slug}' gives an empty slug", root)
    kdir = root / "knowledge"
    estimate = kdir / ESTIMATE_ARTIFACTS["estimate"].path_pattern.format(slug=name, round=round_number)
    path = kdir / ESTIMATE_ARTIFACTS["cost-case"].path_pattern.format(slug=name, round=round_number)
    if not estimate.is_file():
        return _refused("cost-case.create", f"there is no estimate round {round_number} of '{name}'", estimate)
    loaded = load_estimate(estimate)
    if isinstance(loaded, Estimate) and loaded.past_work:
        return _refused("cost-case.create", PRIVATE_CALCULATION, path)
    if path.exists():
        return _refused("cost-case.create", f"{path.name} already exists; refusing to overwrite", path)
    drop = () if round_number >= 2 else ROUND_SECTIONS["cost-case"]
    text = _prepare(root, "cost-case", templates_dir, now, drop)
    if text is None:
        return _refused("cost-case.create", "template cost-case.md not found", path)
    text = _set_meta(text, {"estimate": estimate.name})
    return _save(root, path, text, "cost-case", "cost-case.create", templates_dir, now, knowledge_templates)
