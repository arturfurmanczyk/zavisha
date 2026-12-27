"""Questions for one firm, made from the gaps of its newest version, and the Word file that goes to it.

The file holds the request and that firm's own words, and nothing of another firm, of points or of the own estimate. The
finished file is searched before it is written: names and letters of other firms are refused, and so are their prices,
unless the same number stands in this firm's own offer. A question that only hints at another offer passes the program;
the skill forbids it. No question, name or price goes into a message. `docx` is imported only inside the functions.
"""
from __future__ import annotations

import io
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from .config import project_language
from .estimate_export import _DEFAULT_DRAFT_PREFIX, _DRAFT_PREFIX
from .export_files import NewFile, clear_word_properties, mark_draft_word, write_files
from .i18n import text
from .legal_brief import Term
from .outgoing_check import Secrets, file_texts, project_secrets, search, verdict
from .results import CheckResult, CheckStatus
from .rfp_compare import approved_request
from .rfp_offers import (OFFERS_REL, Offer, Offers, Question, Value, Version, known_names, known_prices, load_offers,
                         proposed, save_offers)
from .rfp_spec import Request
from .rfp_totals import gaps, settled

CHECK_ID = "rfp.questions"
TO_SEND_REL = "exports/estimates/rfp/{slug}/to-send/{letter}"
_ALLOWED_IDS = ("REQ", "NFR", "PART", "TQ")
_WITH_WORDS = ("unclear", "differs", "zero")
_TOTALS = ("first", "all", "later", "yearly", "years", "own")
_EXTRA_RE = re.compile(r"EXTRA-([1-9][0-9]*)")
_PLACEHOLDER_RE = re.compile(r"\{\w+\}")
_ILLEGAL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_FIXED = ("rfp.questions.title", "rfp.questions.draft", "rfp.questions.intro", "rfp.questions.about_version",
          "rfp.questions.column_number", "rfp.questions.column_about", "rfp.questions.column_question",
          "rfp.questions.answer_sender", "rfp.question.send_form_again", "rfp.question.older_round",
          "rfp.question.your_words", "rfp.compare.price_kind", "rfp.compare.valid_until",
          *(f"rfp.question.{why}" for why in ("missing", "unclear", "differs", "zero", "partly-no-remark",
                                               "total-differs", "unread", "no-price-kind",
                                               "extra-no-release-or-kind")))


def _offer_of(offers: Offers, offer_id: str) -> Offer | None:
    return next((o for o in offers.offers if o.id == offer_id and o.versions), None)


def _values(version: Version) -> dict[str, Value | None]:
    return {**version.parts, **version.answers, **version.terms,
            **{f"EXTRA-{n}": e.value for n, e in enumerate(version.extras, 1)},
            "price-kind": version.price_kind_read, "valid-until": version.valid_until_read}


def _label(what: str, request: Request, version: Version, lang: str) -> str:
    """What a question is about, as the firm knows it: our part, id or heading, or its own name of a cost."""
    part = next((p for p in request.parts if p.id == what), None)
    if part is not None:
        return f"{what} {part.name}"
    extra = _EXTRA_RE.fullmatch(what)
    if extra and int(extra[1]) <= len(version.extras):
        return version.extras[int(extra[1]) - 1].name
    if what == "price-kind":
        return text("rfp.compare.price_kind", lang)
    if what == "valid-until":
        return text("rfp.compare.valid_until", lang)
    return "" if what in _TOTALS else what


def _firm_words(value: Value | None) -> str:
    """The words of the firm itself; where form and document differ only the quote, never the two readings."""
    if value is None:
        return ""
    return " ".join((value.quote or ("" if value.differs else value.words)).split())


def _generated(request: Request, offer: Offer, lang: str) -> list[Question]:
    version = offer.versions[-1]

    def question(about: str, words: str) -> Question:
        return Question(offer.id, version.number, about, words)

    found = [question("FORM", text("rfp.question.send_form_again", lang))]
    if version.round != request.round:
        return [*found, question("OLDER", text("rfp.question.older_round", lang))]
    shown = settled(request, version)
    values = _values(shown)
    said: set[str] = set()
    for what, why in gaps(request, version):
        words = text(f"rfp.question.{why}", lang).format(what=_label(what, request, shown, lang))
        theirs = _firm_words(values.get(what)) if why in _WITH_WORDS else ""
        if theirs:
            words = f"{words} {text('rfp.question.your_words', lang).format(words=theirs)}"
        if words not in said:   # several totals that differ ask the same thing once
            said.add(words)
            found.append(question(f"{what}:{why}", words))
    return found


