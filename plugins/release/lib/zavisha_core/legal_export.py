"""The brief for a lawyer as a Word file (exports/legal/<slug>-N.docx).

The brief leaves the company in this file, so every doubt refuses: the checks of the brief run first, the folder must
be ignored by git, and the saved file is read back before it gets its name: a name the user listed as hidden refuses it
(no word is changed here), a word that looks like one waits for the user. This is a help, not a guarantee. A refusal leaves neither a new nor a temporary file. The internal
ids FLAG-, S- and INT- become question numbers and descriptions of sources; LQ- numbers stay, as answers are matched by
them. Quotes and names of provisions are never changed.

`docx` is imported only inside the functions that use it.
"""
from __future__ import annotations

import os
import re
import tempfile
import unicodedata
import hashlib
import zipfile
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from itertools import groupby
from pathlib import Path
from typing import Callable, Iterator
from xml.etree import ElementTree

from . import chain, gates, i18n, law_cite, legal_brief, legal_case, pii
from .analysis_spec import _result
from .artifact import SECTION_RE, Artifact, parse_artifact
from .config import ConfigError, WorkshopConfig, load_config
from .knowledge_checks import _SEPARATOR_CELL_RE, _plain, _split_row
from .legal_brief import Term
from .md_docx import _add_inline, add_markdown
from .paths import DEFAULT_I18N_DIR
from .results import CheckResult, CheckStatus
from .quotes import source_text
from .spec_engine import run_bounded, slugify

EXPORT_ID = "legal.export"
NAMES_ID = "legal.names"
FOLDER = ("exports", "legal")
ANSWER_LINES = 3

# English labels of the file; other languages: the table `legal_export` of their dictionary
LABELS = {
    "draft-prefix": "DRAFT-",
    "draft-header": "DRAFT, not approved",
    "brief": "Brief",
    "version": "version",
    "questions": "Questions",
    "fact": "Fact",
    "source": "Source",
    "option": "Option",
    "effect": "Effect",
    "question": "Question",
    "needed-by": "Answer needed",
    "before-build": "before build",
    "before-launch": "before launch",
    "later": "later",
    "provision": "Provision (hypothesis)",
    "checked": "Text checked on",
    "uncorrected": "The text read may lack published corrections of this act.",
    "act-applies-from": "The act, or a part of it, applies only from: {}.",
    "act-staged": "Parts of the act are not in force yet: {}",
    "act-ends": "The act stops applying on: {}.",
    "act-repealed": "Another act repeals this act or a part of it: {}. Check that the article still applies.",
    "act-missing-amendments": "The text read lacks amendments already in force: {}.",
    "two-wordings": "In the text read, this article holds wording that is outgoing or not yet in force.",
    "answer": "Answer",
    "reply": "About the answer",
    "role": "Role",
    "date": "Date",
    "reference": "Reference of the opinion",
    "some-fact": "a fact noted in the project",
    "some-source": "a source in the project",
}

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_BREAKS = {f"{_W}tab": "\t", f"{_W}br": "\n", f"{_W}cr": "\n", f"{_W}noBreakHyphen": "-"}
_COMMENT_RE = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)
_ID_RE = re.compile(r"(?<![^\W_])(?<!-)(?P<id>(?:FLAG|INT|S)-\d{3,})"
                    r"(?:#(?:page|sheet|slide)-[\w\-]+(?:\.[\w\-]+)*|@\d{1,2}:\d{2}:\d{2})?")
_SOURCE_PREFIX_RE = re.compile(r"^S-\d+\s+")
_MARKUP_RE = re.compile(r"([\\`*_\[\]<>!&|#~])")
_ANY_GAP = r"\s+"
_LINE_GAP = r"(?:[^\S\n]+|[^\S\n]*\n[^\S\n]*)"  # a term may be wrapped over two lines, never over two paragraphs


class _Refused(Exception):
    """The file must not be made; nothing is written."""


# --- terms ------------------------------------------------------------------------------------------------------

def _normal(text: str) -> str:
    """Composed characters, without the invisible ones a term could hide behind."""
    return "".join(c for c in unicodedata.normalize("NFC", text) if c not in pii.IGNORABLE)


