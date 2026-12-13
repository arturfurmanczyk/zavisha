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
}

_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")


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


def lint_i18n(templates_dir: Path | Iterable[Path], i18n_dir: Path) -> list[CheckResult]:
    section_ids = list(_template_headings(templates_dir))
    results: list[CheckResult] = []

    def add(check_id: str, ok: bool, ok_msg: str, fail_msg: str, loc: str) -> None:
        results.append(CheckResult(check_id, CheckStatus.PASSED if ok else CheckStatus.FAILED,
                                   ok_msg if ok else fail_msg, loc))

    for dict_path in sorted(Path(i18n_dir).glob("*.yml")):
        lang = dict_path.stem
        loc = str(dict_path)
        data = _load_dictionary(lang, i18n_dir)
        sections, terms = _table(data, "sections"), _table(data, "terms")
        for sid in section_ids:
            add(f"i18n.{lang}.{sid}", sid in sections, f"section '{sid}' translated",
                f"missing '{lang}' translation for section '{sid}'", loc)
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
