"""Change a draft offer and its private file.

Every function refuses an approved or sent version, writes each file in one step and names only ids and fields in its
messages: a value typed in the wrong place may be a price or a name.
"""
from __future__ import annotations

import re
from dataclasses import fields, replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Callable

from .estimate_digest import check_frozen, is_frozen, set_meta
from .estimate_leaks import _money, _patterns, _prepare, _prices
from .estimate_paths import round_files
from .estimate_rates import load_rates
from .estimate_scenarios import MAIN_NAME, view
from .estimate_spec import Cost, Estimate, load_estimate
from .estimate_tables import replace_rows, write_text
from .offer_new import NOT_USED, ai_cell, cost_stage_kind, roles_of, set_context, stage_kind, uses_ai
from .offer_paths import offer_files
from .offer_private import (Party, PrivateOffer, Settings, load_private, private_number, private_path, save_private,
                            seal)
from .offer_spec import (COST_TREATMENTS, LEFT_OUT, OFFERS_REL, ROLE_TREATMENTS, SETTLEMENTS, STAGE_KINDS, Offer,
                         Result, Stage, Treatment, load_offer, source_estimate)
from .offer_terms import remember_terms
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded, slugify
from .work_log_spec import named_by_estimate

EDIT_ID = "offer.edit"
TIME_AND_MATERIAL = "time-and-material"
FROZEN = "the offer is approved or sent and is not changed; open a new version with /estimate:offer"
NO_PRIVATE = "the private file of this offer is missing; restore it"
_NO_DATA = "no data"
_AMOUNT_NAME_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")
_STAGE_RE = re.compile(r"[1-9][0-9]{0,2}")
_PLACEHOLDER_RE = re.compile(r"\{\{[^{}]*\}\}")
_ALLOWED_PLACEHOLDER_RE = re.compile(r"\{\{(?:client|seller|amount\.[a-z][a-z0-9-]{0,39})\}\}")
_PARTIES = ("seller", "client")
_PARTY_FIELDS = tuple(f.name for f in fields(Party))
_SETTING_FIELDS = tuple(f.name for f in fields(Settings))
_PRICED_ONLY = ("reserve", "step", "own_total", "own_stages")  # refused for hours worked


def passed(message: str, path: Path, check_id: str = EDIT_ID) -> CheckResult:
    return CheckResult(check_id, CheckStatus.PASSED, message, str(path))


def failed(message: str, path: Path, check_id: str = EDIT_ID) -> CheckResult:
    return CheckResult(check_id, CheckStatus.FAILED, message, str(path))


def has_amount(text: str, currency: str) -> bool:
    """True when the text holds money: a number with a currency or a price per time, or one named as a rate."""
    patterns = _patterns(currency) if currency else _patterns()
    shown = _prepare(text)
    return bool(_money(shown, patterns) or _prices(shown, patterns))


def one_line(text: str) -> str:
    return " ".join(text.split())


def newest_offer(root: Path, slug: str, check_id: str = EDIT_ID) -> Offer | list[CheckResult]:
    """The newest version of the offer, read; else the reason as results."""
    name = slugify(slug)
    folder = Path(root) / OFFERS_REL / name
    files = offer_files(folder) if name else {}
    if not files:
        return [failed("there is no offer with this name", folder, check_id)]
    offer = load_offer(files[max(files)])
    return [offer] if isinstance(offer, CheckResult) else offer


def is_draft(offer: Offer) -> bool:
    return not is_frozen(offer.art) and str(offer.art.meta.get("status", "")).strip() == "draft"


def draft_offer(root: Path, slug: str, check_id: str = EDIT_ID) -> Offer | list[CheckResult]:
    offer = newest_offer(root, slug, check_id)
    if isinstance(offer, list):
        return offer
    if not is_draft(offer):
        return [failed(FROZEN, offer.path, check_id)]
    return offer


def read_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _write(path: Path, text: str, message: str) -> list[CheckResult]:
    try:
        write_text(path, text)
    except OSError:
        return [failed("the offer cannot be written; close the file if it is open", path)]
    return [passed(message, path)]


