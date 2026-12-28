"""Paths and rounds of estimate files. Imports nothing of the package: `knowledge_checks` uses it, and the scripts
behind it run without the libraries that the rest of the estimate modules need."""
from __future__ import annotations

import re
from pathlib import Path

_ROUND_RE = re.compile(r"(estimate|cost-case)-r([1-9][0-9]{0,5})\.md")


def round_of(path: Path) -> int | None:
    """The round in an estimate or cost case file name, else None."""
    match = _ROUND_RE.fullmatch(Path(path).name)
    return int(match.group(2)) if match else None


def is_estimate_path(path: Path) -> bool:
    """True for a file in `knowledge/estimates/<slug>/`."""
    parts = Path(path).parts
    return len(parts) >= 4 and parts[-4] == "knowledge" and parts[-3] == "estimates"


def round_files(folder: Path) -> dict[int, Path]:
    """Estimate files of one folder by round number."""
    folder = Path(folder)
    if not folder.is_dir():
        return {}
    found: dict[int, Path] = {}
    for path in folder.iterdir():
        number = round_of(path)
        if number is not None and path.name.startswith("estimate-") and path.is_file():
            found[number] = path
    return dict(sorted(found.items()))


def newest_round(folder: Path) -> int:
    return max(round_files(folder), default=0)
