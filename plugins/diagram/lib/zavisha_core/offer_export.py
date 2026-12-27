"""The last gate before an offer reaches a client: look at the finished Word file, and write it with the workbook.

`look` builds the file as it will be sent, searches it and records what was looked at in the private file. It leaves no
file. `export_offer` writes `to-send/offer-rN.docx` and `confidential/offer-pricing-rN.xlsx` under
`exports/estimates/offer/<slug>/`, both or none. A doubt refuses or asks; it never passes. No message holds an amount
or a party.
"""
from __future__ import annotations

import datetime as dt
import io
import os
import re
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from .config import project_language
from .estimate_digest import is_frozen, set_meta
from .estimate_export import EXPORTS_REL
from .estimate_rates import load_rates, protected_path
from .estimate_spec import Estimate
from .estimate_tables import write_text
from .export_files import NewFile, clear_excel_properties, mark_draft_excel, write_files
from .i18n import text
from .offer_checks import (NO_LETTERHEAD, PRICING_ID, check_offer, letterhead_state, looked_current, priced,
                           text_digest)
from .offer_docx import build_offer
from .offer_margin import _named, margins
from .offer_paths import offer_files
from .offer_price import OfferPrice, as_prices
from .offer_private import (PRIVATE_REL, Looked, PrivateOffer, load_private, private_digest, private_path,
                            save_private, seal)
from .offer_secrets import _party_words, offer_secrets
from .offer_spec import OFFERS_REL, Offer, load_offer, source_estimate
from .offer_xlsx import build_pricing, check_pricing
from .outgoing_check import Found, Secrets, file_texts, places_code, search, verdict
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded, slugify

EXPORT_ID = "offer.export"
LOOK_ID = "offer.look"
_WORD = "offer-r{number}.docx"
_BOOK = "offer-pricing-r{number}.xlsx"
_SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]*")
_PLACEHOLDER_RE = re.compile(r"\{\{[^{}]*\}\}")
_NONE = "none"
# What can be found only because a secret was learned after the offer was approved. Everything else (an id, a path, a
# placeholder, a part that cannot be read) was there when the file was looked at or means that the file is another one.
_LEARNED = frozenset({"amount", "other-price", "hours", "name", "similar", "other-firm"})
_STOPPING = (CheckStatus.FAILED, CheckStatus.ERROR)


class _Stop(Exception):
    def __init__(self, results: list[CheckResult]) -> None:
        super().__init__("stopped")
        self.results = results


@dataclass
class _Ready:
    """One version, read and priced."""

    root: Path
    offer: Offer
    est: Estimate
    private: PrivateOffer = field(repr=False)
    price: OfferPrice = field(repr=False)
    margins: dict | None = field(repr=False)
    rates: object = field(repr=False)
    own: object = field(repr=False)
    lang: str
    letterhead: Path | None
    digest: str
    checks: list[CheckResult]
    sources: dict[Path, bytes] = field(repr=False)


def _result(check_id: str, status: CheckStatus, message: str, location: object = None) -> CheckResult:
    return CheckResult(check_id, status, message, None if location is None else str(location))


def _stop(check_id: str, message: str, location: object = None, status: CheckStatus = CheckStatus.FAILED,
          before: list[CheckResult] = ()) -> _Stop:
    return _Stop([*before, _result(check_id, status, f"{message}; {_nothing(check_id)}", location)])


def _nothing(check_id: str) -> str:
    return "nothing was recorded" if check_id == LOOK_ID else "nothing was exported"


