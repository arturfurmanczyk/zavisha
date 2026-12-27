"""The checks of a request for proposal, as the table of the design says.

A row that fails stops the approval. A row that is `unverified` is a remark: it says what to look at and stops
nothing, so that an approved round, which is never edited, does not fail for what happened after its approval.
"""
from __future__ import annotations

import re
from dataclasses import replace
from datetime import date
from pathlib import Path

from .analysis_checks import check_inputs
from .artifact import Artifact, required_sections
from .estimate_digest import check_frozen, is_frozen
from .estimate_paths import round_files
from .estimate_spec import KINDS, Estimate, load_estimate
from .knowledge_checks import table_rows
from .legal_brief import _COMMON, DECISIONS, Term, _replacement_problem, candidates
from .outgoing_check import _NO_NAMES, Secrets, project_secrets, search
from .results import CheckResult, CheckStatus
from .rfp_new import NO_REQUIREMENTS, approved_requirements, requirement_mark
from .rfp_offers import known_names, known_prices
from .rfp_spec import PAYMENTS, RFP_TYPE, Request, load_request
from .spec_engine import slugify

SOURCE_ID = "rfp.source"
COVERAGE_ID = "rfp.coverage"
PARTS_ID = "rfp.parts"
CRITERIA_ID = "rfp.criteria"
CONTEXT_ID = "rfp.context"
MAPPING_ID = "rfp.mapping"
CONFIDENTIAL_ID = "rfp.confidential"
NO_SECRETS_ID = "rfp.no-secrets"

_REFUSED_KINDS = {"amount": "a known rate or own amount", "other-price": "a price of an offer"}
_ASKED_KINDS = {"amount-alone": "a number equal to a known rate or own amount",
                "other-price-alone": "a number equal to a price of an offer"}

_RELEASES = ("first", "later")
_OUTSIDE = ("our side", "not needed")
_MANY_PARTS = 15
_CURRENCY_RE = re.compile(r"[A-Z]{3}")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_PIECE_RE = re.compile(r"\n\s*\n|\n(?=\s*(?:[-*+]|\d+[.)])\s)")   # a paragraph or a list item ends
_HIDDEN_KINDS = ("name", "undecided", "amount", "amount-alone")      # what the export refuses of a name
_OUTWARD = ("REQ", "NFR", "PART", "TQ")                             # as `rfp_export`: the ids a firm may read
# what the export refuses beyond names and amounts: kind of a finding -> what the user reads
_EXPORT_KINDS = {"id": "an internal id", "path": "a path of the project or of a computer",
                 "leftover": "a placeholder or a comment that was left over", "personal-data": "personal data",
                 "other-firm": "the name of a firm that sent an offer"}


def _rows(check_id: str, messages: list[str], passed: str, path: Path) -> list[CheckResult]:
    if not messages:
        return [CheckResult(check_id, CheckStatus.PASSED, passed, str(path))]
    return [CheckResult(check_id, CheckStatus.FAILED, message, str(path)) for message in messages]


def _remark(check_id: str, message: str, path: Path) -> CheckResult:
    return CheckResult(check_id, CheckStatus.UNVERIFIED, message, str(path))


# --- source -------------------------------------------------------------------------------------------

def _check_source(request: Request, root: Path) -> list[CheckResult]:
    today = approved_requirements(root)
    frozen = is_frozen(request.art)
    if today is None:
        if frozen:
            return [_remark(SOURCE_ID, "the requirements are no longer approved; propose a new round once they are",
                            request.path)]
        return _rows(SOURCE_ID, [NO_REQUIREMENTS], "", request.path)
    now = {r.id: requirement_mark(r) for r in today}
    if frozen:
        stored = request.art.meta.get("requirement_marks")
        was = stored if isinstance(stored, dict) else {}
    else:
        was = {r.id: requirement_mark(r) for r in request.requirements}
    differing = sorted({*(ref for ref in was if was[ref] != now.get(ref)), *(ref for ref in now if ref not in was)})
    if frozen and differing:
        return [_remark(SOURCE_ID, f"the approved requirements changed after this round: {', '.join(differing)}; "
                                   "decide about a new round with /estimate:rfp", request.path)]
    messages = [f"the requirements differ from the approved ones: {', '.join(differing)}; copy them again"] \
        if differing else []
    return _rows(SOURCE_ID, messages, "the requirements are those approved", request.path)