def make_questions(request: Request, offers: Offers, offer_id: str, lang: str) -> list[Question]:
    """First a request to send the whole form again, then one question per gap, then the own ones. What the user
    reworded or removed stays so; a removed question is given with `removed=True`."""
    offer = _offer_of(offers, offer_id)
    if offer is None:
        return []
    number = offer.versions[-1].number
    stored = {q.about: q for q in offers.questions if (q.offer, q.version) == (offer_id, number)}
    found = []
    for question in _generated(request, offer, lang):
        kept = stored.get(question.about)
        if kept is not None:
            if kept.own and kept.text:
                question = replace(question, text=kept.text, own=True)
            question = replace(question, removed=kept.removed)
        found.append(question)
    return found + [q for q in stored.values() if q.about.startswith("OWN-")]


# --- changing -----------------------------------------------------------------------------------------

def _result(status: CheckStatus, message: str, location: object = None) -> CheckResult:
    return CheckResult(CHECK_ID, status, message, None if location is None else str(location))


def _refused(message: str) -> CheckResult:
    return _result(CheckStatus.FAILED, message)


def _loaded(root: Path, slug: str, offer_id: str) -> tuple[Request, Offers, Offer] | CheckResult:
    request = approved_request(Path(root), slug)
    if isinstance(request, CheckResult):
        return request
    offers = load_offers(root, slug)
    if isinstance(offers, CheckResult):
        return offers
    offer = _offer_of(offers, offer_id)
    return _refused("there is no such offer with a version") if offer is None else (request, offers, offer)


def _stored(offers: Offers, question: Question) -> Offers:
    """`offers` with this record in place of an earlier one for the same thing."""
    same = (question.offer, question.version, question.about)
    rows = list(offers.questions)
    at = next((i for i, q in enumerate(rows) if (q.offer, q.version, q.about) == same), None)
    if at is None:
        rows.append(question)
    else:
        rows[at] = question
    return replace(offers, questions=tuple(rows))


def _saved(root: Path, slug: str, offers: Offers, message: str) -> CheckResult:
    result = save_offers(root, slug, offers)
    return replace(result, message=message) if result.status is CheckStatus.PASSED else result


def edit_question(root: Path, slug: str, offer_id: str, about: str, *, text: str | None = None,
                  remove: bool = False) -> CheckResult:
    """Reword or remove the question `about` of the newest version."""
    loaded = _loaded(root, slug, offer_id)
    if isinstance(loaded, CheckResult):
        return loaded
    request, offers, offer = loaded
    found = {q.about: q for q in make_questions(request, offers, offer_id, "en")}
    if about not in found:
        return _refused("there is no such question")
    words = " ".join((text or "").split())
    if not remove and not words:
        return _refused("give the new words of the question")
    if remove:
        old = found[about]
        record = replace(old, text=old.text if old.own else "", removed=True)
    else:
        record = Question(offer_id, offer.versions[-1].number, about, words, True)
    return _saved(root, slug, _stored(offers, record), f"{offer_id}: question {'removed' if remove else 'changed'}")


def add_question(root: Path, slug: str, offer_id: str, text: str) -> CheckResult:
    """An own question for the newest version."""
    loaded = _loaded(root, slug, offer_id)
    if isinstance(loaded, CheckResult):
        return loaded
    _request, offers, offer = loaded
    words = " ".join(text.split())
    if not words:
        return _refused("give the words of the question")
    number = offer.versions[-1].number
    used = [int(q.about[4:]) for q in offers.questions
            if (q.offer, q.version) == (offer_id, number) and re.fullmatch(r"OWN-[1-9][0-9]*", q.about)]
    about = f"OWN-{max(used, default=0) + 1}"
    return _saved(root, slug, _stored(offers, Question(offer_id, number, about, words, True)),
                  f"{offer_id}: added {about}")


# --- the file -----------------------------------------------------------------------------------------

def _clean(words: str) -> str:
    return _ILLEGAL_RE.sub("", words)


def _build(request: Request, version: Version, questions: list[Question], lang: str, draft: bool):
    import docx

    def t(key: str) -> str:
        return text(f"rfp.questions.{key}", lang)

    document = docx.Document()
    document.add_heading(t("title"), 0)
    document.add_paragraph(t("intro"))
    document.add_paragraph(t("about_version").format(number=version.number))
    table = document.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    for cell, key in zip(table.rows[0].cells, ("column_number", "column_about", "column_question")):
        cell.text = t(key)
    shown = settled(request, version)
    for number, question in enumerate(questions, start=1):
        what = question.about.rsplit(":", 1)[0] if ":" in question.about else ""
        cells = table.add_row().cells
        cells[0].text = str(number)
        cells[1].text = _clean(_label(what, request, shown, lang)) if what else ""
        cells[2].text = _clean(question.text)
    document.add_paragraph(t("answer_sender"))
    clear_word_properties(document)
    if draft:
        mark_draft_word(document, t("draft"))
    return document


