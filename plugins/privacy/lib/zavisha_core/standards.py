"""Coverage of the organisation's quality standards: `knowledge/architecture.md`, section `standards`.

A standard may carry a `Quality` column with a quality characteristic of ISO/IEC 25010 (the same names as
the `Category` of a non-functional requirement). `knowledge.standards-coverage` lists the characteristics no
standard covers yet, once for the whole project, instead of asking about them in every specification. It is
`unverified`, never `failed`: an uncovered characteristic may simply not matter here, and only a human says
so. A table without the `Quality` column (template before 0.3.1) is `skipped`.
"""
from __future__ import annotations

import re
from pathlib import Path

from .knowledge_checks import is_placeholder, table_rows
from .results import CheckResult, CheckStatus

# Each characteristic of ISO/IEC 25010:2023 with the names accepted for it (2011 names, Polish names).
CHARACTERISTICS: dict[str, tuple[str, ...]] = {
    "performance efficiency": ("performance", "wydajność"),
    "compatibility": ("kompatybilność",),
    "interaction capability": ("usability", "użyteczność", "zdolność interakcji"),
    "reliability": ("niezawodność",),
    "security": ("bezpieczeństwo",),
    "maintainability": ("utrzymywalność",),
    "flexibility": ("portability", "przenośność", "elastyczność"),
    "safety": ("bezpieczeństwo użytkowania",),
}
_CANONICAL = {name: key for key, names in CHARACTERISTICS.items() for name in (key, *names)}


def _col(row, name: str) -> str:
    header = [h.strip().lower() for h in (row.header or [])]
    i = header.index(name) if name in header else -1
    return row.cells[i].strip() if 0 <= i < len(row.cells) else ""


def check_standards_coverage(architecture: Path) -> list[CheckResult]:
    path = Path(architecture)
    rows = [r for r in table_rows(path, "standards") if not is_placeholder(r)] if path.is_file() else []
    every = table_rows(path, "standards") if path.is_file() else []
    if not every or "quality" not in [h.strip().lower() for h in (every[0].header or [])]:
        return [CheckResult("knowledge.standards-coverage", CheckStatus.SKIPPED,
                            "the standards table has no 'Quality' column (template before 0.3.1)", str(path))]
    if not [r for r in rows if _col(r, "quality")]:
        return [CheckResult("knowledge.standards-coverage", CheckStatus.SKIPPED,
                            "no standard names a quality characteristic yet", str(path))]
    covered: set[str] = set()
    results: list[CheckResult] = []
    for row in rows:
        values = [v.strip().lower() for v in re.split(r"[,;]", re.sub(r"[*`]", "", _col(row, "quality")))]
        for value in [v for v in values if v]:
            if value in _CANONICAL:
                covered.add(_CANONICAL[value])
            elif not re.fullmatch(r"other:\s*\S.*", value):
                results.append(CheckResult("knowledge.standards-coverage", CheckStatus.UNVERIFIED,
                                           f"{row.cells[0].strip()}: Quality '{value}' is not a characteristic of "
                                           "ISO/IEC 25010; use one or write 'other: <name>'",
                                           f"{row.path}:{row.line}"))
    missing = [key for key in CHARACTERISTICS if key not in covered]
    if missing:
        results.append(CheckResult("knowledge.standards-coverage", CheckStatus.UNVERIFIED,
                                   f"no organisational standard covers: {', '.join(missing)}; ask who owns these "
                                   "or record that they do not apply", str(path)))
    return results or [CheckResult("knowledge.standards-coverage", CheckStatus.PASSED,
                                   "every quality characteristic has a standard", str(path))]
