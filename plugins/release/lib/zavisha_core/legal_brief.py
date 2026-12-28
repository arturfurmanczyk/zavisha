"""The brief for a lawyer (knowledge/analysis/legal/briefs/<slug>-N.md) and its list of confidential terms.

The script fills the brief from the case; the rest is written by the skill. The `confidential` table holds one row
per term and word form. A brief for an external reader needs a decision in every row. `blockers` are the checks a
brief must pass before it leaves the company. No network; no message here holds a value of personal data.
"""
from __future__ import annotations

import hashlib
import html
import math
import os
import re
import unicodedata
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

import yaml

from . import chain, flags, legal_case, legal_checks, pii
from .analysis_spec import ARTIFACTS, _result, _set_meta, create_artifact
from .artifact import SECTION_RE, Artifact, parse_artifact, required_sections
from .config import ConfigError, load_config
from .i18n import languages, localize_template
from .knowledge_checks import ID_RE, _scan_file, _split_row, is_placeholder, normalize_term, table_rows
from .quotes import SOURCE_REF_RE, normalize_quote, source_kind
from .results import CheckResult, CheckStatus

AUDIENCES = ("internal", "external")
# keep-internal: kept for a reader inside the company only; it is no decision for an outside one
DECISIONS = ("", "keep", "keep-internal", "replace")
# opener: a single word whose capital may only open a sentence; the user settles these as one group
KINDS = ("amount", "address", "system", "party", "name", "other", "opener")
BRIEF_ID = "legal.brief"
TERMS_ID = "legal.brief-confidential"
MAX_WORDS = 900
_WITHDRAWN = "; the approval no longer holds, the brief is a draft again"
DISCLAIMER = ("Prepared by an analyst with the help of AI. These are questions, not a legal opinion. Every provision "
              "quoted here is a hypothesis.")
# id and heading of every section of templates/analysis/legal-brief.md, as the localizer reads them
_TITLE = "Brief for a lawyer"
_HEADINGS = (
    ("summary", "Summary"), ("what-we-build", "What we build"), ("data-and-parties", "Data and parties"),
    ("facts", "Facts"), ("assumptions", "Assumptions"), ("questions", "Questions"), ("options", "Options"),
    ("decision", "Decision"), ("attachments", "Attachments"), ("not-checked", "Not checked"),
    ("confidential", "Confidential"),
)
_NOT_FOUND = {"pl": "nie znaleziono przepisu", "en": "no provision found"}
_FORM_KINDS = ("system", "party", "name", "other")
_KNOWN_COLUMNS = frozenset(("id", "needed by", "question", "provision", "quote", "checked", "flag", "fact", "source",
                            "described as", "option", "effect", "term", "kind", "decision", "replace with"))
# words that only open a sentence; a capital letter alone does not make them names
_COMMON = frozenset((
    "a aby albo ale bez bo być by co czy dla do dodatkowo gdy gdzie i ich ile im iż jak jaka jaki jakie jakich jako "
    "je jego jej jest jeśli jeżeli już każda każde każdy kiedy która które który lub ma mają mamy może możemy na nad "
    "nam nasz nie nich o od oraz po pod podczas poza przed przez przy się są ta tak także tam te tego tej ten to "
    "tu twój w we wszystkie z za ze że żadna żadne żaden "
    "a all an and any are as at be before both but by can do does each for from how if in is it its may must no not "
    "of on or our should so some such that the their then there these they this those to we what when where which "
    "who why will with without you your "
    "prosimy poniższe poniższych poniższy rozwiązanie role rodzaje właściciel").split())
_AREA_PL = {"personal-data": "dane osobowe", "ai": "sztuczna inteligencja", "consumers": "konsumenci",
            "contracts-and-licences": "umowy i licencje", "copyright": "prawo autorskie",
            "accessibility": "dostępność", "sector": "przepisy branżowe",
            "electronic-messages": "wiadomości elektroniczne", "tax-and-invoicing": "podatki i faktury",
            "cybersecurity": "cyberbezpieczeństwo"}
_RESULT_PL = {"not-checked": "nie sprawdzono", "cannot-tell": "nie da się ocenić"}
# 'Described as' of a fact, from the kind of its source: (words, words with the day it was added)
_SOURCE_WORDS = {
    "en": {"interview": "an interview", "document": "a document", "recording": "a recording", "data": "a data file",
           "picture": "a picture", "law": "a text of law", None: "a source"},
    "pl": {"interview": "wywiad", "document": "dokument", "recording": "nagranie", "data": "plik z danymi",
           "picture": "obraz", "law": "tekst przepisów", None: "źródło"},
}
_ADDED = {"en": "{} added to the project on {}", "pl": "{} w projekcie od {}"}

# one definition of a word, digits included, for the list, the forms and the checks
_WORD_RE = re.compile(r"[^\W_]+(?:[-'’&][^\W_]+)*")
_CODE_OR_COMMENT_RE = re.compile(r"(```.*?```|`[^`\n]*`)|<!--.*?-->", re.DOTALL)
_DASH_RE = re.compile(r"(?<=\w)[\u2010-\u2015\u2212\ufe58\ufe63\uff0d](?=\w)")
_SPLIT_WORD_RE = re.compile(r"\S*[^\W_]\*+[^\W_]\S*")  # `**Al**legro`: markup inside a word