def _kept(request: Request, version: Version, lang: str, others: list[str]) -> list[Term]:
    """What needs no decision: the fixed sentences, the words of our request and the firm's own words. Words that
    hold the name of another firm are never among them."""
    fixed = [piece.strip() for key in _FIXED for piece in _PLACEHOLDER_RE.split(text(key, lang))]
    ours = [p.name for p in request.parts]
    theirs = [e.name for e in version.extras] + list(version.unread)
    theirs += [_firm_words(v) for v in _values(settled(request, version)).values()]
    theirs = [w for w in theirs if not any(name.casefold() in w.casefold() for name in others)]
    return [Term(words, "other", "keep", "") for words in dict.fromkeys((*fixed, *ours, *theirs))
            if any(c.isalpha() for c in words)]


def _secrets(root: Path, slug: str, offer: Offer, request: Request, lang: str) -> Secrets | CheckResult:
    secrets = project_secrets(root)
    if isinstance(secrets, CheckResult):
        return secrets
    prices = known_prices(root)
    if isinstance(prices, CheckResult):
        return prices
    names = known_names(root)
    if isinstance(names, CheckResult):
        return names
    mine = offer.name.casefold()
    own = frozenset().union(*(prices[k] for k, name in names.items() if name.casefold() == mine))
    other = frozenset().union(*(prices[k] for k, name in names.items() if name.casefold() != mine))
    others = [name for name in names.values() if name.casefold() != mine]
    letters = sorted({ident for _slug, ident in names})
    return replace(
        secrets, names=(*request.names, Term(offer.name, "name", "keep", ""),
                        *_kept(request, offer.versions[-1], lang, others)),
        refused_words=(*dict.fromkeys(others), *letters), refused_prices=other - own,
        allowed_amounts=secrets.allowed_amounts | (own - secrets.amounts), allowed_ids=_ALLOWED_IDS)


def _check(secrets: Secrets, name: str, confirm: str | None) -> Callable[[Path], list[CheckResult]]:
    def check(path: Path) -> list[CheckResult]:
        return verdict(search([*file_texts(path), ("file name", name)], secrets), name, confirm)

    return check


def export_questions(root: Path, slug: str, offer_id: str, overwrite: bool = False,
                     confirm: str | None = None) -> list[CheckResult]:
    """Write `to-send/<letter>/questions-<version>.docx` for one firm and record the questions in the offers file."""
    root = Path(root)
    loaded = _loaded(root, slug, offer_id)
    if isinstance(loaded, CheckResult):
        return [loaded]
    request, offers, offer = loaded
    sources = {request.path: request.path.read_bytes()}
    offers_path = root / OFFERS_REL / slug / "offers.yml"
    sources[offers_path] = offers_path.read_bytes()
    lang = project_language(root)
    version = offer.versions[-1]
    questions = [q for q in make_questions(request, offers, offer_id, lang) if not q.removed]
    if not questions:
        return [_refused("there is no question to send")]
    secrets = _secrets(root, slug, offer, request, lang)
    if isinstance(secrets, CheckResult):
        return [secrets]
    draft = bool(proposed(version))
    name = f"questions-{version.number}.docx"
    target = (root / TO_SEND_REL.format(slug=slug, letter=offer_id.removeprefix("OFF-"))
              / (f"{_DRAFT_PREFIX.get(lang, _DEFAULT_DRAFT_PREFIX)}{name}" if draft else name))
    try:
        buffer = io.BytesIO()
        _build(request, version, questions, lang, draft).save(buffer)
    except Exception as exc:  # the text of the exception may hold words of the firm
        return [_result(CheckStatus.ERROR, f"the file cannot be built ({type(exc).__name__})", target)]
    results = write_files(root, [NewFile(target, buffer.getvalue())], overwrite, _check(secrets, name, confirm),
                          sources)
    if any(r.status is not CheckStatus.PASSED for r in results):
        return results
    for question in questions:
        if not question.own:
            offers = _stored(offers, question)
    saved = save_offers(root, slug, offers)
    return results if saved.status is CheckStatus.PASSED else [*results, saved]
