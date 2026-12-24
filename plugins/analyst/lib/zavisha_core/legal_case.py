"""Legal case file of a project (knowledge/analysis/legal/<slug>.md).

One case per idea or change: areas looked at, legal questions, provisions as hypotheses and the answers of a lawyer.
The script writes the tables; `context`, `options` and `open-questions` are written by the agent. Answers are only
added, a changed or repealed provision stays as history. Every write holds the lock of the flag register around
reading, choosing the id and writing. A malformed case file is an error, never silently skipped.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Sequence

import yaml

from . import chain, flags, law_cite
from .artifact import parse_artifact
from .analysis_spec import ARTIFACTS, DEFAULT_SLUG, _result, create_artifact, next_id
from .chain import _atomic_write, _cell, _lines, _table_span
from .config import LEGAL_BASE_AREAS, ConfigError, load_config
from .knowledge_checks import _split_row, normalize_term
from .quotes import normalize_quote, source_kind, source_text, unmarked_parts
from .results import CheckResult, CheckStatus
from .spec_engine import slugify

CHECK_ID = "legal.case"
RECHECK_ID = "legal.recheck"
AREAS = LEGAL_BASE_AREAS
AREA_RESULTS = ("questions", "nothing-seen", "cannot-tell", "not-checked")
NEEDED_BY = ("before-build", "before-launch", "later")
STATES = ("hypothesis", "not-found", "changed", "repealed", "confirmed", "rejected")
FORMS = ("written", "written-outside", "oral")
OUTCOMES = ("clear", "conditional", "needs-more")
STAGES = ("idea", "solution")

_WRITTEN = ("written", "written-outside")
_VERDICTS = ("confirmed", "rejected")
_CURRENT = ("hypothesis", "confirmed")  # provision states that are checked again
_SOURCE_MARKER = "<!-- page: 1 -->"
# op -> (required keys, optional keys)
_OPS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "new": (("stage",), ("context", "change")),
    "material": (("material",), ()),
    "area": (("area", "result"), ("material",)),
    "question": (("flag", "question", "needed_by", "asks_about"), ()),
    "provision": (("question", "source", "quote"), ()),
    "provision-missing": (("question", "reason"), ()),
    "provision-verdict": (("question", "source", "state", "answer"), ()),
    "answer": (("question", "form", "by", "answer", "outcome"), ("date", "reference", "source", "quote")),
    "sent": (("brief", "audience", "recipient_role"), ("sent",)),
}
# section -> (columns, column that must hold an ID or None, {column: allowed values})
_TABLES: dict[str, tuple[int, str | None, dict[int, tuple[str, ...]]]] = {
    "material": (2, None, {}),
    "areas": (3, None, {1: AREA_RESULTS}),
    "questions": (5, "LQ", {3: NEEDED_BY}),
    "provisions": (7, None, {5: STATES}),
    "options": (4, None, {}),
    "briefs": (4, None, {}),
    "answers": (9, "LA", {2: FORMS, 7: OUTCOMES}),
}
_PREFIXES = {
    "pl": {"written": "na piśmie", "written-outside": "na piśmie poza projektem", "oral": "potwierdzone ustnie"},
    "en": {"written": "in writing", "written-outside": "in writing outside the project", "oral": "confirmed orally"},
}


class CaseError(Exception):
    """The case file is unusable; carries the `legal.case` error result."""

    def __init__(self, message: str, location: Path | str | None = None) -> None:
        super().__init__(message)
        self.result = _result(CHECK_ID, CheckStatus.ERROR, message, location)


def _same_reader(case_path: Path, brief: str, audience: str) -> None:
    art = parse_artifact(case_path.parent / "briefs" / f"{brief}.md")
    if isinstance(art, CheckResult):
        raise _Refused(f"the brief '{brief}' cannot be read, so who it was written for is not known")
    meant = art.meta.get("audience")
    if audience == "external" and art.meta.get("written_for") == "internal":
        meant = "internal"
    if meant not in (None, audience):
        raise _Refused(f"the brief was written for the audience '{meant}', not '{audience}'")


class _Refused(Exception):
    """The input is invalid; nothing is written."""


@dataclass(frozen=True)
class AreaRow:
    area: str
    result: str
    material: str
    line: int


@dataclass(frozen=True)
class Question:
    id: str
    flag: str
    question: str
    needed_by: str
    asks_about: str
    line: int


@dataclass(frozen=True)
class Provision:
    question: str
    act: str
    provision: str
    source: str
    checked: str
    state: str
    answer: str
    line: int


@dataclass(frozen=True)
class Option:
    question: str
    option: str
    effect: str
    source: str
    line: int


@dataclass(frozen=True)
class BriefRow:
    brief: str
    audience: str
    sent: str
    recipient_role: str
    line: int


@dataclass(frozen=True)
class Answer:
    id: str
    question: str
    form: str
    by: str
    date: str
    reference: str
    answer: str
    outcome: str
    source: str
    line: int


@dataclass(frozen=True)
class Case:
    path: Path
    context: str
    stage: str
    change: str
    material: list
    areas: list[AreaRow]
    questions: list[Question]
    provisions: list[Provision]
    options: list[Option]
    briefs: list[BriefRow]
    answers: list[Answer]


# --- reading ----------------------------------------------------------------------------------------------------

def case_path(root: Path, slug: str) -> Path:
    name = slugify(slug or "") or DEFAULT_SLUG
    return Path(root) / "knowledge" / ARTIFACTS["legal-case"].path_pattern.format(slug=name)


def _span(lines: list[str], section: str, path: Path) -> tuple[int, int]:
    try:
        return _table_span(lines, section, path)
    except chain.RegisterError as exc:
        raise CaseError(str(exc), path) from exc


def _table(lines: list[str], section: str, path: Path) -> list[tuple[int, list[str]]]:
    """The rows of one section as (line index, cells); a malformed row raises."""
    start, end = _span(lines, section, path)
    columns, prefix, allowed = _TABLES[section]
    rows: list[tuple[int, list[str]]] = []
    for n in range(start + 2, end):
        cells = _split_row(lines[n])
        if (len(cells) != columns or (prefix and not re.fullmatch(rf"{prefix}-\d+", cells[0]))
                or any(cells[i] not in values for i, values in allowed.items())):
            raise CaseError(f"malformed row in section '{section}' at line {n + 1}", path)
        rows.append((n, cells))
    return rows


def _context(lines: list[str], path: Path) -> tuple[str, str, str]:
    """(context, stage, change) of the `context` section."""
    try:
        start = next(n for n, line in enumerate(lines) if line.strip() == "<!-- section: context -->")
    except StopIteration:
        raise CaseError("section 'context' not found", path) from None
    stage = change = ""
    text: list[str] = []
    heading = False
    for line in lines[start + 1:]:
        if line.startswith("<!-- section:"):
            break
        if not heading and line.startswith("## "):
            heading = True
        elif line.startswith("Stage:"):
            stage = line.partition(":")[2].strip()
        elif line.startswith("Change:"):
            change = line.partition(":")[2].strip()
        else:
            text.append(line)
    return "\n".join(text).strip(), stage, change


def _parse(lines: list[str], path: Path) -> Case:
    def rows(section: str, kind):
        return [kind(*cells, n + 1) for n, cells in _table(lines, section, path)]

    context, stage, change = _context(lines, path)
    return Case(path, context, stage, change, [tuple(c) for _, c in _table(lines, "material", path)],
                rows("areas", AreaRow), rows("questions", Question), rows("provisions", Provision),
                rows("options", Option), rows("briefs", BriefRow), rows("answers", Answer))


def _read_lines(path: Path) -> list[str]:
    try:
        return _lines(path)
    except (OSError, UnicodeDecodeError) as exc:
        raise CaseError(f"cannot read the case file: {exc}", path) from exc


def _read_case(path: Path) -> Case:
    return _parse(_read_lines(path), path)


def load(root: Path, slug: str) -> Case | None:
    """The case, None when there is no file. Raises CaseError when it is broken."""
    path = case_path(root, slug)
    return _read_case(path) if path.is_file() else None


def cases(root: Path) -> list[Case]:
    folder = case_path(root, DEFAULT_SLUG).parent
    return [_read_case(p) for p in sorted(folder.glob("*.md"))] if folder.is_dir() else []


# --- answers ----------------------------------------------------------------------------------------------------

def effective_answer(case: Case, question: str) -> tuple[Answer | None, Answer | None]:
    """(answer that holds, later oral answer that says something else). An oral answer never replaces a written one;
    a newest `needs-more` opens the question again."""
    ordered = sorted((a for a in case.answers if a.question == question), key=lambda a: (a.date, a.line))
    written = [a for a in ordered if a.form in _WRITTEN]
    if not written:
        last = ordered[-1] if ordered else None
        return (None if last is None or last.outcome == "needs-more" else last), None
    holds = written[-1]
    later = [a for a in ordered[ordered.index(holds) + 1:] if a.form == "oral"]
    other = later[-1] if later else None
    if other and other.outcome == holds.outcome and normalize_quote(other.answer) == normalize_quote(holds.answer):
        other = None
    return (None if holds.outcome == "needs-more" else holds), other


def decision_prefix(answer: Answer, lang: str) -> str:
    return f"{answer.id}, {_PREFIXES.get(lang.split('-')[0].lower(), _PREFIXES['en'])[answer.form]}: "


# --- writing helpers --------------------------------------------------------------------------------------------

def _clean(value: str) -> str:
    """One line of user text that cannot open a section marker."""
    return " ".join(value.split()).replace("<!--", "< !--")


def _row(cells: Sequence[str]) -> str:
    return "| " + " | ".join(_cell(_clean(c)) or "-" for c in cells) + " |"


def _append(lines: list[str], section: str, cells: Sequence[str], path: Path) -> None:
    lines.insert(_span(lines, section, path)[1], _row(cells))


def _save(path: Path, lines: list[str]) -> None:
    _parse(lines, path)  # never write a file that cannot be read back
    _atomic_write(path, "\n".join(lines))


def _iso(value: str, name: str) -> str:
    try:
        return date.fromisoformat(value.strip()).isoformat()
    except ValueError:
        raise _Refused(f"{name} must be a date YYYY-MM-DD, got '{value}'") from None


def _one_of(value: str, allowed: Sequence[str], name: str) -> str:
    if value not in allowed:
        raise _Refused(f"{name} must be one of {', '.join(allowed)}, got '{value}'")
    return value


def _check_data(op: str, data: dict) -> None:
    if op not in _OPS:
        raise _Refused(f"operation must be one of {', '.join(_OPS)}, got '{op}'")
    required, optional = _OPS[op]
    if not isinstance(data, dict):
        raise _Refused("data must be an object")
    unknown = sorted(str(k) for k in data if k not in required + optional)
    if unknown:
        raise _Refused(f"unknown key for '{op}': {', '.join(unknown)}")
    for key, value in data.items():
        if not isinstance(value, str):
            raise _Refused(f"{key} must be text")
    missing = [k for k in required if not data.get(k, "").strip()]
    if missing:
        raise _Refused(f"missing value for '{op}': {', '.join(missing)}")


def _check_names(data: dict, persons: Sequence[str]) -> None:
    """A person listed in `privacy.dictionary.persons` (full name or surname) is never stored."""
    names: set[str] = set()
    for person in persons:
        words = normalize_term(person).split()
        if words:
            names.add(" ".join(words))
            if len(words[-1]) > 2:
                names.add(words[-1])
    for key, value in data.items():
        text = f" {normalize_term(value)} "
        if any(f" {name} " in text for name in names):
            hint = "quote a part without the name" if key == "quote" else "write a role or a reference number"
            raise _Refused(f"{key} names a person from privacy.dictionary; {hint}")


def _quoted(root: Path, source_id: str, quote: str) -> str:
    """The `S-NNN "quote"` cell, after finding the quote in the text of the source."""
    if not re.fullmatch(r"S-\d+", source_id):
        raise _Refused(f"source must be S-NNN, got '{source_id}'")
    body, problem = source_text(source_id, root)
    if body is None:
        raise _Refused(f"{source_id}: {problem}")
    quote = _clean(quote)
    text = body.split(_SOURCE_MARKER, 1)[-1]
    if normalize_quote(quote) not in normalize_quote(text):
        raise _Refused(f"the quote was not found in {source_id}")
    if source_kind(source_id, root) == "law" and _law_entry(root, source_id)[0].startswith(("DU/", "MP/")):
        parts = unmarked_parts(text)
        if not any(c.isalnum() for c in "".join(parts)):
            raise _Refused(f"the whole article in {source_id} stands in wording that is outgoing [..] or not yet in "
                           "force <..>, so it is not quoted; record that with provision-missing and tell the lawyer")
        if not any(normalize_quote(quote) in normalize_quote(part) for part in parts):
            raise _Refused(f"the quote stands in wording of {source_id} that is outgoing [..] or not yet in force "
                           "<..>; quote a part outside these marks")
    if '"' not in quote:
        return f'{source_id} "{quote}"'
    return f"{source_id} „{quote}”"


def _law_entry(root: Path, source_id: str) -> tuple[str, str, str]:
    """(act, article, date it was read) of a `law` source, from the manifest."""
    if source_kind(source_id, root) != "law":
        raise _Refused(f"{source_id} is not a law source; cite the article with law.py first")
    try:
        data = yaml.safe_load((root / "sources" / "manifest.yml").read_text(encoding="utf-8"))
        entry = next(e for e in data["sources"] if e.get("id") == source_id)
        return str(entry["act"]), str(entry["article"]), date.fromisoformat(str(entry["read_at"])[:10]).isoformat()
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration, yaml.YAMLError):
        raise _Refused(f"{source_id} has no readable act, article and date in the manifest") from None


def _source_of(cell: str) -> str:
    return cell.split(" ", 1)[0]


# --- operations -------------------------------------------------------------------------------------------------

def _new(root: Path, slug: str, data: dict, now: date, areas: Sequence[str]) -> str:
    if not slugify(slug or ""):
        raise _Refused("give a slug for the case")
    stage = _one_of(data["stage"], STAGES, "stage")
    here = Path(__file__).resolve()
    own = [here.parents[2] / "templates", here.parents[2] / "plugins" / "legal" / "templates"]
    templates = next((d / "analysis" for d in own if (d / "analysis" / "legal-case.md").is_file()), own[0] / "analysis")
    knowledge = next((d for d in (templates.parent / "knowledge",
                                  here.parents[2] / "plugins" / "zavisha" / "templates" / "knowledge")
                      if d.is_dir()), templates.parent / "knowledge")
    path, results = create_artifact(root, "legal-case", templates, now, slug=slug, knowledge_templates=knowledge)
    bad = [r for r in results if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]
    if bad:
        raise _Refused("; ".join(r.message for r in bad))
    try:
        lines = _read_lines(path)
        head = next(n for n, line in enumerate(lines) if line.strip() == "<!-- section: context -->") + 2
        text = data.get("context", "").replace("\r", "").replace("<!--", "< !--").strip()
        block = ["", f"Change: {_clean(data.get('change', '')) or '-'}", f"Stage: {stage}"]
        if text:
            # a line of the agent's text must not look like a heading or a table
            block += ["", *(line.lstrip("#| ") for line in text.split("\n"))]
        lines[head:head] = block
        for area in areas:
            _append(lines, "areas", [area, "not-checked", "-"], path)
        _save(path, lines)
    except BaseException:
        path.unlink(missing_ok=True)  # so that `new` can be run again
        raise
    return f"case {path.stem} created"


def _change(root: Path, path: Path, op: str, data: dict, now: date, areas: Sequence[str]) -> str:
    lines = _read_lines(path)
    case = _parse(lines, path)

    def question() -> str:
        if data["question"] not in {q.id for q in case.questions}:
            raise _Refused(f"question {data['question']} not found in this case")
        return data["question"]

    if op == "material":
        _append(lines, "material", [data["material"], now.isoformat()], path)
        message = "material recorded"
    elif op == "area":
        area = _one_of(data["area"], areas, "area")
        result = _one_of(data["result"], AREA_RESULTS, "result")
        material = data.get("material", "").strip()
        if result == "nothing-seen" and material in ("", "-"):
            raise _Refused("nothing-seen needs the material that was read")
        old = next((r for r in case.areas if r.area == area), None)
        if old is None:
            _append(lines, "areas", [area, result, material], path)
        else:
            lines[old.line - 1] = _row([area, result, material])
        message = f"{area}: {result}"
    elif op == "question":
        needed_by = _one_of(data["needed_by"], NEEDED_BY, "needed_by")
        register = flags.load(root)
        if not any(f.id == data["flag"] and f.area == "law" for f in (register.flags if register else [])):
            raise _Refused(f"{data['flag']} is not an existing flag of the area law")
        qid = next_id(root / "knowledge", "LQ")
        _append(lines, "questions", [qid, data["flag"], data["question"], needed_by, data["asks_about"]], path)
        message = f"{qid} recorded"
    elif op == "provision":
        qid = question()
        act, article, checked = _law_entry(root, data["source"])
        if any(p.question == qid and p.state in _CURRENT and _source_of(p.source) == data["source"]
               for p in case.provisions):
            raise _Refused(f"{qid} already has a provision from {data['source']}")
        cell = _quoted(root, data["source"], data["quote"])
        _append(lines, "provisions", [qid, act, article, cell, checked, "hypothesis", "-"], path)
        message = f"provision of {qid} recorded as a hypothesis"
    elif op == "provision-missing":
        qid = question()
        _append(lines, "provisions", [qid, "-", data["reason"], "-", now.isoformat(), "not-found", "-"], path)
        message = f"no provision found for {qid}"
    elif op == "provision-verdict":
        qid = question()
        state = _one_of(data["state"], _VERDICTS, "state")
        if not any(a.id == data["answer"] and a.question == qid for a in case.answers):
            raise _Refused(f"answer must be an existing LA- id of {qid}")
        found = [p for p in case.provisions if p.question == qid and _source_of(p.source) == data["source"]
                 and p.state in _CURRENT + _VERDICTS]
        if not found:
            raise _Refused(f"{qid} has no current provision from {data['source']}")
        p = found[-1]
        lines[p.line - 1] = _row([p.question, p.act, p.provision, p.source, p.checked, state, data["answer"]])
        message = f"provision of {qid} {state} ({data['answer']})"
    elif op == "answer":
        qid = question()
        form = _one_of(data["form"], FORMS, "form")
        outcome = _one_of(data["outcome"], OUTCOMES, "outcome")
        when = _iso(data["date"], "date") if data.get("date") else now.isoformat()
        reference = data.get("reference", "").strip()
        if form == "written":
            if not data.get("source") or not data.get("quote", "").strip():
                raise _Refused("a written answer needs the source S-NNN and a quote from it")
            if source_kind(data["source"], root) == "law":
                raise _Refused("an answer cannot cite a law source")
            origin = _quoted(root, data["source"], data["quote"])
        else:
            if data.get("source") or data.get("quote"):
                raise _Refused(f"an answer of form {form} takes no source and no quote")
            origin = f"user {now.isoformat()}"
        if form != "oral" and reference in ("", "-"):
            raise _Refused("a written answer needs the date or number of the opinion in reference")
        aid = next_id(root / "knowledge", "LA")
        _append(lines, "answers", [aid, qid, form, data["by"], when, reference, data["answer"], outcome, origin], path)
        message = f"{aid} recorded"
    else:  # sent
        _one_of(data["audience"], ("internal", "external"), "audience")
        name = data["brief"].strip()
        if not re.fullmatch(rf"{re.escape(path.stem)}-\d+", name) or not (path.parent / "briefs" / f"{name}.md").is_file():
            raise _Refused(f"there is no brief '{name}' of this case")
        sent = _iso(data["sent"], "sent") if data.get("sent") else now.isoformat()
        _same_reader(path, name, data["audience"])
        _append(lines, "briefs", [name, data["audience"], sent, data["recipient_role"]], path)
        message = f"{name} recorded as sent"
    _save(path, lines)
    return message


def _not_written(check_id: str, path: Path, exc: OSError) -> CheckResult:
    if isinstance(exc, PermissionError):
        message = "cannot write the case file; close it in other programs and run again. Nothing was changed"
        return _result(check_id, CheckStatus.FAILED, message, path)
    return _result(check_id, CheckStatus.ERROR, f"a file operation failed ({type(exc).__name__}); nothing was changed",
                   path)


def apply(root: Path, slug: str, op: str, data: dict, now: date) -> CheckResult:
    """Run one operation on the case; nothing is written unless the result is `passed`."""
    root = Path(root)
    path = case_path(root, slug)
    try:
        _check_data(op, data)
        config = load_config(root)
        _check_names(data, config.privacy_dictionary["persons"])
        areas = [*AREAS, *(a["id"] for a in config.legal_extra_areas)]
        with flags._locked(root):
            if op == "new":
                message = _new(root, slug, data, now, areas)
            elif not path.is_file():
                raise _Refused("there is no case file yet; run the operation 'new' first")
            else:
                message = _change(root, path, op, data, now, areas)
    except _Refused as exc:
        return _result(CHECK_ID, CheckStatus.FAILED, str(exc), path)
    except (CaseError, flags.RegisterError) as exc:
        return exc.result
    except ConfigError as exc:
        return _result(CHECK_ID, CheckStatus.ERROR, str(exc), ".zavisha/config.yml")
    except OSError as exc:
        return _not_written(CHECK_ID, path, exc)
    return _result(CHECK_ID, CheckStatus.PASSED, message, path)


def recheck(root: Path, slug: str, today: date, *, compare=law_cite.compare) -> list[CheckResult]:
    """Compare every current provision with the wording in force. Same: the date is refreshed; changed or repealed:
    the row stays with that state; not available: nothing changes."""
    root = Path(root)
    path = case_path(root, slug)
    try:
        case = load(root, slug)
        if case is None:
            return [_result(RECHECK_ID, CheckStatus.FAILED, "there is no case file", path)]
        sources = dict.fromkeys(_source_of(p.source) for p in case.provisions if p.state in _CURRENT)
        if not sources:
            return [_result(RECHECK_ID, CheckStatus.SKIPPED, "the case has no provision to check", path)]
        # the services are asked outside the lock
        found = {source: compare(root, source, today) for source in sources}
        with flags._locked(root):
            lines = _read_lines(path)
            changed = False
            for p in _parse(lines, path).provisions:
                source = _source_of(p.source)
                if p.state not in _CURRENT or source not in found or found[source][0] == "unavailable":
                    continue
                verdict = found[source][0]
                state = p.state if verdict == "same" else verdict
                lines[p.line - 1] = _row([p.question, p.act, p.provision, p.source, today.isoformat(), state, p.answer])
                changed = True
            if changed:
                _save(path, lines)
    except (CaseError, flags.RegisterError) as exc:
        return [exc.result]
    except OSError as exc:
        return [_not_written(RECHECK_ID, path, exc)]
    statuses = {"same": CheckStatus.PASSED, "unavailable": CheckStatus.UNVERIFIED}
    return [_result(RECHECK_ID, statuses.get(verdict, CheckStatus.FAILED), f"{source}: {description}", path)
            for source, (verdict, description) in found.items()]
