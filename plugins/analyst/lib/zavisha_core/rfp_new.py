"""Create a request for proposal from the approved requirements, open the next round, and mark a round as sent.

Requirements are copied with their text of that day and a fingerprint each, without the references of the project: a
firm cannot read them, and a finished file must not hold them. No path here approves anything.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from pathlib import Path

from .analysis_spec import REVIEW_DAYS, _add_to_index, _read, _set_meta, _write
from .artifact import Artifact, parse_artifact, parse_text
from .config import project_language
from .diagram_table_write import _locate
from .estimate_digest import check_frozen, content_digest, is_frozen, set_meta
from .estimate_new import _cell, _prepare
from .estimate_rounds import _insert_section, _restore, _section_span, _without_meta
from .estimate_tables import edit_row, replace_rows, write_text
from .i18n import localize_template, section_title
from .knowledge_checks import ID_PREFIXES, is_placeholder, table_rows
from .results import CheckResult, CheckStatus
from .rfp_paths import is_request_path, newest_round, round_files, round_of
from .rfp_spec import RFP_REL, RFP_TYPE, Request, Requirement, load_request
from .spec_engine import slugify

CREATE_ID = "rfp.create"
REQUIREMENTS_ID = "rfp.requirements"
NEXT_ID = "rfp.next-round"
CHANGES_ID = "rfp.changes"
SENT_ID = "rfp.sent"
NO_REQUIREMENTS = ("no approved requirements with a row to copy; write and approve them first with "
                   "/analyst:requirements-spec")

_NOT_COPIED = ("digest", "sent", "verified_by", "approved_body")
_CURRENCY_RE = re.compile(r"[A-Z]{3}")
_ESTIMATE_RE = re.compile(r"(\S+) r([1-9][0-9]{0,5})")
# (section, id prefix, has a measure)
_SECTIONS = (("functional", "REQ"), ("non-functional", "NFR"))
# Ids a firm may read; every other id of the project is taken out of the copied text.
_OUTWARD = ("REQ", "NFR", "PART", "TQ")
_INTERNAL = "|".join(p for p in ID_PREFIXES if p not in _OUTWARD)
_ANCHOR = r"(?:#(?:page|sheet|slide)-[\w\-]+(?:\.[\w\-]+)*|@\d{1,2}:\d{2}:\d{2})"
_SOURCE = rf"(?<![\w-])(?:S|INT)-\d+{_ANCHOR}?(?![\w-])"
_REFERENCE = rf"{_SOURCE}|(?<![\w-])(?:(?:{_INTERNAL})-\d+|SPEC-[a-z]+(?:-[a-z]+)*)(?![\w-])"
_REFERENCE_RE = re.compile(_REFERENCE)
_SOURCE_RE = re.compile(_SOURCE)
_BRACKET_RE = re.compile(r"\s*(?:\(([^()\[\]]*)\)|\[([^()\[\]]*)\](?!\())")
# Words that only introduce a reference, so a bracket holding nothing else goes with it.
_LEAD_RE = re.compile(r"(?i)(?<!\w)(?:see also|see|cf\.?|from|per|source|sources|zob\.?|patrz|źródło|wg|and|i)(?!\w)")


def _result(check_id: str, status: CheckStatus, message: str, path: Path) -> list[CheckResult]:
    return [CheckResult(check_id, status, message, str(path))]


def _refused(check_id: str, message: str, path: Path) -> tuple[Path, list[CheckResult]]:
    return path, _result(check_id, CheckStatus.FAILED, message, path)


# --- the requirements ---------------------------------------------------------------------------------

def _without_references(text: str) -> str:
    """`text` without the references of the project, in brackets or written as a source."""

    def bracket(match: re.Match) -> str:
        inner = match.group(1) if match.group(1) is not None else match.group(2)
        if not _REFERENCE_RE.search(inner):
            return match.group(0)
        rest = _LEAD_RE.sub(" ", _REFERENCE_RE.sub(" ", inner))
        if not rest.strip(" ,;:/&-"):
            return ""
        kept = re.sub(r"\s*([,;])(?:\s*[,;])+", r"\1", " ".join(_REFERENCE_RE.sub("", inner).split()))
        opening = match.group(0).lstrip()[0]
        closing = ")" if opening == "(" else "]"
        space = match.group(0)[:len(match.group(0)) - len(match.group(0).lstrip())]
        return f"{space}{opening}{kept.strip(' ,;')}{closing}"

    text = _SOURCE_RE.sub("", _BRACKET_RE.sub(bracket, text))
    return re.sub(r" +([.,;:!?])", r"\1", " ".join(text.split())).strip(" ,;")


def approved_requirements(root: Path) -> list[Requirement] | None:
    """The requirements of the approved requirement specifications, as a firm would read them; None without one.

    A requirement marked `wont` is not ordered, so it is left out."""
    knowledge = Path(root) / "knowledge"
    found: dict[str, Requirement] = {}
    approved = False
    for path in sorted(knowledge.rglob("*.md")) if knowledge.is_dir() else []:
        art = parse_artifact(path)
        if (isinstance(art, CheckResult) or art.meta.get("artifact") != "requirements-spec"
                or art.meta.get("status") != "approved"):
            continue
        approved = True
        for section, prefix in _SECTIONS:
            for row in table_rows(path, section):
                ref = row.cells[0].strip().strip("*`").strip() if row.cells else ""
                if not re.fullmatch(rf"{prefix}-\d+", ref) or is_placeholder(row):
                    continue
                header = [h.strip().strip("*`").strip().lower() for h in (row.header or [])]
                values = {name: row.cells[i] for i, name in enumerate(header) if i < len(row.cells)}
                priority = values.get("priority", "").strip().strip("*`").strip().lower()
                if priority == "wont":
                    continue
                measure = _without_references(values.get("measure", "")) if section == "non-functional" else ""
                found.setdefault(ref, Requirement(ref, _without_references(values.get("requirement", "")),
                                                  priority, measure, row.line))
    return list(found.values()) if approved else None


def requirement_mark(requirement: Requirement) -> str:
    """The fingerprint of what a firm reads of one requirement."""
    full = "\n".join(" ".join(text.split()) for text in
                     (requirement.text, requirement.priority.lower(), requirement.measure))
    return hashlib.sha256(full.encode("utf-8")).hexdigest()[:16]


def _with_requirements(text: str, requirements: list[Requirement], path: Path) -> str:
    """`text` with the requirement rows and their fingerprints. Raises ValueError when it cannot be edited safely."""
    rows = [{"ID": r.id, "Requirement": r.text, "Priority": r.priority, "Measure": r.measure} for r in requirements]
    marks = {r.id: requirement_mark(r) for r in sorted(requirements, key=lambda r: r.id)}
    edited = set_meta(replace_rows(text, "requirements", rows), "requirement_marks", json.dumps(marks))
    check = parse_text(edited, path)
    if isinstance(check, CheckResult) or check.meta.get("requirement_marks") != marks:
        raise ValueError("the request cannot be edited safely")
    return edited


def _draft(path: Path, check_id: str) -> Request | list[CheckResult]:
    request = load_request(path)
    if isinstance(request, CheckResult):
        return [request]
    if is_frozen(request.art) or request.art.meta.get("status") != "draft":
        return _result(check_id, CheckStatus.FAILED,
                       "only a draft is changed; open a new round with /estimate:rfp", path)
    return request


def refresh_requirements(path: Path, root: Path) -> list[CheckResult]:
    """Copy the approved requirements of today into a draft request."""
    path = Path(path)
    request = _draft(path, REQUIREMENTS_ID)
    if isinstance(request, list):
        return request
    requirements = approved_requirements(root)
    if not requirements:
        return _result(REQUIREMENTS_ID, CheckStatus.FAILED, NO_REQUIREMENTS, path)
    try:
        write_text(path, _with_requirements(path.read_bytes().decode("utf-8"), requirements, path))
    except ValueError as exc:
        return _result(REQUIREMENTS_ID, CheckStatus.FAILED, str(exc), path)
    return _result(REQUIREMENTS_ID, CheckStatus.PASSED, f"copied {len(requirements)} requirements", path)


# --- create -------------------------------------------------------------------------------------------

def _value_problem(root: Path, subject: str, currency: str, amounts: str, answer_by: date, valid_days: int,
                   running_years: int, estimate: str) -> str | None:
    if not subject.strip():
        return "the subject is empty"
    if not _CURRENCY_RE.fullmatch(currency):
        return f"currency '{currency}' is not three capital letters"
    if amounts not in ("net", "gross"):
        return "amounts must be net or gross"
    if not isinstance(answer_by, date):
        return "the day by which the firms answer is missing"
    if valid_days < 1 or running_years < 1:
        return "days of validity and running years must be 1 or more"
    if estimate != "none":
        match = _ESTIMATE_RE.fullmatch(estimate)
        if not match or slugify(match.group(1)) != match.group(1):
            return "the estimate must be 'none' or '<slug> r<round>'"
        file = root / "knowledge" / "estimates" / match.group(1) / f"estimate-r{match.group(2)}.md"
        if not file.is_file():
            return f"there is no estimate {estimate}"
    return None


def create_request(root: Path, slug: str, templates_dir: Path, now: date, *, subject: str, currency: str,
                   amounts: str = "net", answer_by: date, valid_days: int, running_years: int = 3,
                   estimate: str = "none") -> tuple[Path, list[CheckResult]]:
    """Create round 1 of a request with the approved requirements in it. Refused when any round exists."""
    root, templates_dir = Path(root), Path(templates_dir)
    name = slugify(slug)
    if not name:
        return _refused(CREATE_ID, f"'{slug}' gives an empty slug", root)
    path = root / RFP_REL / name / "rfp-r1.md"
    if round_files(path.parent) or path.exists():
        return _refused(CREATE_ID, f"a request '{name}' already exists; refusing to overwrite", path)
    problem = _value_problem(root, subject, currency, amounts, answer_by, valid_days, running_years, estimate)
    if problem:
        return _refused(CREATE_ID, problem, path)
    requirements = approved_requirements(root)
    if not requirements:
        return _refused(CREATE_ID, NO_REQUIREMENTS, path)
    # `changes` is written from round 2.
    text = _prepare(root, "rfp", templates_dir, now, ("changes",))
    if text is None:
        return _refused(CREATE_ID, "template rfp.md not found", path)
    context = {"Subject": subject.strip(), "Round": 1, "Currency": currency, "Amounts": amounts,
               "Answer by": answer_by.isoformat(), "Valid for days": valid_days, "Running years": running_years,
               "Estimate": estimate}
    for field, value in context.items():
        row = f"| {field} | {_cell(value)} |"
        text = re.sub(rf"(?m)^\| {re.escape(field)} \|.*$", lambda _m, r=row: r, text, count=1)
    try:
        text = _with_requirements(text, requirements, path)
    except ValueError as exc:
        return _refused(CREATE_ID, str(exc), path)
    return _save(root, path, text, CREATE_ID, now)


def _save(root: Path, path: Path, text: str, check_id: str, now: date) -> tuple[Path, list[CheckResult]]:
    """Write the request and list it in knowledge/index.md, which is created when it is missing."""
    index = root / "knowledge" / "index.md"
    results: list[CheckResult] = []
    if not index.is_file():
        from .estimate_new import _INDEX  # the text of a new index, with its translations
        _write(index, _set_meta(localize_template(_INDEX, project_language(root)), {"date": now.isoformat()}))
        results += _result("analysis.knowledge", CheckStatus.PASSED, "created knowledge/index.md", index)
    rel = path.relative_to(root / "knowledge").as_posix()
    _write(path, text)
    results += _result(check_id, CheckStatus.PASSED, f"created knowledge/{rel}", path)
    results.append(_add_to_index(index, rel, RFP_TYPE.layer, RFP_TYPE.name))
    return path, results


# --- next round ---------------------------------------------------------------------------------------

def next_round(root: Path, slug: str, now: date) -> tuple[Path, list[CheckResult]]:
    """A draft copy of the newest round, which must be approved. Any failure leaves all files as they were."""
    root = Path(root)
    name = slugify(slug)
    folder = root / RFP_REL / name
    number = newest_round(folder) if name else 0
    if not number:
        return _refused(NEXT_ID, f"there is no request '{slug}'", folder)
    source = round_files(folder)[number]
    request = load_request(source)
    if isinstance(request, CheckResult):
        return _refused(NEXT_ID, request.message, source)
    if not is_frozen(request.art):
        return _refused(NEXT_ID, "the newest round is a draft; change it instead of opening a new one", source)
    if any(r.status is CheckStatus.FAILED for r in check_frozen(request.art)):
        return _refused(NEXT_ID, "the newest round differs from its recorded digest; restore it first", source)

    path = folder / f"rfp-r{number + 1}.md"
    index = root / "knowledge" / "index.md"
    snapshot: dict[Path, bytes | None] = {}
    try:
        for target in (path, index):
            snapshot[target] = target.read_bytes() if target.is_file() else None
        text = _without_meta(_read(source), _NOT_COPIED)
        for key, value in (("status", "draft"), ("version", '"0.1"'), ("date", now.isoformat()),
                           ("review_by", (now + timedelta(days=REVIEW_DAYS)).isoformat())):
            text = set_meta(text, key, value)
        text = _empty_changes(text, root)
        lines = text.splitlines(keepends=True)
        table = _locate(lines, ("context",)).get("context")
        row = next((i for i in (table.body if table else [])
                    if lines[i].strip().strip("|").split("|")[0].strip().strip("*`").lower() == "round"), None)
        if row is None:
            raise ValueError("the context table has no Round row")
        text = edit_row(text, "context", row + 1, {"Value": str(number + 1)})
        return _save(root, path, text, NEXT_ID, now)
    except Exception as exc:  # whatever went wrong, no half-made round stays behind
        _restore(snapshot)
        return _refused(NEXT_ID, str(exc) or "the next round cannot be written", source)


def _empty_changes(text: str, root: Path) -> str:
    """`text` with an empty `changes` table, put before the open questions when it is not there."""
    if _section_span(text.splitlines(keepends=True), "changes"):
        return replace_rows(text, "changes", [])
    title = section_title("changes", project_language(root), "Changes")
    return _insert_section(text, f"<!-- section: changes -->\n## {title}\n\n| Change | Item |\n|--------|------|\n")


def _changes(old: Request, new: Request) -> list[dict[str, str]]:
    """Parts, requirements and terms added, removed or changed. A moved row is not a change."""
    rows = []
    for before, after in ((old.parts, new.parts), (old.requirements, new.requirements), (old.terms, new.terms)):
        was = {item.id: _content(item) for item in before}
        now = {item.id: _content(item) for item in after}
        for ref in sorted(set(was) | set(now), key=_number):
            change = "added" if ref not in was else "removed" if ref not in now else "changed"
            if change != "changed" or was[ref] != now[ref]:
                rows.append({"Change": change, "Item": ref})
    return rows


def _content(item: object) -> tuple:
    return tuple((key, " ".join(value.split()) if isinstance(value, str) else value)
                 for key, value in vars(item).items() if key != "line")


def _number(ref: str) -> tuple[str, int, str]:
    prefix, _, digits = ref.rpartition("-")
    return prefix, int(digits) if digits.isdigit() else 0, ref


def write_changes(path: Path) -> list[CheckResult]:
    """Write into a draft what differs from the round before."""
    path = Path(path)
    request = _draft(path, CHANGES_ID)
    if isinstance(request, list):
        return request
    earlier = {n: p for n, p in round_files(path.parent).items() if n < (round_of(path) or 0)}
    if not earlier:
        return _result(CHANGES_ID, CheckStatus.FAILED, "the first round has nothing to compare with", path)
    before = load_request(earlier[max(earlier)])
    if isinstance(before, CheckResult):
        return [before]
    rows = _changes(before, request)
    try:
        write_text(path, replace_rows(path.read_bytes().decode("utf-8"), "changes", rows))
    except ValueError as exc:
        return _result(CHANGES_ID, CheckStatus.FAILED, str(exc), path)
    return _result(CHANGES_ID, CheckStatus.PASSED, f"{len(rows)} changes since round {max(earlier)}", path)


# --- sent ---------------------------------------------------------------------------------------------

def mark_request_sent(path: Path, day: date) -> list[CheckResult]:
    """Write `sent: <day>` into an approved request. It approves nothing, and the digest stays true."""
    path = Path(path)

    def result(status: CheckStatus, message: str) -> list[CheckResult]:
        return _result(SENT_ID, status, message, path)

    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return result(CheckStatus.ERROR, f"cannot read artifact: {type(exc).__name__}")
    art = parse_text(text, path)
    if isinstance(art, CheckResult):
        return [art]
    if art.meta.get("artifact") != "rfp" or not is_request_path(path) or round_of(path) is None:
        return result(CheckStatus.FAILED, "only a request for proposal is marked as sent here")
    if art.meta.get("status") != "approved":
        return result(CheckStatus.FAILED, "only an approved request is marked as sent")
    if not _digest_holds(art):
        return result(CheckStatus.FAILED, "the file differs from its recorded digest or has none; not marked")
    if art.meta.get("sent"):
        return result(CheckStatus.SKIPPED, "already marked as sent; left untouched")
    edited = set_meta(text, "sent", day.isoformat())
    check = parse_text(edited, path)
    if isinstance(check, CheckResult) or not _digest_holds(check) or not check.meta.get("sent"):
        return result(CheckStatus.ERROR, "the frontmatter cannot be edited safely; file left untouched")
    write_text(path, edited)
    return result(CheckStatus.PASSED, "marked as sent")


def _digest_holds(art: Artifact) -> bool:
    return str(art.meta.get("digest", "")).strip() == content_digest(art)
