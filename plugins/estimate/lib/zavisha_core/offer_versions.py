"""Versions of an offer: what the client said, the next version and what changed since the one before.

An approved or sent version is never edited. The next one starts as its copy, with a private file of its own.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from .analysis_spec import REVIEW_DAYS, _add_to_index, _write
from .commercial_terms import topics
from .config import project_language
from .diagram_table_write import _locate
from .estimate_digest import check_frozen, is_frozen, mark_sent, set_meta
from .estimate_people import is_known
from .estimate_rates import protected_path
from .estimate_rounds import _insert_section, _restore, _section_span, _without_meta
from .estimate_spec import OUTCOMES, _MissingColumn, _records
from .estimate_tables import replace_rows, write_text
from .i18n import section_title, text as fixed_text
from .offer_edit import (FROZEN, NO_PRIVATE, draft_offer, failed, has_amount, newest_offer, one_line, passed,
                         read_text)
from .offer_letterhead import letterhead_digest, letterhead_path
from .offer_new import set_context
from .offer_paths import offer_files
from .offer_private import PrivateOffer, load_private, new_private, private_path, save_private, seal
from .offer_spec import OFFER_TYPE, Offer, load_offer
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded, slugify

NEXT_ID = "offer.next-version"
REMARK_ID = "offer.remark"
CHANGES_ID = "offer.changes"
_COLUMNS = ("What the client said", "Role", "Outcome", "What changed", "Cause")
_NOT_COPIED = ("digest", "sent", "verified_by", "approved_body")
_SETTINGS = ("Scenario", "Settlement", "Currency", "Amounts", "Rate set", "AI")
_PRIVATE_SETTINGS = ("reserve", "step", "own_total", "own_stages", "amounts")


def _changes_rows(path: Path) -> list[dict[str, str]]:
    return [dict(zip(_COLUMNS, cells)) for cells, _line in _records(path, "changes", _COLUMNS)]


def _with_changes(text: str, rows: list[dict[str, str]], root: Path) -> str:
    """`text` with these rows in the `changes` table; the section is put before the open questions when missing."""
    if not _section_span(text.splitlines(keepends=True), "changes"):
        title = section_title("changes", project_language(root), "Changes")
        header = f"| {' | '.join(_COLUMNS)} |\n|{'---|' * len(_COLUMNS)}\n"
        text = _insert_section(text, f"<!-- section: changes -->\n## {title}\n\n{header}")
    elif "changes" not in _locate(text.splitlines(keepends=True), ("changes",)):
        raise ValueError("the changes section has no table")
    return replace_rows(text, "changes", rows)


# --- remarks ------------------------------------------------------------------------------------------

def record_remark(root: Path, slug: str, *, text: str, role: str, outcome: str,
                  reason: str = "") -> list[CheckResult]:
    """Write one remark of the client into the draft of a version after the first."""
    root = Path(root)
    offer = draft_offer(root, slug, REMARK_ID)
    if isinstance(offer, list):
        return offer
    text, reason = one_line(text), one_line(reason)
    currency = offer.context.get("Currency", "")
    problem = ""
    if offer.round < 2:
        problem = "the first version answers no remark; open the next version first"
    elif not text:
        problem = "the remark is empty"
    elif outcome not in OUTCOMES:
        problem = f"the outcome is one of {' | '.join(OUTCOMES)}"
    elif outcome == "rejected" and not reason:
        problem = "a rejected remark needs a reason"
    elif not is_known(role, root):
        problem = "the role must be a ROLE- or STK- id or a specialisation code"
    elif has_amount(text, currency) or has_amount(reason, currency):
        problem = "a remark and its reason hold no amount: write what is asked without figures"
    if problem:
        return [failed(problem, offer.path, REMARK_ID)]
    try:
        rows = _changes_rows(offer.path)
        rows.append(dict(zip(_COLUMNS, (text, role, outcome, "", reason))))
        write_text(offer.path, _with_changes(read_text(offer.path), rows, root))
    except (_MissingColumn, ValueError, OSError) as exc:
        return [failed(str(exc), offer.path, REMARK_ID)]
    return [passed("the remark is recorded", offer.path, REMARK_ID)]


# --- the next version ---------------------------------------------------------------------------------

def next_version(root: Path, slug: str, now: date | datetime, *, sent: bool,
                 run: Callable = run_bounded) -> tuple[Path, list[CheckResult]]:
    """Open the version after the newest one, which must be approved, or a draft the client received (`sent`, then
    marked so). Any failure leaves all files as they were."""
    root = Path(root)
    moment = now if isinstance(now, datetime) else datetime.combine(now, datetime.min.time())
    offer = newest_offer(root, slug, NEXT_ID)
    if isinstance(offer, list):
        return root / "knowledge" / "offers" / slugify(slug), offer
    source = offer.path

    def refused(message: str) -> tuple[Path, list[CheckResult]]:
        return source, [failed(message, source, NEXT_ID)]

    frozen = is_frozen(offer.art)
    if not frozen and not sent:
        return refused("a draft that nobody received is corrected in place; no new version is needed")
    if frozen and any(r.status is CheckStatus.FAILED for r in check_frozen(offer.art)):
        return refused("the newest version differs from its recorded digest; restore it first")
    name, number = source.parent.name, offer.round
    old = load_private(root, name, number)
    if old is None:
        return refused(NO_PRIVATE)
    if isinstance(old, CheckResult):
        return source, [old]
    if not frozen and offer.art.meta.get("pricing_seal") != seal(old):
        return refused("the private file does not match the seal of this draft: renew the seal, then try again")

    path = source.parent / f"offer-r{number + 1}.md"
    new_private_file = private_path(root, name, number + 1)
    head = letterhead_path(root, name, number)
    new_head = letterhead_path(root, name, number + 1)
    if path.exists() or new_private_file.exists() or new_head.exists():
        return refused(f"files of version {number + 1} already exist; refusing to overwrite")
    if old.letterhead:
        if not head.is_file() or letterhead_digest(head) != old.letterhead:
            return refused(f"the letterhead {head.name} is missing or was changed; restore it first")
        ignored = protected_path(root, new_head.relative_to(root).as_posix(), run)
        if ignored.status is not CheckStatus.PASSED:
            return source, [ignored]

    fresh = new_private()
    value = PrivateOffer(seller=old.seller, client=old.client,
                         settings=replace(old.settings, own_total=None, own_stages={}),
                         letterhead=old.letterhead, key=fresh.key)
    index = root / "knowledge" / "index.md"
    snapshot: dict[Path, bytes | None] = {}
    made: list[Path] = []
    try:
        for target in (source, path, index):
            snapshot[target] = target.read_bytes() if target.is_file() else None
        results: list[CheckResult] = []
        if not frozen:
            results = mark_sent(source, moment)
            if any(r.status is not CheckStatus.PASSED for r in results):
                _restore(snapshot)
                return refused(results[0].message)
        saved = save_private(root, name, number + 1, value, run)
        if any(r.status is not CheckStatus.PASSED for r in saved):
            _restore(snapshot)
            return source, saved
        made.append(new_private_file)
        if old.letterhead:
            made.append(new_head)
            new_head.write_bytes(head.read_bytes())

        today = moment.date()
        text = _without_meta(read_text(source), _NOT_COPIED)
        for key, meta in (("status", "draft"), ("version", '"0.1"'), ("date", today.isoformat()),
                          ("review_by", (today + timedelta(days=REVIEW_DAYS)).isoformat()),
                          ("pricing_seal", f'"{seal(value)}"')):
            text = set_meta(text, key, meta)
        text = set_context(text, {"Offer date": today.isoformat(), "Valid until": ""})
        carried = ([row for row in _changes_rows(source) if row["What the client said"]
                    and row["Outcome"].strip().strip("*`").lower() == "open"] if number > 1 else [])
        text = _with_changes(text, carried, root)
        _write(path, text)
        rel = path.relative_to(root / "knowledge").as_posix()
        results.append(passed(f"created knowledge/{rel}", path, NEXT_ID))
        results.append(_add_to_index(index, rel, OFFER_TYPE.layer, OFFER_TYPE.name))
    except Exception:  # whatever went wrong, no half-made version stays behind
        _restore(snapshot)
        for target in made:
            target.unlink(missing_ok=True)
        return refused("the next version cannot be written")

    notes = ["give the days of validity again"]
    dropped = [label for label, given in (("own total", old.settings.own_total is not None),
                                          ("own amounts of stages", bool(old.settings.own_stages))) if given]
    if dropped:
        notes.append(f"the {' and '.join(dropped)} of the previous version was not taken over: give it again")
    return path, results + saved + [passed("; ".join(notes), path, NEXT_ID)]


# --- what changed -------------------------------------------------------------------------------------

def _plain(text: str) -> str:
    return " ".join(text.split())


def _section(offer: Offer, section: str) -> str:
    """The text of a section without its heading, so that only different white space is no change."""
    lines = offer.art.body.splitlines()
    span = _section_span(lines, section)
    if span is None:
        return ""
    body = lines[span[0] + 1:span[1]]
    heading = next((i for i, line in enumerate(body) if line.strip()), None)
    if heading is not None and body[heading].startswith("## "):
        del body[heading]
    return _plain(" ".join(body))


def _parts(offer: Offer, private: PrivateOffer) -> list[tuple[str, dict[str, object]]]:
    """(kind, {name: content}) of what a version can change, in the order of the table."""
    scope: dict[str, list[tuple[str, tuple[str, ...]]]] = {}
    for row in offer.results:
        scope.setdefault(row.stage, []).append((_plain(row.text), tuple(sorted(row.covers))))
    stages = {s.number: (_plain(s.name), s.kind) for s in offer.stages}
    settings = tuple(_plain(offer.context.get(name, "")) for name in _SETTINGS)
    settings += tuple(getattr(private.settings, name) for name in _PRIVATE_SETTINGS)
    return [
        ("title", {"": _plain(offer.context.get("Title", ""))}),
        ("need", {"": _section(offer, "need")}),
        ("stage", stages),
        ("scope", {number: sorted(scope.get(number, [])) for number in stages}),
        ("treatment", {t.item: (t.treatment, t.stage, _plain(t.reason)) for t in offer.treatments}),
        *((name, {"": _section(offer, name)}) for name in ("client-part", "excluded", "assumptions")),
        ("term", {t.topic: _plain(t.text) for t in offer.terms}),
        ("settings", {"": settings}),
    ]


def _label(kind: str, name: str, lang: str) -> str:
    if kind == "term":
        names = {t.key: t.name for t in topics(lang, request=False)}
        name = names.get(name) or fixed_text("offer.docx.topic_other", lang)
    label = fixed_text(f"offer.change.{kind.replace('-', '_')}", lang)
    return label.format(number=name, item=name, topic=name)


def _differences(old: Offer, old_private: PrivateOffer, new: Offer, private: PrivateOffer,
                 lang: str) -> list[tuple[str, str]]:
    """(key for the cause, what changed) of every difference."""
    found = []
    for (kind, before), (_kind, after) in zip(_parts(old, old_private), _parts(new, private)):
        for name in sorted(set(before) | set(after), key=lambda n: (len(n), n) if kind in ("stage", "scope") else n):
            if before.get(name) == after.get(name):
                continue
            if kind == "scope" and not (name in before and name in after):
                continue  # an added or removed stage says it
            change = "added" if name not in before else "removed" if name not in after else "changed"
            found.append((f"{kind}:{name}" if name else kind,
                          f"{_label(kind, name, lang)}: {fixed_text(f'offer.change.{change}', lang)}"))
    return found


def write_changes(path: Path, causes: dict[str, str]) -> list[CheckResult]:
    """Write into a draft what differs from the version before. `causes` has one entry for each difference, by
    `title`, `need`, `stage:N`, `scope:N`, `treatment:ID`, `client-part`, `excluded`, `assumptions`, `term:topic`
    and `settings`; `price` may have one. A section is named, its text is not repeated."""
    path = Path(path)

    def refused(message: str) -> list[CheckResult]:
        return [failed(message, path, CHANGES_ID)]

    offer = load_offer(path)
    if isinstance(offer, CheckResult):
        return [offer]
    if is_frozen(offer.art) or str(offer.art.meta.get("status", "")).strip() != "draft":
        return refused(FROZEN)
    earlier = {n: p for n, p in offer_files(path.parent).items() if n < offer.round}
    if not earlier:
        return refused("the first version has nothing to compare with")
    root, name, number = path.resolve().parents[3], path.parent.name, max(earlier)
    before = load_offer(earlier[number])
    if isinstance(before, CheckResult):
        return [before]
    privates = [load_private(root, name, n) for n in (number, offer.round)]
    for value in privates:
        if value is None:
            return refused(NO_PRIVATE)
        if isinstance(value, CheckResult):
            return [value]
    old_private, private = privates
    if not private.prices:
        return refused("compute the price of this version first")

    lang = project_language(root)
    found = _differences(before, old_private, offer, private, lang)
    causes = {key: one_line(cause) for key, cause in causes.items()}
    keys = [key for key, _label_ in found]
    unknown = [key for key in causes if key not in keys and key != "price"]
    if unknown:
        return refused(f"nothing changed for: {', '.join(unknown)}")
    without = [key for key in keys if not causes.get(key)]
    if without:
        return refused(f"give the cause of: {', '.join(without)}")
    if any(has_amount(cause, offer.context.get("Currency", "")) for cause in causes.values()):
        return refused("a cause holds no amount")

    price = "price_changed" if private.prices != old_private.prices else "price_unchanged"
    generated = [("", "", "", label, causes[key]) for key, label in found]
    generated.append(("", "", "", fixed_text(f"offer.change.{price}", lang), causes.get("price", "")))
    try:
        rows = [row for row in _changes_rows(path) if row["What the client said"]]
        rows += [dict(zip(_COLUMNS, cells)) for cells in generated]
        write_text(path, _with_changes(read_text(path), rows, root))
    except (_MissingColumn, ValueError, OSError) as exc:
        return refused(str(exc))
    return [passed(f"{len(found)} differences since version {number}", path, CHANGES_ID)]
