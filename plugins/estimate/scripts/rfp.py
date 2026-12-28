# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "openpyxl>=3.1.5", "python-docx>=1.2.0"]
# ///
"""Every command of a request for proposal and its offers: uv run --script rfp.py COMMAND --slug S [--root PATH]

Commands: new, status, requirements, next-round, changes, names, check, export, sent, offer add, offer show,
offer gaps, offer set, offer propose, offer confirm, offer score, offer questions, offer export-questions,
offer sent, compare.
Offers of firms are read from their files by offer_import.py.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. Only `offer show` and `offer gaps` print
the words of a firm and its name; with `models.sensitive_tasks: local` they print "see the workbook" in their place.
Exit codes: 0 ok, 1 failed, 2 error or unverified.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core.artifact import parse_artifact  # noqa: E402
from zavisha_core.config import ConfigError, load_config, project_language  # noqa: E402
from zavisha_core.estimate_digest import is_frozen  # noqa: E402
from zavisha_core.estimate_people import PERSON_ID_RE  # noqa: E402
from zavisha_core.estimate_spec import format_number  # noqa: E402
from zavisha_core.estimate_tables import replace_rows, write_text  # noqa: E402
from zavisha_core.legal_brief import Term  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.rfp_checks import check_request, undecided_names  # noqa: E402
from zavisha_core.rfp_compare import export_comparison  # noqa: E402
from zavisha_core.rfp_export import export_request  # noqa: E402
from zavisha_core.rfp_new import (create_request, mark_request_sent, next_round, refresh_requirements,  # noqa: E402
                                  write_changes)
from zavisha_core.rfp_offers import (OFFERS_REL, Exclusion, Extra, Offer, Offers, Question, Sent,  # noqa: E402
                                     Value, Version, add_offer, confirm_values, known_names, load_offers,
                                     proposed, propose_item, save_offers, set_score, set_value)
from zavisha_core.rfp_questions import add_question, edit_question, export_questions, make_questions  # noqa: E402
from zavisha_core.rfp_spec import Request, load_request, request_files  # noqa: E402
from zavisha_core.rfp_totals import SCOPES, gaps, settled, totals  # noqa: E402
from zavisha_core.spec_engine import slugify  # noqa: E402

TEMPLATES = PLUGIN / "templates" / "rfp"
HIDDEN = "see the workbook"
_CURRENCY_RE = re.compile(r"[A-Z]{3}")
_ESTIMATE_RE = re.compile(r"none|[a-z0-9]+(?:-[a-z0-9]+)* r[1-9][0-9]{0,5}")
_OFFER_RE = re.compile(r"OFF-[A-Z]+")
_TARGET_RE = re.compile(r"(?:PART|REQ|NFR|TQ|EXTRA|EXCL)-[0-9]+|price-kind|valid-until")
_CRITERION_RE = re.compile(r"CRIT-[0-9]+")
_PART_RE = re.compile(r"PART-[0-9]+")
_REPLACES_RE = re.compile(r"(?:EXTRA|EXCL)-[0-9]+")
_NUMBER_RE = re.compile(r"[0-9]+(?:\.[0-9]+)?")
_EXPORTED_RE = re.compile(r"(?:(?:DRAFT|ROBOCZE)-)?(?:rfp-r|offer-form-r|comparison-|questions-)[\w-]*\.(?:docx|xlsx)")
_STATES = ("price", "included", "not-offered", "missing", "unclear", "yes", "partly", "no")


class _Problem(Exception):
    """The command cannot run. The message must not repeat what was typed."""

    def __init__(self, message: str, status: CheckStatus = CheckStatus.FAILED) -> None:
        super().__init__(message)
        self.status = status


class _Parser(argparse.ArgumentParser):
    """A wrong argument is reported without its value: it may be a price or a word of a firm."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def error(self, message: str) -> None:
        if message.startswith("the following arguments are required") or message.endswith("expected one argument"):
            safe = message
        elif ": invalid " in message:
            safe = f"{message.split(': invalid ')[0]}: invalid value"
        else:
            safe = "unknown or wrong arguments"
        raise _Problem(f"{safe}; see `{self.prog} --help`", CheckStatus.ERROR)