# --- coverage and parts -------------------------------------------------------------------------------

def _check_coverage(request: Request) -> list[CheckResult]:
    parts = {p.id for p in request.parts}
    requirements = [r.id for r in request.requirements]
    covered = {ref for p in request.parts for ref in p.covers}
    messages: list[str] = []
    seen: set[str] = set()
    for side in request.sides:
        subject, where = side.subject, side.where.lower()
        known_kind = subject.lower() in KINDS
        name = subject.lower() if known_kind else subject
        if not known_kind and subject not in requirements:
            messages.append(f"our side: '{subject}' is neither a kind of work nor a requirement of the request")
            continue
        if name in seen:
            messages.append(f"our side: {name} stands twice")
        seen.add(name)
        if where in _OUTSIDE:
            if not side.reason.strip():
                messages.append(f"our side: {name} is left out without a reason")
        elif not known_kind:
            messages.append(f"our side: {name} must be 'our side' or 'not needed'; a part names it in Covers")
        else:
            refs = [ref.strip() for ref in side.where.split(",") if ref.strip()]
            unknown = [ref for ref in refs if ref not in parts]
            if unknown or not refs:
                messages.append(f"our side: {name}: Where must be part ids of the request, 'our side' or "
                                "'not needed'")
        if not known_kind and name in covered:
            messages.append(f"our side: {name} is covered by a part and left out too")
    messages += [f"the kind of work '{kind}' has no answer in our side" for kind in KINDS if kind not in seen]
    messages += [f"{ref} is in no part and not left out with a reason" for ref in requirements
                 if ref not in covered and ref not in seen]
    return _rows(COVERAGE_ID, messages, "every requirement and every kind of work has a place", request.path)


def _ids_problems(ids: list[str], prefix: str) -> list[str]:
    bad = [f"'{ref}' is not a {prefix} id" for ref in ids if not re.fullmatch(rf"{prefix}-\d+", ref)]
    return bad + [f"{ref} stands twice" for ref in sorted({r for r in ids if ids.count(r) > 1})]


def _check_parts(request: Request) -> list[CheckResult]:
    requirements = {r.id for r in request.requirements}
    messages = _ids_problems([p.id for p in request.parts], "PART")
    messages += _ids_problems([t.id for t in request.terms], "TQ")
    messages += _ids_problems([r.id for r in request.requirements], "(?:REQ|NFR)")
    if not request.parts:
        messages.append("there is no part to price")
    for part in request.parts:
        outside = [ref for ref in part.covers if ref not in requirements]
        if outside:
            messages.append(f"{part.id}: Covers names {', '.join(outside)}, which the request does not hold")
        if part.payment not in PAYMENTS:
            messages.append(f"{part.id}: Payment must be {' or '.join(PAYMENTS)}")
        if part.release not in _RELEASES:
            messages.append(f"{part.id}: Release must be {' or '.join(_RELEASES)}")
    rows = _rows(PARTS_ID, messages, f"{len(request.parts)} parts", request.path)
    if len(request.parts) > _MANY_PARTS:
        rows.append(_remark(PARTS_ID, f"{len(request.parts)} parts; more than {_MANY_PARTS} are hard to compare",
                            request.path))
    return rows


# --- criteria, context, mapping -----------------------------------------------------------------------

def _check_criteria(request: Request) -> list[CheckResult]:
    messages = _ids_problems([c.id for c in request.criteria], "CRIT")
    weights = [c.weight for c in request.criteria]
    given = [w for w in weights if w is not None]
    if given and len(given) < len(weights):
        messages.append("some weights are empty; give all of them or none")
    elif given and sum(given) != 100:
        messages.append(f"the weights add up to {sum(given)}, not 100")
    return _rows(CRITERIA_ID, messages, "the weights are whole", request.path)


