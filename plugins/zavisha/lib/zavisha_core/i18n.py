"""Headings and terms. English comes from the templates; other languages from one dictionary each.

A language without a dictionary (basic support) gets the English headings and terms.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

import yaml

from .artifact import SECTION_RE
from .results import CheckResult, CheckStatus

EN_TERMS: dict[str, str] = {
    "assumption": "ASSUMPTION",
    "open_question": "OPEN QUESTION",
    "source": "Source",
    "when_data_is_missing": "When data is missing",
    "as_a": "As a",
    "i_want": "I want",
    "so_that": "So that",
    "given": "Given",
    "when": "When",
    "then": "Then",
    "epic": "Epic",
    "no_epic": "No epic",
    "outcome": "Outcome",
    "confirm_title": "Confirmation sheet",
    "confirm_intro": "Please read the points below and correct anything we got wrong.",
    "confirm_noted": "What we noted",
    "confirm_check": "Please confirm",
    "confirm_open": "Still open",
    "confirm_none": "none",
    "publish.priority": "Priority",
    "publish.epic": "Epic",
    "publish.acceptance_criteria": "Acceptance criteria",
    "publish.linked_stories": "Linked stories",
    "publish.verification": "Verification",
    "publish.category": "Category",
    "publish.measure": "Measure",
    "publish.applies_to": "Applies to",
    # generated diagram sections; `{files}`, `{rebuilt}` are filled in by the writers
    "diagram.generated_host": ("Generated from the tables by the check script{files}; do not edit by hand: change the "
                               "tables and run the check again."),
    "diagram.generated_render": "Generated from the tables by `diagram.py render` ({files}); do not edit by hand: {rebuilt}.",
    "diagram.render_placeholder": "Generated from the tables by `diagram.py render`; do not edit by hand.",
    "diagram.rebuilt": ("render rebuilds these files from the tables; positions moved in draw.io are kept, "
                        "other hand changes come back through /diagram:import"),
    "diagram.rebuilt_kept_nothing": ("render rebuilds these files from the tables; nothing changed in draw.io is kept, "
                                     "change the tables instead"),
    "diagram.no_data": "No data yet.",
    "diagram.not_rendered": "_Not rendered yet._",
    "diagram.not_drawn": "Not drawn: the tables do not make a valid diagram yet; see the check results.",
    "diagram.view.business": "Business view",
    "diagram.view.tech": "Technical view",
}

# template lines replaced whole by `localize_template` (the placeholders of generated sections)
_TEMPLATE_LINES = ("diagram.no_data", "diagram.not_rendered", "diagram.render_placeholder")

_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
_TITLE_RE = re.compile(r"^#\s+(.+?)\s*$")
_FRONTMATTER_RE = re.compile(r"\A---\r?\n.*?\r?\n---\r?\n", re.DOTALL)


def _template_headings(templates_dir: Path | Iterable[Path]) -> dict[str, str]:
    """Map section id -> English heading (first one found across templates, in directory order)."""
    dirs = [Path(templates_dir)] if isinstance(templates_dir, (str, Path)) else [Path(d) for d in templates_dir]
    found: dict[str, str] = {}
    for path in (p for d in dirs for p in sorted(d.glob("*.md"))):
        lines = path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            m = SECTION_RE.search(line)
            if not m or m.group(1) in found:
                continue
            for nxt in lines[i + 1:]:
                if not nxt.strip():
                    continue
                h = _HEADING_RE.match(nxt)
                if h:
                    found[m.group(1)] = h.group(1)
                break
    return found


def _template_titles(templates_dir: Path | Iterable[Path]) -> list[str]:
    """The `# ` title of every template (the first line starting with `# ` after the frontmatter), in order."""
    dirs = [Path(templates_dir)] if isinstance(templates_dir, (str, Path)) else [Path(d) for d in templates_dir]
    found: list[str] = []
    for path in (p for d in dirs for p in sorted(d.glob("*.md"))):
        text = _FRONTMATTER_RE.sub("", path.read_text(encoding="utf-8"), count=1)
        title = next((m.group(1) for m in map(_TITLE_RE.match, text.splitlines()) if m), None)
        if title and title not in found:
            found.append(title)
    return found


def _load_dictionary(lang: str, i18n_dir: Path) -> dict:
    path = Path(i18n_dir) / f"{lang}.yml"
    if not path.is_file():
        raise KeyError(f"no dictionary for language '{lang}'")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _english(lang: str, i18n_dir: Path) -> bool:
    return lang == "en" or not (Path(i18n_dir) / f"{lang}.yml").is_file()


def _table(data: dict, name: str) -> dict:
    value = data.get(name)
    return value if isinstance(value, dict) else {}


def heading(section_id: str, lang: str, i18n_dir: Path, templates_dir: Path | Iterable[Path]) -> str:
    if _english(lang, i18n_dir):
        headings = _template_headings(templates_dir)
        if section_id not in headings:
            raise KeyError(f"section '{section_id}' not found in templates")
        return headings[section_id]
    sections = _table(_load_dictionary(lang, i18n_dir), "sections")
    if section_id not in sections:
        raise KeyError(f"no '{lang}' translation for section '{section_id}'")
    return str(sections[section_id])


def term(term_id: str, lang: str, i18n_dir: Path) -> str:
    if _english(lang, i18n_dir):
        if term_id not in EN_TERMS:
            raise KeyError(f"unknown term '{term_id}'")
        return EN_TERMS[term_id]
    terms = _table(_load_dictionary(lang, i18n_dir), "terms")
    if term_id not in terms:
        raise KeyError(f"no '{lang}' translation for term '{term_id}'")
    return str(terms[term_id])


def localize_template(text: str, lang: str, i18n_dir: Path | None = None) -> str:
    """A template's text in the content language `lang`: the `# ` title (from the dictionary's `titles`), every `## `
    heading right after a `<!-- section: id -->` marker (from `sections`) and the placeholder lines of generated
    sections (from `terms`). Everything else stays: frontmatter, ids, column names, prose, other headings. English and
    a language without a dictionary give the text unchanged; a title or section the dictionary lacks stays English."""
    from .paths import DEFAULT_I18N_DIR
    i18n_dir = Path(i18n_dir or DEFAULT_I18N_DIR)
    if _english(lang, i18n_dir):
        return text
    data = _load_dictionary(lang, i18n_dir)
    titles, sections, terms = _table(data, "titles"), _table(data, "sections"), _table(data, "terms")
    lines_map = {EN_TERMS[k]: str(terms[k]) for k in _TEMPLATE_LINES if k in terms}
    host = EN_TERMS["diagram.generated_host"].format(files="")
    if "diagram.generated_host" in terms:
        lines_map[host] = str(terms["diagram.generated_host"]).format(files="")
    front = _FRONTMATTER_RE.match(text)
    head, body = (text[:front.end()], text[front.end():]) if front else ("", text)
    lines = body.splitlines(keepends=True)
    section: str | None = None
    title_done = False
    for i, line in enumerate(lines):
        content = line.rstrip("\r\n")
        ending = line[len(content):]
        marker = SECTION_RE.search(content)
        if marker:
            section = marker.group(1)
            continue
        if not content.strip():
            continue
        heading_m = _HEADING_RE.match(content)
        if section is not None and heading_m and section in sections:
            lines[i] = f"## {sections[section]}{ending}"
        elif not title_done and (t := _TITLE_RE.match(content)) and t.group(1) in titles:
            lines[i] = f"# {titles[t.group(1)]}{ending}"
        elif content in lines_map:
            lines[i] = lines_map[content] + ending
        if _TITLE_RE.match(content):
            title_done = True
        section = None
    return head + "".join(lines)


def text(term_id: str, lang: str, i18n_dir: Path | None = None) -> str:
    """`term` with the shipped dictionaries by default and English for a language without one or without the key:
    for the fixed texts writers put into project files, which must never fail on a missing translation."""
    from .paths import DEFAULT_I18N_DIR
    try:
        return term(term_id, lang, Path(i18n_dir or DEFAULT_I18N_DIR))
    except KeyError:
        return EN_TERMS[term_id]


def section_title(section_id: str, lang: str, default: str, i18n_dir: Path | None = None) -> str:
    """The heading of `section_id` in `lang` from its dictionary; `default` for English, a language without a
    dictionary or a section the dictionary lacks."""
    from .paths import DEFAULT_I18N_DIR
    i18n_dir = Path(i18n_dir or DEFAULT_I18N_DIR)
    if _english(lang, i18n_dir):
        return default
    return str(_table(_load_dictionary(lang, i18n_dir), "sections").get(section_id, default))


def languages(i18n_dir: Path | None = None) -> list[str]:
    """"en" and every language with a dictionary: the languages Zavisha may have written a fixed text in."""
    from .paths import DEFAULT_I18N_DIR
    return ["en", *sorted(p.stem for p in Path(i18n_dir or DEFAULT_I18N_DIR).glob("*.yml"))]


def lint_i18n(templates_dir: Path | Iterable[Path], i18n_dir: Path) -> list[CheckResult]:
    section_ids = list(_template_headings(templates_dir))
    title_texts = _template_titles(templates_dir)
    results: list[CheckResult] = []

    def add(check_id: str, ok: bool, ok_msg: str, fail_msg: str, loc: str) -> None:
        results.append(CheckResult(check_id, CheckStatus.PASSED if ok else CheckStatus.FAILED,
                                   ok_msg if ok else fail_msg, loc))

    for dict_path in sorted(Path(i18n_dir).glob("*.yml")):
        lang = dict_path.stem
        loc = str(dict_path)
        data = _load_dictionary(lang, i18n_dir)
        sections, terms, titles = _table(data, "sections"), _table(data, "terms"), _table(data, "titles")
        for sid in section_ids:
            add(f"i18n.{lang}.{sid}", sid in sections, f"section '{sid}' translated",
                f"missing '{lang}' translation for section '{sid}'", loc)
        for title in title_texts:
            add(f"i18n.{lang}.title.{title}", title in titles, f"title '{title}' translated",
                f"missing '{lang}' translation for title '{title}'", loc)
        for title in titles:
            if title not in title_texts:
                add(f"i18n.{lang}.title.{title}.stale", False, "", f"stale title key '{title}': no template uses it",
                    loc)
        for tid in EN_TERMS:
            add(f"i18n.{lang}.term.{tid}", tid in terms, f"term '{tid}' translated",
                f"missing '{lang}' translation for term '{tid}'", loc)
        for sid in sections:
            if sid not in section_ids:
                add(f"i18n.{lang}.{sid}.stale", False, "", f"stale section key '{sid}': no template uses it", loc)
        for tid in terms:
            if tid not in EN_TERMS:
                add(f"i18n.{lang}.term.{tid}.stale", False, "", f"stale term key '{tid}': not a known term", loc)
    return results