def _info(check_id: str, message: str, location: object = None,
          status: CheckStatus = CheckStatus.PASSED) -> CheckResult:
    return CheckResult(check_id, status, message, None if location is None else str(location))


def document_path(root: Path, slug: str, offer: str, number: int) -> Path:
    """The masked text of the document of one version, beside offers.yml, in the folder git ignores."""
    return root / OFFERS_REL / slug / f"{offer}-v{number}.md"


def sent_day(offers: Offers, offer_id: str, number: int) -> date | None:
    """The day the questions of one version were sent, as the user said it."""
    return next((s.day for s in offers.sent if (s.offer, s.version) == (offer_id, number)), None)


# --- reading what is there ----------------------------------------------------------------------------

def rounds_of(root: Path, slug: str) -> dict[int, Path]:
    rounds = request_files(root, slug) if slugify(slug) == slug and slug else {}
    if not rounds:
        raise _Problem("there is no request with this slug; create it with `new`")
    return rounds


def _round_path(root: Path, slug: str, number: int | None = None) -> tuple[int, Path]:
    """(round, request file) of round `number`, or of the newest one."""
    rounds = rounds_of(root, slug)
    wanted = max(rounds) if number is None else number
    if wanted not in rounds:
        raise _Problem("the request has no such round")
    return wanted, rounds[wanted]


def loaded(path: Path) -> Request:
    request = load_request(path)
    if isinstance(request, CheckResult):
        raise _Problem(request.message, request.status)
    return request


def offers_of(root: Path, slug: str) -> Offers:
    rounds_of(root, slug)
    offers = load_offers(root, slug)
    if isinstance(offers, CheckResult):
        raise _Problem(offers.message, offers.status)
    return offers


def offer_of(offers: Offers, offer_id: str) -> Offer:
    found = next((o for o in offers.offers if o.id == offer_id), None)
    if found is None:
        raise _Problem("there is no such offer; add it with `offer add`")
    return found


def is_local(root: Path) -> bool:
    """True when documents of firms must not reach a model outside the computer. A broken config counts as that."""
    try:
        return load_config(root).sensitive_tasks == "local"
    except ConfigError:
        return True


# --- the request --------------------------------------------------------------------------------------