def _pattern(term: Term, gap: str) -> str | None:
    """A whole-word pattern; `_` is markup in Markdown, so it does not count as a letter."""
    words = _normal(term.term).split()
    if not words:
        return None
    before = r"(?<![^\W_])" if words[0][0].isalnum() else ""
    after = r"(?![^\W_])" if words[-1][-1].isalnum() else ""
    return before + gap.join(map(re.escape, words)) + after


def _paragraph_text(paragraph: ElementTree.Element) -> str:
    return "".join(node.text or "" if node.tag == f"{_W}t" else _BREAKS.get(node.tag, "")
                   for node in paragraph.iter())


def _texts(path: Path) -> list[str]:
    """Every text of a saved Word file: whole paragraphs of the body, tables, headers, footers and notes (however
    they are split into runs) and the values of the properties."""
    found = []
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            if not name.endswith(".xml") or not name.startswith(("word/", "docProps/")):
                continue
            root = ElementTree.fromstring(archive.read(name))
            if name.startswith("word/"):
                found += [_paragraph_text(p) for p in root.iter(f"{_W}p")]
            else:
                found += [node.text for node in root.iter() if node.text]
    return [text for text in found if text.strip()]


def leaks(path: Path, terms: list[Term]) -> list[str]:
    """The terms decided `replace` that still stand in the saved file, also inside a longer word ("superallegro",
    "Allegro24"), unless the user kept exactly that word."""
    texts = [_normal(legal_brief.plain(text)) for text in _texts(Path(path))]
    plain = {term.term: replace(term, term=legal_brief.plain(term.term)) for term in terms}
    kept = [_normal(t.term).casefold() for t in terms if t.decision in ("keep", "keep-internal")]
    found = []
    for term in terms:
        pattern = _pattern(plain[term.term], _ANY_GAP) if term.decision == "replace" else None
        if pattern and any(re.search(pattern, text, re.IGNORECASE) for text in texts):
            found.append(term.term)
            continue
        name = _normal(plain[term.term].term).casefold().strip()
        if not pattern or len(name) < 4 or term.kind in ("amount", "address"):
            continue
        for text in texts:
            rest = text.casefold()
            for word in kept:
                if name in word and word != name:
                    rest = rest.replace(word, " ")
            inside = re.search(rf"[\w.-]*{re.escape(name)}[\w-]*", rest)
            if inside:
                found.append(f"{term.term} (inside '{inside.group(0)}')")
                break
    return found


def _way_out(found: str, texts: list[str], terms: list[Term]) -> str:
    """Which word stopped the export, where it stands and what the user can do about it."""
    name, _, rest = found.partition(" (inside '")
    word = rest[:-2] if rest else ""
    said = next((t.replace_with for t in terms if t.term == name), "")
    sought = _normal(word or legal_brief.plain(name)).casefold()
    around = ""
    for text in texts:
        line = " ".join(_normal(legal_brief.plain(text)).split())
        at = line.casefold().find(sought)
        if at >= 0:
            around = f" in: '{line[max(0, at - 40):at + len(sought) + 40]}'"
            break
    if word:
        return (f"'{name}' stands inside '{word}'{around}. Reword it, or, when '{word}' is an ordinary word or part of "
                f"the law's own text, record '{word}' as keep with brief-decide; that word is then let through everywhere in the file.")
    return (f"'{name}' stands{around}. Reword that sentence with '{said}'. When it is the title of an act or its "
            f"quoted words, which cannot be reworded, the only way is to record '{name}' as keep with brief-decide. Keep lets the name into the whole file, "
            "not only into that place: read the file for it before you send it.")


# --- places that look like a hidden name -------------------------------------------------------------------------

SIMILAR_ID = "legal.similar-names"
LIMITS_ID = "legal.limits"
_TOKEN_RE = re.compile(r"[^\W_]+(?:[-'’&.][^\W_]+)*")