def plain(text: str) -> str:
    """`text` as the reader of the Word file sees its words: composed characters, no invisible ones, entities of
    letters resolved, no markup or odd dash inside a word."""
    def entity(m: re.Match) -> str:
        char = html.unescape(m.group(0))
        return char if len(char) == 1 and (char.isalnum() or char.isspace() or char in pii.IGNORABLE) else m.group(0)

    text = unicodedata.normalize("NFC", re.sub(r"&#?\w+;", entity, text))
    text = "".join(c for c in text if c not in pii.IGNORABLE)
    return _SPLIT_WORD_RE.sub(lambda m: m.group(0).replace("*", ""), _DASH_RE.sub("-", text))
_NUMBER = r"\d+(?:[ \u00a0\u202f.,]\d{3})*(?:[.,]\d{1,2})?"
_CURRENCY = r"(?:zł(?:otych|ote|oty)?|PLN|EUR|USD|GBP|CHF|euro|€|\$|£)"
_AMOUNT_RE = re.compile(
    rf"(?<![\w.,/-])(?:(?:\d+(?:[.,]\d+)?[ \u00a0]?[-–][ \u00a0]?)?{_NUMBER}[ \u00a0]?(?:(?:(?:tys|mln|mld)\.?|tysi(?:ąc|ęc)\w*|milion\w*|miliard\w*|thousand|million|billion)[ \u00a0]?)?"
    rf"{_CURRENCY}(?!\w)"
    rf"|(?:PLN|EUR|USD|GBP|CHF|€|\$|£)[ \u00a0]?{_NUMBER}(?!\w))")