def _is_date(text: str) -> bool:
    if not _DATE_RE.fullmatch(text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _check_context(request: Request) -> list[CheckResult]:
    def cell(name: str) -> str:
        return request.context.get(name, "").strip().strip("*`").strip()

    messages: list[str] = []
    if not _CURRENCY_RE.fullmatch(cell("Currency")):
        messages.append("the context has no currency (three capital letters)")
    if request.amounts not in ("net", "gross"):
        messages.append("Amounts must be net or gross")
    if not _is_date(cell("Answer by")):
        messages.append("the context has no day of answer (YYYY-MM-DD)")
    if not re.fullmatch(r"[1-9][0-9]{0,3}", cell("Valid for days")):
        messages.append("Valid for days must be a whole number of days")
    if cell("Round") != str(request.round):
        messages.append("Round differs from the round in the file name")
    return _rows(CONTEXT_ID, messages, "the settings of the round are there", request.path)


def _check_mapping(request: Request, root: Path) -> list[CheckResult]:
    used = [(m, ref) for m in request.mapped for ref in (*m.items, *m.costs)]
    given = request.context.get("Estimate", "").strip().strip("*`").strip()
    messages: list[str] = []
    items: set[str] | None = None  # None: there is no estimate to compare with
    costs: set[str] | None = None
    if given.lower() != "none":
        estimate = request.estimate
        if estimate is None or slugify(estimate[0]) != estimate[0]:
            messages.append("Estimate must be `<slug> r<round>` or `none`")
        else:
            file = root / "knowledge" / "estimates" / estimate[0] / f"estimate-r{estimate[1]}.md"
            loaded = load_estimate(file) if file.is_file() else None
            if not isinstance(loaded, Estimate):
                messages.append(f"the estimate {given} is missing or cannot be read")
            else:
                items = {i.id.strip().strip("*`") for i in loaded.items}
                costs = {c.id.strip().strip("*`") for c in loaded.costs}
    elif used:
        messages.append("the request names no estimate, so the work mapping stays empty")
    parts = {p.id for p in request.parts}
    taken: dict[str, str] = {}
    for mapped in request.mapped:
        if (mapped.items or mapped.costs) and mapped.part not in parts:
            messages.append(f"work mapping: '{mapped.part}' is not a part of the request")
        for refs, known in ((mapped.items, items), (mapped.costs, costs)):
            for ref in refs:
                if known is not None and ref not in known:
                    messages.append(f"work mapping: {ref} is not in the estimate")
                if ref in taken:
                    messages.append(f"work mapping: {ref} is in {taken[ref]} and again in {mapped.part}")
                taken.setdefault(ref, mapped.part)
    return _rows(MAPPING_ID, messages, "the work mapping fits the estimate", request.path)


# --- names --------------------------------------------------------------------------------------------

def _outgoing(request: Request) -> list[tuple[str, str]]:
    """(section, text) of the words of a request that a firm may read. Ids and the reasons of our side are not among
    them, and neither is a criterion not shown to firms."""
    found = [("context", request.context.get("Subject", ""))]
    for section in ("background", "scope"):
        body = _COMMENT_RE.sub(" ", request.art.sections.get(section, ""))
        body = "\n".join("" if line.lstrip().startswith("#") else line for line in body.splitlines())
        # a paragraph is one text, so that a name wrapped over two lines is one name, as in the finished file
        found += [(section, piece) for piece in _PIECE_RE.split(body)]
    for part in request.parts:
        found += [("parts", part.name), ("parts", part.includes)]
    for requirement in request.requirements:
        found += [("requirements", requirement.text), ("requirements", requirement.measure)]
    for term in request.terms:
        found += [("terms", term.question), ("terms", term.condition)]
    found += [("criteria", c.name) for c in request.criteria if c.shown]
    return [(section, text) for section, text in found if text.strip()]


def outgoing_texts(request: Request) -> list[str]:
    """The words a firm may read, one piece each, and the descriptions that stand in for hidden names."""
    replacements = [t.replace_with for t in request.names if t.decision.strip() == "replace"]
    return [text for _, text in _outgoing(request)] + [text for text in replacements if text.strip()]


def undecided_names(request: Request, root: Path) -> list[Term]:
    """Names in the outgoing text that are not in the confidential table. Currencies are no names. Amounts, and a
    single word that only opens a sentence, are asked about when the file is made."""
    listed = {t.term.casefold() for t in request.names}
    currencies = _NO_NAMES | {request.currency.casefold()}
    found = candidates(root, "\n".join(outgoing_texts(request)))
    return [t for t in found if t.kind not in ("amount", "opener") and t.term.casefold() not in listed
            and not all(word in currencies for word in t.term.casefold().split())]


def _hidden_in_text(request: Request) -> list[str]:
    """Where a name or an amount that must not go out still stands, found with the search of the export."""
    secrets = Secrets(frozenset(), frozenset(), tuple(request.names), undecided_names="ignore")
    messages = []
    for found in search(_outgoing(request), secrets):
        if found.refused and found.kind in _HIDDEN_KINDS:
            word = found.around.partition("«")[2].partition("»")[0]
            what = f"'{word}'" if found.kind in ("name", "undecided") else "a hidden amount"
            messages.append(f"{what} must not go out and stands in section '{found.place}'; reword it (requirements "
                            "are changed where they are approved, then copied again)")
    return list(dict.fromkeys(messages))


def _check_confidential(request: Request, root: Path) -> list[CheckResult]:
    messages: list[str] = []
    for term in request.names:
        decision = term.decision.strip()
        if decision not in DECISIONS or decision in ("", "keep-internal"):
            messages.append(f"'{term.term}' has no decision for a file that goes out; record keep or replace")
        elif decision == "replace":
            problem = _replacement_problem(term, request.names, [])
            if problem:
                messages.append(problem)
    messages += [f"'{t.term}' is not on the list, so it has no decision; record keep or replace"
                 for t in undecided_names(request, root)]
    messages += _hidden_in_text(request)
    rows = _rows(CONFIDENTIAL_ID, messages, "no name waits for a decision", request.path)
    if messages and is_frozen(request.art):  # an approved round cannot be edited; the export still searches
        return [_remark(CONFIDENTIAL_ID, message, request.path) for message in messages]
    return rows


# --- secrets ------------------------------------------------------------------------------------------

def _body_lines(path: Path) -> list[tuple[str, str]]:
    """(line, text) of the file below its frontmatter, which holds only fingerprints and dates."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    start = 0
    if lines and lines[0].strip() == "---":
        start = next((i + 1 for i in range(1, len(lines)) if lines[i].strip() == "---"), 0)
    return [(f"line {number}", line) for number, line in enumerate(lines[start:], start + 1) if line.strip()]


def _has_estimate(root: Path) -> bool:
    base = root / "knowledge" / "estimates"
    return base.is_dir() and any(round_files(folder) for folder in base.iterdir())


def _check_no_secrets(request: Request, root: Path) -> list[CheckResult]:
    """Rates, own amounts and prices of offers in the request. What cannot be searched for is a remark, so that a
    colleague who has neither the rates nor the offers can approve; the check before a file goes out stays strict."""
    def unsearched(reason: str) -> CheckResult:
        return _remark(NO_SECRETS_ID, f"not searched: {reason}", request.path)

    secrets = project_secrets(root)
    if isinstance(secrets, CheckResult):
        return [unsearched(secrets.message)]
    remarks = []
    prices = known_prices(root)
    if isinstance(prices, CheckResult):
        remarks.append(unsearched(prices.message))
        prices = {}
    if secrets.no_rates_file and _has_estimate(root):
        remarks.append(unsearched("there is no rates file, so known rates and what is computed from them are unknown"))
    secrets = replace(secrets, refused_prices=frozenset().union(*prices.values()), undecided_names="ignore",
                      currencies=tuple({*secrets.currencies, request.currency} - {""}))
    frozen = is_frozen(request.art)
    found = []
    for each in search(_body_lines(request.path), secrets):
        location = f"{request.path}:{each.place.removeprefix('line ')}"
        if each.kind in _REFUSED_KINDS:
            status = CheckStatus.UNVERIFIED if frozen else CheckStatus.FAILED
            found.append(CheckResult(NO_SECRETS_ID, status, f"{_REFUSED_KINDS[each.kind]} stands in the request",
                                     location))
        elif each.kind in _ASKED_KINDS:
            found.append(CheckResult(NO_SECRETS_ID, CheckStatus.UNVERIFIED, _ASKED_KINDS[each.kind], location))
    if found or remarks:
        return found + remarks
    return _rows(NO_SECRETS_ID, [], "no known rate, own amount or price of an offer", request.path)


# --- what the export would refuse --------------------------------------------------------------------

def _firm_names(root: Path) -> list[str]:
    names = known_names(root)
    return [] if isinstance(names, CheckResult) else sorted({n for n in names.values() if n.strip()})


def _unnamed(rows: list[CheckResult], firms: list[str]) -> list[CheckResult]:
    """`rows` without the name of any firm, or a word of it: a message never says who sent an offer."""
    words = {w for name in firms for w in (name, *name.split()) if len(w) > 1 and w.casefold() not in _COMMON}
    if not words:
        return rows
    pattern = re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, sorted(words, key=len, reverse=True)))})(?!\w)",
                         re.IGNORECASE)
    return [replace(row, message=pattern.sub("***", row.message)) for row in rows]


def _export_texts(request: Request) -> list[tuple[str, str]]:
    """What a firm may read, with the cells of the files that are no prose: the currency and the list of changes."""
    changes = table_rows(request.path, "changes") if request.round >= 2 else []
    return (_outgoing(request) + [("context", request.currency)]
            + [("changes", cell) for row in changes for cell in row.cells])


def _check_export(request: Request, root: Path, reported: list[CheckResult]) -> list[CheckResult]:
    """What the export would refuse in the words of a request, found by its search with its settings. `reported` are
    the rows of the checks before, so that one thing is not said twice. What the export only asks about stays out:
    it is asked when the file is made."""
    secrets = project_secrets(root)
    if isinstance(secrets, CheckResult):  # no rate can be searched for (a remark above); everything else still can
        secrets = Secrets(frozenset(), frozenset(), (), root=root)
    prices, names = known_prices(root), known_names(root)
    messages: list[str] = []
    if isinstance(prices, CheckResult) or isinstance(names, CheckResult):
        messages.append("the offers cannot be read, so what they forbid cannot be searched for")
        prices, names = {}, {}
    secrets = replace(secrets, names=tuple(request.names), allowed_ids=_OUTWARD,
                      refused_words=tuple(sorted(set(names.values()))),
                      refused_prices=frozenset().union(*prices.values()),
                      currencies=tuple(sorted({*secrets.currencies, request.currency} - {""})))
    said = " ".join(row.message for row in reported if row.status is not CheckStatus.PASSED).casefold()
    stopped = any(row.status is CheckStatus.FAILED and row.check_id in (CONFIDENTIAL_ID, NO_SECRETS_ID)
                  for row in reported)
    for found in search(_export_texts(request), secrets):
        if not found.refused:
            continue
        where = f"stands in section '{found.place}'"
        word = found.around.partition("«")[2].partition("»")[0]
        if found.kind in _EXPORT_KINDS:
            messages.append(f"{_EXPORT_KINDS[found.kind]} {where}; the export would refuse it")
        elif found.kind == "undecided" and f"'{word.casefold()}'" not in said:
            messages.append(f"'{word}' is not on the list, so it has no decision, and {where}; record keep or replace")
        elif found.kind in ("amount", "amount-alone", "other-price") and not stopped:
            messages.append(f"an amount that must not go out {where}; the export would refuse it")
    return [CheckResult(NO_SECRETS_ID, CheckStatus.UNVERIFIED if is_frozen(request.art) else CheckStatus.FAILED,
                        message, str(request.path)) for message in dict.fromkeys(messages)]


# --- all of them --------------------------------------------------------------------------------------

def check_request(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    """All checks of one parsed request. Another artifact type yields no results."""
    if art.meta.get("artifact") != "rfp":
        return []
    root = Path(root)
    request = load_request(art.path)
    sections = list(RFP_TYPE.sections)
    if not isinstance(request, CheckResult) and request.round >= 2:
        sections.append("changes")
    results = required_sections(art, sections) + check_inputs(art, root)
    results += check_frozen(art)  # before the tables are read: a file with a broken table can be changed too
    if isinstance(request, CheckResult):
        return results + [request]
    results += _check_source(request, root)
    results += _check_coverage(request)
    results += _check_parts(request)
    results += _check_criteria(request)
    results += _check_context(request)
    results += _check_mapping(request, root)
    names = _check_confidential(request, root) + _check_no_secrets(request, root)
    refused = _check_export(request, root, names)
    if refused:  # "nothing found" would contradict what was found
        names = [r for r in names if not (r.check_id == NO_SECRETS_ID and r.status is CheckStatus.PASSED)]
    return results + _unnamed(names + refused, _firm_names(root))
