"""Paths and versions of offer files. Imports nothing of the package, like `rfp_paths`: `knowledge_checks` uses it,
and `offer_spec` imports `knowledge_checks`."""
from __future__ import annotations

import re
from pathlib import Path

_ROUND_RE = re.compile(r"offer-r([1-9][0-9]{0,5})\.md")


def offer_round(path: Path) -> int | None:
    """The version number in an offer file name, else None."""
    match = _ROUND_RE.fullmatch(Path(path).name)
    return int(match.group(1)) if match else None


def is_offer_path(path: Path) -> bool:
    """True for `knowledge/offers/<slug>/offer-rN.md`."""
    parts = Path(path).parts
    return (len(parts) >= 4 and parts[-4] == "knowledge" and parts[-3] == "offers"
            and offer_round(path) is not None)


def offer_files(folder: Path) -> dict[int, Path]:
    """Offer files of one folder by version number."""
    folder = Path(folder)
    if not folder.is_dir():
        return {}
    found: dict[int, Path] = {}
    for path in folder.iterdir():
        number = offer_round(path)
        if number is not None and path.is_file():
            found[number] = path
    return dict(sorted(found.items()))