def _new(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    if not args.slug or slugify(args.slug) != args.slug:
        raise _Problem("--slug takes small letters, digits and hyphens")
    _, results = create_request(root, args.slug, TEMPLATES, date.today(), subject=args.subject,
                                currency=args.currency, amounts=args.amounts, answer_by=args.answer_by,
                                valid_days=args.valid_days, running_years=args.years, estimate=args.estimate)
    return results


def _exported(root: Path, slug: str) -> list[str]:
    base = root / "exports" / "estimates" / "rfp" / slug
    return sorted(p.relative_to(base).as_posix() for p in base.rglob("*")
                  if p.is_file() and _EXPORTED_RE.fullmatch(p.name)) if base.is_dir() else []


def _status(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    number, path = _round_path(root, args.slug)
    request = loaded(path)
    sent = request.art.meta.get("sent")
    lines = [
        f"newest round: {number}",
        f"status: {request.art.meta.get('status', '')}",
        f"sent: {f'yes, {sent}' if sent else 'no'}",
        f"parts: {len(request.parts)}, requirements: {len(request.requirements)}, terms: {len(request.terms)}, "
        f"criteria: {len(request.criteria)}",
        f"files to send: {', '.join(_exported(root, args.slug)) or 'none'}",
    ]
    offers = offers_of(root, args.slug)
    for offer in offers.offers:
        if not offer.versions:
            lines.append(f"{offer.id}: no version yet")
            continue
        newest = offer.versions[-1]
        day = sent_day(offers, offer.id, newest.number)
        lines.append(f"{offer.id}: version {newest.number} of {len(offer.versions)}, round {newest.round}, received "
                     f"{newest.received}, from {' and '.join(sorted(newest.digests)) or 'nothing'}, "
                     f"{len(proposed(newest))} not confirmed" + (f", questions sent on {day}" if day else ""))
    if not offers.offers:
        lines.append("offers: none")
    return [_info("rfp.status", line, path) for line in lines]


def _requirements(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return refresh_requirements(_round_path(root, args.slug)[1], root)


def _next_round(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    rounds_of(root, args.slug)
    return next_round(root, args.slug, date.today())[1]


def _changes(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return write_changes(_round_path(root, args.slug)[1])


def _decision(entry: str) -> tuple[str, str, str]:
    """(term, decision, replacement) of `TERM=keep` or `TERM=replace:WORDS`."""
    term, equals, said = entry.partition("=")
    decision, colon, words = said.partition(":")
    term, words = " ".join(term.split()), " ".join(words.split())
    if not (equals and term and (decision == "keep" and not colon or decision == "replace" and words)):
        raise _Problem("--decide takes TERM=keep or TERM=replace:WORDS")
    return term, decision, words


def _names(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug)
    request = loaded(path)
    found = undecided_names(request, root)
    if args.decide:
        if is_frozen(request.art) or request.art.meta.get("status") != "draft":
            raise _Problem("only a draft is changed; open a new round with `next-round`")
        terms = list(request.names)
        for entry in args.decide:
            name, decision, words = _decision(entry)
            at = next((i for i, t in enumerate(terms) if t.term.casefold() == name.casefold()), None)
            if at is None:
                kind = next((t.kind for t in found if t.term.casefold() == name.casefold()), "other")
                terms.append(Term(name, kind, decision, words))
            else:
                terms[at] = replace(terms[at], decision=decision, replace_with=words)
        table = [{"Term": t.term, "Kind": t.kind, "Decision": t.decision, "Replace with": t.replace_with}
                 for t in terms]
        try:
            write_text(path, replace_rows(path.read_bytes().decode("utf-8"), "confidential", table))
        except ValueError as exc:
            raise _Problem(str(exc)) from None
        return [_info("rfp.names", f"decisions recorded for {len(args.decide)} term(s)", path)]

    firms = known_names(root)
    if isinstance(firms, CheckResult):
        return [firms]
    words = {w.casefold() for name in firms.values() for w in (name, *name.split()) if len(w) > 1}
    listed = [(t.term, t.kind, t.decision or "no decision") for t in request.names]
    listed += [(t.term, t.kind, "no decision") for t in found]
    results = [_info("rfp.names", f"{term} | {kind} | {decision}", path,
                     CheckStatus.UNVERIFIED if decision == "no decision" else CheckStatus.PASSED)
               for term, kind, decision in listed if term.casefold() not in words]
    if len(results) < len(listed):
        results.append(_info("rfp.names", "a name of a firm that sent an offer stands in the request; reword it", path,
                             CheckStatus.FAILED))
    return results or [_info("rfp.names", "no name waits for a decision", path)]


def _check(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _, path = _round_path(root, args.slug, args.round)
    art = parse_artifact(path)
    if isinstance(art, CheckResult):
        return [art]
    found = check_request(art, root, project_language(root))
    return found or [_info("rfp.type", "the file is not a request for proposal", path, CheckStatus.FAILED)]


def _export(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    number, _ = _round_path(root, args.slug, args.round)
    return export_request(root, args.slug, number, args.overwrite, args.confirm)


def _sent(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    rounds = rounds_of(root, args.slug)
    if args.round is not None:
        return mark_request_sent(_round_path(root, args.slug, args.round)[1], args.date)
    approved = [n for n, p in rounds.items() if loaded(p).art.meta.get("status") == "approved"]
    if not approved:
        raise _Problem("no round of the request is approved, so none was sent")
    return mark_request_sent(rounds[max(approved)], args.date)


# --- offers -------------------------------------------------------------------------------------------

def _offer_add(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    rounds_of(root, args.slug)
    return [add_offer(root, args.slug, args.name)]


def _theirs(words: str, local: bool) -> str:
    """Words of a firm as one line, marked as a quotation; nothing but where to look when models are local."""
    flat = " ".join(words.split())
    if not flat:
        return ""
    return HIDDEN if local else f"«{flat}»"


def _said(value: Value, local: bool, program_words: bool = False) -> str:
    said = [value.state]
    if value.amount is not None:
        said.append(f"amount {format_number(value.amount)}")
    if value.calc:
        said.append(f"computed {_theirs(value.calc, local)}")
    if value.hours is not None:
        said.append(f"hours {format_number(value.hours)}")
    if value.included_in:
        said.append(f"in {value.included_in}")
    if value.words:  # the kind of price and the day are words of the program
        said.append(value.words if program_words and value.state == "yes" else f"words {_theirs(value.words, local)}")
    if value.place:
        said.append(f"place {_theirs(value.place, local)}")
    if value.quote:
        said.append(f"quote {_theirs(value.quote, local)}")
    said.append(f"from {value.origin}, {value.status}")
    if value.status == "confirmed":
        said[-1] = f"from {value.origin}, confirmed by {value.by} on {value.day}"
    if value.carried_from:
        said.append(f"carried from version {value.carried_from}")
    return ", ".join(said)


def _total_lines(request: Request, version: Version) -> list[str]:
    found = []
    for scope, total in ((s, t) for s, t in totals(request, version).items() if s in SCOPES):
        if not total.comparable:
            return [f"no totals: the offer answers round {version.round}"]
        said = f"total {scope}: {format_number(total.value) if total.priced else 'no price'}"
        if total.without:
            said += f"{' at least' if total.priced else ''}, without {', '.join(total.without)}"
        if total.exclusions:
            said += f", with {total.exclusions} exclusions"
        found.append(f"{said}, price {total.price_kind}")
    return found


def _version_lines(request: Request, version: Version, local: bool) -> list[str]:
    lines = [f"version {version.number}, round {version.round}, received {version.received}, from "
             f"{' and '.join(sorted(version.digests)) or 'nothing'}"]
    for target, read, plain in (("price-kind", version.price_kind_read, version.price_kind),
                                ("valid-until", version.valid_until_read, version.valid_until)):
        if read is not None:
            lines.append(f"{target}: {_said(read, local, program_words=True)}")
        else:
            lines.append(f"{target}: {plain or 'missing'}")
    for values in (version.parts, version.answers, version.terms):
        lines += [f"{target}: {_said(value, local)}" for target, value in values.items()]
    for n, extra in enumerate(version.extras, 1):
        row = ", ".join(filter(None, (_theirs(extra.name, local), extra.kind, extra.release)))
        lines.append(f"EXTRA-{n}: {row}, {_said(extra.value, local)}")
    for n, item in enumerate(version.exclusions, 1):
        line = f"EXCL-{n}: {item.kind}{f' of {item.part}' if item.part else ''}, {_theirs(item.text, local)}"
        lines.append(line if item.source is None else f"{line}, {_said(item.source, local)}")
    lines += [f"not read: {what}" for what in version.unread]
    lines += [f"the firm states, {key}: {format_number(value)}" for key, value in version.firm_totals.items()]
    return lines + _total_lines(request, version)


def _shown(root: Path, args: argparse.Namespace) -> list[tuple[Offer, Request | None, Version | None]]:
    """(offer, the request of its round, its newest version) of one offer or of all; None without a version."""
    offers = offers_of(root, args.slug)
    rounds = rounds_of(root, args.slug)
    found = []
    for offer in [offer_of(offers, args.offer)] if args.offer else offers.offers:
        if not offer.versions:
            found.append((offer, None, None))
            continue
        version = offer.versions[-1]
        if version.round not in rounds:
            raise _Problem(f"{offer.id} answers round {version.round}, whose request is missing")
        found.append((offer, loaded(rounds[version.round]), version))
    return found


def _offer_show(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    local = is_local(root)
    lines = []
    for offer, request, version in _shown(root, args):
        if version is None:
            lines.append(f"{offer.id}: {offer.name}, no version yet")
            continue
        lines.append(f"{offer.id}: {offer.name}")
        lines += [f"{offer.id} {line}" for line in _version_lines(request, version, local)]
    return [_info("rfp.show", line) for line in lines] or [_info("rfp.show", "there is no offer yet")]


def _offer_gaps(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    local = is_local(root)
    results = []
    for offer, request, version in _shown(root, args):
        if version is None:
            results.append(_info("rfp.gaps", f"{offer.id}: no version yet"))
            continue
        shown = settled(request, version)
        values = {**shown.parts, **shown.answers, **shown.terms,
                  **{f"EXTRA-{n}": e.value for n, e in enumerate(shown.extras, 1)},
                  "price-kind": shown.price_kind_read, "valid-until": shown.valid_until_read}
        newest = max(rounds_of(root, args.slug))
        if version.round != newest:
            results.append(_info("rfp.gaps", f"{offer.id}: answers round {version.round}, the newest is {newest}",
                                 status=CheckStatus.UNVERIFIED))
        found = gaps(request, version)
        for what, why in found:
            value = values.get(what)
            words = value.words if value is not None and why in ("unclear", "differs", "zero") else ""
            said = f"{offer.id} {what}: {why}" if why != "unread" else f"{offer.id} not read: {what}"
            results.append(_info("rfp.gaps", f"{said}, {_theirs(words, local)}" if words else said))
        if not found:
            results.append(_info("rfp.gaps", f"{offer.id}: no gaps"))
    return results or [_info("rfp.gaps", "no offer has a version yet")]


def _value_of(args: argparse.Namespace, words: str) -> Value:
    return Value(args.state, amount=args.amount, hours=args.hours, included_in=args.included_in, words=words,
                 place=args.place, quote=args.quote)


def _text_of_newest(root: Path, args: argparse.Namespace) -> str:
    offer = offer_of(offers_of(root, args.slug), args.offer)
    if not offer.versions:
        raise _Problem("the offer has no version yet; import a file with offer_import.py")
    path = document_path(root, args.slug, offer.id, offer.versions[-1].number)
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise _Problem("the newest version has no text of a document; import it with offer_import.py") from None


def _offer_set(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    words = " ".join((args.words or "").split())
    if not words and args.target.startswith("TQ-") and args.state == "yes":
        words = " ".join(args.quote.split())  # for a term the words are the answer
    value = replace(_value_of(args, words), calc=" ".join((args.calc or "").split()))
    return [set_value(root, args.slug, args.offer, args.target, value, _text_of_newest(root, args))]


def _offer_propose(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    if args.type == "extra":
        if args.text is not None or args.part is not None:
            raise _Problem("--text and --part belong to an assumption or an exclusion")
        value = _value_of(args, "")
        item: Extra | Exclusion = Extra(args.name or "", args.payment or "", args.release or "",
                                        value if args.state else replace(value, state="unclear"))
    else:
        if any(v is not None for v in (args.name, args.payment, args.release, args.state, args.amount, args.hours,
                                       args.included_in)):
            raise _Problem("an assumption or an exclusion takes --text, --part, --place and --quote only")
        item = Exclusion(args.text or "", args.part or "", args.type,
                         source=Value("yes", place=args.place, quote=args.quote))
    return [propose_item(root, args.slug, args.offer, item, _text_of_newest(root, args), replaces=args.replaces)]


def _offer_confirm(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    rounds_of(root, args.slug)
    return [confirm_values(root, args.slug, args.offer, args.targets, args.by, date.today())]


def _offer_score(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    rounds_of(root, args.slug)
    return [set_score(root, args.slug, args.offer, args.criterion, args.points, args.by, date.today())]


def _questions(root: Path, slug: str, offers: Offers, offer_id: str) -> list[Question]:
    """The questions of the newest version of one offer, removed ones too."""
    rounds = rounds_of(root, slug)
    approved = [r for r in (loaded(rounds[n]) for n in sorted(rounds, reverse=True))
                if r.art.meta.get("status") == "approved"]
    if not approved:
        raise _Problem("there is no approved round of this request")
    return make_questions(approved[0], offers, offer_id, project_language(root))


def _offer_questions(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    offers = offers_of(root, args.slug)
    offer_of(offers, args.offer)
    if args.text is not None and args.edit is None:
        raise _Problem("--text goes with --edit")
    if args.add is not None:
        return [add_question(root, args.slug, args.offer, args.add)]
    if args.remove is not None:
        return [edit_question(root, args.slug, args.offer, args.remove, remove=True)]
    if args.edit is not None:
        return [edit_question(root, args.slug, args.offer, args.edit, text=args.text or "")]
    questions = _questions(root, args.slug, offers, args.offer)
    if not questions:
        raise _Problem("the offer has no version yet")
    # ids and states only: a question quotes the firm; the words are in the exported file
    return [_info("rfp.questions", ", ".join(filter(None, (f"{args.offer} {q.about}", "own" if q.own else "",
                                                           "removed" if q.removed else ""))))
            for q in questions]


def _offer_export_questions(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    offer_of(offers_of(root, args.slug), args.offer)
    return export_questions(root, args.slug, args.offer, args.overwrite, args.confirm)


def _offer_sent(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    """Record the day the user says the questions of the newest version were sent."""
    offers = offers_of(root, args.slug)
    offer = offer_of(offers, args.offer)
    if not offer.versions:
        raise _Problem("the offer has no version yet, so no question was sent")
    version = offer.versions[-1]
    if args.date > date.today():
        raise _Problem("the day lies in the future")
    if args.date < version.received:
        raise _Problem("the day lies before the offer was received")
    said = f"{offer.id}: questions of version {version.number}"
    written = sent_day(offers, offer.id, version.number)
    if written == args.date:
        return [_info("rfp.sent-questions", f"{said} are already recorded as sent on {written}",
                      status=CheckStatus.SKIPPED)]
    if written is not None:
        raise _Problem(f"{said} are already recorded as sent on {written}; that day stays")
    if all(q.removed for q in _questions(root, args.slug, offers, offer.id)):
        raise _Problem(f"{offer.id}: there is no question of version {version.number} that was not removed")
    record = Sent(offer.id, version.number, args.date)
    saved = save_offers(root, args.slug, replace(offers, sent=(*offers.sent, record)))
    if saved.status is not CheckStatus.PASSED:
        return [saved]
    return [_info("rfp.sent-questions", f"{said} sent on {args.date}")]


def _compare(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    rounds_of(root, args.slug)
    return export_comparison(root, args.slug, with_own_estimate=args.with_own_estimate, overwrite=args.overwrite)


# --- the command line ---------------------------------------------------------------------------------

def _positive(text: str) -> int:
    if not text.isascii() or not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError("not a positive number")
    return int(text)


def _number(text: str) -> Decimal:
    if not _NUMBER_RE.fullmatch(text):
        raise argparse.ArgumentTypeError("not a number")
    return Decimal(text)


def _matching(pattern: re.Pattern[str]):
    def check(text: str) -> str:
        if not pattern.fullmatch(text):
            raise argparse.ArgumentTypeError("wrong form")
        return text

    return check


def _targets(text: str) -> list[str]:
    found = [part.strip() for part in text.split(",") if part.strip()]
    if not found or not all(_TARGET_RE.fullmatch(part) for part in found):
        raise argparse.ArgumentTypeError("wrong form")
    return found


def _parser() -> _Parser:
    parser = _Parser(prog="rfp.py", description="Requests for proposal and offers of firms.")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(group, name: str, run) -> argparse.ArgumentParser:
        sub = group.add_parser(name)
        sub.set_defaults(run=run)
        sub.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
        sub.add_argument("--slug", required=True)
        return sub

    new = command(commands, "new", _new)
    new.add_argument("--subject", required=True)
    new.add_argument("--currency", type=_matching(_CURRENCY_RE), required=True)
    new.add_argument("--amounts", choices=("net", "gross"), default="net")
    new.add_argument("--answer-by", type=date.fromisoformat, required=True, help="YYYY-MM-DD")
    new.add_argument("--valid-days", type=_positive, required=True)
    new.add_argument("--years", type=_positive, default=3)
    new.add_argument("--estimate", type=_matching(_ESTIMATE_RE), default="none", help="'<slug> r<round>' or none")
    command(commands, "status", _status)
    command(commands, "requirements", _requirements)
    command(commands, "next-round", _next_round)
    command(commands, "changes", _changes)
    command(commands, "names", _names).add_argument("--decide", action="append", default=[],
                                                    metavar="TERM=keep|TERM=replace:WORDS")
    command(commands, "check", _check).add_argument("--round", type=_positive, default=None)
    exported = command(commands, "export", _export)
    exported.add_argument("--round", type=_positive, default=None)
    exported.add_argument("--overwrite", action="store_true")
    exported.add_argument("--confirm", default=None, help="codes of places to look at, with commas")
    sent = command(commands, "sent", _sent)
    sent.add_argument("--date", type=date.fromisoformat, required=True, help="YYYY-MM-DD")
    sent.add_argument("--round", type=_positive, default=None)
    compare = command(commands, "compare", _compare)
    compare.add_argument("--with-own-estimate", action="store_true")
    compare.add_argument("--overwrite", action="store_true")

    group = commands.add_parser("offer").add_subparsers(dest="offer_command", required=True)

    def of_offer(name: str, run, required: bool = True) -> argparse.ArgumentParser:
        sub = command(group, name, run)
        sub.add_argument("--offer", type=_matching(_OFFER_RE), required=required, default=None, help="OFF-A")
        return sub

    command(group, "add", _offer_add).add_argument("--name", required=True, help="the firm, no person")
    of_offer("show", _offer_show, required=False)
    of_offer("gaps", _offer_gaps, required=False)

    setting = of_offer("set", _offer_set)
    setting.add_argument("--target", type=_matching(_TARGET_RE), required=True)
    setting.add_argument("--words", default=None)
    setting.add_argument("--calc", default=None, help="instead of --amount: 100 + 200, or 100 * 12 for a monthly price")
    proposing = of_offer("propose", _offer_propose)
    proposing.add_argument("--type", choices=("extra", "assumption", "exclusion"), required=True)
    proposing.add_argument("--name", default=None, help="extra: its name")
    proposing.add_argument("--payment", choices=("one-off", "yearly"), default=None)
    proposing.add_argument("--release", choices=("first", "later"), default=None)
    proposing.add_argument("--text", default=None, help="assumption or exclusion: its text")
    proposing.add_argument("--part", type=_matching(_PART_RE), default=None)
    proposing.add_argument("--replaces", type=_matching(_REPLACES_RE), default=None, help="EXTRA-1 or EXCL-1")
    for sub in (setting, proposing):
        sub.add_argument("--state", choices=_STATES, required=sub is setting, default=None)
        sub.add_argument("--amount", type=_number, default=None)
        sub.add_argument("--hours", type=_number, default=None)
        sub.add_argument("--included-in", type=_matching(_PART_RE), default=None)
        sub.add_argument("--place", required=True, help="where the quote stands")
        sub.add_argument("--quote", required=True, help="words of the document; write --quote=... ")

    confirming = of_offer("confirm", _offer_confirm)
    confirming.add_argument("--targets", type=_targets, required=True, help="PART-001,EXTRA-1,EXCL-1,price-kind")
    scoring = of_offer("score", _offer_score)
    scoring.add_argument("--criterion", type=_matching(_CRITERION_RE), required=True)
    scoring.add_argument("--points", type=_number, required=True, help="0 to 5 in steps of 0.5")
    for sub in (confirming, scoring):
        sub.add_argument("--by", type=_matching(PERSON_ID_RE), required=True, help="ROLE-, STK- or SPEC- id")

    questions = of_offer("questions", _offer_questions)
    change = questions.add_mutually_exclusive_group()
    change.add_argument("--add", default=None, metavar="TEXT")
    change.add_argument("--edit", default=None, metavar="ABOUT", help="with --text")
    change.add_argument("--remove", default=None, metavar="ABOUT")
    questions.add_argument("--text", default=None)
    of_offer("sent", _offer_sent).add_argument("--date", type=date.fromisoformat, required=True, help="YYYY-MM-DD")
    sending = of_offer("export-questions", _offer_export_questions)
    sending.add_argument("--overwrite", action="store_true")
    sending.add_argument("--confirm", default=None)
    return parser


def run_command(parser: argparse.ArgumentParser, argv: list[str] | None, check_id: str) -> int:
    """Parse, run and print one result table. Never a traceback, and never the text of an unknown exception."""
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        args = parser.parse_args(argv)
        root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve()
        if not root.is_dir():
            raise _Problem("the project root is not a folder", CheckStatus.ERROR)
        results = args.run(root, args)
    except _Problem as exc:
        results = [CheckResult(check_id, exc.status, str(exc))]
    except Exception as exc:  # the text of the exception may hold a price, a name or a word of a firm
        results = [CheckResult(check_id, CheckStatus.ERROR, f"the command could not finish ({type(exc).__name__})")]
    sys.stdout.write(format_results(results))
    return exit_code(results)


def main(argv: list[str] | None = None) -> int:
    return run_command(_parser(), argv, "rfp.command")


if __name__ == "__main__":
    sys.exit(main())
