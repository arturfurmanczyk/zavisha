"""Law acts from the two official services: references, state, download and cache.

Only `api.sejm.gov.pl` and `publications.europa.eu` are asked, only over https. What goes out is a checked
act identifier or a few words of a title. The state of an act is asked every time; only the text is cached.
No `LawError` message contains the query or the address.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import urllib.parse
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from . import pii, web_fetch
from .web_address import WebError, check_url

PL_BASE = "https://api.sejm.gov.pl/eli/acts"
EU_RESOURCE = "https://publications.europa.eu/resource/celex/"
EU_SPARQL = "https://publications.europa.eu/webapi/rdf/sparql"
HOSTS = frozenset({"api.sejm.gov.pl", "publications.europa.eu"})
MAX_WORDS = 6
_MAX_WORDS_CHARS = 200
_FIND_LIMIT = 10

_PL_RE = re.compile(r"(?:DU|MP)/[0-9]{4}/[1-9][0-9]{0,4}")
_EU_RE = re.compile(r"[1-9][0-9]{4}[A-Z]{1,2}[0-9]{4}")
_FILE_RE = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9._-]*")
_AMENDING = "Akty zmieniające"

_JSON = "application/json"
_SPARQL_JSON = "application/sparql-results+json"
_EU_ACCEPT = "application/xhtml+xml, text/html"
# The Sejm service answers 406 to a list of types for some PDFs; the type of the answer is checked anyway.
_PL_ACCEPT = "*/*"
_XSD_STRING = "http://www.w3.org/2001/XMLSchema#string"
_EXTENSIONS = {"application/pdf": "pdf", "application/xhtml+xml": "xhtml", "text/html": "html"}
_TYPES = frozenset({_JSON, _SPARQL_JSON, *_EXTENSIONS})


class LawError(Exception):
    """A refused or failed request about a law act. `message` never contains the query."""

    def __init__(self, check_id: str, message: str):
        super().__init__(message)
        self.check_id = check_id
        self.message = message

    def __str__(self) -> str:
        return self.message


@dataclass(frozen=True)
class ActRef:
    kind: str    # "pl" or "eu"
    value: str   # "DU/2014/827" or "32016R0679"


@dataclass(frozen=True)
class Upcoming:
    act: str
    date: str


@dataclass(frozen=True)
class ActState:
    ref: ActRef
    title: str
    in_force: bool
    version: str
    text_url: str
    upcoming: tuple[Upcoming, ...]
    uncorrected: bool = False  # the base act stands in and has corrections this text lacks
    notes: tuple[tuple[str, str], ...] = ()  # (kind, detail): why the text may not be the law of today
    amended: tuple[Upcoming, ...] = ()  # amendments already in force


@dataclass(frozen=True)
class ActText:
    state: ActState
    content_type: str
    body: bytes


def parse_ref(text: str) -> ActRef:
    if isinstance(text, str):
        if _PL_RE.fullmatch(text):
            return ActRef("pl", text)
        if _EU_RE.fullmatch(text):
            return ActRef("eu", text)
    raise LawError("law.act", "not an act identifier; expected DU/<year>/<position>, MP/<year>/<position> "
                              "or a CELEX number such as 32016R0679")


def _checked(ref: ActRef) -> ActRef:
    if parse_ref(ref.value) != ref:
        raise LawError("law.act", "the act identifier does not match its kind")
    return ref


def _official(url: str) -> str:
    """The https form of an address on one of the two services; anything else is refused before connecting."""
    address = check_url(url)
    default_port = 443 if address.scheme == "https" else 80
    if address.host not in HOSTS or address.port != default_port:
        raise WebError("law.host", "the address is not one of the two official services")
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(("https", address.host, parts.path, parts.query, ""))


def fetch(url: str, accept: str, language: str) -> web_fetch.Page:
    """`web_fetch.download` limited to the official hosts; a redirect to http is upgraded to https."""
    try:
        if not url.startswith("https://"):
            raise WebError("law.host", "only https addresses of the official services are accepted")
        return web_fetch.download(_official(url), accept=accept, language=language, types=_TYPES,
                                  rewrite=_official)
    except WebError as exc:
        if exc.check_id == "law.host":
            raise LawError(exc.check_id, exc.message) from None
        raise


def _ask(get, url: str, accept: str, language: str) -> web_fetch.Page:
    try:
        return get(url, accept, language)
    except WebError as exc:
        reason = exc.message if exc.message.startswith("the server answered with status") else "no usable answer"
        raise LawError("law.fetch", f"the official service could not be read: {reason}") from None


def _unreadable() -> LawError:
    return LawError("law.service", "the official service gave an answer that could not be read")


def _ask_json(get, url: str, accept: str, language: str) -> dict:
    page = _ask(get, url, accept, language)
    try:
        data = json.loads(page.body.decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        raise _unreadable() from None
    if not isinstance(data, dict):
        raise _unreadable()
    return data


def _pl_data(ref: ActRef, get) -> dict:
    return _ask_json(get, f"{PL_BASE}/{ref.value}", _JSON, "pl")


def find(words: str, *, get=fetch) -> list[ActState]:
    """Polish acts by words of the title. The results carry no text address: ask `state` for one act."""
    parts = words.split()
    text = " ".join(parts)
    if not parts or len(parts) > MAX_WORDS or len(text) > _MAX_WORDS_CHARS:
        raise LawError("law.words", f"give from 1 to {MAX_WORDS} words of the title")
    if pii.detect(text, [], [], []):
        raise LawError("law.personal-data", "the words look like personal data and were not sent")
    query = urllib.parse.urlencode({"title": text, "limit": _FIND_LIMIT}, quote_via=urllib.parse.quote)
    items = _ask_json(get, f"{PL_BASE}/search?{query}", _JSON, "pl").get("items")
    if not isinstance(items, list):
        raise _unreadable()

    found = []
    for item in items[:_FIND_LIMIT]:
        value = item.get("ELI") if isinstance(item, dict) else None
        if not isinstance(value, str) or not _PL_RE.fullmatch(value):
            continue
        ref = ActRef("pl", value)
        # The search list may not say whether an act is in force; the act itself does.
        data = item if "inForce" in item else _pl_data(ref, get)
        found.append(ActState(ref, str(item.get("title") or ""), data.get("inForce") == "IN_FORCE",
                              str(data.get("changeDate") or ""), "", ()))
    return found


def _later(value, today: date) -> bool:
    try:
        return date.fromisoformat(str(value)[:10]) > today
    except ValueError:
        return False


def _pl_text_url(ref: ActRef, data: dict, amendments: list) -> str:
    """The unified text (`U`); the original (`O`, `H`) only for an act that was never amended."""
    texts = [t for t in data.get("texts") or [] if isinstance(t, dict)]
    for kind in ("U",) if amendments else ("U", "O", "H"):
        for entry in texts:
            name = entry.get("fileName")
            if entry.get("type") == kind and isinstance(name, str) and _FILE_RE.fullmatch(name):
                return f"{PL_BASE}/{ref.value}/text/{kind}/{name}"
    return ""


_PL_MONTHS = ("stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września",
              "października", "listopada", "grudnia")
_PL_DAY_RE = re.compile(rf"(\d{{1,2}})\s+({'|'.join(_PL_MONTHS)})\s+(\d{{4}})")
_BASE_ACT, _LATER = "Tekst jednolity dla aktu", "Nowelizacje po tekście jednolitym"
_REPEALING = "Akty uchylające"


def _staged(comments, today: date) -> bool:
    """The record says in words that a part enters into force after `today`."""
    return any(_later(f"{y}-{_PL_MONTHS.index(m) + 1:02}-{int(d):02}", today)
               for d, m, y in _PL_DAY_RE.findall(str(comments or "")))


def _pl_state(ref: ActRef, today: date, get) -> ActState:
    data = _pl_data(ref, get)
    version = data.get("changeDate")
    references = data.get("references") or {}
    if not isinstance(version, str) or not version or not isinstance(references, dict):
        raise _unreadable()
    lists = [references.get(_AMENDING), references.get(_LATER)]
    for base in references.get(_BASE_ACT) or []:  # an announcement of a consolidated text: its act is amended on
        value = base.get("id") if isinstance(base, dict) else None
        if isinstance(value, str) and _PL_RE.fullmatch(value):
            lists.append((_pl_data(ActRef("pl", value), get).get("references") or {}).get(_AMENDING))
    amendments = [a for entries in lists for a in entries or [] if isinstance(a, dict)]
    found = set()
    for entry in amendments:
        act = entry.get("id") or (entry.get("act") or {}).get("ELI") or ""
        day = str(entry.get("date") or "")[:10]
        if day:
            found.add(Upcoming(str(act), day))
    upcoming = [u for u in found if _later(u.date, today)]
    amended = [u for u in found if not _later(u.date, today)]
    notes = []
    if _later(data.get("entryIntoForce"), today):
        notes.append(("applies-from", str(data["entryIntoForce"])[:10]))
    closing = [str(data[key])[:10] for key in ("repealDate", "expirationDate") if _later(data.get(key), today)]
    closing += [str(e.get("date"))[:10] for e in references.get(_REPEALING) or []
                if isinstance(e, dict) and _later(e.get("date"), today)]
    if closing:
        notes.append(("ends", ", ".join(sorted(set(closing)))))
    if _staged(data.get("comments"), today):
        notes.append(("staged", " ".join(str(data["comments"]).split())[:600]))
    in_force = data.get("inForce") == "IN_FORCE"
    text_url = _pl_text_url(ref, data, amendments)
    if in_force and not text_url:
        raise _no_current_text()
    order = lambda u: (u.date, u.act)  # noqa: E731
    return ActState(ref, str(data.get("title") or ""), in_force, version, text_url,
                    tuple(sorted(upcoming, key=order)), notes=tuple(notes), amended=tuple(sorted(amended, key=order)))


def _no_current_text() -> LawError:
    return LawError("law.current-text", "the current wording of the act was not found")


def _eu_language(lang: str) -> str:
    return "pol" if lang == "pl" else "eng"


def _eu_query(celex: str, language: str) -> str:
    """The act and the consolidated versions that consolidate it. Both are found by an exact value: a filter
    over every work of the service takes longer than the time limit."""
    number = f'"{celex}"^^<{_XSD_STRING}>'
    return (
        "PREFIX cdm:<http://publications.europa.eu/ontology/cdm#> "
        "SELECT ?celex ?force ?end ?start ?title WHERE{"
        f"{{?w cdm:resource_legal_id_celex {number}}}UNION"
        f"{{?b cdm:resource_legal_id_celex {number}.?w cdm:act_consolidated_consolidates_resource_legal ?b}}"
        "?w cdm:resource_legal_id_celex ?celex."
        "OPTIONAL{?w cdm:resource_legal_in-force ?force}"
        "OPTIONAL{?w cdm:resource_legal_date_end-of-validity ?end}"
        "OPTIONAL{?w cdm:resource_legal_date_entry-into-force ?start}"
        "OPTIONAL{?e cdm:expression_belongs_to_work ?w;cdm:expression_uses_language "
        f"<http://publications.europa.eu/resource/authority/language/{language.upper()}>;"
        "cdm:expression_title ?title}}"
    )


def _eu_state(ref: ActRef, lang: str, today: date, get) -> ActState:
    query = urllib.parse.urlencode({"query": _eu_query(ref.value, _eu_language(lang)), "format": _SPARQL_JSON},
                                   quote_via=urllib.parse.quote)
    data = _ask_json(get, f"{EU_SPARQL}?{query}", _SPARQL_JSON, "en")
    try:
        rows = [{key: str(cell["value"]) for key, cell in row.items()} for row in data["results"]["bindings"]]
    except (KeyError, TypeError, AttributeError):
        raise _unreadable() from None

    base = [r for r in rows if r.get("celex") == ref.value]
    if not base:
        raise LawError("law.act", "the act was not found")
    flags = {r["force"].lower() for r in base if "force" in r}
    if not flags:
        raise LawError("law.state", "the service does not say whether the act is in force")
    # The service may list several end dates (an old one next to 9999-12-31): the act ended when all are past.
    ends = [r["end"][:10] for r in base if "end" in r]
    ended = bool(ends) and all(end < today.isoformat() for end in ends)
    in_force = flags <= {"1", "true"} and not ended

    consolidated = re.compile(f"0{ref.value[1:]}-([0-9]{{8}})")
    past, future = [], {}
    for row in rows:
        match = consolidated.fullmatch(row.get("celex", ""))
        if not match:
            continue
        stamp = match.group(1)
        day = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:]}"
        if _later(day, today):
            future[match.group(0)] = day
        else:
            past.append((stamp, match.group(0)))
    version = max(past)[1] if past else ref.value
    upcoming = tuple(Upcoming(act, day) for act, day in sorted(future.items(), key=lambda item: item[1]))
    title = next((r["title"] for r in base if r.get("title")), "")
    # parts of an act often apply later than the act: every date still ahead is told, not guessed per article
    notes = []
    starts = sorted({r["start"][:10] for r in base if "start" in r and _later(r["start"], today)})
    if starts:
        notes.append(("applies-from", ", ".join(starts)))
    closing = sorted({end for end in ends if _later(end, today) and not end.startswith("9999")})
    if closing and not ended:
        notes.append(("ends", ", ".join(closing)))
    # amending acts that entered into force after the day of the consolidated text read are not in it
    read = max(past)[0] if past else "00000000"
    amending = _eu_amendments(ref, get)
    missing = [(act, day) for act, day in amending
               if day.replace("-", "") > read and not _later(day, today)]
    if missing:
        notes.append(("missing-amendments", ", ".join(f"{act} ({day})" for act, day in missing)))
    # an old end date beside 9999-12-31 says nothing by itself; another act that repeals this one does. A repeal of
    # a part only looks the same, so it is a warning for the user, never a refusal
    repealers = _eu_amendments(ref, get, "repeals")
    if repealers and not ended:
        said = ", ".join(sorted({act for act, _ in repealers}))
        passed = sorted({end for end in ends if not _later(end, today)})
        notes.append(("repealed", said + (f"; end of validity {', '.join(passed)}" if passed else "")))
    known = {u.date for u in upcoming}
    upcoming = tuple(sorted((*upcoming, *(Upcoming(act, day) for act, day in amending
                                          if _later(day, today) and day not in known)), key=lambda u: (u.date, u.act)))
    return ActState(ref, title, in_force, version, EU_RESOURCE + version, upcoming, notes=tuple(notes))


def _eu_amendments(ref: ActRef, get, relation: str = "amends") -> list[tuple[str, str]]:
    """(other act, day it entered into force) of every act that `amends` or `repeals` this one."""
    query = ("PREFIX cdm:<http://publications.europa.eu/ontology/cdm#> SELECT DISTINCT ?amender ?day WHERE{"
             f'?b cdm:resource_legal_id_celex "{ref.value}"^^<{_XSD_STRING}>.'
             f"?a cdm:resource_legal_{relation}_resource_legal ?b."
             "?a cdm:resource_legal_id_celex ?amender."
             "?a cdm:resource_legal_date_entry-into-force ?day}")
    address = urllib.parse.urlencode({"query": query, "format": _SPARQL_JSON}, quote_via=urllib.parse.quote)
    data = _ask_json(get, f"{EU_SPARQL}?{address}", _SPARQL_JSON, "en")
    try:
        rows = data["results"]["bindings"]
        return sorted({(str(r["amender"]["value"]), str(r["day"]["value"])[:10]) for r in rows
                       if "amender" in r and "day" in r}, key=lambda pair: (pair[1], pair[0]))
    except (KeyError, TypeError, AttributeError):
        raise _unreadable() from None


def _eu_linked(ref: ActRef, relation: str, get) -> bool:
    """Whether another work `amends` or `corrects` the act."""
    query = ("PREFIX cdm:<http://publications.europa.eu/ontology/cdm#> SELECT ?a WHERE{"
             f'?b cdm:resource_legal_id_celex "{ref.value}"^^<{_XSD_STRING}>.'
             f"?a cdm:resource_legal_{relation}_resource_legal ?b}}LIMIT 1")
    address = urllib.parse.urlencode({"query": query, "format": _SPARQL_JSON}, quote_via=urllib.parse.quote)
    data = _ask_json(get, f"{EU_SPARQL}?{address}", _SPARQL_JSON, "en")
    try:
        return bool(list(data["results"]["bindings"]))
    except (KeyError, TypeError):
        raise _unreadable() from None


def state(ref: ActRef, lang: str, today: date, *, get=fetch) -> ActState:
    _checked(ref)
    if ref.kind == "pl":
        return _pl_state(ref, today, get)
    return _eu_state(ref, lang, today, get)


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=path.parent, suffix=".zavisha-tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _with_missing(current: ActState, body: bytes) -> ActText:
    """A unified PDF carries the date of its text; an amendment that entered into force later is not in it."""
    if current.ref.kind == "pl" and current.amended and "/text/U/" in current.text_url:
        import pymupdf  # only the law scripts carry it
        try:
            with pymupdf.open(stream=body, filetype="pdf") as document:
                stamp = re.search(r"\b20\d\d-\d\d-\d\d\b", document[0].get_text())
        except Exception:  # an unreadable file is refused by the reader of articles
            stamp = None
        missing = [u for u in current.amended if not stamp or u.date > stamp.group(0)]
        if missing:
            detail = ", ".join(f"{u.act} ({u.date})" for u in missing)
            current = replace(current, notes=(*current.notes, ("missing-amendments", detail)))
    return ActText(current, "application/pdf" if current.ref.kind == "pl" else "", body)


def text(root: Path, ref: ActRef, lang: str, today: date, *, get=fetch) -> ActText:
    """The current text of the act. The state is always asked; the text comes from the cache when the
    version (and, for EU acts, the language) is the one already stored."""
    current = state(ref, lang, today, get=get)
    if not current.text_url:
        raise _no_current_text()
    language = "pol" if ref.kind == "pl" else _eu_language(lang)
    folder = Path(root) / ".zavisha" / "cache" / "law" / f"{ref.kind}-{ref.value.replace('/', '_')}"
    stem = re.sub(r"[^A-Za-z0-9.-]", "_", current.version)
    marker = folder / f"{stem}.lang"  # one file per version: the marker says which language it holds
    paths = {mime: folder / f"{stem}.{ext}" for mime, ext in _EXTENSIONS.items()}

    if marker.is_file() and marker.read_bytes() == language.encode("ascii"):
        for mime, path in paths.items():
            if path.is_file():
                body = path.read_bytes()
                return ActText(_with_missing(current, body).state, mime, body)

    accept = _EU_ACCEPT if ref.kind == "eu" else _PL_ACCEPT
    try:
        page = _ask(get, current.text_url, accept, language if ref.kind == "eu" else "pl")
    except LawError as exc:
        # Some consolidations of the publication itself have no text. The base act is the same wording only when
        # no act amends it.
        if ref.kind != "eu" or current.version == ref.value or not exc.message.endswith("status 404") \
                or _eu_linked(ref, "amends", get):
            raise
        current = replace(current, version=ref.value, text_url=EU_RESOURCE + ref.value,
                          uncorrected=_eu_linked(ref, "corrects", get))
        stem, marker = ref.value, folder / f"{ref.value}.lang"
        paths = {mime: folder / f"{stem}.{ext}" for mime, ext in _EXTENSIONS.items()}
        page = _ask(get, current.text_url, accept, language)
    if page.content_type not in paths or not page.body:
        raise _unreadable()
    marker.unlink(missing_ok=True)
    for path in paths.values():
        path.unlink(missing_ok=True)
    _write_atomic(paths[page.content_type], page.body)
    _write_atomic(marker, language.encode("ascii"))
    return ActText(_with_missing(current, page.body).state, page.content_type, page.body)
