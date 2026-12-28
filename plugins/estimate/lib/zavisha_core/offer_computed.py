"""The computed block of the `price` section of an offer, and `refresh`, which writes it with the prices and the seal.

The text holds placeholders for every amount and rate; only hours stand as numbers. The amounts go into the private
file (`offer_price.as_prices`), so the Markdown file never holds one and no message repeats one.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from .artifact import parse_artifact
from .config import project_language
from .estimate_cost_case import _block, _markdown_table, _section_span, _with_block
from .estimate_digest import is_frozen, set_meta
from .estimate_people import display_name, split_code
from .estimate_rates import load_rates
from .estimate_spec import Estimate, format_number
from .estimate_tables import write_text
from .i18n import languages, text
from .offer_paths import offer_files
from .offer_price import (FIXED_PRICE, ONCE, TIME_AND_MATERIAL, YEARLY, as_prices, cost_rows, line_hours, offer_price)
from .offer_private import load_private, private_path, save_private, seal
from .offer_spec import OFFERS_REL, Offer, load_offer, source_estimate
from .results import CheckResult, CheckStatus

_SECTION = "price"
_REFRESH_ID = "offer.refresh"
_FROZEN_ID = "offer.frozen"


def _word(key: str, lang: str) -> str:
    return text(f"offer.docx.{key}", lang)


def _table(header: list[str], rows: list[list[str]], lang: str) -> str:
    return _markdown_table([_word(key, lang) for key in header], rows)


def _fixed_parts(offer: Offer, lang: str) -> list[str]:
    parts = []
    for kind, title, total in ((ONCE, "one_off", "total"), (YEARLY, "yearly", "total_yearly")):
        rows = [[_word("stage", lang).format(number=s.number, name=s.name), f"{{{{price.stage.{s.number}}}}}"]
                for s in offer.stages if s.kind == kind]
        if rows:
            rows.append([_word(total, lang), f"{{{{price.{kind}}}}}"])
            parts.append(f"**{_word(title, lang)}**\n\n{_table(['column_stage', 'column_price'], rows, lang)}")
    return parts


def _hour_parts(offer: Offer, est: Estimate, lang: str) -> list[str]:
    root = offer.path.resolve().parents[3]
    speaks_of_ai = offer.context.get("AI", "").strip().strip("*`").strip().lower() == "yes"
    hours = line_hours(offer, est)
    header = ["column_specialisation", "column_rate", "column_hours_from", "column_hours_to", "column_amount_from",
              "column_amount_to"]
    parts = []
    for kind, title, prefix in ((ONCE, "one_off", ""), (YEARLY, "yearly", "yearly.")):
        rows = []
        for (code, row_kind), value in hours.items():
            if row_kind != kind:
                continue
            shown = code if speaks_of_ai else split_code(code)[0]  # no mode unless the offer speaks of AI
            rows.append([display_name(shown, root, lang), f"{{{{rate.{code}}}}}", format_number(value.low),
                         format_number(value.high), f"{{{{from.{prefix}{code}}}}}", f"{{{{to.{prefix}{code}}}}}"])
        if rows:
            parts.append(f"**{_word(title, lang)}**\n\n{_table(header, rows, lang)}")
    return [*parts, _word("forecast", lang)]


def _passed_on_parts(offer: Offer, est: Estimate, lang: str) -> list[str]:
    names: dict[str, str] = {}
    for cost, answer in cost_rows(offer, est):
        if answer.treatment == "passed-on":
            names.setdefault(cost.id.strip().strip("*`").strip(), cost.name)
    if not names:
        return []
    rows = [[name, f"{{{{cost.{key}}}}}"] for key, name in names.items()]
    return [f"**{_word('passed_on', lang)}**\n\n{_table(['column_cost', 'column_forecast_amount'], rows, lang)}"]


def price_block(offer: Offer, est: Estimate, lang: str) -> str:
    """The text of the price section. ValueError when a role or a cost has no treatment or there is no settlement."""
    if offer.settlement == FIXED_PRICE:
        parts = _fixed_parts(offer, lang)
    elif offer.settlement == TIME_AND_MATERIAL:
        parts = _hour_parts(offer, est, lang)
    else:
        raise ValueError(f"the settlement is not chosen: {FIXED_PRICE} or {TIME_AND_MATERIAL}")
    return "\n\n".join([*parts, *_passed_on_parts(offer, est, lang)])


def _written(content: str) -> str | None:
    """What stands between the computed markers of the price section; None without one pair of them."""
    lines = content.splitlines()
    span = _section_span(lines, _SECTION)
    try:
        block = _block(lines, span) if span else None
    except ValueError:
        return None
    return None if block is None else "\n".join(lines[block[0] + 1:block[1]]).strip()


def block_differs(offer: Offer, est: Estimate) -> bool:
    """True when the block is not a fresh one in any language Zavisha writes, or cannot be computed."""
    written = _written(offer.path.read_text(encoding="utf-8"))
    if written is None:
        return True
    try:
        return all(written != price_block(offer, est, lang).strip() for lang in languages())
    except ValueError:
        return True


def refresh(root: Path, slug: str) -> list[CheckResult]:
    """Compute the newest version of an offer and write its prices, block and seal. With any problem both files stay
    as they were."""
    root = Path(root).resolve()
    folder = root / OFFERS_REL / slug

    def result(status: CheckStatus, message: str, location: Path = folder,
               check_id: str = _REFRESH_ID) -> list[CheckResult]:
        return [CheckResult(check_id, status, message, str(location))]

    try:
        private_path(root, slug, 1)  # refuses a name that is not one of an offer
    except ValueError as exc:
        return result(CheckStatus.FAILED, str(exc))
    versions = offer_files(folder)
    if not versions:
        return result(CheckStatus.FAILED, "there is no such offer")
    number = max(versions)
    path = versions[number]
    art = parse_artifact(path)
    if isinstance(art, CheckResult):
        return [art]
    if is_frozen(art):
        return result(CheckStatus.FAILED, "the offer is approved or sent and is not changed", path, _FROZEN_ID)
    offer = load_offer(path)
    if isinstance(offer, CheckResult):
        return [offer]
    est = source_estimate(offer)
    if isinstance(est, CheckResult):
        return [est]
    old = load_private(root, slug, number)
    if isinstance(old, CheckResult):
        return [old]
    if old is None:
        return result(CheckStatus.FAILED, "the private file of the offer is missing", path)
    sets = load_rates(root)
    if isinstance(sets, CheckResult):
        return [sets]
    rates = sets.get(offer.context.get("Rate set", "").strip().strip("*`").strip())
    if rates is None:
        return result(CheckStatus.FAILED, "the rate set of the offer is not chosen or not in the rates file", path)
    try:
        price = offer_price(offer, est, old, rates)
        body = price_block(offer, est, project_language(root))
        new = replace(old, prices=as_prices(price))
        before = path.read_bytes().decode("utf-8")
        if _section_span(before.splitlines(), _SECTION) is None:
            raise ValueError(f"the offer has no section '{_SECTION}'")
        content = set_meta(_with_block(before, _SECTION, body), "pricing_seal", f'"{seal(new)}"')
    except ValueError as exc:  # the messages of these functions hold no amount
        return result(CheckStatus.FAILED, str(exc), path)

    if new != old:
        saved = save_private(root, slug, number, new)
        if saved[0].status is not CheckStatus.PASSED:
            return saved
    if content != before:
        try:
            write_text(path, content)
        except OSError:
            back = save_private(root, slug, number, old) if new != old else []
            left = any(r.status is not CheckStatus.PASSED for r in back)
            return result(CheckStatus.ERROR, "the offer cannot be written" + (
                "; the private file could not be put back, run the command again" if left else ""), path)
    return result(CheckStatus.PASSED, "the price is computed and kept in the private file", path)
