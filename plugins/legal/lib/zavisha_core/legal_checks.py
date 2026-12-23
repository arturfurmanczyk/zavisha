"""Deterministic checks of a legal case and of rows that cite a law source or the answer of a lawyer.

`check_case` checks one case file (legal.areas, legal.question, legal.provision, legal.provision-age, legal.answer,
legal.no-verdict). `legal_rows` checks rules and requirements (legal.law-as-source, legal.decision) and the reasons
in the flag register. No network. The checks advise; they never say that something is allowed or not.
"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from . import flags, legal_case
from .artifact import SECTION_RE, Artifact
from .config import ConfigError, load_config
from .knowledge_checks import is_placeholder, table_rows
from .quotes import source_kind
from .reference_checks import _ARTIFACT_SECTIONS, _LAYER_SECTIONS
from .results import CheckResult, CheckStatus

AREAS_ID = "legal.areas"
QUESTION_ID = "legal.question"
PROVISION_ID = "legal.provision"
AGE_ID = "legal.provision-age"
ANSWER_ID = "legal.answer"
DECISION_ID = "legal.decision"
LAW_SOURCE_ID = "legal.law-as-source"
VERDICT_ID = "legal.no-verdict"

# the tables `legal_rows` looks at: those of the reference checks, plus the constraints of a specification
ARTIFACT_SECTIONS = {**_ARTIFACT_SECTIONS,
                     "requirements-spec": (*_ARTIFACT_SECTIONS["requirements-spec"], "constraints")}
LAYER_SECTIONS = _LAYER_SECTIONS

_CURRENT = ("hypothesis", "confirmed")
_ANSWER_CELLS = 9
_SOURCE_CELL_RE = re.compile(r'(S-\d+)\s+(?:"(.+)"|„(.+)”)')
_SOURCE_RE = re.compile(r"(?<![\w-])S-\d+")
_LA_RE = re.compile(r"(?<![\w-])LA-\d+")
_USER_RE = re.compile(r"(?i)(?<![\w-])user\s+(\d{4}-\d{2}-\d{2})(?![\w-])")

_QUOTED_RE = re.compile(r'„[^”\n]*”|„[^“"\n]*[“"]|“[^”\n]*”|«[^»\n]*»|"[^"\n]*"')
_QUESTION_RE = re.compile(
    r"(?:(?i:(?<!\w)czy(?!\w))|(?:^[ \t]*(?:[-+] )?|(?<=[.!?|:] ))(?:Is|Are|Does|Do|Can|May|Would|Will)(?!\w))"
    r"(?:[^?!.|\n]|\.(?![ \t]+[A-ZĄĆĘŁŃÓŚŹŻ]))*\?", re.MULTILINE)
_VERDICT_RE = re.compile(
    r"(?<!\w)(?:(?:nie)?zgodn(?:e|y|a|ego|ej|ym)\s+z\s+(?:prawem|przepisami|RODO)|brak\s+ryzyka?|nie\s+ma\s+ryzyka\s+prawnego"
    r"|nie\s+narusza\w*\s+(?:prawa|przepisów|RODO|ustawy)|(?:jest|są|będzie)\s+(?:w\s+pełni\s+)?(?:nie)?legaln(?:y|a|e|i)|compliant"
    r"|no\s+(?:legal\s+)?risks?|(?:is|are|be)\s+(?:(?:fully|completely|perfectly|entirely)\s+)?"
    r"(?:il|un)?(?:legal|lawful))(?!\w)", re.IGNORECASE)


def _r(check_id: str, status: CheckStatus, message: str, location: object = None) -> CheckResult:
    return CheckResult(check_id, status, message, str(location) if location is not None else None)


def _or_passed(check_id: str, found: list[CheckResult], count: int, ok: str, path: Path) -> list[CheckResult]:
    if found:
        return found
    if not count:
        return [_r(check_id, CheckStatus.SKIPPED, "nothing to check yet", path)]
    return [_r(check_id, CheckStatus.PASSED, ok, path)]


def _date(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        return None


def _quote_problem(root: Path, cell: str) -> str | None:
    """Why a `S-NNN "quote"` cell does not hold (None: the quote is in the source)."""
    match = _SOURCE_CELL_RE.fullmatch(cell.strip())
    if not match:
        return 'the source must read S-NNN "quote"'
    try:
        legal_case._quoted(root, match.group(1), match.group(2) or match.group(3))
    except legal_case._Refused as exc:
        return str(exc)
    return None


# --- verdicts ---------------------------------------------------------------------------------------------------

def verdict_phrases(text: str) -> list[str]:
    """Phrases that state a verdict, outside quotes and questions."""
    text = re.sub(r"[*_`]", "", _QUOTED_RE.sub(" ", text))
    text = "\n".join(line for line in text.split("\n") if not line.lstrip().startswith(">"))
    return [m.group(0) for m in _VERDICT_RE.finditer(_QUESTION_RE.sub(" ", text))]


def check_verdicts(art: Artifact, skip: tuple[str, ...]) -> list[CheckResult]:
    """legal.no-verdict over the body of `art` without the sections named in `skip`."""
    lines = art.body.splitlines()
    try:
        offset = len(art.path.read_text(encoding="utf-8").splitlines()) - len(lines)
    except (OSError, UnicodeDecodeError):
        offset = 0
    found = []
    section = None
    for number, line in enumerate(lines, start=offset + 1):
        marker = SECTION_RE.search(line)
        if marker:
            section = marker.group(1)
        if section in skip:
            continue
        found += [_r(VERDICT_ID, CheckStatus.FAILED,
                     f"'{phrase}' states a verdict; say what was looked at, what was not found and what was not "
                     "checked", f"{art.path}:{number}") for phrase in verdict_phrases(line)]
    return found or [_r(VERDICT_ID, CheckStatus.PASSED, "no verdict phrases", art.path)]


# --- the case ---------------------------------------------------------------------------------------------------

def _areas(path: Path, extra: list[dict]) -> list[CheckResult]:
    known = [*legal_case.AREAS, *(a["id"] for a in extra)]
    found, seen, open_areas = [], set(), []
    for row in table_rows(path, "areas"):
        where = f"{path}:{row.line}"
        area, result, material = [*row.cells, "", "", ""][:3]
        if area not in known or area in seen:
            found.append(_r(AREAS_ID, CheckStatus.FAILED, f"'{area}' is not an area or is listed twice", where))
        seen.add(area)
        if result not in legal_case.AREA_RESULTS:
            found.append(_r(AREAS_ID, CheckStatus.FAILED,
                            f"{area}: result '{result}' must be one of {', '.join(legal_case.AREA_RESULTS)}", where))
        elif result == "nothing-seen" and material in ("", "-"):
            found.append(_r(AREAS_ID, CheckStatus.FAILED, f"{area}: nothing-seen needs the material that was read",
                            where))
        elif result in ("not-checked", "cannot-tell"):
            open_areas.append(f"{area} ({result})")
    missing = [a for a in known if a not in seen]
    if missing:
        found.append(_r(AREAS_ID, CheckStatus.FAILED, f"no row for the area(s): {', '.join(missing)}", path))
    if open_areas:
        found.append(_r(AREAS_ID, CheckStatus.UNVERIFIED, f"still open: {', '.join(open_areas)}", path))
    return found or [_r(AREAS_ID, CheckStatus.PASSED, "every area has a result", path)]


def _questions(case: legal_case.Case, root: Path) -> list[CheckResult]:
    try:
        register = flags.load(root)
    except flags.RegisterError as exc:
        return [exc.result]
    law = {f.id for f in (register.flags if register else []) if f.area == "law"}
    answered = {p.question for p in case.provisions}
    found = []
    for q in case.questions:
        where = f"{case.path}:{q.line}"
        if q.flag not in law:
            found.append(_r(QUESTION_ID, CheckStatus.FAILED, f"{q.id}: {q.flag} is not a flag of the area law", where))
        if q.id not in answered:
            found.append(_r(QUESTION_ID, CheckStatus.FAILED,
                            f"{q.id}: no row in provisions; cite an article or record that none was found", where))
    return _or_passed(QUESTION_ID, found, len(case.questions), "every question has a flag and a provision row",
                      case.path)


def _provisions(case: legal_case.Case, root: Path) -> list[CheckResult]:
    rows = [p for p in case.provisions if p.state != "not-found"]
    found = []
    for p in rows:
        problems = []
        problem = _quote_problem(root, p.source)
        if problem:
            problems.append(problem)
        try:
            act, article, _ = legal_case._law_entry(root, legal_case._source_of(p.source))
            if act != p.act:
                problems.append(f"the act is '{p.act}' but the source holds '{act}'")
            if article != p.provision:
                problems.append(f"the provision is '{p.provision}' but the source holds article '{article}'")
        except legal_case._Refused as exc:
            problems.append(str(exc))
        if _date(p.checked) is None:
            problems.append("no date of the check")
        if problems:
            found.append(_r(PROVISION_ID, CheckStatus.FAILED, f"{p.question}: {'; '.join(problems)}",
                            f"{case.path}:{p.line}"))
    return _or_passed(PROVISION_ID, found, len(rows), "every provision is quoted from its law source", case.path)


def _ages(case: legal_case.Case, limit: int, today: date) -> list[CheckResult]:
    found = []
    for p in case.provisions:
        where = f"{case.path}:{p.line}"
        if p.state in _CURRENT:
            checked = _date(p.checked)
            if checked and (today - checked).days > limit:
                found.append(_r(AGE_ID, CheckStatus.UNVERIFIED,
                                f"{p.question}: {p.act} article {p.provision} was checked on {p.checked}, more than "
                                f"{limit} days ago; check it again", where))
        elif p.state in ("changed", "repealed"):
            newer = any(n.line > p.line and n.state in _CURRENT
                        and (n.question, n.act, n.provision) == (p.question, p.act, p.provision)
                        for n in case.provisions)
            if not newer:
                found.append(_r(AGE_ID, CheckStatus.UNVERIFIED,
                                f"{p.question}: {p.act} article {p.provision} is {p.state} and no newer row replaces "
                                "it", where))
    return _or_passed(AGE_ID, found, len(case.provisions), "no provision is out of date", case.path)


def _answer_forms(path: Path, root: Path) -> list[CheckResult]:
    """Form of every answer row, read cell by cell so that a bad form is reported and not only unreadable."""
    found = []
    for row in table_rows(path, "answers"):
        if len(row.cells) != _ANSWER_CELLS:
            continue  # reading the case reports the malformed row
        aid, _, form, by, when, _, _, _, source = row.cells
        problems = []
        if form not in legal_case.FORMS:
            problems.append(f"form '{form}' must be one of {', '.join(legal_case.FORMS)}")
        if by in ("", "-"):
            problems.append("no role in By")
        if _date(when) is None:
            problems.append("no date")
        if form == "written":
            problem = _quote_problem(root, source)
            if problem:
                problems.append(f"a written answer needs a quote: {problem}")
        if problems:
            found.append(_r(ANSWER_ID, CheckStatus.FAILED, f"{aid}: {'; '.join(problems)}", f"{path}:{row.line}"))
    return found


def _answers(case: legal_case.Case, failed: list[CheckResult], lang: str) -> list[CheckResult]:
    found = list(failed)
    oral = []
    for qid in dict.fromkeys(a.question for a in case.answers):
        holds, other = legal_case.effective_answer(case, qid)
        if holds and holds.form == "oral":
            oral.append(holds.id)
        if other:
            written = sorted((a for a in case.answers if a.question == qid and a.form != "oral"),
                             key=lambda a: (a.date, a.line))[-1]
            found.append(_r(ANSWER_ID, CheckStatus.UNVERIFIED,
                            f"{qid}: the later oral answer {other.id} ({other.outcome}: {other.answer}) differs from "
                            f"the written answer {written.id} ({written.outcome}: {written.answer})",
                            f"{case.path}:{other.line}"))
    if oral:
        words = legal_case._PREFIXES.get(lang.split("-")[0].lower(), legal_case._PREFIXES["en"])["oral"]
        found.append(_r(ANSWER_ID, CheckStatus.PASSED, f"{words}: {', '.join(oral)}", case.path))
    return _or_passed(ANSWER_ID, found, len(case.answers), "every answer has its form, role and date", case.path)


def check_case(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    """All checks of one case file. An unreadable case adds its `legal.case` error to what could still be read."""
    root, path = Path(root), art.path
    try:
        config = load_config(root)
    except ConfigError as exc:
        return [_r("legal.case", CheckStatus.ERROR, str(exc), ".zavisha/config.yml")]
    results = _areas(path, config.legal_extra_areas)
    bad_answers = _answer_forms(path, root)
    try:
        case = legal_case._read_case(path)
    except legal_case.CaseError as exc:
        return results + bad_answers + [exc.result] + check_verdicts(art, ("answers",))
    results += _questions(case, root)
    results += _provisions(case, root)
    results += _ages(case, config.legal_provision_max_age_days, date.today())
    results += _answers(case, bad_answers, lang)
    return results + check_verdicts(art, ("answers",))


# --- rows of rules and requirements -----------------------------------------------------------------------------

def _all_answers(root: Path) -> tuple[dict[str, legal_case.Answer], bool, list[CheckResult]]:
    """(answers of every case by id, whether there is any case file, rows for the unreadable ones)."""
    folder = legal_case.case_path(root, legal_case.DEFAULT_SLUG).parent
    paths = sorted(folder.glob("*.md")) if folder.is_dir() else []
    answers: dict[str, legal_case.Answer] = {}
    broken = []
    for path in paths:
        try:
            answers.update((a.id, a) for a in legal_case._read_case(path).answers)
        except legal_case.CaseError as exc:
            broken.append(_r(DECISION_ID, CheckStatus.UNVERIFIED,
                             f"{path.name} cannot be read, so its answers are not known: {exc}", path))
    return answers, bool(paths), broken


def _says(text: str, answer: legal_case.Answer) -> bool:
    """True when `text` holds the decision prefix of the answer, in Polish or English."""
    return any(legal_case.decision_prefix(answer, lang).strip() in text for lang in ("pl", "en"))


def _row_decision(text: str, answers: dict) -> list[str]:
    """A rule or requirement: an oral answer is cited as `LA-NNN (oral)` or with its decision prefix."""
    found = []
    for aid in dict.fromkeys(_LA_RE.findall(text)):
        answer = answers.get(aid)
        if answer is None:
            found.append(f"{aid} is not an answer of any legal case")
        elif answer.form == "oral" and not _says(text, answer) and not re.search(rf"{aid}\s*\(oral\)", text):
            found.append(f"{aid} was answered orally; write '{aid} (oral)'")
    return found


def _register_rows(root: Path, answers: dict) -> list[CheckResult]:
    """legal.decision over the reasons of the flag register: each cited `LA-` carries its decision prefix."""
    path = flags.register_path(root)
    try:
        register = flags.load(root)
    except flags.RegisterError as exc:
        return [_r(DECISION_ID, CheckStatus.UNVERIFIED, f"the reasons cannot be read: {exc}", path)]
    found, cited = [], False
    for decision in register.decisions if register else []:
        for aid in dict.fromkeys(_LA_RE.findall(decision.reason)):
            cited = True
            answer = answers.get(aid)
            if answer is None:
                message = f"{aid} is not an answer of any legal case"
            elif not _says(decision.reason, answer):
                message = (f"the reason cites {aid} without how it was answered; start it with "
                           f"'{legal_case.decision_prefix(answer, 'en').strip()}'")
            else:
                continue
            found.append(_r(DECISION_ID, CheckStatus.UNVERIFIED, f"{decision.flag}: {message}", path))
    if found or not cited:
        return found
    return [_r(DECISION_ID, CheckStatus.PASSED, "every cited answer says how it was given", path)]


def _rests_on_law(text: str, answers: dict, root: Path, kinds: dict) -> list[str]:
    """Law sources of a row that neither an answer nor the user's decision backs."""
    laws = []
    for sid in dict.fromkeys(_SOURCE_RE.findall(text)):
        if sid not in kinds:
            kinds[sid] = source_kind(sid, root)
        if kinds[sid] == "law":
            laws.append(sid)
    if not laws:
        return []
    if any(a in answers and answers[a].outcome in ("clear", "conditional") for a in _LA_RE.findall(text)):
        return []
    if any(_date(m.group(1)) for m in _USER_RE.finditer(text)):
        return []
    return laws