def _fold(word: str) -> str:
    """Lower case without diacritics, so that "Łoś" meets "łosia"."""
    decomposed = unicodedata.normalize("NFKD", word.casefold().replace("ł", "l"))
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _looks_like(name: str, token: str) -> bool:
    """A loose test on purpose: the user reads every hit, a miss is never seen."""
    if len(name) >= 4 and name[:len(name) - 2 if len(name) >= 5 else 3] in token:
        return True
    parts = [token, *re.split(r"[-'’&.]", token)]
    if len(name) == 3 and name in token:
        return True
    if len(name) >= 2:
        stem = name[:max(2, len(name) - 1)]
        return any(part.startswith(stem) and len(part) <= len(name) + 3 for part in parts)
    return token == name or token.startswith(f"{name}-")


def similar_places(texts: list[str], terms: list[Term]) -> list[tuple[str, str, str]]:
    """(word, hidden term, its surroundings) of every word of the finished file that looks like a name the user
    decided to hide: other forms, joined words, other letter case."""
    hidden = [term for term in terms if term.decision == "replace" and term.kind != "amount"]
    names = [(_fold(word), term.term) for term in hidden if term.kind != "address"
             for word in _TOKEN_RE.findall(legal_brief.plain(term.term))
             if word.casefold() not in legal_brief._COMMON]
    for term in hidden:  # the name inside a hidden web address: "allegro" of "allegro.pl"
        if term.kind == "address":
            host = re.sub(r"^\w+://", "", term.term).split("/")[0].split("@")[-1].split(".")
            if len(host) > 1:
                names.append((_fold(host[-2]), term.term))
    # the user's own description of a name is not asked about for that name, but it is for every other one
    own = {term.term: {_fold(word) for word in _TOKEN_RE.findall(legal_brief.plain(term.replace_with))}
           for term in hidden}
    found: dict[tuple[str, str], tuple[str, str, str]] = {}
    for text in texts:
        text = " ".join(_normal(legal_brief.plain(text)).split())
        for match in _TOKEN_RE.finditer(text):
            word = match.group(0)
            if word.casefold() in legal_brief._COMMON:
                continue
            folded = _fold(word)
            hit = next((term for name, term in names if _looks_like(name, folded)
                        and not (folded in own[term] and name not in folded)), None)
            if hit:
                around = text[max(0, match.start() - 40):match.end() + 40]
                found.setdefault((word, around), (word, hit, around))
    return list(found.values())


class _Similar(Exception):
    def __init__(self, places: list[tuple[str, str, str]], code: str):
        super().__init__("similar places wait for the user")
        self.places, self.code = places, code


# --- content ----------------------------------------------------------------------------------------------------

def _labels(lang: str) -> dict[str, str]:
    if i18n._english(lang, DEFAULT_I18N_DIR):
        return dict(LABELS)
    own = i18n._table(i18n._load_dictionary(lang, DEFAULT_I18N_DIR), "legal_export")
    return {key: str(own.get(key, text)) for key, text in LABELS.items()}


@dataclass(frozen=True)
class _Words:
    """What replaces the words that must not reach the reader."""
    labels: dict[str, str]
    terms: list[Term]               # their replacements are escaped for Markdown
    flags: dict[str, str]           # FLAG- id -> numbers of its questions
    sources: dict[str, str]         # S- or INT- id -> its description

    def _name(self, match: re.Match) -> str:
        key = match.group("id")
        if key.startswith("FLAG-"):
            return self.flags.get(key, self.labels["some-fact"])
        return self.sources.get(key, self.labels["some-source"])

    def clean(self, markdown: str) -> str:
        return _ID_RE.sub(self._name, markdown)  # names are never changed here: the user rewords the brief


def _blocks(section: str) -> Iterator[tuple[bool, list[str]]]:
    """(is a table, its lines) for every block of a section, without comments."""
    lines = _COMMENT_RE.sub(" ", section).split("\n")
    for is_table, group in groupby(lines, key=lambda line: line.lstrip().startswith("|")):
        yield is_table, list(group)


def _rows(lines: list[str]) -> tuple[list[str], list[list[str]]]:
    """(header, body rows) of a table."""
    rows = [cells for cells in map(_split_row, lines)
            if not all(_SEPARATOR_CELL_RE.match(c) for c in cells if c)]
    return (rows[0], rows[1:]) if rows else ([], [])