def _source(offer: Offer) -> Estimate | list[CheckResult]:
    est = source_estimate(offer)
    return [est] if isinstance(est, CheckResult) else est


def _left_out(treatments: list[Treatment]) -> set[str]:
    return {t.item for t in treatments if t.treatment == LEFT_OUT}


def _stage_rows(stages: list[Stage]) -> list[dict[str, str]]:
    return [{"Stage": s.number, "Name": s.name, "Kind": s.kind} for s in stages]


def _scope_rows(results: list[Result]) -> list[dict[str, str]]:
    return [{"Stage": r.stage, "Result": r.text, "Covers": ", ".join(r.covers) or "none"} for r in results]


def _treatment_rows(rows: list[Treatment]) -> list[dict[str, str]]:
    return [{"Item": t.item, "Treatment": t.treatment, "Stage": t.stage, "Reason": t.reason} for t in rows]


def _private(root: Path, offer: Offer) -> PrivateOffer | list[CheckResult]:
    value = load_private(root, offer.path.parent.name, offer.round)
    if value is None:
        return [failed(NO_PRIVATE, offer.path)]
    return [value] if isinstance(value, CheckResult) else value


# --- settings -----------------------------------------------------------------------------------------

def _rate_set_problem(root: Path, offer: Offer, name: str, client_confirmed: bool) -> CheckResult | None:
    """Why the offer cannot have this rate set. No message repeats the name: it may be a rate typed in its place."""
    from .estimate_market import load_market  # late: they import the gates
    from .estimate_market_accept import holds_market

    sets = load_rates(root)
    if isinstance(sets, CheckResult):
        return sets
    if name not in sets:
        return failed("there is no rate set with this name", offer.path)
    if sets[name].currency != offer.context.get("Currency", ""):
        return failed("the currency of the rate set differs from the one of the estimate", offer.path)
    if sets[name].amounts != offer.context.get("Amounts", ""):
        return failed("the rate set is net and the estimate gross, or the other way round", offer.path)
    market = load_market(root)
    if isinstance(market, CheckResult):  # nobody can tell whether the set holds market rates
        return market
    if client_confirmed:
        return None
    reasons = []
    if holds_market(market, sets[name], name):
        reasons.append("this set holds market rates: say that it is meant for the client")
    if named_by_estimate(root, name):
        reasons.append("an estimate names this set, so it may hold own costs: say that it is meant for the client")
    return failed("; ".join(reasons), offer.path) if reasons else None


def _blocks_time_and_material(offer: Offer, private: PrivateOffer | None) -> list[str]:
    found = [t.item for t in offer.treatments if t.treatment == "included"]
    found = [f"the cost {item} is included" for item in found]
    if private is None:
        return found
    settings = private.settings
    named = [("reserve", settings.reserve is not None), ("step", settings.step != 1),
             ("own_total", settings.own_total is not None), ("own_stages", bool(settings.own_stages))]
    return found + [f"the offer has {name}" for name, given in named if given]