def legal_rows(targets: list[tuple[Path, tuple[str, ...]]], root: Path) -> list[CheckResult]:
    """legal.law-as-source and legal.decision over the tables of `targets`. A project without a case file, a cited
    law source or a cited answer gets no rows."""
    root = Path(root)
    answers, has_cases, broken = _all_answers(root)
    loaded = [(Path(path), [r for s in sections for r in table_rows(path, s) if not is_placeholder(r)])
              for path, sections in targets]
    kinds: dict[str, str | None] = {}
    checked = []
    relevant = has_cases
    for path, rows in loaded:
        found = []
        for row in rows:
            text = " ".join(row.cells)
            where = f"{path}:{row.line}"
            laws = _rests_on_law(text, answers, root, kinds)
            if laws:
                found.append(_r(LAW_SOURCE_ID, CheckStatus.UNVERIFIED,
                                f"{row.cells[0]} rests on the text of an act ({', '.join(laws)}) without an answer "
                                "LA- or a decision of the user", where))
            problems = _row_decision(text, answers)
            if problems:
                found.append(_r(DECISION_ID, CheckStatus.UNVERIFIED, f"{row.cells[0]}: {'; '.join(problems)}", where))
            relevant = relevant or bool(_LA_RE.search(text))
        checked.append((path, found))
    register = _register_rows(root, answers)
    if not (relevant or register or "law" in kinds.values()):
        return []
    results = broken + register
    for path, found in checked:
        results += found
        reported = {r.check_id for r in found}
        for check_id, ok in ((LAW_SOURCE_ID, "no row rests on the text of an act alone"),
                             (DECISION_ID, "every cited answer says how it was given")):
            if check_id not in reported:
                results.append(_r(check_id, CheckStatus.PASSED, ok, path))
    return results
