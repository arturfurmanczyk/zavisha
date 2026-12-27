"""The checks of one offer version (`offer.*`, with `estimate.no-rates` and `offer.frozen`).

A decision that is still missing is `unverified`, a wrong one `failed`; approval refuses both. A remark about the price
or about a newer draft round of the estimate is a `passed` row with its words, so that it is seen. No message holds an
amount or a party. Neither `docx` nor `openpyxl` is imported.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Callable

from .artifact import Artifact
from .commercial_terms import topics
from .config import project_language
from .estimate_digest import check_frozen, content_digest, is_frozen
from .estimate_leaks import check_no_rates
from .estimate_market import load_market
from .estimate_market_accept import holds_market
from .estimate_paths import round_files, round_of
from .estimate_people import display_name, split_code
from .estimate_rates import load_rates
from .estimate_spec import Estimate, load_estimate
from .i18n import text
from .offer_computed import _written, block_differs
from .offer_docx import role_names
from .offer_letterhead import letterhead_digest, letterhead_path
from .offer_margin import margins, remarks
from .offer_new import NOT_USED, ai_cell
from .offer_price import (FIXED_PRICE, TIME_AND_MATERIAL, YEARLY, OfferPrice, as_prices, cost_kind, offer_price)
from .offer_private import PrivateOffer, load_private, private_digest, seal
from .offer_secrets import private_leaks
from .offer_spec import (COST_TREATMENTS, LEFT_OUT, ROLE_TREATMENTS, SETTLEMENTS, STAGE_KINDS, Offer, load_offer,
                         source_estimate)
from .results import CheckResult, CheckStatus
from .work_log_spec import named_by_estimate

SOURCE_ID = "offer.source"
SCOPE_ID = "offer.scope"
TREATMENTS_ID = "offer.treatments"
SETTINGS_ID = "offer.settings"
TERMS_ID = "offer.terms"
PRICING_ID = "offer.pricing"
PRIVATE_ID = "offer.private"
OUTGOING_ID = "offer.outgoing"
NO_LETTERHEAD = "none"

_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_PLACEHOLDER_RE = re.compile(r"\{\{([^{}\n]*)\}\}")
_NO_DATA = ("", "no data")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_TEXT_SECTIONS = ("need", "client-part", "excluded", "assumptions")  # their own text goes out


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def _rows(check_id: str, path: Path, wrong: list[str], missing: list[str], done: str) -> list[CheckResult]:
    found = [CheckResult(check_id, CheckStatus.FAILED, message, str(path)) for message in wrong]
    found += [CheckResult(check_id, CheckStatus.UNVERIFIED, message, str(path)) for message in missing]
    return found or [CheckResult(check_id, CheckStatus.PASSED, done, str(path))]


def _one(check_id: str, status: CheckStatus, message: str, location: object) -> list[CheckResult]:
    return [CheckResult(check_id, status, message, str(location))]


def text_digest(offer: Offer, root: Path) -> str:
    """The digest of what an offer says: its file without `pricing_seal` and without the keys that approval writes,
    the language, and the names that the Word file takes from the project's knowledge for roles and specialisations.
    ValueError when the estimate cannot be used."""
    est = source_estimate(offer)
    if isinstance(est, CheckResult):
        raise ValueError("the estimate of the offer cannot be used")
    lang, roles = project_language(root), role_names(root)
    names = {code: [display_name(code, root, lang), display_name(split_code(code)[0], root, lang)]
             if code.startswith("SPEC-") else roles.get(code, "")
             for code in sorted({_bare(row.role) for row in est.effort})}
    meta = {key: value for key, value in offer.art.meta.items() if key != "pricing_seal"}
    said = json.dumps([content_digest(replace(offer.art, meta=meta)), lang, names], sort_keys=True)
    return hashlib.sha256(said.encode("utf-8")).hexdigest()


def letterhead_state(root: Path, offer: Offer, private: PrivateOffer) -> tuple[Path | None, str, str]:
    """(copy of the letterhead or None, its digest or `none`, why it cannot be used or "")."""
    path = letterhead_path(root, offer.path.resolve().parent.name, offer.round)
    if not private.letterhead:
        problem = (f"{path.name} is there, but the private file does not record it: take the letterhead again"
                   if path.exists() else "")
        return None, NO_LETTERHEAD, problem
    if not path.is_file():
        return None, NO_LETTERHEAD, f"the copy of the letterhead, {path.name}, is missing: restore it"
    digest = letterhead_digest(path)
    if digest != private.letterhead:
        return path, digest, f"{path.name} was changed: take the letterhead again"
    return path, digest, ""


def looked_current(root: Path, offer: Offer, private: PrivateOffer) -> bool:
    """True when the finished file was looked at with this text, these private data and this letterhead."""
    looked = private.looked
    if looked is None:
        return False
    _, digest, problem = letterhead_state(root, offer, private)
    return (not problem and looked.letterhead == digest and looked.text == text_digest(offer, root)
            and looked.private == private_digest(private))


def priced(offer: Offer, est: Estimate, private: PrivateOffer, sets: dict) -> OfferPrice:
    """The price with the rates of today. ValueError, without an amount, when there is none. A version that is
    approved or sent was confirmed when it was made, so a later estimate that names its set does not ask again."""
    rates = sets.get(_bare(offer.context.get("Rate set", "")))
    if rates is None:
        raise ValueError("the rate set of the offer is not chosen or not in the rates file")
    if is_frozen(offer.art):
        offer = replace(offer, context={**offer.context, "Client rates confirmed": "yes"})
    return offer_price(offer, est, private, rates)


# --- source -------------------------------------------------------------------------------------------

def _check_source(offer: Offer, est: Estimate | CheckResult) -> list[CheckResult]:
    if isinstance(est, CheckResult):
        return [est]
    path = offer.estimate_path
    number = round_of(path)
    if number is None:
        return _one(SOURCE_ID, CheckStatus.FAILED, "the offer does not name a round of an estimate", offer.path)
    whole = load_estimate(path)
    if isinstance(whole, CheckResult):
        return _one(SOURCE_ID, CheckStatus.FAILED, f"{path.name} cannot be read", offer.path)
    frozen = [r for r in check_frozen(whole.art) if r.status is not CheckStatus.PASSED]
    wrong = []
    if str(whole.art.meta.get("status", "")).strip() != "approved" or frozen:
        wrong.append(f"{path.name} is not approved or differs from its recorded digest")
    elif str(offer.art.meta.get("estimate_digest", "")) != str(whole.art.meta.get("digest", "")):
        wrong.append(f"{path.name} is not the round this offer was made from")
    remarks_found = []
    if not is_frozen(offer.art):
        for newer, file in sorted(round_files(path.parent).items()):
            if newer <= number:
                continue
            later = load_estimate(file)
            if isinstance(later, CheckResult):
                wrong.append(f"round {newer} of the estimate cannot be read")
            elif str(later.art.meta.get("status", "")).strip() == "approved":
                wrong.append(f"round {newer} of the estimate is approved: take it over with a refresh of the source")
            else:
                remarks_found.append(f"round {newer} of the estimate is a draft; the offer rests on round {number}")
        if _written(offer.path.read_text(encoding="utf-8")) is not None and block_differs(offer, est):
            wrong.append("the computed block of the price differs from a fresh one: compute the price again")
    found = _rows(SOURCE_ID, offer.path, wrong, [], "the offer rests on the approved estimate")
    return found + [CheckResult(SOURCE_ID, CheckStatus.PASSED, message, str(offer.path)) for message in remarks_found]


# --- scope and treatments -----------------------------------------------------------------------------

def _left_out(offer: Offer) -> set[str]:
    return {row.item for row in offer.treatments if row.treatment == LEFT_OUT}


def _check_scope(offer: Offer, est: Estimate) -> list[CheckResult]:
    wrong: list[str] = []
    missing: list[str] = []
    numbers = [stage.number for stage in offer.stages]
    kinds = {stage.number: stage.kind for stage in offer.stages}
    if len(set(numbers)) != len(numbers):
        wrong.append("a stage number is used twice")
    wrong += [f"stage {s.number} is neither {' nor '.join(STAGE_KINDS)}" for s in offer.stages
              if s.kind not in STAGE_KINDS]
    if not numbers:
        missing.append("there is no stage")
    items = {_bare(item.id): _bare(item.kind) for item in est.items}
    left = _left_out(offer)
    placed: dict[str, str] = {}
    for result in offer.results:
        if result.stage not in kinds:
            wrong.append(f"line {result.line}: there is no such stage")
        for item in result.covers:
            if item not in items:
                wrong.append(f"line {result.line}: the estimate has no such work item")
                continue
            if item in left:
                wrong.append(f"{item} is left out and in a stage")
            elif placed.setdefault(item, result.stage) != result.stage:
                wrong.append(f"{item} is in two stages")
            kind = "yearly" if items[item] == "maintenance" else "once"
            if kinds.get(result.stage) not in (None, kind):
                wrong.append(f"{item} belongs to a stage of the kind {kind}")
    missing += [f"{item} is in no stage and not left out" for item in items if item not in placed and item not in left]
    missing += [f"{row.item} is left out without a reason" for row in offer.treatments
                if row.treatment == LEFT_OUT and not _bare(row.reason)]
    with_result = {r.stage for r in offer.results if _bare(r.text)}
    missing += [f"stage {number} has no result" for number in numbers if number not in with_result]
    return _rows(SCOPE_ID, offer.path, wrong, missing, "every work item has a stage or is left out")


def _check_treatments(offer: Offer, est: Estimate) -> list[CheckResult]:
    wrong: list[str] = []
    missing: list[str] = []
    whole = load_estimate(offer.estimate_path)
    if isinstance(whole, CheckResult):
        return _one(TREATMENTS_ID, CheckStatus.ERROR, "the estimate cannot be read", offer.path)
    known = {_bare(x) for x in (*(i.id for i in whole.items), *(c.id for c in whole.costs),
                                *(r.role for r in whole.effort))}
    answers: dict = {}
    for row in offer.treatments:
        if row.item in answers:
            wrong.append(f"line {row.line}: a second treatment of the same id")
        elif row.item not in known and row.treatment:
            wrong.append(f"line {row.line}: the estimate has no such cost, role or work item")
        answers.setdefault(row.item, row)
    kinds = {stage.number: stage.kind for stage in offer.stages}

    for cost in est.costs:
        key = _bare(cost.id)
        answer = answers.get(key)
        if answer is None or not answer.treatment:
            missing.append(f"{key} has no treatment")
            continue
        if answer.treatment not in COST_TREATMENTS:
            wrong.append(f"{key}: a cost is {' | '.join(COST_TREATMENTS)}")
            continue
        if answer.treatment in ("included", "passed-on") and cost.amount() is None:
            wrong.append(f"{key}: a cost without a price can only be client-pays or internal")
        if answer.treatment != "included":
            continue
        if offer.settlement == TIME_AND_MATERIAL:
            wrong.append(f"{key}: an offer for hours worked cannot include a cost")
        elif not _bare(answer.stage):
            missing.append(f"{key} is included and names no stage")
        elif kinds.get(_bare(answer.stage)) != cost_kind(cost):
            wrong.append(f"{key} is included in a stage that does not exist or is not of its kind "
                         f"({cost_kind(cost) if cost_kind(cost) == YEARLY else 'once'})")

    left = _left_out(offer)
    roles = sorted({_bare(row.role) for row in est.effort
                    if not _bare(row.role).startswith("SPEC-") and _bare(row.item) not in left})
    for role in roles:
        answer = answers.get(role)
        if answer is None or not answer.treatment:
            missing.append(f"{role} has no treatment")
        elif answer.treatment not in ROLE_TREATMENTS:
            wrong.append(f"{role}: a role is {' | '.join(ROLE_TREATMENTS)}")
    return _rows(TREATMENTS_ID, offer.path, wrong, missing, "every cost and role has a treatment")


# --- settings and terms -------------------------------------------------------------------------------

def _day(value: str) -> dt.date | None:
    if not _DATE_RE.fullmatch(value):
        return None
    try:
        return dt.date.fromisoformat(value)
    except ValueError:
        return None


def _check_settings(offer: Offer, est: Estimate, root: Path) -> list[CheckResult]:
    wrong: list[str] = []
    missing: list[str] = []
    cell = {name: _bare(value) for name, value in offer.context.items()}
    if cell.get("Title", "") in ("", "<title>"):
        missing.append("the offer has no title")
    if not cell.get("Settlement"):
        missing.append("the settlement is not chosen")
    elif offer.settlement not in SETTLEMENTS:
        wrong.append(f"the settlement is one of {' | '.join(SETTLEMENTS)}")
    if cell.get("Currency", "") != _bare(est.currency):
        wrong.append("the currency differs from the one of the estimate")
    if cell.get("Amounts", "") != _bare(est.context.get("Amounts", "")) or cell.get("Amounts") not in ("net", "gross"):
        wrong.append("net or gross differs from the estimate")

    name = cell.get("Rate set", "")
    if not name:
        missing.append("the rate set for the client is not chosen")
    else:
        sets, market = load_rates(root), load_market(root)
        for loaded in (sets, market):
            if isinstance(loaded, CheckResult):
                return _one(SETTINGS_ID, CheckStatus.ERROR, loaded.message, loaded.location or offer.path)
        if name not in sets:
            wrong.append("the rates file has no rate set with the name of the offer")
        else:
            if (sets[name].currency, sets[name].amounts) != (cell.get("Currency"), cell.get("Amounts")):
                wrong.append("the currency, or net or gross, of the rate set differs from the offer")
            confirmed = cell.get("Client rates confirmed", "").lower()
            if confirmed not in ("", "yes"):
                wrong.append("`Client rates confirmed` is empty or `yes`")
            elif (not confirmed and not is_frozen(offer.art)
                  and (holds_market(market, sets[name], name) or named_by_estimate(root, name))):
                missing.append("say that the rate set is meant for the client: an estimate names it or it holds "
                               "market rates")

    days = {}
    for field in ("Offer date", "Valid until"):
        value = cell.get(field, "")
        if not value:
            missing.append(f"`{field}` is empty")
        elif (day := _day(value)) is None:
            wrong.append(f"`{field}` is no date YYYY-MM-DD")
        else:
            days[field] = day
    if len(days) == 2 and days["Valid until"] < days["Offer date"]:
        wrong.append("`Valid until` is before the offer date")

    answer = cell.get("AI", "").lower()
    if ai_cell(est, cell.get("AI", ""), _left_out(offer)) == NOT_USED:
        if answer != NOT_USED:
            wrong.append(f"no priced work uses AI, so the row AI reads `{NOT_USED}`")
    elif not answer or answer == NOT_USED:
        missing.append("say whether the offer speaks of AI: yes or no")
    elif answer not in ("yes", "no"):
        wrong.append("the row AI is `yes` or `no`")
    return _rows(SETTINGS_ID, offer.path, wrong, missing, "the settings of the offer are complete")


def _outgoing_texts(offer: Offer) -> list[str]:
    """What of the writer's own words goes to the client; comments and the template's notes on terms do not."""
    sections = [_COMMENT_RE.sub("", offer.art.sections.get(name, "")) for name in _TEXT_SECTIONS]
    return [offer.context.get("Title", ""), *(s.name for s in offer.stages), *(r.text for r in offer.results),
            *(row.text for row in offer.terms), *sections]


def _check_terms(offer: Offer, private: PrivateOffer | None) -> list[CheckResult]:
    wrong: list[str] = []
    missing: list[str] = []
    wanted = [topic.key for topic in topics("en", request=False) if topic.key != "ai"] + ["other"]
    seen: set[str] = set()
    for row in offer.terms:
        if row.topic not in wanted:
            wrong.append(f"line {row.line}: there is no such topic of the terms")
        elif row.topic in seen:
            wrong.append(f"the topic {row.topic} is there twice")
        else:
            seen.add(row.topic)
            if _bare(row.text).lower() in _NO_DATA:
                missing.append(f"the topic {row.topic} has no data")
    missing += [f"the topic {key} is missing" for key in wanted if key not in seen]

    amounts = private.settings.amounts if private is not None else {}
    named = {m.group(1).strip() for part in _outgoing_texts(offer) for m in _PLACEHOLDER_RE.finditer(part)}
    for name in sorted(named):
        if name in ("client", "seller"):
            continue
        if not name.startswith("amount."):
            wrong.append("there is a placeholder that is not {{client}}, {{seller}} or {{amount.name}}")
        elif name[len("amount."):] not in amounts:
            missing.append("a named amount of the terms has no value")
    return _rows(TERMS_ID, offer.path, list(dict.fromkeys(wrong)), list(dict.fromkeys(missing)),
                 "every topic of the terms has an answer")


# --- price, private data, outgoing ---------------------------------------------------------------------

def _remark_rows(offer: Offer, est: Estimate, private: PrivateOffer, price: OfferPrice, sets: dict,
                 lang: str) -> list[CheckResult]:
    own = sets.get(private.settings.cost_set)
    found = []
    try:
        for key in remarks(offer, est, private, price, own):
            name, _, number = key.partition(":")
            found.append(text(f"offer.remark.{name}", lang).format(number=number))
        own_margins = margins(offer, est, private, price, own)
    except ValueError as exc:  # no amount in these messages
        return _one(PRICING_ID, CheckStatus.UNVERIFIED, f"the margin cannot be computed: {exc}", offer.path)
    if own_margins is not None and own is None:
        found.append("the set with own costs is not in the rates file, so there is no margin")
    return [CheckResult(PRICING_ID, CheckStatus.PASSED, message, str(offer.path)) for message in found]


def _check_pricing(offer: Offer, est: Estimate, private: PrivateOffer, root: Path, lang: str) -> list[CheckResult]:
    if not private.prices:
        return _one(PRICING_ID, CheckStatus.UNVERIFIED, "no price is computed yet", offer.path)
    if str(offer.art.meta.get("pricing_seal", "")) != seal(private):
        return _one(PRICING_ID, CheckStatus.FAILED, "the private file does not match the seal of the offer", offer.path)
    if _written(offer.path.read_text(encoding="utf-8")) is None:
        return _one(PRICING_ID, CheckStatus.UNVERIFIED, "the price section holds no computed block", offer.path)
    done = CheckResult(PRICING_ID, CheckStatus.PASSED, "the price is kept and sealed", str(offer.path))
    if is_frozen(offer.art):
        return [done]
    sets = load_rates(root)
    if isinstance(sets, CheckResult):
        return _one(PRICING_ID, CheckStatus.ERROR, sets.message, sets.location)
    try:
        price = priced(offer, est, private, sets)
    except ValueError as exc:  # the messages of these functions hold no amount
        return _one(PRICING_ID, CheckStatus.FAILED, f"the price cannot be computed: {exc}", offer.path)
    if as_prices(price) != private.prices:
        return _one(PRICING_ID, CheckStatus.FAILED,
                    "the kept prices differ from a fresh calculation: compute the price again", offer.path)
    return [done, *_remark_rows(offer, est, private, price, sets, lang)]


def _check_outgoing(offer: Offer, private: PrivateOffer, root: Path) -> list[CheckResult]:
    looked = private.looked
    _, digest, problem = letterhead_state(root, offer, private)
    if problem:
        return _one(OUTGOING_ID, CheckStatus.FAILED, problem, offer.path)
    if looked is None:
        return _one(OUTGOING_ID, CheckStatus.UNVERIFIED, "the finished file was not looked at yet: run look",
                    offer.path)
    changed = [what for what, old, new in (
        ("the text or a name it shows", looked.text, text_digest(offer, root)),
        ("the prices, parties or settings", looked.private, private_digest(private)),
        ("the letterhead", looked.letterhead, digest)) if old != new]
    if changed:
        return _one(OUTGOING_ID, CheckStatus.UNVERIFIED,
                    f"{', '.join(changed)} changed since the finished file was looked at: run look again", offer.path)
    return _one(OUTGOING_ID, CheckStatus.PASSED, "the finished file was looked at as it is now", offer.path)


# --- all ----------------------------------------------------------------------------------------------

def _guarded(check_id: str, path: Path, check: Callable[[], list[CheckResult]]) -> list[CheckResult]:
    """A check that cannot finish has not passed. The text of an exception may hold an amount."""
    try:
        return check()
    except Exception as exc:
        return _one(check_id, CheckStatus.ERROR, f"the check could not finish ({type(exc).__name__})", path)


def check_offer(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    """Every check of the offer version at `art.path`."""
    root = Path(root).resolve()
    offer = load_offer(art.path)
    if isinstance(offer, CheckResult):
        return [offer]
    path = offer.path
    results: list[CheckResult] = []
    try:
        est = source_estimate(offer)
        private = load_private(root, path.resolve().parent.name, offer.round)
    except Exception as exc:
        return _one(SOURCE_ID, CheckStatus.ERROR, f"the offer cannot be checked ({type(exc).__name__})", path)
    results += _guarded(SOURCE_ID, path, lambda: _check_source(offer, est))
    usable = private if isinstance(private, PrivateOffer) else None
    if isinstance(est, CheckResult):
        for check_id in (SCOPE_ID, TREATMENTS_ID, SETTINGS_ID):
            results += _one(check_id, CheckStatus.UNVERIFIED, "the estimate of the offer cannot be used", path)
    else:
        results += _guarded(SCOPE_ID, path, lambda: _check_scope(offer, est))
        results += _guarded(TREATMENTS_ID, path, lambda: _check_treatments(offer, est))
        results += _guarded(SETTINGS_ID, path, lambda: _check_settings(offer, est, root))
    results += _guarded(TERMS_ID, path, lambda: _check_terms(offer, usable))

    if usable is None:
        if isinstance(private, CheckResult):
            why, status, where = private.message, CheckStatus.ERROR, private.location
        else:
            why, status, where = "the private file of the offer is missing", CheckStatus.UNVERIFIED, path
        for check_id in (PRICING_ID, PRIVATE_ID, OUTGOING_ID):
            results += _one(check_id, status, why, where)
    else:
        if isinstance(est, CheckResult):
            results += _one(PRICING_ID, CheckStatus.UNVERIFIED, "the estimate of the offer cannot be used", path)
        else:
            results += _guarded(PRICING_ID, path, lambda: _check_pricing(offer, est, usable, root, lang))
        results += _guarded(PRIVATE_ID, path, lambda: private_leaks(offer, usable))
        results += _guarded(OUTGOING_ID, path, lambda: _check_outgoing(offer, usable, root))
    results += _guarded("estimate.no-rates", path, lambda: check_no_rates(offer.art, root))
    results += _guarded("offer.frozen", path, lambda: check_frozen(offer.art))
    return results


__all__ = ["check_offer", "letterhead_state", "looked_current", "priced", "text_digest", "FIXED_PRICE",
           "NO_LETTERHEAD"]
