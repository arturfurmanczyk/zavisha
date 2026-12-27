# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "openpyxl>=3.1.5", "python-docx>=1.2.0"]
# ///
"""Every command of an offer to a client: uv run --script offer.py COMMAND --slug S [--root PATH]

Commands: new, status, settings, stage set, stage remove, place, leave-out, treat, terms list, terms set, party, price,
amount, letterhead, refresh, check, look, export, remark, revise, changes.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. No output holds an amount, a rate, a margin
or the name of a party. After the private file was typed by hand, the next command renews the seal of a draft.
Exit codes: 0 ok, 1 failed, 2 error or unverified.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import replace
from datetime import date
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core.artifact import parse_artifact  # noqa: E402
from zavisha_core.config import project_language  # noqa: E402
from zavisha_core.estimate_export import EXPORTS_REL  # noqa: E402
from zavisha_core.offer_checks import check_offer  # noqa: E402
from zavisha_core.offer_computed import refresh  # noqa: E402
from zavisha_core.offer_edit import (has_amount, is_draft, leave_out, newest_offer, place,  # noqa: E402
                                     refresh_source, remove_stage, set_private, set_settings, set_stage, set_terms,
                                     treat)
from zavisha_core.offer_export import export_offer, look  # noqa: E402
from zavisha_core.offer_letterhead import letterhead_digest, letterhead_path, take_letterhead  # noqa: E402
from zavisha_core.offer_new import create_offer  # noqa: E402
from zavisha_core.offer_paths import offer_files  # noqa: E402
from zavisha_core.offer_private import all_private, load_private, private_path, save_private, seal  # noqa: E402
from zavisha_core.offer_spec import OFFERS_REL, Offer  # noqa: E402
from zavisha_core.offer_terms import load_terms  # noqa: E402
from zavisha_core.offer_versions import next_version, record_remark, write_changes  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.spec_engine import slugify  # noqa: E402

TEMPLATES = PLUGIN / "templates" / "offer"
COMMAND_ID = "offer.command"
STATUS_ID = "offer.status"
SEAL_ID = "offer.seal"
_PRICE_DONE = ("the price is kept and sealed", "the offer rests on the approved estimate")
_EXPORTED_RE = re.compile(r"(?:(?:DRAFT|ROBOCZE)-)?offer(?:-pricing)?-r[0-9]+\.(?:docx|xlsx)")
_ROUND_RE = re.compile(r"[1-9][0-9]{0,5}")


class _Problem(Exception):
    """The command cannot run. The message must not repeat what was typed."""

    def __init__(self, message: str, status: CheckStatus = CheckStatus.FAILED) -> None:
        super().__init__(message)
        self.status = status


class _Refused(Exception):
    """The command stops with these results."""

    def __init__(self, results: list[CheckResult]) -> None:
        super().__init__("refused")
        self.results = results


class _Parser(argparse.ArgumentParser):
    """A wrong argument is reported without its value: it may be a price or a name."""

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


def _passed(results: list[CheckResult]) -> bool:
    return all(r.status is CheckStatus.PASSED for r in results)


# --- the newest version and its private file -----------------------------------------------------------

def _newest(root: Path, slug: str) -> Offer:
    if not slug or slugify(slug) != slug:
        raise _Problem("there is no offer with this name; --slug takes small letters, digits and hyphens")
    offer = newest_offer(root, slug, COMMAND_ID)
    if isinstance(offer, list):
        raise _Refused(offer)
    return offer


def _private(root: Path, offer: Offer):
    """The private file of the version; None without one."""
    value = load_private(root, offer.path.parent.name, offer.round)
    if isinstance(value, CheckResult):
        raise _Refused([value])
    return value


def _synced(root: Path, slug: str) -> list[CheckResult]:
    """Before every command: a private file that was typed by hand gets a new seal and, when there was a price, a new
    one. An approved or sent version is left alone and the difference is reported."""
    offer = _newest(root, slug)
    private = _private(root, offer)
    if private is None or offer.art.meta.get("pricing_seal") == seal(private):
        return []
    if not is_draft(offer):
        return [_info(SEAL_ID, "the private file no longer matches the seal of this approved or sent version: "
                               "restore it from your copy", offer.path, CheckStatus.UNVERIFIED)]
    results = set_private(root, slug)
    if not _passed(results):
        raise _Refused(results)
    found = [_info(SEAL_ID, "the private file was changed by hand: the seal is renewed", offer.path)]
    return found + _recomputed(root, slug) if private.prices else found


def _recomputed(root: Path, slug: str) -> list[CheckResult]:
    """Compute the price again after something it rests on changed. A price that cannot be computed yet does not undo
    the change, so it is only reported as open."""
    results = refresh(root, slug)
    return [r if r.status is CheckStatus.PASSED else
            replace(r, status=CheckStatus.UNVERIFIED, message=f"the price is not computed: {r.message}")
            for r in results]


def _had_price(root: Path, slug: str) -> bool:
    private = _private(root, _newest(root, slug))
    return private is not None and bool(private.prices)


def _checked(root: Path, offer: Offer) -> list[CheckResult]:
    art = parse_artifact(offer.path)
    if isinstance(art, CheckResult):
        return [art]
    return check_offer(art, root, project_language(root))


def _remarks(root: Path, slug: str) -> list[CheckResult]:
    return [r for r in _checked(root, _newest(root, slug)) if _is_remark(r)]


def _is_remark(result: CheckResult) -> bool:
    return (result.status is CheckStatus.PASSED and result.check_id in ("offer.pricing", "offer.source")
            and result.message not in _PRICE_DONE)


# --- new and status ------------------------------------------------------------------------------------

def _new(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    if not args.slug or slugify(args.slug) != args.slug:
        raise _Problem("--slug takes small letters, digits and hyphens")
    _, results = create_offer(root, args.estimate, args.slug, TEMPLATES, date.today(), title=args.title,
                              scenario=args.scenario)
    if _passed(results):
        results.append(_info("offer.create", "parties and pricing can be typed into the private file instead of told",
                             private_path(root, args.slug, 1).relative_to(root).as_posix()))
    return results


def _step(result: CheckResult) -> int:
    """The step of the skill that answers this row."""
    check, said = result.check_id, result.message
    if check == "offer.settings":
        for step, words in ((2, ("settlement",)), (5, ("rate set", "Client rates")),
                            (6, ("Offer date", "Valid until")), (7, ("AI",))):
            if any(word in said for word in words):
                return step
        return 1
    return {"offer.scope": 3, "offer.treatments": 4, "offer.pricing": 5, "estimate.no-rates": 5, "offer.terms": 6,
            "offer.private": 8, "offer.outgoing": 9, "offer.frozen": 10}.get(check, 1)


def _status_row(result: CheckResult) -> CheckResult | None:
    if _is_remark(result):
        return _info(STATUS_ID, f"remark: {result.message}", result.location)
    if result.status in (CheckStatus.PASSED, CheckStatus.SKIPPED):
        return None
    if result.status is CheckStatus.ERROR:
        return result
    said = "wrong" if result.status is CheckStatus.FAILED else "missing"
    return _info(STATUS_ID, f"{said}: {result.message}", result.location)


def _exported(root: Path, slug: str) -> list[str]:
    base = root / EXPORTS_REL / "offer" / slug
    return sorted(p.relative_to(base).as_posix() for p in base.rglob("*")
                  if p.is_file() and _EXPORTED_RE.fullmatch(p.name)) if base.is_dir() else []


def _status(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    offer = _newest(root, args.slug)
    private = _private(root, offer)
    sent = offer.art.meta.get("sent")
    head = [f"version {offer.round}", f"status: {offer.art.meta.get('status', '')}",
            f"sent: {f'yes, {sent}' if sent else 'no'}", f"settlement: {offer.settlement or 'not chosen'}",
            f"price computed: {'yes' if private is not None and private.prices else 'no'}",
            f"files made: {', '.join(_exported(root, args.slug)) or 'none'}"]
    rows = [(0, _info(STATUS_ID, line, offer.path)) for line in head]
    found = _checked(root, offer)
    rows += [(_step(r), row) for r in found if (row := _status_row(r)) is not None]
    if is_draft(offer):
        if private is not None:
            rows += [(6, _info(STATUS_ID, f"missing: the {who} has no name", offer.path))
                     for who in ("seller", "client") if not getattr(private, who).name]
        for key, empty in (("owner", str(offer.art.meta.get("owner", "")).strip() in ("", "TBD")),
                           ("sources", not offer.art.meta.get("sources"))):
            if empty:
                rows.append((8, _info(STATUS_ID, f"missing: `{key}` in the header of the offer, before `look`",
                                      offer.path)))
    return [row for _step_, row in sorted(rows, key=lambda pair: pair[0])]


def _check(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    offer = _newest(root, args.slug)
    if args.round is not None and args.round != offer.round:
        files = offer_files(root / OFFERS_REL / args.slug)
        if args.round not in files:
            raise _Problem("the offer has no such version")
        art = parse_artifact(files[args.round])
        return [art] if isinstance(art, CheckResult) else check_offer(art, root, project_language(root))
    return _checked(root, offer)


# --- the answers ---------------------------------------------------------------------------------------

def _settings(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    priced = _had_price(root, args.slug)
    results = set_settings(root, args.slug, settlement=args.settlement, rate_set=args.rate_set,
                           client_confirmed=args.client_confirmed, offer_date=args.offer_date,
                           valid_days=args.valid_days, ai=args.ai)
    if priced and _passed(results) and (args.settlement or args.rate_set):
        results += _recomputed(root, args.slug)
    return results


def _stage_set(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return set_stage(root, args.slug, args.number, args.name, args.kind)


def _stage_remove(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return remove_stage(root, args.slug, args.number)


def _place(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return place(root, args.slug, args.items, args.stage)


def _leave_out(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return leave_out(root, args.slug, args.items, args.reason)


def _treat(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return treat(root, args.slug, args.item, args.treatment, args.stage, args.reason)


def _shown(term: str, currency: str, privates: list) -> str:
    """A remembered or written term, or where to read it when it holds something that must not be repeated: money, a
    party of any offer of the project, or a number that a private file keeps."""
    hidden = has_amount(re.sub(r"\{\{[^{}]*\}\}", " ", term), currency)
    flat = " ".join(term.split()).casefold()
    digits = re.sub(r"(?<=\d)[ \u00a0](?=\d{3})", "", term)
    for private in privates:
        settings = private.settings
        words = [w for p in (private.seller, private.client) for w in (p.name, p.address, p.tax_number, p.contact)]
        numbers = {*private.prices.values(), *settings.amounts.values(), *settings.own_stages.values(),
                   settings.own_total}
        hidden = (hidden or any(w and " ".join(w.split()).casefold() in flat for w in words)
                  or any(n and re.search(rf"(?<![0-9]){re.escape(f'{n:f}')}(?![0-9])", digits) for n in numbers)
                  or bool(settings.reserve
                          and re.search(rf"(?<![0-9.,]){re.escape(f'{settings.reserve:f}')}\s?%", term)))
    return "not shown here: it holds an amount or a name; read it in the file" if hidden else f"«{term}»"


def _terms_list(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    offer = _newest(root, args.slug)
    remembered, files = load_terms(root), all_private(root)
    for loaded in (remembered, files):
        if isinstance(loaded, CheckResult):
            return [loaded]
    privates = list(files.values())
    currency = offer.context.get("Currency", "")
    results = []
    for row in offer.terms:
        text = row.text.strip()
        said = text if text.lower() in ("no data", "left-out") else _shown(text, currency, privates)
        line = f"{row.topic}: in the offer: {said}"
        if row.topic in remembered:
            kept = remembered[row.topic]
            line += f"; remembered: {kept if kept.lower() == 'left-out' else _shown(kept, currency, privates)}"
        results.append(_info("offer.terms", line))
    return results or [_info("offer.terms", "the offer has no table of terms", offer.path, CheckStatus.FAILED)]


def _pairs(entries: list[str], option: str, form: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for entry in entries:
        key, equals, value = entry.partition("=")
        if not equals or not key.strip() or key.strip() in found:
            raise _Problem(f"{option} takes {form}, each name once")
        found[key.strip()] = value
    return found


def _terms_set(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return set_terms(root, args.slug, _pairs(args.term, "--term", "TOPIC=TEXT"), remember=args.remember)


def _party(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    given = {name: value for name, value in (("name", args.name), ("address", args.address),
                                             ("tax_number", args.tax_number), ("contact", args.contact))
             if value is not None}
    if not given:
        raise _Problem("name what to write: --name, --address, --tax-number or --contact")
    return set_private(root, args.slug, party={args.who: given})


def _price(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    settings: dict[str, object] = {name: value for name, value in (
        ("reserve", args.reserve), ("step", args.step), ("own_total", args.own_total), ("cost_set", args.cost_set))
        if value is not None}
    if args.own_stage:
        settings["own_stages"] = _pairs(args.own_stage, "--own-stage", "NUMBER=AMOUNT")
    results = set_private(root, args.slug, settings=settings) if settings else []
    if not _passed(results):
        return results
    computed = refresh(root, args.slug)
    results += computed
    if _passed(computed):
        results += _remarks(root, args.slug)
        results.append(_info("offer.price", "`export` writes the private workbook with the price and the margin"))
    return results


def _amount(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return set_private(root, args.slug, settings={"amounts": {args.name: args.value}})


def _letterhead(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    """Copy the owner's Word file, record its digest and renew the seal: all or nothing."""
    offer = _newest(root, args.slug)
    if not is_draft(offer):
        raise _Problem("the offer is approved or sent and is not changed; open a new version with `revise`")
    private = _private(root, offer)
    if private is None:
        raise _Problem("the private file of this offer is missing; restore it")
    target = letterhead_path(root, args.slug, offer.round)
    held = private_path(root, args.slug, offer.round)
    before = {path: path.read_bytes() if path.is_file() else None for path in (target, held, offer.path)}

    def undo() -> None:
        for path, data in before.items():
            path.unlink(missing_ok=True) if data is None else path.write_bytes(data)

    source = Path(args.source)
    results = take_letterhead(source if source.is_absolute() else root / source, target)
    if not _passed(results):
        return results
    try:
        for step in (lambda: save_private(root, args.slug, offer.round,
                                          replace(private, letterhead=letterhead_digest(target))),
                     lambda: set_private(root, args.slug)):
            made = step()
            if not _passed(made):
                undo()
                return made
    except OSError:
        undo()
        raise _Problem("the letterhead cannot be recorded, so everything is as before") from None
    return results + [_info("offer.letterhead", "the letterhead is recorded; `look` shows the text it keeps",
                            offer.path)]