def _padded(rows: list[list[str]], width: int) -> list[list[str]]:
    return [[*row, *[""] * width][:width] for row in rows]


def _words(art: Artifact, case: legal_case.Case, labels: dict[str, str], terms: list[Term]) -> tuple[_Words, int]:
    """(the words, number of facts without a description of their source)."""
    flags: dict[str, list[str]] = {}
    for question in case.questions:
        flags.setdefault(question.flag, []).append(question.id)
    sources: dict[str, str] = {}
    undescribed = 0
    for is_table, lines in _blocks(art.sections.get("facts", "")):
        header, rows = _rows(lines) if is_table else ([], [])
        if len(header) != 4:
            continue
        for _, _, source, described in _padded(rows, 4):
            if described in ("", "-"):
                undescribed += 1
                continue
            described = _ID_RE.sub(labels["some-source"], described).replace("|", "\\|")
            for match in _ID_RE.finditer(source):
                sources.setdefault(match.group("id"), described)
    escaped = [replace(t, replace_with=_MARKUP_RE.sub(r"\\\1", t.replace_with)) for t in terms]
    return _Words(labels, escaped, {k: ", ".join(v) for k, v in flags.items()}, sources), undescribed


def _add_table(document, header: list[str], rows: list[list[str]]) -> None:
    if rows:
        add_markdown(document, "\n".join([legal_case._row(header), "|" + "---|" * len(header),
                                          *map(legal_case._row, rows)]))


def _act_notes(root: Path, quote: str) -> tuple[str, list[tuple[str, str]]]:
    """(title of the act, (label key, detail) of each warning) from the law source a quote cell names."""
    source = legal_case._source_of(quote)
    body, _ = source_text(source, root) if re.fullmatch(r"S-\d+", source) else (None, "")
    if body is None:
        return "", []
    head, _, text = body.partition(legal_case._SOURCE_MARKER)
    line = re.search(r"(?m)^Act: \S+ (.+)$", head)
    two = bool(re.search(r"<(?!!--)[^<>]*[a-ząćęłńóśźż]{3}", text))
    notes = [(key, "") for key, holds in (("two-wordings", two), ("uncorrected", law_cite.UNCORRECTED in head))
             if holds]
    notes += [(f"act-{kind}", detail) for kind, detail in re.findall(r"(?m)^Note ([a-z-]+): (.*)$", head)
              if kind in law_cite.NOTES]
    return (line.group(1).strip() if line else ""), notes


def _has_content(lines: list[str]) -> bool:
    """A section with more than its heading and an empty table."""
    table = [line for line in lines if line.lstrip().startswith("|")]
    prose = [line for line in lines if line.strip() and not line.lstrip().startswith(("|", "#"))]
    return bool(prose) or len(_rows(table)[1]) > 0


def _add_questions(document, rows: list[list[str]], words: _Words, root: Path) -> None:
    """Every question with its provisions and an empty box for the answer. Quotes and provisions stay as they are; a
    term in them is found by `leaks`."""
    labels = words.labels
    grouped: dict[str, list[list[str]]] = {}
    for row in _padded(rows, 6):
        grouped.setdefault(_plain(row[0]), []).append(row)
    for qid, items in grouped.items():
        _, needed, question, *_ = items[0]
        _add_inline(document.add_heading(level=3), f"{qid}: {words.clean(question)}")
        needed = labels[needed] if needed in legal_case.NEEDED_BY else words.clean(needed)
        document.add_paragraph(f"{labels['needed-by']}: {needed}")
        for *_, provision, quote, checked in items:
            if quote in ("", "-"):  # "no provision found" and its reason
                _add_inline(document.add_paragraph(), words.clean(provision))
            else:
                title, notes = _act_notes(root, quote)
                named = f"{provision} ({title})" if title else provision
                document.add_paragraph(f"{labels['provision']}: {named}")
                for key, detail in notes:
                    document.add_paragraph(labels[key].replace("{}", detail))
                document.add_paragraph(_SOURCE_PREFIX_RE.sub("", quote), style="Quote")
            if checked not in ("", "-"):
                document.add_paragraph(f"{labels['checked']}: {words.clean(checked)}")
        box = document.add_table(rows=1, cols=1)
        box.style = "Table Grid"
        cell = box.cell(0, 0)
        cell.paragraphs[0].add_run(f"{qid}. {labels['answer']}:").bold = True
        for _ in range(ANSWER_LINES):
            cell.add_paragraph()
        document.add_paragraph()