_ADDRESS_RES = (
    re.compile(r"https?://[^\s|\"„”<>()]+"),
    re.compile(r"(?<![\w@./-])(?:[\w-]+\.)+(?:pl|com|eu|org|net|io|gov|info|biz|de|uk|ai|app|dev|shop|store|cloud|online|tech|site|co)(?![\w-])"
               r"(?:/[^\s|\"„”<>()]*)?"),
    re.compile(r"(?<!\w)(?:ul|al|pl|os)\.[ \u00a0]*[^\W\d_]+(?:[ -][^\W\d_]+)*[ \u00a0]+\d+\w?(?:/\d+)?"),
)
_DEADLINE_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.\d{4}|(?i:\d{1,2}\s+(?:stycz|lut|mar|kwie|maj|czerw|lip|sierp|wrze|"
    r"paźd|listop|grud|january|february|march|april|may|june|july|august|september|october|november|december)\w*)")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_FRONT_RE = re.compile(r"\A\ufeff?---\r?\n.*?\r?\n---\r?\n", re.DOTALL)


@dataclass(frozen=True)
class Term:
    term: str
    kind: str
    decision: str
    replace_with: str


class _Refused(Exception):
    """The input is invalid; nothing is written."""


# --- the text of a brief ----------------------------------------------------------------------------------------

def _disclaimers() -> set[str]:
    return {localize_template(DISCLAIMER, lang).strip() for lang in languages()}


def _lines_of(text: str, headings: bool = False):
    """(section, line) of the body: without frontmatter, comments, the `confidential` section and, unless
    `headings`, the headings."""
    body = _CODE_OR_COMMENT_RE.sub(  # a comment inside code is text the reader gets
        lambda m: m.group(0) if m.group(1) or SECTION_RE.fullmatch(m.group(0)) else " ", _FRONT_RE.sub("", text))
    section = None
    for line in body.split("\n"):
        line = line.rstrip("\r")
        marker = SECTION_RE.search(line)
        if marker:
            section = marker.group(1)
            continue
        if section != "confidential" and (headings or not line.startswith("#")):
            yield section, line


def _template_headings() -> set[str]:
    # not read from the template file: approval runs this from the zavisha plugin, which does not carry it
    template = f"# {_TITLE}\n" + "".join(f"<!-- section: {sid} -->\n## {head}\n" for sid, head in _HEADINGS)
    return {line.strip() for lang in languages() for line in localize_template(template, lang).splitlines()
            if line.startswith("#")}


def _skipped(column: str, cells: list[str], header: list[str]) -> bool:
    """Cells the script writes and a person cannot use to name anything."""
    value = cells[header.index(column)]
    if column == "quote":
        return True  # the words of the act, checked against its source
    if column == "provision":
        return "quote" in header and header.index("quote") < len(cells) and cells[header.index("quote")] not in ("", "-")
    if column == "needed by":
        return value in legal_case.NEEDED_BY
    return column == "checked" and (value in ("", "-") or legal_checks._date(value) is not None)


def _segments(text: str) -> list[str]:
    """The pieces of text to look for terms in: headings the template does not give, prose lines and table cells,
    without ids, the script's cells of provisions and quotes."""
    out: list[str] = []
    header: list[str] | None = None
    fixed = _disclaimers()
    own = _template_headings()
    for section, line in _lines_of(text, headings=True):
        if line.startswith("#"):
            header = None
            if line.strip() not in own:
                out.append(line.lstrip("#").strip())
            continue
        if line.lstrip().startswith("|"):
            cells = _split_row(line)
            if header is None:
                header = [c.lower() for c in cells]
                out += [c for c in cells if c.lower() not in _KNOWN_COLUMNS]
            elif not all(re.fullmatch(r":?-+:?", c) for c in cells if c):
                out += [c for i, c in enumerate(cells)  # only the script's own table holds acts' words
                        if i >= len(header) or section != "questions" or not _skipped(header[i], cells, header)]
            continue
        header = None
        if line.strip() and line.strip() not in fixed:
            out.append(re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", line))
    return [ID_RE.sub(" , ", s) for s in out]


def word_count(text: str) -> int:
    return sum(1 for _, line in _lines_of(text) for token in line.split() if re.search(r"\w", token))


# --- candidates -------------------------------------------------------------------------------------------------

def _present(term: str, text: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, re.IGNORECASE) is not None


def similar_forms(term: str, text: str) -> list[str]:
    """Other forms of `term` standing in `text`: every word shares a beginning of at least 4 letters and two thirds
    of the word of the term (shorter words must be equal)."""
    words = [w.casefold() for w in _WORD_RE.findall(term)]
    if not words or re.search(r"\d", term):
        return []
    tokens = list(_WORD_RE.finditer(text))
    found: dict[str, str] = {}

    def like(word: str, other: str) -> bool:
        common = len(os.path.commonprefix([word, other]))
        if word == other or common >= max(4, math.ceil(len(word) * 2 / 3)):
            return True
        # short Polish names change their end: Żabka/żabce, IKEA/Ikei
        cut = 2 if word.endswith(("ka", "ki", "kę", "ką", "ko", "ga", "gi", "ek")) else 1 if word[-1] in "aeiouyąę" else 0
        return bool(cut) and len(word) >= 4 and common >= max(3, len(word) - cut) and len(other) <= len(word) + 2

    for i in range(len(tokens) - len(words) + 1):
        window = tokens[i:i + len(words)]
        if any(text[a.end():b.start()].strip(" \u00a0") for a, b in zip(window, window[1:])):
            continue
        other = [m.group(0).casefold() for m in window]
        if other != words and all(map(like, words, other)):
            form = text[window[0].start():window[-1].end()]
            found.setdefault(form.casefold(), form)
    return list(found.values())


def _name_like(word: str) -> bool:
    """A capital anywhere (Allegro, eMAG, x-Kom, P4) or digits after letters (allegro24, web2print)."""
    return any(c.isalpha() for c in word) and (any(c.isupper() for c in word)
                                              or re.search(r"[^\W\d_]\d", word) is not None)


def _capitalized(segment: str) -> list[tuple[str, str]]:
    """(term, kind) of words and runs of words that look like names, and of each word of a run. A common word that
    opens a sentence, cell or bullet is left out; another single opener is listed as `opener`."""
    runs: list[list[re.Match]] = []
    previous = None
    for m in _WORD_RE.finditer(segment):
        if not _name_like(m.group(0)):
            previous = None
            continue
        if previous is not None and not segment[previous.end():m.start()].strip(" \u00a0&"):
            runs[-1].append(m)
        else:
            runs.append([m])
        previous = m
    found = []

    def common(m: re.Match) -> bool:
        return m.group(0).casefold() in _COMMON

    def add(run: list[re.Match], kind: str) -> None:
        term = segment[run[0].start():run[-1].end()]
        if len(term) > 1 or term == "X":  # a lone letter is a variant or a list mark, except the company X
            found.append((term, kind))

    for run in runs:
        before = segment[:run[0].start()].rstrip(" \t\u00a0*_`\"'„“”«(")
        opens = not before or before[-1] in ".!?…"
        if opens and common(run[0]):
            if len(run) > 1:
                add(run[1:], "name")
                add(run, "opener")  # "May Consulting", "IT Solutions"
        else:
            word = run[0].group(0)
            plain_word = word[1:] == word[1:].lower() and not any(c.isdigit() for c in word)
            add(run, "opener" if opens and len(run) == 1 and plain_word else "name")
        if len(run) > 1:  # the name may be one word of the run: "Klient Allegro"
            for m in run:
                if not common(m):
                    add([m], "name")
    return found


def _knowledge_names(root: Path) -> list[tuple[str, str]]:
    """(name, kind) of the systems and stakeholders of knowledge/."""
    found = []
    base = root / "knowledge"
    for path in sorted(base.rglob("*.md")) if base.is_dir() else []:
        if "legal" in path.relative_to(base).parts:
            continue
        for row in _scan_file(path, definitions=True)[0]:
            match = re.fullmatch(r"(SYS|STK)-\d+", row.cells[0])
            if not match or len(row.cells) < 2 or is_placeholder(row):
                continue
            name = re.sub(r"[*_`]", "", row.cells[1]).strip()
            if len(name) > 1 and "<" not in name:
                found.append((name, "system" if match.group(1) == "SYS" else "party"))
    return found


def _acts(root: Path) -> list[str]:
    try:
        return sorted({p.act for case in legal_case.cases(root) for p in case.provisions if p.act not in ("", "-")},
                      key=len, reverse=True)
    except legal_case.CaseError:
        return []  # a broken case only means that more candidates are listed


def candidates(root: Path, text: str) -> list[Term]:
    """Terms of `text` a person should decide about, each with its other forms. Personal data is left out: it
    blocks the brief and is never copied into the list."""
    root = Path(root)
    dictionary = load_config(root).privacy_dictionary
    allowed = {normalize_term(t) for t in dictionary["allow_terms"]}
    segments = _segments(plain(text))
    for act in _acts(root):
        segments = [s.replace(act, " , ") for s in segments]
    joined = "\n".join(segments)
    found: list[tuple[str, str]] = []
    found += [(m.group(0), "amount") for s in segments for m in _AMOUNT_RE.finditer(s)]
    found += [(m.group(0).rstrip(".,;:"), "address") for s in segments for rx in _ADDRESS_RES for m in rx.finditer(s)]
    found += [(name, kind) for name, kind in _knowledge_names(root)
              if _present(name, joined) or similar_forms(name, joined)]
    words = [pair for s in segments for pair in _capitalized(s)]
    found += sorted(words, key=lambda pair: pair[1] == "opener")

    out: dict[str, Term] = {}

    def add(term: str, kind: str) -> None:
        hits = pii.detect(term, dictionary["allow_terms"], dictionary["allow_persons"], dictionary["persons"])
        if normalize_term(term) not in allowed and not any(h.valid for h in hits):
            out.setdefault(term.casefold(), Term(term, kind, "", ""))

    for term, kind in found:
        add(term, kind)
        if kind in _FORM_KINDS:
            for form in similar_forms(term, joined):
                add(form, kind)
    return list(out.values())


# --- the confidential table -------------------------------------------------------------------------------------

def _term_rows(lines: list[str], path: Path) -> list[Term]:
    start, end = chain._table_span(lines, "confidential", path)
    rows = []
    for line in lines[start + 2:end]:
        cells = [*_split_row(line), "", "", "", ""][:4]
        if cells[0]:
            rows.append(Term(*cells))
    return rows


def terms(brief: Path) -> list[Term]:
    """The rows of the `confidential` table; empty when the file or the table cannot be read."""
    try:
        return _term_rows(chain._lines(Path(brief)), Path(brief))
    except (OSError, UnicodeDecodeError, chain.RegisterError):
        return []


def body_hash(art: Artifact) -> str:
    """Of the text a person approved; the approval writes it into the frontmatter as `approved_body`."""
    covered = f"{_audience(art)}\n" + art.body.replace("\r\n", "\n").strip()
    return hashlib.sha256(covered.encode("utf-8")).hexdigest()


def _withdraw(lines: list[str]) -> bool:
    """`status: approved` of the frontmatter back to draft; True when it was approved."""
    for number, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            break
        if line.strip() == "status: approved":
            lines[number] = "status: draft"
            return True
    return False


def _write_terms(path: Path, lines: list[str], rows: list[Term]) -> bool:
    """Write the table; True when that changed an approved brief, which makes it a draft again."""
    before = list(lines)
    start, end = chain._table_span(lines, "confidential", path)
    lines[start + 2:end] = ["| " + " | ".join(chain._cell(legal_case._clean(c))
                                              for c in (t.term, t.kind, t.decision, t.replace_with)) + " |"
                            for t in rows]
    withdrawn = lines != before and _withdraw(lines)
    chain._atomic_write(path, "\n".join(lines))
    return withdrawn


def _audience(art: Artifact) -> str:
    """An unknown audience is read as external, the stricter of the two."""
    return "internal" if art.meta.get("audience") == "internal" else "external"


def _slug_of(brief: Path) -> str:
    return re.sub(r"-\d+$", "", Path(brief).stem)


def _sent(case: legal_case.Case) -> set[str]:
    return {Path(row.brief.strip()).stem for row in case.briefs}


def _quotes(lines_text: str) -> list[str]:
    """The quoted law texts of the `questions` table."""
    out, header = [], None
    for section, line in _lines_of(lines_text):
        if section != "questions" or not line.lstrip().startswith("|"):
            continue
        cells = _split_row(line)
        if header is None:
            header = [c.lower() for c in cells]
        elif "quote" in header and header.index("quote") < len(cells):
            out.append(re.sub(r"^S-\d+\s+", "", cells[header.index("quote")]))
    return out


def _same_group(a: str, b: str) -> bool:
    return a.casefold() == b.casefold() or similar_forms(a, b) == [b] or similar_forms(b, a) == [a]


def _replacement_problem(term: Term, rows: list[Term], quotes: list[str]) -> str | None:
    """Why a `replace` row cannot be used (None: it can)."""
    if not term.replace_with.strip() or term.replace_with.strip() == "-":
        return f"'{term.term}': replace needs a description in Replace with"
    group = [t.term for t in rows if _same_group(term.term, t.term)] + [term.term]
    if any(g.casefold() in term.replace_with.casefold() for g in group):
        return f"'{term.term}': the description holds the term itself"
    if any(_present(term.term, q) for q in quotes):
        return (f"'{term.term}' stands in the quote of a provision; replacing it would change the text of the act; "
                "give a more exact term")
    return None


def _open_brief(root: Path, brief: Path) -> tuple[Artifact, str, list[str]]:
    """(artifact, file text, lines) of a brief that may still be changed."""
    art = parse_artifact(brief)
    if isinstance(art, CheckResult):
        raise _Refused(art.message)
    if art.meta.get("artifact") != "legal-brief":
        raise _Refused("the file is not a brief")
    case = legal_case.load(root, _slug_of(brief))
    if case and brief.stem in _sent(case):
        raise _Refused("the brief was sent and is not changed; create the next one")
    lines = chain._lines(brief)
    return art, "\n".join(lines), lines


def _guarded(root: Path, brief: Path, work) -> CheckResult:
    try:
        with flags._locked(root):
            message = work()
    except _Refused as exc:
        return _result(TERMS_ID, CheckStatus.FAILED, f"{exc}; nothing was written", brief)
    except (legal_case.CaseError, flags.RegisterError) as exc:
        return exc.result
    except (chain.RegisterError, ConfigError, OSError, UnicodeDecodeError) as exc:
        return _result(TERMS_ID, CheckStatus.ERROR, f"nothing was changed: {exc}", brief)
    return _result(TERMS_ID, CheckStatus.PASSED, message, brief)


def refresh_terms(root: Path, brief: Path) -> CheckResult:
    """Add the candidates and word forms the list does not hold yet; rows and decisions are never removed."""
    root, brief = Path(root), Path(brief)

    def work() -> str:
        art, text, lines = _open_brief(root, brief)
        rows = _term_rows(lines, brief)
        known = {t.term.casefold() for t in rows}
        joined = "\n".join(_segments(text))
        quotes = _quotes(text)
        default = "keep-internal" if _audience(art) == "internal" else ""
        found = candidates(root, text)
        for base in [*rows, *found]:
            if base.kind in _FORM_KINDS:
                found += [Term(f, base.kind, "", "") for f in similar_forms(base.term, joined)]
        added = 0
        for term in found:
            if term.term.casefold() in known:
                continue
            known.add(term.term.casefold())
            new = replace(term, decision=default)
            # only a replacement is taken over: "keep" is a word of the user about one term
            decided = next((t for t in rows if t.decision == "replace" and _same_group(t.term, term.term)), None)
            if decided:
                new = replace(term, decision=decided.decision, replace_with=decided.replace_with)
                if new.decision == "replace" and _replacement_problem(new, rows, quotes):
                    new = term
            rows.append(new)
            added += 1
        if default:
            rows = [t if t.decision else replace(t, decision=default) for t in rows]
        note = _WITHDRAWN if _write_terms(brief, lines, rows) else ""
        return f"{added} term(s) added, {len(rows)} on the list{note}"

    return _guarded(root, brief, work)


def decide_terms(root: Path, brief: Path, rows: list[dict]) -> CheckResult:
    """Record decisions: {term, decision, replace_with?, kind?}. A replacement covers every form of the term unless a
    form has its own item or its own other description; "keep" covers only the term named, so that it never
    decides about another name. A term that is not on the list is added."""
    root, brief = Path(root), Path(brief)

    def work() -> str:
        art, text, lines = _open_brief(root, brief)
        if not isinstance(rows, list) or not rows or not all(
                isinstance(r, dict) and set(r) <= {"term", "decision", "replace_with", "kind"}
                and all(isinstance(v, str) for v in r.values()) and r.get("term", "").strip() for r in rows):
            raise _Refused("give a list of items with term, decision and, for replace, replace_with")
        listed = _term_rows(lines, brief)
        quotes = _quotes(text)
        explicit = {legal_case._clean(r["term"]).casefold() for r in rows}
        changed: list[str] = []
        for item in rows:
            name = legal_case._clean(item["term"])
            decision = item.get("decision", "") or ("keep" if _audience(art) == "internal" else "")
            if decision in ("keep", "keep-internal"):
                decision = "keep-internal" if _audience(art) == "internal" else "keep"
            elif decision != "replace":
                raise _Refused(f"'{name}': decision must be keep or replace")
            replacement = legal_case._clean(item.get("replace_with", "")) if decision == "replace" else ""
            if not any(t.term.casefold() == name.casefold() for t in listed):
                kind = item.get("kind") or "other"
                if kind not in KINDS:
                    raise _Refused(f"kind must be one of {', '.join(KINDS)}")
                listed.append(Term(name, kind, "", ""))
                listed += [Term(f, kind, "", "") for f in similar_forms(name, "\n".join(_segments(text)))
                           if not any(t.term.casefold() == f.casefold() for t in listed)]
            if decision == "replace":  # word forms of a listed opener are not on the list yet
                listed += [Term(f, "name", "", "") for f in similar_forms(name, "\n".join(_segments(text)))
                           if not any(t.term.casefold() == f.casefold() for t in listed)]
            before = next((t.replace_with for t in listed if t.term.casefold() == name.casefold()), "")
            for i, t in enumerate(listed):
                own = t.term.casefold() == name.casefold()
                if own or (decision == "replace" and t.term.casefold() not in explicit and _same_group(name, t.term)
                           and (t.decision != "replace" or t.replace_with == before)):
                    listed[i] = replace(t, decision=decision, replace_with=replacement)
                    changed.append(t.term.casefold())
        for t in listed:
            if t.term.casefold() in changed and t.decision == "replace":
                problem = _replacement_problem(t, listed, quotes)
                if problem:
                    raise _Refused(problem)
        note = _WITHDRAWN if _write_terms(brief, lines, listed) else ""
        return f"decisions recorded for {len(set(changed))} term(s){note}"

    return _guarded(root, brief, work)


# --- creating ---------------------------------------------------------------------------------------------------

def _templates_dir() -> Path:
    here = Path(__file__).resolve()
    own = [here.parents[2] / "templates", here.parents[2] / "plugins" / "legal" / "templates"]
    return next((d / "analysis" for d in own if (d / "analysis" / "legal-brief.md").is_file()), own[0] / "analysis")


def _provision_label(p: legal_case.Provision) -> str:
    return f"{p.act}, {p.provision}" if p.provision.startswith("anx") else f"{p.act}, art. {p.provision}"


def _manifest_dates(root: Path) -> dict[str, str]:
    """S- id -> the day it was added ("" when not recorded); empty for a missing or broken manifest."""
    try:
        data = yaml.safe_load((root / "sources" / "manifest.yml").read_text(encoding="utf-8"))
        return {str(e["id"]): str(e.get("date") or "") for e in data["sources"]}
    except (OSError, UnicodeDecodeError, yaml.YAMLError, KeyError, TypeError, AttributeError):
        return {}


def _described_as(root: Path, source: str, lang: str) -> str:
    """What the reader learns about where a fact comes from: only what the recorded sources say, never a role, a
    page or a file name. "-" when `source` names no source the project knows."""
    words = _SOURCE_WORDS.get(lang, _SOURCE_WORDS["en"])
    added = _ADDED.get(lang, _ADDED["en"])
    dates = _manifest_dates(root)
    found = []
    for match in SOURCE_REF_RE.finditer(source):
        ref = match.group("id")
        if ref.startswith("INT-"):
            found.append(words["interview"])
        elif ref in dates:
            word = words[source_kind(ref, root)]
            found.append(added.format(word, dates[ref]) if dates[ref] else word)
    return "; ".join(dict.fromkeys(found)) or "-"


def _add_rows(lines: list[str], section: str, rows: list[list[str]], path: Path) -> None:
    end = chain._table_span(lines, section, path)[1]
    lines[end:end] = [legal_case._row(cells) for cells in rows]


def _add_bullets(lines: list[str], section: str, items: list[str]) -> None:
    start = next(n for n, line in enumerate(lines) if line.strip() == f"<!-- section: {section} -->")
    end = next((n for n in range(start + 1, len(lines)) if lines[n].startswith("<!-- section:")), len(lines))
    lines[end:end] = [*(f"- {legal_case._clean(item)}" for item in items), ""]


_AREA_BULLET_RE = re.compile(rf"- [^:]+: (?:not-checked|cannot-tell|{'|'.join(_RESULT_PL.values())})\s*$")


def _emptied(lines: list[str], path: Path) -> dict[str, str]:
    """Take out what the script writes, so that it can be written again; returns flag -> 'Described as'."""
    start, end = chain._table_span(lines, "facts", path)
    described = {}
    for line in lines[start + 2:end]:
        cells = [*_split_row(line), "", "", "", ""][:4]
        if cells[0]:
            described[cells[0]] = cells[3] or "-"
    for section in ("facts", "questions", "options"):
        start, end = chain._table_span(lines, section, path)
        del lines[start + 2:end]
    first = next(n for n, line in enumerate(lines) if line.strip() == "<!-- section: not-checked -->")
    last = next((n for n in range(first + 1, len(lines)) if lines[n].startswith("<!-- section:")), len(lines))
    lines[first:last] = [line for line in lines[first:last] if not _AREA_BULLET_RE.match(line)]
    return described


def _fill(path: Path, case: legal_case.Case, root: Path, areas: list[str], lang: str, rebuild: bool = False) -> None:
    register = flags.load(root)
    known = {f.id: f for f in (register.flags if register else [])}
    questions = sorted(case.questions, key=lambda q: (legal_case.NEEDED_BY.index(q.needed_by),
                                                      int(q.id.split("-")[1])))
    not_found = _NOT_FOUND.get(lang.split("-")[0].lower(), _NOT_FOUND["en"])
    lines = chain._lines(path)
    earlier = _emptied(lines, path) if rebuild else {}  # words the user gave for a source the script cannot name
    if rebuild:
        _withdraw(lines)
    code = lang.split("-")[0].lower()
    polish = code == "pl"
    facts = []
    for fid in dict.fromkeys(q.flag for q in questions):
        if fid not in known:
            continue
        described = _described_as(root, known[fid].source, code)
        if described == "-":
            described = earlier.get(fid, "-")
        facts.append([fid, known[fid].fact, known[fid].source, described])
    _add_rows(lines, "facts", facts, path)
    rows = []
    for q in questions:
        head = [q.id, q.needed_by, q.question]
        current = [p for p in case.provisions if p.question == q.id and p.state in ("hypothesis", "confirmed")]
        rows += [[*head, _provision_label(p), p.source, p.checked] for p in current]
        if not current:
            missing = [p for p in case.provisions if p.question == q.id and p.state == "not-found"]
            reason = f": {missing[-1].provision}" if missing else ""
            rows.append([*head, not_found + reason, "-", missing[-1].checked if missing else "-"])
    _add_rows(lines, "questions", rows, path)
    _add_rows(lines, "options", [[o.option, o.effect, o.question] for o in case.options], path)
    results = {r.area: r.result for r in case.areas}
    open_areas = [(a, results.get(a, "not-checked")) for a in dict.fromkeys([*areas, *results])
                  if results.get(a, "not-checked") in ("not-checked", "cannot-tell")]
    untouched = [f"{_AREA_PL.get(a, a)}: {_RESULT_PL[r]}" if polish else f"{a}: {r}" for a, r in open_areas]
    if untouched:
        _add_bullets(lines, "not-checked", untouched)
    chain._atomic_write(path, "\n".join(lines))


def outside_anew(art) -> bool:
    """A brief that was written for the legal department, with its names, is never one for a law firm."""
    return art.meta.get("written_for") != "external"


def create(root: Path, slug: str, audience: str, now: date,
           rebuild: bool = False) -> tuple[Path | None, list[CheckResult]]:
    """The next brief of a case. A draft that was not sent is not duplicated; `rebuild` writes its facts, questions,
    options and unchecked areas again from the case and keeps the rest."""
    root = Path(root)

    def refused(message: str, path: Path | None = None):
        return path, [_result(BRIEF_ID, CheckStatus.FAILED, message, path)]

    if audience not in AUDIENCES:
        return refused(f"audience must be one of {', '.join(AUDIENCES)}")
    try:
        config = load_config(root)
        with flags._locked(root):
            case = legal_case.load(root, slug)
            if case is None:
                return refused("there is no case file")
            name = case.path.stem
            folder = case.path.parent / "briefs"
            pattern = re.compile(rf"{re.escape(name)}-(\d+)")
            files = {int(m.group(1)): p for p in folder.glob("*.md") if (m := pattern.fullmatch(p.stem))}
            sent = _sent(case)
            numbers = [*files, *(int(m.group(1)) for s in sent if (m := pattern.fullmatch(s)))]
            last = max(numbers, default=0)
            anew = False  # a law firm after the legal department: a new brief, so no text or "keep" comes along
            if audience == "external" and last in files:
                before = parse_artifact(files[last])
                anew = not isinstance(before, CheckResult) and outside_anew(before)
            if rebuild and not anew:
                if last not in files or files[last].stem in sent:
                    return refused("there is no brief that can be rebuilt")
                meta = {"audience": audience, **({"written_for": "internal"} if audience == "internal" else {})}
                chain._atomic_write(files[last], _set_meta(chain._read(files[last]), meta))
                _fill(files[last], case, root, [*legal_case.AREAS, *(a["id"] for a in config.legal_extra_areas)],
                      config.language, rebuild=True)
                return files[last], [_result(BRIEF_ID, CheckStatus.PASSED, "rebuilt from the case; check the text "
                                             "written by hand against it", files[last])]
            if last in files and files[last].stem not in sent and not anew:
                art = parse_artifact(files[last])
                if isinstance(art, CheckResult) or art.meta.get("status") != "approved":
                    return refused(f"{files[last].name} is not approved and not sent yet; work on it", files[last])
            templates = _templates_dir()
            here = Path(__file__).resolve()
            knowledge = next((d for d in (templates.parent / "knowledge",
                                          here.parents[2] / "plugins" / "zavisha" / "templates" / "knowledge")
                              if d.is_dir()), templates.parent / "knowledge")
            path, results = create_artifact(root, "legal-brief", templates, now, slug=f"{name}-{last + 1}",
                                            knowledge_templates=knowledge)
            if any(r.status in (CheckStatus.FAILED, CheckStatus.ERROR) for r in results):
                return None, results
            try:
                source = case.path.relative_to(root).as_posix()
                text = chain._read(path)
                chain._atomic_write(path, _set_meta(text, {"audience": audience, "written_for": audience,
                                                       "sources": f"[{source}]"}))
                _fill(path, case, root, [*legal_case.AREAS, *(a["id"] for a in config.legal_extra_areas)],
                      config.language)
            except BaseException:
                path.unlink(missing_ok=True)  # so that the brief can be created again
                raise
    except (legal_case.CaseError, flags.RegisterError) as exc:
        return None, [exc.result]
    except ConfigError as exc:
        return None, [_result(BRIEF_ID, CheckStatus.ERROR, str(exc), ".zavisha/config.yml")]
    except (chain.RegisterError, OSError, UnicodeDecodeError) as exc:
        return None, [_result(BRIEF_ID, CheckStatus.ERROR, f"cannot create the brief: {exc}")]
    return path, results


# --- checks -----------------------------------------------------------------------------------------------------

def _or_passed(check_id: str, found: list[CheckResult], ok: str, path: Path) -> list[CheckResult]:
    return found or [_result(check_id, CheckStatus.PASSED, ok, path)]


def _brief_provisions(path: Path, case: legal_case.Case, root: Path) -> tuple[list[CheckResult], list[CheckResult]]:
    """(legal.provision rows, legal.brief rows) of the `questions` table against the case."""
    provision_rows, brief_rows, asked, quoted = [], [], set(), set()
    known = {q.id for q in case.questions}
    in_force = [p for p in case.provisions if p.state in ("hypothesis", "confirmed")]
    for row in table_rows(path, "questions"):
        qid, _, _, label, quote, checked = [*row.cells, "", "", "", "", "", ""][:6]
        where = f"{path}:{row.line}"
        if qid not in known:
            brief_rows.append(_result(BRIEF_ID, CheckStatus.FAILED, f"{qid} is not a question of the case", where))
            continue
        asked.add(qid)

        def bad(message: str) -> None:
            provision_rows.append(_result(legal_checks.PROVISION_ID, CheckStatus.FAILED, f"{qid}: {message}", where))

        if quote in ("", "-"):
            if not label.startswith(tuple(_NOT_FOUND.values())):
                bad("a provision is given without its quote")
            elif any(p.question == qid for p in in_force):
                bad("'no provision found' is written, but the case has a current provision")
            elif not any(p.question == qid and p.state in ("not-found", "rejected", "changed", "repealed")
                         for p in case.provisions):
                bad("'no provision found' is written, but the case does not record it")
            continue
        source = legal_case._source_of(quote)
        quoted.add((qid, source))
        rows = [p for p in case.provisions if p.question == qid and legal_case._source_of(p.source) == source]
        current = [p for p in rows if p.state in ("hypothesis", "confirmed")]
        if not current:
            if any(p.state in ("changed", "repealed") for p in rows):
                brief_rows.append(_result(BRIEF_ID, CheckStatus.FAILED,
                                          f"{qid}: the provision from {source} is changed or repealed", where))
            else:
                bad("the quote is not a current provision of the case")
            continue
        p = current[-1]
        if normalize_quote(quote) != normalize_quote(p.source) or label != _provision_label(p):
            bad("the provision or its quote differs from the case")
        if legal_checks._date(checked) is None:
            bad("no date of the check")
    brief_rows += [_result(BRIEF_ID, CheckStatus.FAILED, f"{q.id} of the case is not in the brief", path)
                   for q in case.questions if q.id not in asked]
    provision_rows += [_result(legal_checks.PROVISION_ID, CheckStatus.FAILED,
                               f"{p.question}: the provision from {legal_case._source_of(p.source)} is not in the brief",
                               path)
                       for p in in_force
                       if p.question in asked and (p.question, legal_case._source_of(p.source)) not in quoted]
    subset = replace(case, provisions=[p for p in case.provisions if p.question in asked])
    provision_rows += [r for r in legal_checks._provisions(subset, root) if r.status is CheckStatus.FAILED]
    return provision_rows, brief_rows


def _personal_data(path: Path, text: str, dictionary: dict) -> list[CheckResult]:
    """Kind and line of every finding, never the value."""
    front = _FRONT_RE.match(text)
    first = front.group(0).count("\n") + 1 if front else 1
    found = []
    for number, line in enumerate(text[front.end() if front else 0:].split("\n"), start=first):
        for hit in pii.detect(line, dictionary["allow_terms"], dictionary["allow_persons"], dictionary["persons"]):
            found.append(_result(BRIEF_ID, CheckStatus.FAILED, f"personal data of kind '{hit.type}'"
                                 + ("" if hit.valid else " is possible; check it by hand"), f"{path}:{number}"))
    return found


def _confidential(art: Artifact, root: Path, text: str) -> list[CheckResult]:
    path = art.path
    rows = terms(path)
    external = _audience(art) == "external"
    quotes = _quotes(text)
    found = []
    for t in rows:
        if t.decision not in DECISIONS:
            found.append(f"'{t.term}': decision must be keep or replace")
        elif external and t.decision in ("", "keep-internal"):
            found.append(f"'{t.term}' has no decision; record keep or replace with brief-decide")
        elif t.decision == "replace":
            problem = _replacement_problem(t, rows, quotes)
            if problem:
                found.append(problem)
    if external and outside_anew(art):
        found.append("this brief was not written for a law firm; create a new one for audience external")
    if external:
        listed = {t.term.casefold() for t in rows}
        said = "\n".join(t.replace_with for t in rows if t.decision == "replace")  # they reach the reader too
        found += [f"'{c.term}' is not on the list, so it has no decision; record keep or replace with brief-decide"
                  for c in [*candidates(root, text), *candidates(root, f"<!-- section: summary -->\n{said}")]
                  if c.term.casefold() not in listed]
    return _or_passed(TERMS_ID, [_result(TERMS_ID, CheckStatus.FAILED, m, path) for m in found],
                      "no term waits for a decision", path)


def check_brief(art: Artifact, root: Path, lang: str) -> list[CheckResult]:
    """legal.provision, legal.no-verdict, legal.brief and legal.brief-confidential of one brief."""
    root, path = Path(root), art.path
    try:
        dictionary = load_config(root).privacy_dictionary
        text = "\n".join(chain._lines(path))
        brief = [_result(BRIEF_ID, CheckStatus.FAILED, r.message, path)
                 for r in required_sections(art, list(ARTIFACTS["legal-brief"].sections))
                 if r.status is CheckStatus.FAILED]
        opening = art.body.split("<!-- section:", 1)[0]
        if not any(line.strip() in _disclaimers() for line in opening.splitlines()):
            brief.append(_result(BRIEF_ID, CheckStatus.FAILED, "the opening disclaimer is missing", path))
        provisions: list[CheckResult] = []
        try:
            case = legal_case.load(root, _slug_of(path))
        except legal_case.CaseError as exc:
            case = None
            provisions.append(_result(legal_checks.PROVISION_ID, CheckStatus.ERROR, exc.result.message, path))
        if case is None:
            brief.append(_result(BRIEF_ID, CheckStatus.FAILED, "there is no readable case file for the brief", path))
        else:
            more, extra = _brief_provisions(path, case, root)
            provisions += more
            brief += extra
        brief += _personal_data(path, text, dictionary)
        words = word_count(text)
        if words > MAX_WORDS:
            brief.append(_result(BRIEF_ID, CheckStatus.UNVERIFIED,
                                 f"the brief has {words} words, more than {MAX_WORDS}", path))
        if not _DEADLINE_RE.search(_COMMENT_RE.sub(" ", art.sections.get("decision", ""))):
            brief.append(_result(BRIEF_ID, CheckStatus.UNVERIFIED, "no date of the decision", path))
        return (_or_passed(legal_checks.PROVISION_ID, provisions, "the provisions agree with the case", path)
                + legal_checks.check_verdicts(art, ("confidential",))
                + _or_passed(BRIEF_ID, brief, "the brief is complete", path)
                + _confidential(art, root, text))
    except (ConfigError, OSError, UnicodeDecodeError) as exc:
        return [_result(BRIEF_ID, CheckStatus.ERROR, f"the brief cannot be checked: {exc}", path)]


def blockers(root: Path, brief: Path) -> list[CheckResult]:
    """The checks that stop a brief from leaving the company when one is `failed` or `error`."""
    art = parse_artifact(Path(brief))
    if isinstance(art, CheckResult):
        return [_result(BRIEF_ID, CheckStatus.ERROR, art.message, brief)]
    return check_brief(art, Path(root), art.meta.get("language", "en"))
