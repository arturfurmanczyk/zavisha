"""Write the Word request and the offer form of one round to `exports/estimates/rfp/<slug>/to-send/`, both or none.

Each finished file is searched for what must not go out: the secrets of the project, and the name and price of every
firm that has sent an offer. No rate, price or name of a firm goes into a message of this module.
"""
from __future__ import annotations

import io
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from .config import project_language
from .estimate_export import _DEFAULT_DRAFT_PREFIX, _DRAFT_PREFIX, EXPORTS_REL
from .export_files import NewFile, write_files
from .legal_brief import Term
from .outgoing_check import file_texts, project_secrets, search, verdict
from .results import CheckResult, CheckStatus
from .rfp_checks import check_request
from .rfp_docx import _build as build_document
from .rfp_form import _build as build_form
from .rfp_offers import known_names, known_prices
from .rfp_spec import form_code, load_request, request_files
from .spec_engine import run_bounded, slugify

EXPORT_ID = "rfp.export"
_OUTWARD = ("REQ", "NFR", "PART", "TQ")   # the only ids a firm may read
_NAMES = {".docx": "rfp-r{round}.docx", ".xlsx": "offer-form-r{round}.xlsx"}
_SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]*")


def _stop(status: CheckStatus, message: str, location: object = None) -> list[CheckResult]:
    return [CheckResult(EXPORT_ID, status, f"{message}; nothing was exported",
                        None if location is None else str(location))]


def _bytes(built) -> bytes:
    buffer = io.BytesIO()
    built.save(buffer)
    return buffer.getvalue()


def export_request(root: Path, slug: str, round_number: int, overwrite: bool = False, confirm: str | None = None,
                   run: Callable = run_bounded) -> list[CheckResult]:
    """The request and the form of one round, both or none.

    A draft is written under a name and with a mark that say so. A place that is refused stops the export; a place to
    look at gives a code per file, and `confirm` holds the codes the user agreed to."""
    root = Path(root)
    if not _SLUG_RE.fullmatch(slug) or slugify(slug) != slug:
        return _stop(CheckStatus.FAILED, "not a name of a request")
    path = request_files(root, slug).get(round_number)
    if path is None:
        return _stop(CheckStatus.FAILED, f"there is no request '{slug}' of round {round_number}")
    source = path.read_bytes()
    request = load_request(path)
    if isinstance(request, CheckResult):
        return [request, *_stop(CheckStatus.ERROR, "the request cannot be read", path)]
    lang = project_language(root)
    stopping = [r for r in check_request(request.art, root, lang)
                if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]
    if stopping:
        return [*stopping, *_stop(CheckStatus.FAILED, "the checks of the request did not pass", path)]
    secrets = project_secrets(root)
    if isinstance(secrets, CheckResult):
        return [secrets, *_stop(CheckStatus.ERROR, "the secrets of the project cannot be searched for")]
    prices, names = known_prices(root), known_names(root)
    for unread in (prices, names):
        if isinstance(unread, CheckResult):
            return [unread, *_stop(CheckStatus.ERROR, "the offers cannot be read, so they cannot be searched for")]

    draft = str(request.art.meta.get("status", "")).strip() != "approved"
    try:
        document, fixed = build_document(request, lang, draft)
        form = build_form(request, lang, draft)
        built = {".docx": _bytes(document), ".xlsx": _bytes(form.book)}
    except Exception as exc:  # the text of the exception may quote the request
        return _stop(CheckStatus.ERROR, f"the files cannot be built ({type(exc).__name__})", path)

    # the fixed texts of the files are names nobody has to decide about
    kept = tuple(Term(said, "other", "keep", "") for said in dict.fromkeys([*fixed, *form.used]) if said.strip())
    secrets = replace(secrets, names=(*request.names, *kept), allowed_ids=_OUTWARD,
                      refused_words=tuple(sorted(set(names.values()))),
                      refused_prices=frozenset().union(*prices.values()),
                      currencies=tuple(sorted({*secrets.currencies, request.currency} - {""})))
    prefix = _DRAFT_PREFIX.get(lang, _DEFAULT_DRAFT_PREFIX) if draft else ""
    code = form_code(request)

    def check(temporary: Path) -> list[CheckResult]:
        try:
            texts = file_texts(temporary)
        except ValueError as exc:
            return [CheckResult(EXPORT_ID, CheckStatus.ERROR, str(exc))]
        # the code of the form is a digest of what the firm is asked; its digits are no amount
        texts = [(place, said.replace(code, " ")) for place, said in texts]
        name = _NAMES[temporary.suffix].format(round=round_number)
        return verdict(search(texts, secrets), name, confirm)

    folder = root / EXPORTS_REL / "rfp" / slug / "to-send"
    new = [NewFile(folder / f"{prefix}{_NAMES[suffix].format(round=round_number)}", data)
           for suffix, data in built.items()]
    results = write_files(root, new, overwrite, check, {path: source}, run)
    if secrets.no_rates_file:
        results.append(CheckResult(EXPORT_ID, CheckStatus.UNVERIFIED,
                                   "there is no rates file, so no rate or amount computed from one was searched for"))
    return results