def _clear_properties(document) -> None:
    """No author and no trace of the tool; the parts with the application name and the preview are dropped."""
    core = document.core_properties
    for name in ("author", "category", "comments", "content_status", "identifier", "keywords", "language",
                 "last_modified_by", "subject", "title", "version"):
        setattr(core, name, "")
    core.created = core.modified = datetime.now(timezone.utc)
    relations = document.part.package.rels
    for key in [k for k, r in relations.items() if r.reltype.endswith(("/extended-properties", "/thumbnail"))]:
        del relations[key]


def _build(art: Artifact, number: int, words: _Words, approved: bool, root: Path):
    """The document in memory."""
    import docx

    labels = words.labels
    document = docx.Document()
    # the leading newline keeps a `---` line from being read as frontmatter
    add_markdown(document, "\n" + words.clean(art.body[:SECTION_RE.search(art.body).start()]))
    for name, text in art.sections.items():
        if name == "confidential" or (name == "options" and not _has_content(_COMMENT_RE.sub(" ", text).split("\n"))):
            continue
        if name not in ("facts", "questions", "options"):
            add_markdown(document, "\n" + words.clean(text))
            continue
        for is_table, lines in _blocks(text):
            header, rows = _rows(lines) if is_table else ([], [])
            if is_table and name == "questions":
                _add_questions(document, rows, words, root)
            elif name == "facts" and len(header) == 4:
                _add_table(document, [labels["questions"], labels["fact"], labels["source"]],
                           [[words.flags.get(_plain(flag), "-"), words.clean(fact), words.clean(described)]
                            for flag, fact, _, described in _padded(rows, 4)])
            elif name == "options" and [c.lower() for c in header] == ["option", "effect", "question"]:
                _add_table(document, [labels["option"], labels["effect"], labels["question"]],
                           [[words.clean(cell) for cell in row] for row in _padded(rows, 3)])
            else:
                add_markdown(document, "\n" + words.clean("\n".join(lines)))

    document.add_heading(labels["reply"], level=2)
    fields = document.add_table(rows=3, cols=2)
    fields.style = "Table Grid"
    for row, key in zip(fields.rows, ("role", "date", "reference")):
        row.cells[0].text = f"{labels[key]}:"

    for section in document.sections:
        if not approved:
            section.header.paragraphs[0].text = labels["draft-header"]
        # the number only: the name of the case may hold a replaced term
        section.footer.paragraphs[0].text = (f"{labels['brief']} {number}, {labels['version']} "
                                             f"{art.meta.get('version')}, {art.meta.get('date')}")
    _clear_properties(document)
    return document


# --- export -----------------------------------------------------------------------------------------------------

def _require_ignored(root: Path, target: Path, run: Callable) -> None:
    """The file is confidential: without a clear "ignored" from git nothing is written."""
    proc, reason = gates._git(root, run, "check-ignore", "-q", "--", target.relative_to(root).as_posix())
    if proc is None:
        raise _Refused(f"cannot check that {'/'.join(FOLDER)} is ignored by git: {reason}")
    if proc.returncode == 1:
        raise _Refused(f"{'/'.join(FOLDER)} is not ignored by git; add 'exports/' to .gitignore first")
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()
        raise _Refused(f"cannot check that {'/'.join(FOLDER)} is ignored by git: "
                       f"{tail[-1] if tail else 'git check-ignore failed'}")


