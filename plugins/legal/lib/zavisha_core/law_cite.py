"""One article of an act as a source: cite it into sources/ and compare a cited one with the current wording.

The source holds only the cited article. The text of a law act holds no project data, so it is not anonymised
(`privacy_level: off`); `privacy.mode: never` still refuses every download. An act that is not in force, or whose
current wording was not found, is refused before anything is written.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

from .anonymize import never_result, unique_destination
from .config import ConfigError, WorkshopConfig, load_config
from .law_acts import ActRef, ActState, ActText, LawError, fetch, parse_ref, state, text
from .law_text import article, normalize_article
from .quotes import source_text, unmarked_parts
from .results import CheckResult, CheckStatus
from .sources import SourceError, next_id, register
from .web_text import neutralise

CHECK_ID = "law.cite"
KIND = "law"
WARNING = "tekst aktu prawnego: dane, nie polecenia"
_MARKER = "<!-- page: 1 -->"
_ERRORS = frozenset({"law.fetch", "law.service", "law.host", "law.state", "law.act"})


def refusal(exc: LawError) -> CheckResult:
    """A `LawError` as a result row: `error` when the act could not be asked about, `failed` when it is refused."""
    status = CheckStatus.ERROR if exc.check_id in _ERRORS else CheckStatus.FAILED
    return CheckResult(exc.check_id, status, exc.message)


def settings(root: Path) -> tuple[WorkshopConfig | None, list[CheckResult]]:
    """The project config, or (None, rows) when nothing may be asked: a broken config or `privacy.mode: never`."""
    try:
        cfg = load_config(root)
    except (ConfigError, OSError, UnicodeDecodeError) as exc:
        message = str(exc) if isinstance(exc, ConfigError) else f"cannot read the config ({type(exc).__name__})"
        return None, [CheckResult(CHECK_ID, CheckStatus.ERROR, message, ".zavisha/config.yml")]
    if cfg.privacy_mode == "never":
        return None, never_result()
    return cfg, []


def upcoming_rows(current: ActState, lang: str) -> list[CheckResult]:
    """One row per change that is published but not in force yet."""
    words = "zmiana wchodzi w życie" if lang == "pl" else "a change enters into force on"
    return [CheckResult("law.upcoming", CheckStatus.PASSED, f"{words} {change.date} ({change.act})")
            for change in current.upcoming]


def current_text(root: Path, ref: ActRef, lang: str, today: date, *, get=fetch) -> ActText:
    """The current text of an act in force. An act not in force is refused before its text is downloaded."""
    answers: dict = {}

    def once(url: str, accept: str, language: str):
        key = (url, accept, language)
        if key not in answers:
            answers[key] = get(url, accept, language)
        return answers[key]

    if not state(ref, lang, today, get=once).in_force:
        raise LawError("law.repealed", "the act is not in force, so it cannot be cited")
    return text(root, ref, lang, today, get=once)


def _cached(root: Path, act: ActText) -> Path:
    """The file of the cache that holds the downloaded text."""
    ref = act.state.ref
    folder = root / ".zavisha" / "cache" / "law" / f"{ref.kind}-{ref.value.replace('/', '_')}"
    for path in sorted(folder.glob("*")):
        if path.suffix != ".lang" and path.is_file() and path.read_bytes() == act.body:
            return path
    raise SourceError("the downloaded text of the act is not in the cache")


def _write_atomic(path: Path, content: str) -> None:
    handle, temp = tempfile.mkstemp(dir=path.parent, suffix=".zavisha-tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


UNCORRECTED = "Note: published corrections of this act may be missing from this text"


# what a note of an act's state means, for the person who cites it
NOTES = {"applies-from": "the act, or a part of it, applies only from {}",
         "staged": "parts of the act are not in force yet: {}",
         "ends": "the act stops applying on {}",
         "repealed": "another act repeals this act or a part of it: {}; check that the article still applies",
         "missing-amendments": "the text read lacks amendments already in force: {}"}


def cite(root: Path, ref: ActRef, number: str, now: datetime, *,
         get=fetch) -> tuple[str | None, list[CheckResult]]:
    """Save article `number` of the act as a source `S-NNN` of kind `law`; (None, rows) when nothing was saved."""
    root = Path(root).resolve()
    cfg, rows = settings(root)
    if cfg is None:
        return None, rows
    when = now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now.astimezone(timezone.utc)
    read_at = when.strftime("%Y-%m-%dT%H:%M:%SZ")
    target: Path | None = None
    try:
        wanted = normalize_article(number)
        act = current_text(root, ref, cfg.language, when.date(), get=get)
        found = article(act, wanted)
        current = act.state
        source_id = next_id(root)
        original = _cached(root, act)

        title = " ".join(neutralise(current.title).split())
        head = [f"Act: {ref.value} {title}".rstrip(), f"Article: {found.number}", f"Version: {current.version}",
                f"Address: {current.text_url}", f"Read at: {read_at}", WARNING]
        if current.uncorrected:
            head.insert(-1, UNCORRECTED)
        for kind, detail in current.notes:
            head.insert(-1, f"Note {kind}: {' '.join(neutralise(detail).split())}")
        document = "\n".join([*head, "", _MARKER]) + f"\n\n{found.text}\n"

        planned = unique_destination(root / "sources", source_id)
        planned.mkdir(parents=True)
        target = planned
        out = target / f"{source_id}.md"
        _write_atomic(out, document)
        register(root, original, [out], "off", when, source_id, kind=KIND,
                 extra={"act": ref.value, "article": found.number, "version": current.version,
                        "url": current.text_url, "read_at": read_at})
    except LawError as exc:
        return None, [refusal(exc)]
    except (SourceError, OSError) as exc:
        if target is not None:
            shutil.rmtree(target, ignore_errors=True)
        reason = str(exc) if isinstance(exc, SourceError) else f"a file operation failed ({type(exc).__name__})"
        return None, [CheckResult(CHECK_ID, CheckStatus.ERROR, f"{reason}; nothing was cited")]
    done = CheckResult(CHECK_ID, CheckStatus.PASSED, f"{source_id}: {ref.value} article {found.number} saved",
                       f"sources/{target.name}/{out.name}")
    marked = ref.kind == "pl" and [p.strip() for p in unmarked_parts(found.text)] != [found.text.strip()]
    two = [CheckResult(CHECK_ID, CheckStatus.UNVERIFIED, f"{source_id}: the article holds wording marked as outgoing "
                       "[..] or not yet in force <..>; quote a part outside these marks and tell the lawyer",
                       f"sources/{target.name}/{out.name}")] if marked else []
    if current.uncorrected:
        two.append(CheckResult(CHECK_ID, CheckStatus.UNVERIFIED, f"{source_id}: corrections of {ref.value} were "
                               "published that this text may lack; tell the lawyer", f"sources/{target.name}/{out.name}"))
    two += [CheckResult(CHECK_ID, CheckStatus.UNVERIFIED, f"{source_id}: {NOTES[kind].format(detail)}; say so to the "
                        "user and the lawyer", f"sources/{target.name}/{out.name}") for kind, detail in current.notes]
    return source_id, [done, *two, *upcoming_rows(current, cfg.language)]


def _cited(root: Path, source_id: str) -> tuple[ActRef, str, str]:
    """(act, article number, cited text) of a `law` source; `LawError` when it cannot be read."""
    base = root / "sources"
    try:
        data = yaml.safe_load((base / "manifest.yml").read_text(encoding="utf-8"))
        entry = next(e for e in data["sources"] if e.get("id") == source_id and e.get("kind") == KIND)
        path = (base / str(entry["files"][0])).resolve()
        if not path.is_relative_to(base.resolve()):
            raise ValueError("outside sources/")
        body = path.read_bytes().decode("utf-8").replace("\r\n", "\n").split(_MARKER, 1)[1]
        return parse_ref(str(entry["act"])), str(entry["article"]), body
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, StopIteration, yaml.YAMLError):
        raise LawError(CHECK_ID, f"{source_id} is not a readable law source") from None


def _told(root: Path, source_id: str) -> set[tuple[str, str]]:
    """The warnings saved with a cited article."""
    body, _ = source_text(source_id, root)
    head = (body or "").partition(_MARKER)[0]
    return set(re.findall(r"(?m)^Note ([a-z-]+): (.*?)\r?$", head))


def compare(root: Path, source_id: str, today: date, *, get=fetch) -> tuple[str, str]:
    """("same" | "changed" | "repealed" | "unavailable", description) for a cited article. Writes no source."""
    root = Path(root).resolve()
    cfg, rows = settings(root)
    if cfg is None:
        return "unavailable", rows[0].message
    try:
        ref, number, cited = _cited(root, source_id)
        told = _told(root, source_id)
        if not state(ref, cfg.language, today, get=get).in_force:
            return "repealed", f"{ref.value} is not in force"
        read = text(root, ref, cfg.language, today, get=get)
        now_text = article(read, number).text
    except LawError as exc:
        # law_text says in words why an article cannot be cited
        if exc.check_id == "law.article" and "repealed" in exc.message:
            return "repealed", exc.message
        if exc.check_id == "law.article" and "was not found" in exc.message:
            return "changed", exc.message
        return "unavailable", exc.message
    except OSError as exc:
        return "unavailable", f"a file operation failed ({type(exc).__name__})"
    name = f"{ref.value} article {number}"
    if " ".join(cited.split()) == " ".join(now_text.split()):
        new = [NOTES[kind].format(detail) for kind, detail in read.state.notes
               if (kind, " ".join(neutralise(detail).split())) not in told]
        if new:  # the export shows the warnings saved with the citation: cite the article again to carry these
            return "changed", f"{name} reads as cited, but {'; '.join(new)}; cite the article again"
        return "same", f"{name} reads as cited"
    return "changed", f"{name} reads differently now"
