# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "pymupdf", "python-docx", "openpyxl"]
# ///
"""Take a file of a firm into an offer: uv run --script offer_import.py raw/offers/FILE --slug S --offer OFF-A

Options: --round N (the request round it answers), --received YYYY-MM-DD (default today), --carry (start from the
version before), --same-version (a document that came with the form already imported that day), --allow-ner-download.
The filled form is read cell by cell. Any other .docx, .xlsx or .pdf is turned into masked text, written to
.zavisha/estimate/rfp/<slug>/, which git ignores; values are then proposed with `rfp.py offer set`.
Project root: $CLAUDE_PROJECT_DIR, else the current directory (--root only in a terminal: the guard of raw/ blocks it).
Prints ids and counts, never the content or the name of the file.
Exit codes: 0 ok, 1 failed, 2 error or unverified.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from rfp import (_OFFER_RE, _Parser, _Problem, _info, _matching, _positive, document_path, is_local,  # noqa: E402
                 loaded, offer_of, offers_of, rounds_of, run_command)
from zavisha_core.anonymize import is_offer, never_result  # noqa: E402
from zavisha_core.config import load_config  # noqa: E402
from zavisha_core.estimate_rates import protected_path  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus  # noqa: E402
from zavisha_core.rfp_form import is_form, read_form  # noqa: E402
from zavisha_core.rfp_offer_text import read_document  # noqa: E402
from zavisha_core.rfp_offers import Version, add_version, save_offers  # noqa: E402
from zavisha_core.rfp_spec import Request  # noqa: E402

CHECK_ID = "rfp.import"
_SAME_ORDER = "with --same-version the form first and the document after it: import them in that order"


def _approved(root: Path, slug: str, number: int | None) -> list[Request]:
    """The approved rounds a file may answer, newest first; only round `number` when it is given."""
    rounds = rounds_of(root, slug)
    if number is not None and number not in rounds:
        raise _Problem("the request has no such round")
    found = [loaded(rounds[n]) for n in sorted(rounds, reverse=True) if number in (None, n)]
    found = [r for r in found if str(r.art.meta.get("status", "")).strip() == "approved"]
    if not found:
        raise _Problem("no such round of the request is approved")
    return found


def _redacted(result: CheckResult, file: Path) -> CheckResult:
    """A refusal of the form without the name of the file or of a sheet the firm added."""
    if "is not part of the form" in result.message:
        return replace(result, message="the form holds a sheet that does not belong to it", location=None)
    return replace(result, location=None) if result.location == file.name else result


def _form_version(file: Path, requests: list[Request]) -> "Version | list[CheckResult]":
    """The form read against the round whose code it carries."""
    first = None
    for request in requests:
        read = read_form(file, request)
        if isinstance(read, Version):
            return read
        if not any(r.message.startswith("unknown code") for r in read):
            return [_redacted(r, file) for r in read]
        first = first or read
    return [_redacted(r, file) for r in first]


def _counts(version: Version) -> str:
    states = [v.state for v in version.parts.values()]
    answers = [v.state for v in version.answers.values()]
    return (f"parts: {states.count('price')} priced, {states.count('missing')} missing, {states.count('unclear')} "
            f"unclear; requirements answered: {sum(a in ('yes', 'partly', 'no') for a in answers)} of "
            f"{len(answers)}; extra costs: {len(version.extras)}; assumptions and exclusions: "
            f"{len(version.exclusions)}; not read: {len(version.unread)}")


def run(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    if load_config(root).privacy_mode == "never":
        return never_result()
    offers = offers_of(root, args.slug)
    offer = offer_of(offers, args.offer)
    file = Path(args.file) if Path(args.file).is_absolute() else root / args.file
    if not is_offer(file, root):
        raise _Problem("put the file of the firm into raw/offers/; only a file there is read")
    if not file.is_file():
        raise _Problem("there is no such file in raw/offers/")
    received = args.received or date.today()
    form = is_form(file)
    digest = hashlib.sha256(file.read_bytes()).hexdigest()
    newest = offer.versions[-1] if offer.versions else None
    if newest is not None and digest in newest.digests.values():
        raise _Problem("this file is already in the newest version")

    number = args.round
    if args.same_version:
        if args.carry:
            raise _Problem("--carry starts a new version; do not give it with --same-version")
        if form or newest is None or "form" not in newest.digests:
            raise _Problem(_SAME_ORDER)
        if "document" in newest.digests:
            raise _Problem("the newest version has a document already; add a new version")
        if newest.received != received:
            raise _Problem("the newest version was received on another day; add a new version")
        if number not in (None, newest.round):
            raise _Problem("the newest version answers another round")
        number = newest.round
    requests = _approved(root, args.slug, number)

    if form:
        read = _form_version(file, requests)
        if isinstance(read, list):
            return read
        read = replace(read, received=received)
        added = add_version(root, args.slug, offer.id, read, carry=args.carry)
        if added.status is not CheckStatus.PASSED:
            return [added]
        version = offer_of(offers_of(root, args.slug), offer.id).versions[-1]
        status = CheckStatus.UNVERIFIED if version.unread else CheckStatus.PASSED
        return [added, _info(CHECK_ID, f"{offer.id} version {version.number}, from the form, round {version.round}; "
                                       f"{_counts(version)}", status=status)]

    # a document: its masked text goes to the ignored folder, and nothing is written before git is sure to leave it out
    number_of_text = newest.number if args.same_version else (newest.number + 1 if newest else 1)
    target = document_path(root, args.slug, offer.id, number_of_text)
    incoming = target.with_name(f"{offer.id}-incoming.md")
    for path in (target, incoming):
        guard = protected_path(root, path.relative_to(root).as_posix())
        if guard.status is not CheckStatus.PASSED:
            return [guard]
    out, unread, results = read_document(file, incoming, root, allow_download=args.allow_ner_download)
    if out is None:
        return [replace(r, location=None) for r in results]
    try:
        if args.same_version:
            joined = replace(newest, digests={**newest.digests, "document": digest},
                             unread=tuple(dict.fromkeys((*newest.unread, *unread))))
            offers = replace(offers, offers=tuple(
                replace(o, versions=(*o.versions[:-1], joined)) if o.id == offer.id else o for o in offers.offers))
            done = save_offers(root, args.slug, offers)
            message = f"{offer.id} version {newest.number}: the document is added"
            done = replace(done, message=message) if done.status is CheckStatus.PASSED else done
        else:
            document = Version(0, received, requests[0].round, digests={"document": digest}, unread=tuple(unread))
            done = add_version(root, args.slug, offer.id, document, carry=args.carry)
        if done.status is not CheckStatus.PASSED:
            return [done]
        os.replace(incoming, target)
    finally:
        incoming.unlink(missing_ok=True)
    said = f"text of the document: {target.relative_to(root).as_posix()}; not read: {len(unread)}"
    if is_local(root):
        said += "; models.sensitive_tasks is local, so do not read that text: ask the firm for the form"
    return [done, *(replace(r, location=None) for r in results), _info(CHECK_ID, said)]


def _parser() -> _Parser:
    parser = _Parser(prog="offer_import.py", description="Take a file of a firm from raw/offers/ into an offer.")
    parser.set_defaults(run=run)
    parser.add_argument("file", help="raw/offers/<file>")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--offer", type=_matching(_OFFER_RE), required=True, help="OFF-A")
    parser.add_argument("--round", type=_positive, default=None)
    parser.add_argument("--received", type=date.fromisoformat, default=None, help="YYYY-MM-DD, default today")
    parser.add_argument("--carry", action="store_true")
    parser.add_argument("--same-version", action="store_true")
    parser.add_argument("--allow-ner-download", action="store_true",
                        help="level full: the user agreed to download the local NER model")
    return parser


def main(argv: list[str] | None = None) -> int:
    return run_command(_parser(), argv, CHECK_ID)


if __name__ == "__main__":
    sys.exit(main())