def _write(document, target: Path, terms: list[Term], config: WorkshopConfig, confirm: str,
           reader: str) -> list[str]:
    """Save, read the saved file back and only then give it its name; returns its texts."""
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=target.parent, prefix=f"{target.stem}.", suffix=".docx")
    os.close(handle)
    temporary = Path(name)
    try:
        document.save(str(temporary))
        left = leaks(temporary, terms)
        if left:
            texts = _texts(temporary)
            raise _Refused("the brief still holds a hidden name, and the export changes no words. "
                           + " ".join(_way_out(found, texts, terms) for found in left))
        texts = _texts(temporary)
        words = config.privacy_dictionary
        kinds = sorted({hit.type for text in texts for hit in
                        pii.detect(text, words["allow_terms"], words["allow_persons"], words["persons"])})
        if kinds:
            raise _Refused(f"the finished file held personal data of kind {', '.join(kinds)} (the value is not "
                           "repeated here); remove it from the brief and run the export again")
        places = similar_places(texts, terms)
        if places:  # the code stands for this brief, this list and these places; any change asks again
            with zipfile.ZipFile(temporary) as archive:  # every page part: text, headers, footers, notes
                pages = [(n, archive.read(n)) for n in sorted(archive.namelist()) if n.startswith("word/")]
            code = hashlib.sha256(repr((target.name, reader, terms, places, pages)).encode("utf-8")).hexdigest()[:12]
            if confirm != code:
                raise _Similar(places, code)
        try:
            os.replace(temporary, target)
        except PermissionError:
            raise _Refused(f"{target.name} is open in another program; close it in Word and run again") from None
    except BaseException:
        with suppress(OSError):
            temporary.unlink(missing_ok=True)
        raise
    return texts


def _names_row(texts: list[str], config: WorkshopConfig, target: Path, run: Callable) -> CheckResult:
    """Always `unverified`: a person reads the file before it is sent."""
    message = "names of people are not detected"
    if config.privacy_level == "full":
        from . import ner
        text = "\n".join(texts)
        words = config.privacy_dictionary
        try:
            spans = ner.SubprocessNer(run=run)(text)
        except ner.NerUnavailable as exc:
            message += f" (the local model did not run: {exc.reason})"
        else:
            hits = pii.merge_ner(text, [], spans, words["allow_terms"], words["allow_persons"])
            count = sum(1 for hit in hits if hit.type == "person")
            message = (f"the local model marked {count} possible name(s) of people; it can miss names and its quality "
                       "on Polish text is unverified")
    return _result(NAMES_ID, CheckStatus.UNVERIFIED,
                   f"{message}. A hidden name may also stand in a form this check does not see. Read the whole "
                   "file before it is sent", target)