def _prepare(root: Path, slug: str, number: int | None, check_id: str) -> _Ready:
    if not _SLUG_RE.fullmatch(slug) or slugify(slug) != slug:
        raise _stop(check_id, "not a name of an offer")
    versions = offer_files(root / OFFERS_REL / slug)
    number = max(versions, default=None) if number is None else number
    path = versions.get(number)
    if path is None:
        raise _stop(check_id, f"there is no offer '{slug}'" + (f" of version {number}" if number else ""))
    source = path.read_bytes()
    offer = load_offer(path)
    if isinstance(offer, CheckResult):
        raise _stop(check_id, "the offer cannot be read", path, before=[offer])
    lang = project_language(root)

    frozen = is_frozen(offer.art)
    rows = check_offer(offer.art, root, lang)
    # The search of the finished file looks for the rates itself; a rate added after approval is shown, not refused.
    stopping = [r for r in rows if r.status in _STOPPING and not (frozen and r.check_id == "estimate.no-rates")]
    if stopping:
        raise _stop(check_id, "the checks of the offer did not pass", path, before=stopping)

    private_file = private_path(root, slug, number)
    held = private_file.read_bytes() if private_file.is_file() else None
    private = load_private(root, slug, number)
    if isinstance(private, CheckResult):
        raise _stop(check_id, "the private file cannot be read", private_file, before=[private])
    if private is None or held is None:
        raise _stop(check_id, "the private file of the offer is missing", private_file)
    if not private.prices:
        raise _stop(check_id, "no price is computed yet: compute it first", path)
    est = source_estimate(offer)
    if isinstance(est, CheckResult):
        raise _stop(check_id, "the estimate of the offer cannot be used", path, before=[est])
    sets = load_rates(root)
    if isinstance(sets, CheckResult):
        raise _stop(check_id, "the rates file cannot be read", path, before=[sets])
    own = sets.get(private.settings.cost_set)
    if _named(offer, private) and own is None:
        raise _stop(check_id, "the set with own costs is not in the rates file, so own cost cannot be searched for",
                    path)
    try:
        price = priced(offer, est, private, sets)
        found = margins(offer, est, private, price, own)
    except ValueError as exc:  # the messages of these functions hold no amount
        raise _stop(check_id, f"there is no price: {exc}", path) from None

    letterhead, digest, problem = letterhead_state(root, offer, private)
    if problem:
        raise _stop(check_id, problem, path)
    sources = {path: source, private_file: held, offer.estimate_path: offer.estimate_path.read_bytes()}
    if letterhead is not None:
        sources[letterhead] = letterhead.read_bytes()
    return _Ready(root, offer, est, private, price, found, sets[offer.context["Rate set"].strip().strip("*`").strip()],
                  own, lang, letterhead, digest, rows, sources)


# --- building and searching -----------------------------------------------------------------------------

def _build(ready: _Ready, draft: bool, check_id: str) -> tuple[bytes, tuple[str, ...]]:
    try:
        document, kept = build_offer(ready.offer, ready.est, ready.private, ready.price, ready.lang,
                                     letterhead=ready.letterhead, draft=draft)
        buffer = io.BytesIO()
        document.save(buffer)
    except ValueError as exc:  # a placeholder may hold whatever its writer typed
        said = _PLACEHOLDER_RE.sub("{{...}}", str(exc))
        raise _stop(check_id, f"the Word file cannot be built: {said}", ready.offer.path) from None
    except Exception as exc:
        raise _stop(check_id, f"the Word file cannot be built ({type(exc).__name__})", ready.offer.path,
                    CheckStatus.ERROR) from None
    return buffer.getvalue(), kept


def _secrets(ready: _Ready, kept: tuple[str, ...], check_id: str) -> Secrets:
    found = offer_secrets(ready.root, ready.offer, ready.est, ready.private, ready.price, ready.margins, ready.lang,
                          kept)
    if isinstance(found, CheckResult):
        raise _stop(check_id, "what must not go out cannot be collected", ready.offer.path, CheckStatus.ERROR,
                    before=[found])
    return found


def _search_bytes(ready: _Ready, data: bytes, secrets: Secrets, check_id: str, run: Callable) -> list[Found]:
    """What is found in a Word file that is written beside the private file for this only, and then deleted."""
    guard = protected_path(ready.root, f"{PRIVATE_REL}/~look.docx", run)
    if guard.status is not CheckStatus.PASSED:
        raise _Stop([guard])
    handle, name = tempfile.mkstemp(dir=ready.root / PRIVATE_REL, prefix="~look-", suffix=".docx")
    path = Path(name)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
        return search(file_texts(path), secrets)
    except ValueError as exc:  # `file_texts`: its message names the kind of problem only
        raise _stop(check_id, str(exc), ready.offer.path, CheckStatus.ERROR) from None
    finally:
        path.unlink(missing_ok=True)


def _learned(found: list[Found], ready: _Ready) -> list[Found]:
    """For an approved version that was looked at as it is: a secret learned since then is asked about."""
    if not (is_frozen(ready.offer.art) and looked_current(ready.root, ready.offer, ready.private)):
        return found
    return [replace(f, refused=False) if f.refused and f.kind in _LEARNED else f for f in found]


def _agreed(ready: _Ready, confirm: str | None) -> str:
    """The codes the user gave, and the code kept from the look when nothing has changed since then. It covers the same
    places only."""
    looked = ready.private.looked
    kept = looked.code if looked and looked_current(ready.root, ready.offer, ready.private) else ""
    return f"{confirm or ''} {kept}"