def _refresh(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    priced = _had_price(root, args.slug)
    results = refresh_source(root, args.slug)
    if _passed(results) and priced:
        results += _recomputed(root, args.slug)
    return results


# --- the finished file and the versions ----------------------------------------------------------------

def _look(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return look(root, args.slug, confirm=args.confirm)


def _export(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return export_offer(root, args.slug, args.round, overwrite=args.overwrite, confirm=args.confirm)


def _remark(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    return record_remark(root, args.slug, text=args.text, role=args.role, outcome=args.outcome, reason=args.reason)


def _revise(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    _newest(root, args.slug)
    return next_version(root, args.slug, date.today(), sent=args.sent == "yes")[1]


def _changes(root: Path, args: argparse.Namespace) -> list[CheckResult]:
    offer = _newest(root, args.slug)
    return write_changes(offer.path, _pairs(args.cause, "--cause", "KEY=TEXT"))


# --- the command line ----------------------------------------------------------------------------------

def _positive(text: str) -> int:
    if not _ROUND_RE.fullmatch(text):
        raise argparse.ArgumentTypeError("not a positive number")
    return int(text)


def _items(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


def _parser() -> _Parser:
    parser = _Parser(prog="offer.py", description="Offers to a client, made from an approved estimate.")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(group, name: str, run, sync: bool = True) -> argparse.ArgumentParser:
        sub = group.add_parser(name)
        sub.set_defaults(run=run, sync=sync)
        sub.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
        sub.add_argument("--slug", required=True, help="the name of the offer")
        return sub

    new = command(commands, "new", _new, sync=False)
    new.add_argument("--estimate", required=True, help="the name of the estimate")
    new.add_argument("--title", required=True)
    new.add_argument("--scenario", default=None)
    command(commands, "status", _status)

    settings = command(commands, "settings", _settings)
    settings.add_argument("--settlement", choices=("fixed-price", "time-and-material"), default=None)
    settings.add_argument("--rate-set", default=None)
    settings.add_argument("--client-confirmed", action="store_true", help="the user says the set is for the client")
    settings.add_argument("--offer-date", type=date.fromisoformat, default=None, help="YYYY-MM-DD")
    settings.add_argument("--valid-days", type=_positive, default=None)
    settings.add_argument("--ai", choices=("yes", "no"), default=None)

    stage = commands.add_parser("stage").add_subparsers(dest="stage_command", required=True)
    setting = command(stage, "set", _stage_set)
    setting.add_argument("--number", required=True)
    setting.add_argument("--name", required=True)
    setting.add_argument("--kind", choices=("once", "yearly"), required=True)
    command(stage, "remove", _stage_remove).add_argument("--number", required=True)

    placing = command(commands, "place", _place)
    placing.add_argument("--items", type=_items, required=True, help="WI-001,WI-002")
    placing.add_argument("--stage", required=True)
    leaving = command(commands, "leave-out", _leave_out)
    leaving.add_argument("--items", type=_items, required=True, help="WI-001,WI-002")
    leaving.add_argument("--reason", required=True)
    treating = command(commands, "treat", _treat)
    treating.add_argument("--item", required=True, help="COST-, ROLE- or STK- id")
    treating.add_argument("--treatment", required=True,
                          help="a cost: included, passed-on, client-pays, internal; a role: ours, client")
    treating.add_argument("--stage", default="")
    treating.add_argument("--reason", default="")

    terms = commands.add_parser("terms").add_subparsers(dest="terms_command", required=True)
    command(terms, "list", _terms_list)
    writing = command(terms, "set", _terms_set)
    writing.add_argument("--term", action="append", required=True, metavar="TOPIC=TEXT")
    writing.add_argument("--remember", action="store_true", help="keep them for the next offer")

    party = command(commands, "party", _party)
    party.add_argument("--who", choices=("seller", "client"), required=True)
    for name in ("--name", "--address", "--tax-number", "--contact"):
        party.add_argument(name, default=None)

    price = command(commands, "price", _price)
    price.add_argument("--reserve", default=None, help="percent; '' clears")
    price.add_argument("--step", default=None, help="prices are rounded to it")
    price.add_argument("--own-total", default=None, help="'' clears")
    price.add_argument("--own-stage", action="append", default=[], metavar="NUMBER=AMOUNT")
    price.add_argument("--cost-set", default=None, help="the rate set with own costs; '' clears")

    amount = command(commands, "amount", _amount)
    amount.add_argument("--name", required=True, help="the name in {{amount.name}}")
    amount.add_argument("--value", required=True, help="'' removes")
    command(commands, "letterhead", _letterhead).add_argument("--from", dest="source", required=True,
                                                              help="a .docx file")
    command(commands, "refresh", _refresh)
    command(commands, "check", _check).add_argument("--round", type=_positive, default=None)
    command(commands, "look", _look).add_argument("--confirm", default=None, help="codes, with commas")
    exported = command(commands, "export", _export)
    exported.add_argument("--round", type=_positive, default=None)
    exported.add_argument("--overwrite", action="store_true")
    exported.add_argument("--confirm", default=None, help="codes of places to look at, with commas")

    remark = command(commands, "remark", _remark)
    remark.add_argument("--text", required=True)
    remark.add_argument("--role", required=True, help="ROLE-, STK- or SPEC- id")
    remark.add_argument("--outcome", choices=("accepted", "rejected", "open"), required=True)
    remark.add_argument("--reason", default="")
    # no sync: a draft the client received must not get a new seal and price just before it is frozen
    command(commands, "revise", _revise, sync=False).add_argument("--sent", choices=("yes", "no"), required=True,
                                                                  help="did the client receive this draft")
    command(commands, "changes", _changes).add_argument("--cause", action="append", default=[], metavar="KEY=TEXT")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Parse, run and print one result table. Never a traceback, and never the text of an unknown exception."""
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    before: list[CheckResult] = []
    try:
        args = _parser().parse_args(argv)
        root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve()
        if not root.is_dir():
            raise _Problem("the project root is not a folder", CheckStatus.ERROR)
        if args.sync:
            before = _synced(root, args.slug)
        results = before + args.run(root, args)
    except _Problem as exc:
        results = [*before, CheckResult(COMMAND_ID, exc.status, str(exc))]
    except _Refused as exc:
        results = before + exc.results
    except Exception as exc:  # the text of the exception may hold a price or a name
        results = [*before, CheckResult(COMMAND_ID, CheckStatus.ERROR,
                                        f"the command could not finish ({type(exc).__name__})")]
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