def set_settings(root: Path, slug: str, *, settlement: str | None = None, rate_set: str | None = None,
                 client_confirmed: bool = False, offer_date: date | None = None, valid_days: int | None = None,
                 ai: str | None = None) -> list[CheckResult]:
    """The settings in the `context` of a draft. `client_confirmed`: the user says the rate set is for the client."""
    root = Path(root)
    offer = draft_offer(root, slug)
    if isinstance(offer, list):
        return offer
    if (settlement, rate_set, offer_date, valid_days, ai) == (None,) * 5 and not client_confirmed:
        return [failed("name what to change", offer.path)]
    values: dict[str, str] = {}

    if settlement is not None:
        if settlement not in SETTLEMENTS:
            return [failed(f"the settlement is one of {' | '.join(SETTLEMENTS)}", offer.path)]
        if settlement == TIME_AND_MATERIAL:
            private = load_private(root, offer.path.parent.name, offer.round)
            if isinstance(private, CheckResult):
                return [private]
            blocked = _blocks_time_and_material(offer, private)
            if blocked:
                return [failed(f"not for time-and-material: {'; '.join(blocked)}", offer.path)]
        values["Settlement"] = settlement

    if rate_set is not None or client_confirmed:
        name = rate_set if rate_set is not None else offer.context.get("Rate set", "").strip()
        if not name:
            return [failed("name the rate set that is meant for the client", offer.path)]
        problem = _rate_set_problem(root, offer, name, client_confirmed)
        if problem is not None:
            return [problem]
        values["Rate set"] = name
        values["Client rates confirmed"] = "yes" if client_confirmed else ""

    old_day = _iso(offer.context.get("Offer date", ""))
    old_until = _iso(offer.context.get("Valid until", ""))
    day = offer_date or old_day
    if offer_date is not None:
        values["Offer date"] = offer_date.isoformat()
        if valid_days is None and old_day and old_until:
            values["Valid until"] = (offer_date + (old_until - old_day)).isoformat()
    if valid_days is not None:
        if day is None:
            return [failed("give the date of the offer first", offer.path)]
        if valid_days < 1:
            return [failed("the days of validity are 1 or more", offer.path)]
        try:
            values["Valid until"] = (day + timedelta(days=valid_days)).isoformat()
        except OverflowError:
            return [failed("the days of validity are too many", offer.path)]

    est = _source(offer)
    if isinstance(est, list):
        return est
    left_out = _left_out(offer.treatments)
    if ai is not None:
        if not uses_ai(est, left_out):
            return [failed("no priced work of this scenario uses AI, so there is nothing to answer", offer.path)]
        if ai not in ("yes", "no"):
            return [failed("the answer about AI is yes or no", offer.path)]
        values["AI"] = ai
    else:
        cell = ai_cell(est, offer.context.get("AI", ""), left_out)
        if cell != offer.context.get("AI", ""):
            values["AI"] = cell

    try:
        text = set_context(read_text(offer.path), values)
    except ValueError as exc:
        return [failed(str(exc), offer.path)]
    return _write(offer.path, text, f"changed: {', '.join(values)}")