def _masked(results: list[CheckResult], private: PrivateOffer) -> list[CheckResult]:
    """The surroundings of a find may quote the offer: the parties of this offer are blanked."""
    words = set()
    for party in (private.seller, private.client):
        words |= set().union(*_party_words(party))
        for value in (party.name, party.address, party.tax_number, party.contact):
            words |= {value, *re.split(r"[\n,;]", value)}
    words = sorted({w.strip() for w in words if len(w.strip()) > 2}, key=len, reverse=True)
    if not words:
        return results
    # whole words only, so that the code of the places is never broken
    pattern = re.compile(r"(?<![^\W_])(?:%s)(?![^\W_])" % "|".join(
        r"\s+".join(map(re.escape, word.split())) for word in words), re.IGNORECASE)
    return [replace(r, message=pattern.sub("***", r.message)) for r in results]


# --- look -----------------------------------------------------------------------------------------------

def _look(root: Path, slug: str, confirm: str | None, run: Callable) -> list[CheckResult]:
    ready = _prepare(root, slug, None, LOOK_ID)
    offer, private = ready.offer, ready.private
    if is_frozen(offer.art) or str(offer.art.meta.get("status", "")).strip() != "draft":
        raise _stop(LOOK_ID, "the version is approved or sent and is not changed; the export asks for a code itself",
                    offer.path)
    unfinished = [r for r in ready.checks if r.check_id == PRICING_ID and r.status is not CheckStatus.PASSED]
    if unfinished:
        raise _stop(LOOK_ID, "compute the price first", offer.path, before=unfinished)
    data, kept = _build(ready, False, LOOK_ID)
    found = _search_bytes(ready, data, _secrets(ready, kept, LOOK_ID), LOOK_ID, run)
    name = _WORD.format(number=offer.round)
    problems = verdict(found, name, _agreed(ready, confirm), slug)
    if problems:
        return _masked([replace(r, location=f"{name}: {r.location}" if r.location else name) for r in problems],
                       private)

    asked = [f for f in found if not f.refused]
    code = places_code(asked, name, slug) if asked else _NONE
    new = replace(private, looked=Looked(text_digest(offer, ready.root), private_digest(private),
                                         ready.digest or NO_LETTERHEAD, code, dt.date.today()))
    if any(not path.is_file() or path.read_bytes() != held for path, held in ready.sources.items()):
        raise _stop(LOOK_ID, "a file changed while it was looked at; run it again", offer.path)
    private_file = private_path(root, slug, offer.round)
    saved = save_private(root, slug, offer.round, new, run)
    if any(r.status is not CheckStatus.PASSED for r in saved):
        return saved
    try:
        content = set_meta(ready.sources[offer.path].decode("utf-8"), "pricing_seal", f'"{seal(new)}"')
        write_text(offer.path, content)
    except (OSError, ValueError):
        private_file.write_bytes(ready.sources[private_file])
        raise _stop(LOOK_ID, "the offer cannot be written; close the file if it is open", offer.path) from None
    agreed = f", with {len(asked)} place(s) that may stay" if asked else ""
    return [_result(LOOK_ID, CheckStatus.PASSED, f"the finished file was looked at{agreed}", offer.path)]


def look(root: Path, slug: str, *, confirm: str | None = None, run: Callable = run_bounded) -> list[CheckResult]:
    """Search the finished form of the newest draft and record that in its private file. No file is left.

    A place that is refused stops; a place to look at gives a code, and `confirm` is the code the user agreed to."""
    try:
        return _look(Path(root).resolve(), slug, confirm, run)
    except _Stop as exc:
        return exc.results
    except Exception as exc:  # fail closed; the text of the exception may hold an amount
        return [_result(LOOK_ID, CheckStatus.ERROR,
                        f"the look could not finish ({type(exc).__name__}); nothing was recorded")]


# --- export ----------------------------------------------------------------------------------------------

def _workbook(ready: _Ready, draft: bool) -> bytes:
    book = build_pricing(ready.offer, ready.est, ready.private, ready.price, ready.margins, ready.rates, ready.own,
                         ready.lang)
    if draft:
        mark_draft_excel(book, text("offer.xlsx.draft", ready.lang))
    clear_excel_properties(book)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _final_findings(ready: _Ready, run: Callable) -> list[Found] | None:
    """What a draft would hold without its mark; None while something is not filled in."""
    try:
        data, kept = _build(ready, False, EXPORT_ID)
    except _Stop:  # only the build may fail here: a search that cannot be made stops the export
        return None
    return _learned(_search_bytes(ready, data, _secrets(ready, kept, EXPORT_ID), EXPORT_ID, run), ready)


