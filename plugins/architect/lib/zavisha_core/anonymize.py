"""Apply a privacy level (off, rules, full) to one text file; shared by the privacy and analyst plugins."""
from __future__ import annotations

import shutil
from pathlib import Path

from .pii import anonymize_text
from .pseudonyms import PseudonymError, PseudonymMap
from .results import CheckResult, CheckStatus

FULL_MESSAGE = "level full is planned in plan 04; set privacy.level to rules in .zavisha/config.yml if acceptable"


def error(message: str, location: str | None = None) -> list[CheckResult]:
    return [CheckResult("privacy.anonymize", CheckStatus.ERROR, message, location)]


def show(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name


def unique_destination(directory: Path, name: str) -> Path:
    """A path in `directory` for `name` that does not exist yet (`a.pdf`, `a-1.pdf`, `a-2.pdf`, ...)."""
    dest, n = directory / name, 1
    stem, suffix = Path(name).stem, Path(name).suffix
    while dest.exists():
        dest, n = directory / f"{stem}-{n}{suffix}", n + 1
    return dest


def quarantine_file(src: Path, root: Path) -> Path:
    """Move `src` into raw/_quarantine/ (copy when it lies outside raw/: never delete a file outside raw/)."""
    qdir = root / "raw" / "_quarantine"
    qdir.mkdir(parents=True, exist_ok=True)
    dest = unique_destination(qdir, src.name)
    try:
        if src.is_relative_to(root / "raw"):
            shutil.move(src, dest)
        else:
            shutil.copy2(src, dest)
    except OSError:
        # e.g. the source is open in another program: the copy may exist but the original could not be removed
        if src.exists():
            dest.unlink(missing_ok=True)
        raise
    return dest


def mask_text(text: str, root: Path, cfg) -> str:
    """Pseudonymise a short string (a file name) with the project's map; findings are not reported."""
    pmap = PseudonymMap.for_project(root)
    pmap.load()
    masked, _ = anonymize_text(text, cfg, pmap)
    pmap.save()
    return masked


def apply_level(src: Path, out: Path, level: str, root: Path, cfg) -> list[CheckResult]:
    """Write the anonymised `src` to `out`. Level full quarantines `src` and fails; off copies unchanged."""
    if level == "full":
        dest = quarantine_file(src, root)
        return [CheckResult("privacy.level", CheckStatus.FAILED, FULL_MESSAGE, show(dest, root))]
    if level == "off":
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out)
        return [CheckResult("privacy.level", CheckStatus.UNVERIFIED, "privacy level off; file copied unchanged",
                            show(out, root))]

    try:
        text = src.read_bytes().decode("utf-8")  # keep line endings as they are
    except UnicodeDecodeError:
        return error("input is not UTF-8 text; convert it first", show(src, root))
    try:
        pmap = PseudonymMap.for_project(root)
        pmap.load()
        masked, results = anonymize_text(text, cfg, pmap)
        pmap.save()
    except PseudonymError as exc:
        return error(str(exc))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(masked, encoding="utf-8", newline="")
    return [CheckResult(r.check_id, r.status, r.message, r.location or show(out, root)) for r in results]