def _iso(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        return None


# --- stages and scope ---------------------------------------------------------------------------------

def _contents(offer: Offer, est: Estimate, number: str) -> list[tuple[str, str]]:
    """(id, kind of stage it needs) of the work items and costs that stand in this stage."""
    items = {item.id: stage_kind(item.kind) for item in est.items}
    costs = {cost.id: cost_stage_kind(cost.kind) for cost in est.costs}
    found = [(ref, items[ref]) for r in offer.results if r.stage == number for ref in r.covers if ref in items]
    return found + [(t.item, costs[t.item]) for t in offer.treatments if t.stage == number and t.item in costs]


def set_stage(root: Path, slug: str, number: str, name: str, kind: str) -> list[CheckResult]:
    """Add a stage, or change the name and kind of one."""
    offer = draft_offer(root, slug)
    if isinstance(offer, list):
        return offer
    number, name = str(number), one_line(name)
    if not _STAGE_RE.fullmatch(number):
        return [failed("a stage has a number from 1", offer.path)]
    if not name:
        return [failed("the stage has no name", offer.path)]
    if has_amount(name, offer.context.get("Currency", "")):
        return [failed("the name of a stage holds no amount", offer.path)]
    if kind not in STAGE_KINDS:
        return [failed(f"the kind is one of {' | '.join(STAGE_KINDS)}", offer.path)]
    est = _source(offer)
    if isinstance(est, list):
        return est
    wrong = [ref for ref, needs in _contents(offer, est, number) if needs != kind]
    if wrong:
        return [failed(f"these cannot stand in a {kind} stage: {', '.join(wrong)}", offer.path)]
    stages = [s for s in offer.stages if s.number != number]
    stages.append(Stage(number, name, kind, 0))
    stages.sort(key=lambda s: (not s.number.isdigit(), int(s.number) if s.number.isdigit() else 0))
    try:
        text = replace_rows(read_text(offer.path), "stages", _stage_rows(stages))
    except ValueError as exc:
        return [failed(str(exc), offer.path)]
    return _write(offer.path, text, f"stage {number} is saved")


def remove_stage(root: Path, slug: str, number: str) -> list[CheckResult]:
    root = Path(root)
    offer = draft_offer(root, slug)
    if isinstance(offer, list):
        return offer
    number = str(number)
    if number not in {s.number for s in offer.stages}:
        return [failed("there is no stage with this number", offer.path)]
    held = [ref for r in offer.results if r.stage == number for ref in (r.covers or ("a result",))]
    held += [t.item for t in offer.treatments if t.stage == number]
    private = load_private(root, offer.path.parent.name, offer.round)
    if isinstance(private, CheckResult):
        return [private]
    if private is not None and number in private.settings.own_stages:
        held.append("an own amount")
    if held:
        return [failed(f"stage {number} still holds: {', '.join(held)}; place these elsewhere first", offer.path)]
    try:
        text = replace_rows(read_text(offer.path), "stages",
                            _stage_rows([s for s in offer.stages if s.number != number]))
    except ValueError as exc:
        return [failed(str(exc), offer.path)]
    return _write(offer.path, text, f"stage {number} is removed")


def _items_of(est: Estimate, items: list[str], path: Path) -> dict[str, str] | CheckResult:
    """id -> kind of stage it needs, for every id of `items`."""
    known = {item.id: stage_kind(item.kind) for item in est.items}
    if not items:
        return failed("name the work items", path)
    unknown = [ref for ref in items if ref not in known]
    if unknown:
        return failed(f"no work item of this scenario has the id: {', '.join(unknown)}", path)
    return {ref: known[ref] for ref in items}


def _write_scope(offer: Offer, est: Estimate, results: list[Result],
                 treatments: list[Treatment], message: str) -> list[CheckResult]:
    try:
        text = replace_rows(read_text(offer.path), "scope", _scope_rows(results))
        text = replace_rows(text, "treatments", _treatment_rows(treatments))
        cell = ai_cell(est, offer.context.get("AI", ""), _left_out(treatments))
        if cell != offer.context.get("AI", ""):
            text = set_context(text, {"AI": cell})
    except ValueError as exc:
        return [failed(str(exc), offer.path)]
    return _write(offer.path, text, message)


def place(root: Path, slug: str, items: list[str], stage: str) -> list[CheckResult]:
    """Put work items into a stage, also items that were left out. A result whose items all move goes along with its
    text; an item taken out of a shared result gets a row of its own, with its name."""
    offer = draft_offer(root, slug)
    if isinstance(offer, list):
        return offer
    est = _source(offer)
    if isinstance(est, list):
        return est
    stage = str(stage)
    target = next((s for s in offer.stages if s.number == stage), None)
    if target is None:
        return [failed("there is no stage with this number", offer.path)]
    wanted = _items_of(est, items, offer.path)
    if isinstance(wanted, CheckResult):
        return [wanted]
    wrong = [ref for ref, needs in wanted.items() if needs != target.kind]
    if wrong:
        return [failed(f"these cannot stand in a {target.kind} stage: {', '.join(wrong)}", offer.path)]

    results = []
    for row in offer.results:
        moving = [ref for ref in row.covers if ref in wanted]
        if row.stage == stage or not moving:
            results.append(row)
        elif len(moving) == len(row.covers):
            results.append(replace(row, stage=stage))
        else:
            results.append(replace(row, covers=tuple(r for r in row.covers if r not in wanted)))
    here = {ref for row in results if row.stage == stage for ref in row.covers}
    names = {item.id: item.name for item in est.items}
    results += [Result(stage, names[ref], (ref,), 0) for ref in wanted if ref not in here]
    treatments = [t for t in offer.treatments if t.item not in wanted]
    return _write_scope(offer, est, results, treatments, f"stage {stage}: {', '.join(wanted)}")


def leave_out(root: Path, slug: str, items: list[str], reason: str) -> list[CheckResult]:
    """Leave work items out of the offer, with a reason that stays internal."""
    offer = draft_offer(root, slug)
    if isinstance(offer, list):
        return offer
    reason = one_line(reason)
    if not reason:
        return [failed("leaving work out needs a reason", offer.path)]
    if has_amount(reason, offer.context.get("Currency", "")):
        return [failed("a reason holds no amount", offer.path)]
    est = _source(offer)
    if isinstance(est, list):
        return est
    wanted = _items_of(est, items, offer.path)
    if isinstance(wanted, CheckResult):
        return [wanted]
    results = []
    for row in offer.results:
        kept = tuple(ref for ref in row.covers if ref not in wanted)
        if kept == row.covers:
            results.append(row)
        elif kept:
            results.append(replace(row, covers=kept))
    treatments = [t for t in offer.treatments if t.item not in wanted]
    treatments += [Treatment(ref, LEFT_OUT, "", reason, 0) for ref in wanted]
    return _write_scope(offer, est, results, treatments, f"left out: {', '.join(wanted)}")


# --- costs and people ---------------------------------------------------------------------------------

def _priced(cost: Cost) -> bool:
    return cost.amount() is not None


def _cost_problem(offer: Offer, cost: Cost, treatment: str, stage: str) -> str:
    if treatment not in COST_TREATMENTS:
        return f"{cost.id}: a cost is one of {' | '.join(COST_TREATMENTS)}"
    if treatment == "included" and offer.settlement == TIME_AND_MATERIAL:
        return f"{cost.id}: a cost cannot be included for time-and-material, nothing would carry it"
    if treatment in ("included", "passed-on") and not _priced(cost):
        return f"{cost.id} has no price, so it can only be client-pays or internal"
    if treatment == "included" and not stage:
        return f"{cost.id}: name the stage that includes it"
    if stage:
        target = next((s for s in offer.stages if s.number == stage), None)
        if target is None:
            return "there is no stage with this number"
        if target.kind != cost_stage_kind(cost.kind):
            return f"{cost.id} is {cost_stage_kind(cost.kind)}: it cannot stand in a {target.kind} stage"
    return ""


def treat(root: Path, slug: str, item: str, treatment: str, stage: str = "", reason: str = "") -> list[CheckResult]:
    """Say how one other cost or one role is treated."""
    offer = draft_offer(root, slug)
    if isinstance(offer, list):
        return offer
    reason, stage = one_line(reason), str(stage).strip()
    if has_amount(reason, offer.context.get("Currency", "")):
        return [failed("a reason holds no amount", offer.path)]
    est = _source(offer)
    if isinstance(est, list):
        return est
    cost = next((c for c in est.costs if c.id == item), None)
    if cost is not None:
        problem = _cost_problem(offer, cost, treatment, stage)
    elif item not in roles_of(est):
        named = f"{item}: " if re.fullmatch(r"(?:COST|ROLE|STK|WI)-[0-9]+", item) else ""
        problem = f"{named}not a cost or a role of this scenario"
    elif treatment not in ROLE_TREATMENTS:
        problem = f"{item}: a role is one of {' | '.join(ROLE_TREATMENTS)}"
    else:
        problem = f"{item}: a role has no stage" if stage else ""
    if problem:
        return [failed(problem, offer.path)]
    row = Treatment(item, treatment, stage, reason, 0)
    rows = [row if t.item == item else t for t in offer.treatments]
    if not any(t.item == item for t in offer.treatments):
        rows.append(row)
    try:
        text = replace_rows(read_text(offer.path), "treatments", _treatment_rows(rows))
    except ValueError as exc:
        return [failed(str(exc), offer.path)]
    return _write(offer.path, text, f"{item}: {treatment}")


# --- terms --------------------------------------------------------------------------------------------

def _term_problem(text: str, currency: str) -> str:
    if not text:
        return "a term is empty; write left-out to leave it out"
    if any(not _ALLOWED_PLACEHOLDER_RE.fullmatch(mark) for mark in _PLACEHOLDER_RE.findall(text)):
        return "the only placeholders are {{client}}, {{seller}} and {{amount.name}}"
    if has_amount(_PLACEHOLDER_RE.sub(" ", text), currency):
        return "a term holds no amount: write {{amount.name}} and give its value in the private file"
    return ""


def set_terms(root: Path, slug: str, values: dict[str, str], *, remember: bool,
              run: Callable = run_bounded) -> list[CheckResult]:
    """Write texts of topics into the offer and, with `remember`, keep them for the next offer."""
    root = Path(root)
    offer = draft_offer(root, slug)
    if isinstance(offer, list):
        return offer
    known = [t.topic for t in offer.terms]
    if not values:
        return [failed("name the topics", offer.path)]
    if any(topic not in known for topic in values):
        return [failed(f"the topics are: {', '.join(known)}", offer.path)]
    texts = {topic: one_line(text) for topic, text in values.items()}
    currency = offer.context.get("Currency", "")
    for topic, text in texts.items():
        problem = _term_problem(text, currency)
        if problem:
            return [failed(f"{topic}: {problem}", offer.path)]
    rows = [{"Topic": t.topic, "Text": texts.get(t.topic, t.text)} for t in offer.terms]
    try:
        content = replace_rows(read_text(offer.path), "terms", rows)
    except ValueError as exc:
        return [failed(str(exc), offer.path)]
    results = _write(offer.path, content, f"terms saved: {', '.join(texts)}")
    if remember and results[0].status is CheckStatus.PASSED:
        results += remember_terms(root, texts, run)
    return results


# --- private data -------------------------------------------------------------------------------------

class _Wrong(Exception):
    """A value that is not taken. The message names the field only."""


def _number(value: object, where: str, *, zero: bool = False, most: int | None = None) -> Decimal | None:
    """None for an empty value, which clears the field."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    number = value if isinstance(value, Decimal) else None
    if isinstance(value, str):
        try:
            number = private_number(value)
        except ValueError:
            pass
    if (number is None or not number.is_finite() or number < 0 or (number == 0 and not zero)
            or (most is not None and number > most)):
        rule = f"from 0 to {most}" if most is not None else "above zero"
        raise _Wrong(f"{where} must be a number {rule}, without a point or comma between thousands")
    return number


def _merged(old: dict[str, Decimal], new: object, where: str, valid: Callable[[str], object],
            rule: str) -> dict[str, Decimal]:
    """`old` with the entries of `new`; an empty value removes one, and None or "" removes all."""
    if new is None or new == "":
        return {}
    if not isinstance(new, dict):
        raise _Wrong(f"{where} is a list of names with numbers")
    found = dict(old)
    for key, value in new.items():
        key = str(key)
        if not valid(key):
            raise _Wrong(f"{where}: {rule}")
        number = _number(value, f"{where}, an entry")
        if number is None:
            found.pop(key, None)
        else:
            found[key] = number
    return found


def _parties(value: PrivateOffer, party: dict) -> PrivateOffer:
    if not set(party) <= set(_PARTIES):
        raise _Wrong(f"a party is one of {' | '.join(_PARTIES)}")
    for side, given in party.items():
        if not isinstance(given, dict) or not set(given) <= set(_PARTY_FIELDS):
            raise _Wrong(f"{side} has the fields {', '.join(_PARTY_FIELDS)}")
        value = replace(value, **{side: replace(getattr(value, side),
                                                **{k: str(v or "").strip() for k, v in given.items()})})
    return value


def _new_settings(root: Path, offer: Offer, old: Settings, given: dict) -> Settings:
    if not set(given) <= set(_SETTING_FIELDS):
        raise _Wrong(f"the settings are {', '.join(_SETTING_FIELDS)}")
    if offer.settlement == TIME_AND_MATERIAL:
        refused = [name for name in _PRICED_ONLY if given.get(name) not in (None, "", {})]
        if refused:
            raise _Wrong(f"not for time-and-material: {', '.join(refused)}")
    if given.get("own_total") not in (None, "") and given.get("own_stages") not in (None, "", {}):
        raise _Wrong("give own_total or own_stages, not both")
    values: dict[str, object] = {}
    if "reserve" in given:
        values["reserve"] = _number(given["reserve"], "reserve", zero=True, most=100)
    if "step" in given:
        step = _number(given["step"], "step")
        values["step"] = Decimal(1) if step is None else step
    if "own_total" in given:
        values["own_total"] = _number(given["own_total"], "own_total")
        if values["own_total"] is not None:
            values["own_stages"] = {}
    if "own_stages" in given:
        stages = {s.number for s in offer.stages}
        values["own_stages"] = _merged(old.own_stages, given["own_stages"], "own_stages", stages.__contains__,
                                       "no stage has this number")
        if values["own_stages"]:
            values["own_total"] = None
    if "amounts" in given:
        values["amounts"] = _merged(old.amounts, given["amounts"], "amounts", _AMOUNT_NAME_RE.fullmatch,
                                    "a name has small letters, digits and '-', and starts with a letter")
    if "cost_set" in given:
        name = str(given["cost_set"] or "").strip()
        if name:
            sets = load_rates(root)
            if isinstance(sets, CheckResult):
                raise _Wrong("the rates file cannot be read")
            if name not in sets:
                raise _Wrong("cost_set: there is no rate set with this name")
            if (sets[name].currency, sets[name].amounts) != (offer.context.get("Currency", ""),
                                                             offer.context.get("Amounts", "")):
                raise _Wrong("cost_set: the currency or net and gross differ from the ones of the estimate")
        values["cost_set"] = name
    return replace(old, **values)


def set_private(root: Path, slug: str, *, party: dict[str, dict[str, str]] | None = None,
                settings: dict[str, object] | None = None, run: Callable = run_bounded) -> list[CheckResult]:
    """Change parties and pricing in the private file and renew the seal of the draft: both or neither.

    `party`: {"seller" | "client": {field of `Party`: text}}. `settings`: {field of `Settings`: value}; numbers as
    typed text or Decimal, "" clears, `own_stages` and `amounts` are merged by key. Without both the seal alone is
    renewed, after the file was edited by hand."""
    root = Path(root)
    offer = draft_offer(root, slug)
    if isinstance(offer, list):
        return offer
    old = _private(root, offer)
    if isinstance(old, list):
        return old
    try:
        new = _parties(old, party or {})
        new = replace(new, settings=_new_settings(root, offer, old.settings, settings or {}))
    except _Wrong as exc:
        return [failed(str(exc), offer.path)]
    name, number = offer.path.parent.name, offer.round
    path = private_path(root, name, number)
    before = path.read_bytes()
    saved = save_private(root, name, number, new, run)
    if any(r.status is not CheckStatus.PASSED for r in saved):
        return saved
    changed = [f"{side} {field}" for side, given in (party or {}).items() for field in given] + list(settings or {})
    try:
        write_text(offer.path, set_meta(read_text(offer.path), "pricing_seal", f'"{seal(new)}"'))
    except (OSError, ValueError):
        path.write_bytes(before)
        return [failed("the offer cannot be written, so the private file is as before", offer.path)]
    return [*saved, passed(f"saved: {', '.join(changed) or 'the seal'}", offer.path)]


# --- the source estimate ------------------------------------------------------------------------------

def _newest_approved(folder: Path) -> tuple[Path, Estimate] | str:
    """The newest round that is approved; a newer draft is left alone, a changed approved one is refused."""
    for _round, path in sorted(round_files(folder).items(), reverse=True):
        est = load_estimate(path)
        if isinstance(est, CheckResult):
            return f"{path.name} cannot be read: {est.message}"
        if str(est.art.meta.get("status", "")).strip() != "approved":
            continue
        if est.past_work:
            return "the newest approved round is an estimate of past work"
        differs = [r for r in check_frozen(est.art) if r.status is not CheckStatus.PASSED]
        return f"{path.name}: {differs[0].message}" if differs else (path, est)
    return "there is no approved round of the estimate"


def refresh_source(root: Path, slug: str) -> list[CheckResult]:
    """Put the draft on the newest approved round of its estimate and name what now needs an answer."""
    root = Path(root)
    offer = draft_offer(root, slug)
    if isinstance(offer, list):
        return offer
    found = _newest_approved(offer.estimate_path.parent)
    if isinstance(found, str):
        return [failed(found, offer.path)]
    source, whole = found
    newer = [p.name for n, p in sorted(round_files(source.parent).items()) if n > whole.round]
    notes = [passed(f"a newer round is still a draft: {', '.join(newer)}", offer.path)] if newer else []
    if source.resolve() == offer.estimate_path and offer.art.meta.get("estimate_digest") == whole.art.meta["digest"]:
        return [passed(f"the offer already rests on {source.name}", offer.path), *notes]

    name = offer.context.get("Scenario", "").strip().strip("*`")
    try:
        est = view(whole, name or MAIN_NAME)
    except ValueError:
        return [failed(f"{source.name} has no scenario of this offer", offer.path)]

    items = {item.id: stage_kind(item.kind) for item in est.items}
    costs = {cost.id: cost for cost in est.costs}
    roles = roles_of(est)
    kinds = {stage.number: stage.kind for stage in offer.stages}
    dropped: set[str] = set()
    results = []
    for row in offer.results:
        kept = tuple(ref for ref in row.covers
                     if ref in items and items[ref] == kinds.get(row.stage, items[ref]))
        dropped.update(ref for ref in row.covers if ref not in items)
        if kept == row.covers:
            results.append(row)
        elif kept:
            results.append(replace(row, covers=kept))

    treatments = []
    for row in offer.treatments:
        if row.treatment == LEFT_OUT and row.item in items:
            treatments.append(row)
        elif row.item in roles:
            treatments.append(row)
        elif row.item in costs:
            wrong = row.treatment and _cost_problem(offer, costs[row.item], row.treatment, row.stage)
            treatments.append(replace(row, treatment="", stage="") if wrong else row)
        else:
            dropped.add(row.item)
    known = {t.item for t in treatments}
    treatments += [Treatment(ref, "", "", "", 0) for ref in [*costs, *roles] if ref not in known]

    placed = {ref for row in results for ref in row.covers} | _left_out(treatments)
    need_stage = [ref for ref in items if ref not in placed]
    need_answer = [t.item for t in treatments if not t.treatment]

    values: dict[str, str] = {"Currency": est.currency, "Amounts": est.context.get("Amounts", "")}
    cell = ai_cell(est, offer.context.get("AI", ""), _left_out(treatments))
    values["AI"] = cell
    lost_rates = bool(offer.context.get("Rate set", "").strip()) and (
        (offer.context.get("Currency"), offer.context.get("Amounts")) != (values["Currency"], values["Amounts"]))
    if lost_rates:
        values.update({"Rate set": "", "Client rates confirmed": ""})
    try:
        text = read_text(offer.path)
        text = set_meta(text, "estimate", f'"{source.relative_to(root.resolve()).as_posix()}"')
        text = set_meta(text, "estimate_digest", f'"{whole.art.meta["digest"]}"')
        text = set_context(text, values)
        text = replace_rows(text, "scope", _scope_rows(results))
        text = replace_rows(text, "treatments", _treatment_rows(treatments))
    except ValueError as exc:
        return [failed(str(exc), offer.path)]

    message = [f"the offer now rests on {source.name}"]
    if need_stage:
        message.append(f"need a stage or to be left out: {', '.join(need_stage)}")
    if need_answer:
        message.append(f"need a treatment: {', '.join(need_answer)}")
    if dropped:
        message.append(f"no longer in the estimate and removed: {', '.join(sorted(dropped))}")
    if lost_rates:
        message.append("the currency or net and gross changed: name the rate set again")
    if uses_ai(est, _left_out(treatments)) and cell in ("", NOT_USED):
        message.append("the answer about AI is needed")
    written = _write(offer.path, text, "; ".join(message))
    return written + notes