def _together(made: list[Found], final: list[Found] | None) -> list[Found]:
    """The places of the final form, so that one code serves it and the draft, and every place of the draft that the
    final form does not have."""
    if final is None:
        return made

    def key(found: Found) -> tuple[str, str]:
        return found.kind, found.mark or found.around

    left = Counter(map(key, final))
    extra = []
    for each in made:
        if left[key(each)]:
            left[key(each)] -= 1
        else:
            extra.append(each)
    return [*final, *extra]


def _remarks(ready: _Ready) -> list[CheckResult]:
    found = []
    for name, words in (("Offer date", "the offer date is in the past"),
                        ("Valid until", "the date `Valid until` is over")):
        value = ready.offer.context.get(name, "").strip().strip("*`").strip()
        try:
            past = dt.date.fromisoformat(value) < dt.date.today()
        except ValueError:
            continue
        if past:
            found.append(_result(EXPORT_ID, CheckStatus.PASSED, f"{words}; the file is made as asked",
                                 ready.offer.path))
    return found


def _export(root: Path, slug: str, number: int | None, overwrite: bool, confirm: str | None,
            run: Callable) -> list[CheckResult]:
    ready = _prepare(root, slug, number, EXPORT_ID)
    offer = ready.offer
    number = offer.round
    frozen = is_frozen(offer.art)
    draft = str(offer.art.meta.get("status", "")).strip() != "approved" or not frozen
    data, kept = _build(ready, draft, EXPORT_ID)
    secrets = _secrets(ready, kept, EXPORT_ID)
    final = _final_findings(ready, run) if draft else None
    name = _WORD.format(number=number)
    agreed = _agreed(ready, confirm)
    # an approved workbook must give the approved prices; rates changed by hand since then would give others
    same_prices = not frozen or as_prices(ready.price) == ready.private.prices

    prefix = text("offer.draft_prefix", ready.lang) if draft else ""
    base = root / EXPORTS_REL / "offer" / slug
    new = [NewFile(base / "to-send" / f"{prefix}{name}", data)]
    if same_prices:
        new.append(NewFile(base / "confidential" / f"{prefix}{_BOOK.format(number=number)}", _workbook(ready, draft)))

    def check(temporary: Path) -> list[CheckResult]:
        if temporary.suffix == ".xlsx":
            results = check_pricing(temporary, ready.price, ready.margins)
            return [r for r in results if r.status is CheckStatus.PASSED] if all(
                r.status is CheckStatus.PASSED for r in results) else [
                _result(EXPORT_ID, CheckStatus.FAILED, "the workbook does not give the numbers of the program")]
        try:
            texts = file_texts(temporary)
        except ValueError as exc:
            return [_result(EXPORT_ID, CheckStatus.ERROR, str(exc))]
        made = _learned(search(texts, secrets), ready)
        return _masked(verdict(_together(made, final), name, agreed, slug), ready.private)

    results = write_files(root, new, overwrite, check, ready.sources, run)
    if any(r.status is not CheckStatus.PASSED for r in results):
        return results
    if same_prices:
        results[-1] = replace(results[-1], message=f"{results[-1].message}; it is confidential, never attach it")
    else:
        results.append(_result(EXPORT_ID, CheckStatus.UNVERIFIED,
                               "the workbook is not made: the rates changed since the approval, so it would not give "
                               "the prices of the offer", offer.path))
    return results if draft else [*results, *_remarks(ready)]


def export_offer(root: Path, slug: str, number: int | None = None, *, overwrite: bool = False,
                 confirm: str | None = None, run: Callable = run_bounded) -> list[CheckResult]:
    """The Word file of a version and the private workbook, both or none. Without `number` the newest version.

    A version that is not approved gets the prefix and the mark of a draft. `confirm` is the code, or several with
    commas, of the places the user agreed to."""
    try:
        return _export(Path(root).resolve(), slug, number, overwrite, confirm, run)
    except _Stop as exc:
        return exc.results
    except Exception as exc:  # fail closed; the text of the exception may hold an amount
        return [_result(EXPORT_ID, CheckStatus.ERROR,
                        f"the export could not finish ({type(exc).__name__}); nothing was exported")]


__all__ = ["look", "export_offer", "EXPORT_ID", "LOOK_ID"]
