"""Apply a privacy level (off, rules, full) to one text file; shared by the privacy and analyst plugins."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .config import ConfigError, load_config
from .ner import DEFAULT_MODEL_ID, GLINER2_MODEL_SIZE_MB as NER_SIZE_MB, NerUnavailable, SubprocessNer
from .pii import anonymize_text
from .pseudonyms import PseudonymError, PseudonymMap
from .results import CheckResult, CheckStatus

LEVEL_STRENGTH = {"off": 0, "rules": 1, "full": 2}
NEVER_MESSAGE = ("privacy.mode is never in .zavisha/config.yml: sources are not imported or anonymised by the "
                 "workshop; nothing was read")
OFFERS_REFUSED = ("raw/offers/ holds offers of firms and sources/ is in git: use /estimate:compare-offers; "
                  "the file was left where it is")


def never_result(location: str | None = None) -> list[CheckResult]:
    return [CheckResult("privacy.mode", CheckStatus.ERROR, NEVER_MESSAGE, location)]


def is_offer(raw: Path, root: Path) -> bool:
    """True when the file is in raw/offers/ as given or once its links are followed, in any letter case."""
    given = Path(os.path.abspath(raw)), Path(os.path.abspath(root))
    for path, base in (given, (Path(raw).resolve(), Path(root).resolve())):
        parts = [p.casefold() for p in path.parts]
        head = [p.casefold() for p in base.parts] + ["raw", "offers"]
        if parts[:len(head)] == head and len(parts) > len(head):
            return True
    return False


def _git_leaves_out(out: Path, root: Path) -> bool:
    """True only when `out` (resolved, like `root`) is outside sources/ and git is sure to leave it out."""
    from .estimate_rates import protected_path  # imported here: most callers of this module never ask git

    if not out.is_relative_to(root):
        return False
    relative = out.relative_to(root)
    if not relative.parts or relative.parts[0].casefold() == "sources":
        return False
    return protected_path(root, relative.as_posix()).status is CheckStatus.PASSED


def weaker_level(asked: str | None, configured: str) -> str | None:
    """Refusal message when `asked` is weaker than the project's `configured` level (off < rules < full)."""
    if asked is None or LEVEL_STRENGTH.get(asked, -1) >= LEVEL_STRENGTH.get(configured, 0):
        return None
    return (f"level '{asked}' is weaker than the project's privacy.level '{configured}'; refused. "
            "Change privacy.level in .zavisha/config.yml if the project really needs it")


def run(src: Path, out: Path, level: str | None, root: Path, allow_download: bool = False,
        ner_factory=SubprocessNer) -> list[CheckResult]:
    """Anonymise one file at `level` (default: the project's privacy.level), never weaker than that level.

    `privacy.mode: never` is an error before the file is touched. Level full needs the local NER model;
    `allow_download` is passed only after the user agreed to the model name and size.

    A file in raw/offers/ is written only where git is sure not to take it, and never into sources/."""
    given = Path(src), Path(root)  # before the links are followed
    root = Path(root).resolve()
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        return error(str(exc), ".zavisha/config.yml")
    src, out = Path(src).resolve(), Path(out).resolve()
    if cfg.privacy_mode == "never":
        return never_result(show(src, root))
    if is_offer(*given) and not _git_leaves_out(out, root):
        return error(OFFERS_REFUSED, "raw/offers/")
    refused = weaker_level(level, cfg.privacy_level)
    if refused:
        return [CheckResult("privacy.level", CheckStatus.ERROR, refused, show(src, root))]
    level = level or cfg.privacy_level
    if not src.is_file():
        return error("input file not found", show(src, root))
    if out == src:
        return error("the output file must not be the input file", show(src, root))
    try:
        return apply_level(src, out, level, root, cfg, allow_download, ner_factory)
    except OSError as exc:
        return error(f"file operation failed: {exc.strerror or type(exc).__name__}", show(out, root))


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


def mask_text(text: str, root: Path, cfg, ner=None) -> str:
    """Pseudonymise a short string (a file name) with the project's map; findings are not reported.

    With `ner` (level full) the NER masks it too; `NerUnavailable` propagates."""
    pmap = PseudonymMap.for_project(root)
    pmap.load()
    masked, _ = anonymize_text(text, cfg, pmap, ner)
    pmap.save()
    return masked


def apply_level(src: Path, out: Path, level: str, root: Path, cfg, allow_download: bool = False,
                ner_factory=SubprocessNer, quarantine: bool = True) -> list[CheckResult]:
    """Write the anonymised `src` to `out`. Level off copies unchanged; level full adds local NER to the rules
    and, when NER is unavailable, fails and (with `quarantine`) moves `src` to the quarantine, never falling
    back to rules. `allow_download` lets NER download its model (after the user agreed to name and size);
    a caller that owns a derived copy of the source passes `quarantine=False` and deletes the copy itself."""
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
        if level == "full":
            try:
                masked, results = anonymize_text(text, cfg, pmap, ner_factory(DEFAULT_MODEL_ID, allow_download))
            except NerUnavailable as exc:
                return ner_failed(src, root, exc.message(), exc.size_mb, quarantine)
            except PseudonymError:
                raise  # a key or map problem, reported like at rules
            except Exception as exc:  # noqa: BLE001 - fail closed: no NER result, no output
                return ner_failed(src, root, f"the NER step failed ({type(exc).__name__}); nothing was written",
                                  NER_SIZE_MB, quarantine)
        else:
            masked, results = anonymize_text(text, cfg, pmap)
        pmap.save()
    except PseudonymError as exc:
        return error(str(exc))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(masked, encoding="utf-8", newline="")
    return [CheckResult(r.check_id, r.status, r.message, r.location or show(out, root)) for r in results]


def ner_failed_message(message: str, size_mb: int) -> str:
    return (f"level full needs local NER, which is unavailable: {message} (model size about {size_mb} MB). "
            "Nothing was written; only the user may choose level rules for this run instead")


def ner_failed(src: Path, root: Path, message: str, size_mb: int, quarantine: bool = True) -> list[CheckResult]:
    location = show(quarantine_file(src, root), root) if quarantine else show(src, root)
    return [CheckResult("privacy.level", CheckStatus.FAILED, ner_failed_message(message, size_mb), location)]
