"""Import raw sources (PDF, Office, images, recordings) as Markdown: convert, anonymise, register in
sources/manifest.yml.

Heavy libraries (PyMuPDF, python-docx, openpyxl, python-pptx, PyAV, faster-whisper) are imported inside the
functions that need them, so this module loads in plugins that do not ship them. Messages never contain file
content.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import yaml

from .anonymize import (apply_level, mask_text, ner_failed_message, never_result, quarantine_file, show,
                        unique_destination)
from .config import ConfigError, load_config
from .media import AUDIO, MEDIA, VIDEO, ModelMissing, Transcriber, convert_media
from .ner import DEFAULT_MODEL_ID, NerUnavailable, SubprocessNer
from .pseudonyms import PseudonymError
from .results import CheckResult, CheckStatus

SUPPORTED = {".pdf", ".docx", ".xlsx", ".pptx", ".png", ".jpg", ".jpeg", ".webp"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
PDF_DPI = 150
_ID_RE = re.compile(r"^S-(\d+)$")


class SourceError(RuntimeError):
    """A source could not be converted or registered."""


def _res(status: CheckStatus, check_id: str, message: str, location: str | None = None) -> CheckResult:
    return CheckResult(check_id, status, message, location)


# --- conversion -----------------------------------------------------------------------------------------------

def _cell(value: object) -> str:
    return ("" if value is None else str(value)).replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def _table(rows: list[list[object]]) -> str:
    rows = [r for r in rows if any(_cell(c) for c in r)]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    lines = []
    for i, row in enumerate(rows):
        cells = [_cell(c) for c in row] + [""] * (width - len(row))
        lines.append("| " + " | ".join(cells) + " |")
        if i == 0:
            lines.append("| " + " | ".join(["---"] * width) + " |")
    return "\n".join(lines)


def _pdf(path: Path, out_dir: Path, written: list[Path], stem: str) -> list[CheckResult]:
    import pymupdf

    doc = pymupdf.open(str(path))
    try:
        if doc.needs_pass:
            raise SourceError("PDF is password-protected")
        if doc.page_count == 0:
            raise SourceError("PDF has no pages (corrupted?)")
        parts, empty = [], 0
        for number, page in enumerate(doc, start=1):
            text = page.get_text("text").strip()
            empty += not text
            png = out_dir / f"{stem}-p{number}.png"
            page.get_pixmap(dpi=PDF_DPI).save(str(png))
            written.append(png)
            parts.append(f"<!-- page: {number} -->\n\n{text}\n\n![page {number}]({quote(png.name)})")
    finally:
        doc.close()
    _write_md(out_dir, stem, "\n\n".join(parts), written)
    if empty:
        return [_res(CheckStatus.UNVERIFIED, "sources.text",
                     f"{empty} of {len(parts)} page(s) have no text layer (scanned?); OCR is not available",
                     path.name)]
    return []


def _docx(path: Path, out_dir: Path, written: list[Path], stem: str) -> list[CheckResult]:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = docx.Document(str(path))
    parts = []
    for child in doc.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            para = Paragraph(child, doc)
            text = para.text.strip()
            if not text:
                continue
            style = para.style.name if para.style is not None else ""
            level = re.match(r"Heading (\d)$", style)
            if style == "Title":
                text = f"# {text}"
            elif level:
                text = f"{'#' * int(level.group(1))} {text}"
            elif style.startswith("List"):
                text = f"- {text}"
            parts.append(text)
        elif tag == "tbl":
            table = _table([[cell.text for cell in row.cells] for row in Table(child, doc).rows])
            if table:
                parts.append(table)
    _write_md(out_dir, stem, "\n\n".join(parts), written)
    return []


def _xlsx(path: Path, out_dir: Path, written: list[Path], stem: str) -> list[CheckResult]:
    import openpyxl

    wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        parts = []
        for ws in wb.worksheets:
            table = _table([list(row) for row in ws.iter_rows(values_only=True)])
            parts.append(f"<!-- sheet: {ws.title} -->\n\n{table}".rstrip())
    finally:
        wb.close()
    _write_md(out_dir, stem, "\n\n".join(parts), written)
    return []


def _pptx(path: Path, out_dir: Path, written: list[Path], stem: str) -> list[CheckResult]:
    import pptx

    prs = pptx.Presentation(str(path))
    parts = []
    for number, slide in enumerate(prs.slides, start=1):
        texts = []
        for shape in slide.shapes:
            if shape.has_text_frame and shape.text_frame.text.strip():
                texts.append(shape.text_frame.text.strip())
            elif getattr(shape, "has_table", False) and shape.has_table:
                texts.append(_table([[cell.text for cell in row.cells] for row in shape.table.rows]))
        parts.append(f"<!-- slide: {number} -->\n\n" + "\n\n".join(texts))
    _write_md(out_dir, stem, "\n\n".join(parts), written)
    return []


def _image(path: Path, out_dir: Path, written: list[Path], stem: str) -> list[CheckResult]:
    with path.open("rb") as f:
        head = f.read(12)
    jpeg = head.startswith(bytes.fromhex("ffd8ff"))
    magic = {".png": head.startswith(bytes.fromhex("89504e470d0a1a0a")), ".jpg": jpeg, ".jpeg": jpeg,
             ".webp": head[:4] == b"RIFF" and head[8:12] == b"WEBP"}
    if not magic[path.suffix.lower()]:
        raise SourceError(f"not a valid {path.suffix.lower()[1:]} image (corrupted?)")
    copy = out_dir / f"{stem}{path.suffix}"
    shutil.copyfile(path, copy)
    written.append(copy)
    _write_md(out_dir, stem, f"![{stem}]({quote(copy.name)})", written)
    return []


def _write_md(out_dir: Path, stem: str, body: str, written: list[Path]) -> None:
    md = out_dir / f"{stem}.md"
    md.write_text(body.rstrip() + "\n", encoding="utf-8", newline="\n")
    written.insert(0, md)


_CONVERTERS = {".pdf": _pdf, ".docx": _docx, ".xlsx": _xlsx, ".pptx": _pptx,
               ".png": _image, ".jpg": _image, ".jpeg": _image, ".webp": _image}


def convert(path: Path, out_dir: Path, stem: str | None = None) -> tuple[list[Path], list[CheckResult]]:
    """Convert one source into `out_dir`: the Markdown file first, then images. Any error: empty list, one error.

    Output files are named after `stem` (default: the source file name without extension).
    """
    path, out_dir = Path(path), Path(out_dir)
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED:
        return [], [_res(CheckStatus.ERROR, "sources.convert",
                         f"unsupported format {suffix or '(no extension)'}; supported: {', '.join(sorted(SUPPORTED))}",
                         path.name)]
    if not path.is_file():
        return [], [_res(CheckStatus.ERROR, "sources.convert", "file not found", path.name)]
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    try:
        results = _CONVERTERS[suffix](path, out_dir, written, stem or path.stem)
    except SourceError as exc:
        message = str(exc)
    except Exception as exc:  # library errors are many and varied; none may escape as a traceback
        message = f"cannot read the file ({type(exc).__name__}): corrupted, password-protected or not a valid {suffix[1:]}"
    else:
        return written, results or [_res(CheckStatus.PASSED, "sources.convert", f"converted to {len(written)} file(s)",
                                         path.name)]
    for p in written:
        p.unlink(missing_ok=True)
    return [], [_res(CheckStatus.ERROR, "sources.convert", message, path.name)]


# --- quarantine and manifest ----------------------------------------------------------------------------------

def quarantine(path: Path, root: Path, reason: str) -> Path:
    """Move `path` to raw/_quarantine/ (never overwriting) and note the reason in raw/_quarantine/README.md."""
    root = Path(root)
    dest = quarantine_file(Path(path), root)
    readme = dest.parent / "README.md"
    header = "# Quarantine\n\nSources that could not be imported. Fix or remove them by hand.\n\n"
    existing = readme.read_text(encoding="utf-8") if readme.is_file() else header
    day = datetime.now(timezone.utc).date().isoformat()
    readme.write_text(existing + f"- `{dest.name}` ({day}): {' '.join(reason.split())}\n", encoding="utf-8")
    return dest


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        return "image"
    if suffix in AUDIO:
        return "audio"
    if suffix in VIDEO:
        return "video"
    return suffix.lstrip(".")


def _load_manifest(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise SourceError("sources/manifest.yml is not valid YAML; fix or remove it") from exc
    entries = (data or {}).get("sources", []) if isinstance(data, dict) or data is None else None
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise SourceError("sources/manifest.yml must hold a `sources:` list of entries")
    return entries


def next_id(root: Path) -> str:
    """The id the next `register` call would use: max existing number + 1 (an id freed by removing the last entry
    can be reused; an id in the middle never is)."""
    return _next_id(_load_manifest(Path(root) / "sources" / "manifest.yml"))


def _next_id(entries: list[dict]) -> str:
    numbers = [int(m.group(1)) for e in entries if (m := _ID_RE.match(str(e.get("id", ""))))]
    return f"S-{max(numbers, default=0) + 1:03d}"


def register(root: Path, original: Path, outputs: list[Path], privacy_level: str, now: datetime,
             source_id: str | None = None, original_name: str | None = None, kind: str | None = None,
             extra: dict | None = None) -> str:
    """Append an entry to sources/manifest.yml (written atomically, last) and return its id (`S-NNN`).

    The id is max+1 over the entries present, unless `source_id` (reserved earlier by `next_id`) is given.
    `original_name` overrides the recorded file name (the import passes a pseudonymised one); `kind` overrides
    the kind derived from the file suffix (tracker-import records `tracker`).
    `extra` fields are added after `files` in the order given; a key colliding with a standard field is rejected.
    """
    if extra:
        for key in extra:
            if key in {"id", "original_name", "sha256", "kind", "date", "privacy_level", "files"}:
                raise SourceError(f"extra manifest field '{key}' collides with a standard field")
    root, original = Path(root), Path(original)
    base = root / "sources"
    manifest = base / "manifest.yml"
    entries = _load_manifest(manifest)
    new_id = source_id or _next_id(entries)
    if any(e.get("id") == new_id for e in entries):
        raise SourceError(f"source id {new_id} is already in sources/manifest.yml")
    files = [p.relative_to(base).as_posix() if Path(p).is_relative_to(base) else Path(p).name for p in outputs]
    entry = {
        "id": new_id,
        "original_name": original_name if original_name is not None else original.name,
        "sha256": _sha256(original),
        "kind": kind if kind is not None else _kind(original),
        "date": now.date().isoformat(),
        "privacy_level": privacy_level,
        "files": files,
    }
    if extra:
        entry.update(extra)
    entries.append(entry)
    base.mkdir(parents=True, exist_ok=True)
    tmp = manifest.with_name("manifest.yml.tmp")
    tmp.write_text(yaml.safe_dump({"sources": entries}, allow_unicode=True, sort_keys=False), encoding="utf-8")
    os.replace(tmp, manifest)
    return new_id


# --- the import run -------------------------------------------------------------------------------------------

def _reject(raw: Path, root: Path, target: Path | None, results: list[CheckResult], reason: str) -> list[CheckResult]:
    """Quarantine `raw`, drop the partial output and report; never raises."""
    if target is not None:
        shutil.rmtree(target, ignore_errors=True)
    try:
        dest = quarantine(raw, root, reason)
    except Exception as exc:  # a locked file (open in Word or Acrobat) must not end in a traceback
        return results + [_res(CheckStatus.ERROR, "sources.quarantine",
                               f"could not move to quarantine: {type(exc).__name__}; close the file and rerun",
                               show(raw, root))]
    failed = any(r.status is CheckStatus.FAILED for r in results)
    return results + [_res(CheckStatus.FAILED if failed else CheckStatus.ERROR, "sources.quarantine",
                           "source moved to raw/_quarantine/ and nothing was written to sources/", show(dest, root))]


MEDIA_NEEDS_SCRIPT = "audio and video are imported with media_import.py"


OFFERS_REFUSED = ("raw/offers/ holds offers of firms and sources/ is in git: use /estimate:compare-offers; "
                  "the file was left where it is")


def _is_offer(raw: Path, root: Path) -> bool:
    """True when the file is in raw/offers/ as given or once its links are followed, in any letter case."""
    given = Path(os.path.abspath(raw)), Path(os.path.abspath(root))
    for path, base in (given, (Path(raw).resolve(), Path(root).resolve())):
        parts = [p.casefold() for p in path.parts]
        head = [p.casefold() for p in base.parts] + ["raw", "offers"]
        if parts[:len(head)] == head and len(parts) > len(head):
            return True
    return False


def import_source(raw: Path, root: Path, images_reviewed: bool = False, now: datetime | None = None,
                  transcriber: Transcriber | None = None, slides: bool = True, allow_download: bool = False,
                  ner_factory=SubprocessNer) -> list[CheckResult]:
    """Convert `raw` into sources/, anonymise the text by the project's privacy level and register it.

    A file in raw/offers/ is refused before anything else and stays there: it is not quarantined either.

    Level off copies unchanged under the raw file name. Level rules anonymises with the vendored detector and
    names everything by source id (sources/S-NNN/S-NNN.md, S-NNN-pN.png), and the manifest keeps the original
    file name pseudonymised, so no file name carries a person's name. Level full adds local NER (GLiNER2) to the
    rules, also on the original file name kept in the manifest; when NER is unavailable the original is
    quarantined (checked before any conversion) and the run fails, and the converted copy is deleted, not
    quarantined. `allow_download` lets NER download its model (only after the user agreed to the name and size);
    it is about NER only, the Whisper model has its own consent. Images and PDF page renders may show sensitive data
    that no text rule can mask: with a level other than off they are copied only when the human confirmed with
    `images_reviewed`. Any failed step quarantines the original and leaves sources/ without a partial entry.

    Recordings (and, when a `transcriber` is given, any file that is not a document or image) go through
    `convert_media` with the config language; slide frames are images and follow the same review rule. A
    recording without a `transcriber` is an `error` and stays in the raw folder (media_import.py brings the
    transcriber). Two failures leave the recording in place instead of quarantining it: a transcriber error on a
    readable file (`sources.transcript` `error`), slide frames that could not be written (`sources.frames`
    `error`: full disk, locked folder, out of memory) and `ModelMissing`, which propagates to the caller.
    """
    if _is_offer(raw, root):  # before anything: an offer is neither converted nor moved
        return [_res(CheckStatus.ERROR, "sources.import", OFFERS_REFUSED, "raw/offers/")]
    root, raw = Path(root).resolve(), Path(raw).resolve()
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        return [_res(CheckStatus.ERROR, "sources.import", str(exc), ".zavisha/config.yml")]
    if cfg.privacy_mode == "never":
        return never_result(show(raw, root))
    if not raw.is_file():
        return [_res(CheckStatus.ERROR, "sources.import", "input file not found", show(raw, root))]
    suffix = raw.suffix.lower()
    recording = suffix in MEDIA or (transcriber is not None and suffix not in SUPPORTED)
    if recording and transcriber is None:
        return [_res(CheckStatus.ERROR, "sources.import",
                     f"{MEDIA_NEEDS_SCRIPT}; the file was left in raw/", show(raw, root))]
    level = cfg.privacy_level

    ner = None
    if level == "full":
        # Masking the file name is the first real NER call and so the availability check: it runs before any
        # conversion or transcription, so an unavailable NER quarantines the source up front (no extra probe call).
        ner = ner_factory(DEFAULT_MODEL_ID, allow_download)

    # A broken manifest or pseudonym map is the project's problem, not the source's: report, never quarantine.
    try:
        source_id = next_id(root)  # reserved now so file names are known; recorded in the manifest last
        original_name = raw.name if level == "off" else mask_text(raw.name, root, cfg, ner)
    except NerUnavailable as exc:
        return _reject(raw, root, None, [_res(CheckStatus.FAILED, "privacy.level",
                                              ner_failed_message(exc.message(), exc.size_mb), show(raw, root))],
                       "local NER is unavailable")
    except (SourceError, PseudonymError, OSError) as exc:
        reason = str(exc) if not isinstance(exc, OSError) else f"cannot read project files ({type(exc).__name__})"
        return [_res(CheckStatus.ERROR, "sources.import", f"{reason}; the source was left in raw/", show(raw, root))]
    stem = raw.stem if level == "off" else source_id
    work = root / "raw" / "_work" / raw.stem
    target: Path | None = None
    try:
        shutil.rmtree(work, ignore_errors=True)
        if recording:
            outputs, results = convert_media(raw, work, stem, transcriber, cfg.language, slides)
        else:
            outputs, results = convert(raw, work, stem)
        errors = [r for r in results if r.status is CheckStatus.ERROR]
        if errors and all(r.check_id in ("sources.transcript", "sources.frames") for r in errors):
            # the recording is readable; transcription or writing frames failed: keep it in place for a rerun
            return results + [_res(CheckStatus.ERROR, "sources.import",
                                   "nothing was written to sources/; the recording was left in raw/",
                                   show(raw, root))]
        if errors:
            return _reject(raw, root, None, results, errors[0].message)

        target = unique_destination(root / "sources", stem)
        target.mkdir(parents=True)
        copied, withheld = [], 0
        for item in outputs:
            dest = target / item.name
            if item.suffix.lower() == ".md":
                step = apply_level(item, dest, level, root, cfg, allow_download, ner_factory, quarantine=False)
                results += step
                if any(r.status in (CheckStatus.ERROR, CheckStatus.FAILED) for r in step):
                    return _reject(raw, root, target, results, "anonymisation failed")
            elif level == "off" or images_reviewed:
                shutil.copyfile(item, dest)
            else:
                withheld += 1
                continue
            copied.append(dest)
        if withheld:
            results.append(_res(CheckStatus.UNVERIFIED, "sources.image",
                                f"{withheld} image file(s) not copied to sources/: images can show sensitive data "
                                "that text rules cannot mask; the human reviews them, then reruns with "
                                "--images-reviewed", show(target, root)))
        register(root, raw, copied, level, now or datetime.now(), source_id, original_name)
        results.append(_res(CheckStatus.PASSED, "sources.import", f"{source_id} imported: {len(copied)} file(s)",
                            show(target, root)))
        return results
    except ModelMissing:
        if target is not None:
            shutil.rmtree(target, ignore_errors=True)
        raise  # not the recording's fault: the caller reports it and the file stays in place
    except Exception as exc:  # whatever fails, the original is quarantined and sources/ gets no partial entry
        reason = str(exc) if isinstance(exc, SourceError) else f"import failed ({type(exc).__name__})"
        return _reject(raw, root, target, [_res(CheckStatus.ERROR, "sources.import", reason, show(raw, root))], reason)
    finally:
        shutil.rmtree(work, ignore_errors=True)