def _export(root: Path, slug: str, number: int, overwrite: bool, run: Callable,
            confirm: str) -> list[CheckResult]:
    case_file = legal_case.case_path(root, slug)
    path = case_file.parent / "briefs" / f"{case_file.stem}-{number}.md"
    if not path.is_file():
        raise _Refused(f"there is no brief {path.stem}")
    before = path.read_bytes()
    checked = legal_brief.blockers(root, path)
    stop = [r for r in checked if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]
    if stop:
        ids = ", ".join(dict.fromkeys(r.check_id for r in stop))
        return [_result(EXPORT_ID, CheckStatus.FAILED, f"checks of the brief stop the export: {ids}; nothing was "
                        "written", path), *stop]
    rows = [r for r in checked if r.status is CheckStatus.UNVERIFIED]

    config = load_config(root)
    labels = _labels(config.language)
    art = parse_artifact(path)
    case = legal_case.load(root, slug)
    if isinstance(art, CheckResult) or case is None:
        raise _Refused("the brief or its case cannot be read")
    # unlike `terms`, this raises when the table cannot be read: an empty list would replace nothing
    terms = legal_brief._term_rows(chain._lines(path), path)
    approved = art.meta.get("status") == "approved"
    if approved and art.meta.get("approved_body") != legal_brief.body_hash(art):
        approved = False
        rows.append(_result(EXPORT_ID, CheckStatus.UNVERIFIED,
                            "exported as a draft, because the brief changed after its approval (the text is not the "
                            "approved one); approve it again",
                            path))
    if approved:
        version = gates.check_version_bump(root, path, run=run)
        if version.status in (CheckStatus.FAILED, CheckStatus.ERROR):
            approved = False
            rows.append(_result(EXPORT_ID, CheckStatus.UNVERIFIED,
                                f"exported as a draft, because the brief changed after its approval: {version.message}",
                                path))
        elif version.status is CheckStatus.UNVERIFIED:
            rows.append(version)
    if path.read_bytes() != before:
        raise _Refused("the brief changed during the export; run it again")

    target = root.joinpath(*FOLDER, f"{'' if approved else labels['draft-prefix']}{path.stem}.docx")
    _require_ignored(root, target, run)
    if target.exists() and not overwrite:
        return [_result(EXPORT_ID, CheckStatus.UNVERIFIED,
                        "already exists; ask the user, and use --overwrite only when they agree", target)]

    words, undescribed = _words(art, case, labels, terms)
    texts = _write(_build(art, number, words, approved, root), target, terms, config, confirm,
                   str(art.meta.get("audience")))

    rows.insert(0, _result(EXPORT_ID, CheckStatus.PASSED,
                           "written" if approved else "written and marked as a draft on every page", target))
    if undescribed:
        rows.append(_result(EXPORT_ID, CheckStatus.UNVERIFIED,
                            f"{undescribed} fact(s) have no 'Described as', so the file does not say where they come "
                            "from", path))
    in_name = [t.term for t in terms if t.decision == "replace" and (name := slugify(t.term))
               and f"-{name}-" in f"-{path.stem}-"]
    if in_name:
        rows.append(_result(EXPORT_ID, CheckStatus.UNVERIFIED, "the name of the file holds "
                            + ", ".join(f"'{t}'" for t in in_name) + "; rename the file before it is sent", target))
    rows.append(_result(LIMITS_ID, CheckStatus.UNVERIFIED,
                        f"before you send: check the provisions again (law.py recheck --case {case_file.stem}); the "
                        "law may have changed since it was quoted. Zavisha also does not show provisions whose start "
                        "depends on a decision or an announcement, may miss an EU amendment that is not yet in the "
                        "consolidated text, and does not warn when a directive has to be transposed only later", target))
    rows.append(_result(LIMITS_ID, CheckStatus.UNVERIFIED,
                        "read the whole file before you send it: the text Zavisha wrote itself may hold a role or a "
                        "source nobody gave, also a fact. Check the sections Summary, What we build, Data and parties, "
                        "Assumptions, Decision and Attachments, and in Facts every 'Described as' cell that does not "
                        "come from a recorded source", target))
    return [*rows, _names_row(texts, config, target, run)]


def export(root: Path, slug: str, number: int, overwrite: bool = False,
           run: Callable = run_bounded, confirm: str = "") -> list[CheckResult]:
    """Write brief `number` of the case to Word. A brief that is not approved, or changed after its approval, gives a
    file marked as a draft. Words that look like a hidden name stop the file until the user has seen them: `confirm`
    is the code printed with them."""
    try:
        return _export(Path(root), slug, number, overwrite, run, confirm)
    except _Similar as exc:
        return [_result(EXPORT_ID, CheckStatus.FAILED, f"{len(exc.places)} place(s) look like a hidden name; nothing "
                        "was written. Show every one to the user; only after they say these may stay, run export again "
                        f"with --confirm {exc.code}"),
                *[_result(SIMILAR_ID, CheckStatus.UNVERIFIED, f"'{word}' (like '{term}'): {around}")
                  for word, term, around in exc.places]]
    except _Refused as exc:
        return [_result(EXPORT_ID, CheckStatus.FAILED, f"{exc}; nothing was written")]
    except ConfigError as exc:
        return [_result(EXPORT_ID, CheckStatus.ERROR, str(exc), ".zavisha/config.yml")]
    except (chain.RegisterError, legal_case.CaseError, OSError, ValueError, zipfile.BadZipFile,
            ElementTree.ParseError) as exc:  # only the type: the text of an error could quote the brief
        return [_result(EXPORT_ID, CheckStatus.ERROR,
                        f"the Word file could not be made ({type(exc).__name__}); nothing was written")]
