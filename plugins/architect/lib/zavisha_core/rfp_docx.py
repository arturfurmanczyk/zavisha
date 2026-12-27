"""The Word file of a request for proposal.

What goes out is a list in this module, section by section, never "everything but". `work-mapping`, `confidential`,
`open-questions`, the estimate, the reasons of our side, the weights and the criteria not shown to firms have no way
into the document. `docx` is imported only inside the functions.
"""
from __future__ import annotations

from .estimate_spec import KINDS, _records
from .export_files import clear_word_properties, mark_draft_word
from .i18n import text, with_translations
from .md_docx import add_markdown
from .rfp_spec import Request

# Instructions of the template; they are for whoever fills the file, not for a firm.
_INSTRUCTIONS = ("What is in and out of the order.",
                 "Who asks and why, and what exists today, written for someone outside the company.")
_SIDE_WORDS = {"our side": "rfp.our_side.our_side", "not needed": "rfp.our_side.not_needed"}


class Words:
    """The fixed texts of one language; `used` holds each one that was asked for, for the check of the finished file."""

    def __init__(self, lang: str) -> None:
        self.lang, self.used = lang, []

    def __call__(self, key: str, **values: object) -> str:
        said = text(key, self.lang).format(**values)
        self.used.append(said)
        return said

    def known(self, prefix: str, value: str) -> str:
        """The word of a fixed value such as a priority; an unknown value as it stands."""
        try:
            return self(f"{prefix}.{value}")
        except KeyError:
            return value


def plain(value: object) -> str:
    """A cell of the request as a reader sees it, without characters that no file can hold."""
    cleaned = "".join(c for c in str(value) if c in "\t\n" or c >= " " and c not in "\ufffe\uffff")
    return cleaned.replace("\\|", "|").strip().strip("*`").strip()


def _prose(body: str) -> str:
    """A section without its heading and without the instructions of the template."""
    instructions = with_translations(_INSTRUCTIONS)
    kept: list[str] = []
    paragraph: list[str] = []

    def flush() -> None:
        if " ".join(line.strip() for line in paragraph) not in instructions:
            kept.extend(paragraph)
        paragraph.clear()

    for line in body.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith(("#", "-", "*", "|", "<!--", "```", ">")):
            paragraph.append(line)
            continue
        flush()
        if not stripped.startswith("## "):
            kept.append(line)
    flush()
    return "\n".join(kept)


def _table(document, header: list[str], rows: list[list[str]]) -> None:
    table = document.add_table(rows=1 + len(rows), cols=len(header))
    table.style = "Table Grid"
    for number, (row, values) in enumerate(zip(table.rows, [header, *rows])):
        for cell, value in zip(row.cells, values):
            run = cell.paragraphs[0].add_run(plain(value))
            run.bold = number == 0 or None


def _head(document, t: Words, key: str) -> None:
    document.add_heading(t(key), level=1)


def _basics(document, request: Request, t: Words) -> None:
    def cell(name: str) -> str:
        return plain(request.context.get(name, ""))

    rows = [("rfp.docx.subject", cell("Subject")), ("rfp.docx.round", str(request.round)),
            ("rfp.docx.currency", request.currency),
            ("rfp.docx.amounts", t.known("rfp.amounts", request.amounts)), ("rfp.docx.answer_by", cell("Answer by")),
            ("rfp.docx.valid_days", cell("Valid for days")),
            ("rfp.docx.running_years", str(request.running_years))]
    _head(document, t, "rfp.docx.section_context")
    table = document.add_table(rows=len(rows), cols=2)
    table.style = "Table Grid"
    for row, (key, value) in zip(table.rows, rows):
        row.cells[0].paragraphs[0].add_run(t(key)).bold = True
        row.cells[1].paragraphs[0].add_run(plain(value))


def _parts(document, request: Request, t: Words) -> None:
    _head(document, t, "rfp.docx.section_parts")
    header = [t(f"rfp.docx.column_{name}") for name in ("id", "part", "includes", "payment", "release", "covers")]
    _table(document, header, [[p.id, p.name, p.includes, t.known("rfp.payment", p.payment),
                               t.known("rfp.release", p.release), ", ".join(p.covers)] for p in request.parts])


def _requirements(document, request: Request, t: Words) -> None:
    _head(document, t, "rfp.docx.section_requirements")
    header = [t(f"rfp.docx.column_{name}") for name in ("id", "requirement", "priority", "measure")]
    _table(document, header, [[r.id, r.text, t.known("rfp.priority", r.priority), r.measure]
                              for r in request.requirements])


def _our_side(document, request: Request, t: Words) -> None:
    """Where each kind of work and requirement belongs; the reason stays at home."""
    if not request.sides:
        return
    _head(document, t, "rfp.docx.section_our_side")
    rows = []
    for side in request.sides:
        kind = side.subject.lower()
        subject = t(f"rfp.kind.{kind}") if kind in KINDS else side.subject
        word = _SIDE_WORDS.get(side.where.lower())
        rows.append([subject, t(word) if word else side.where])
    _table(document, [t("rfp.docx.column_subject"), t("rfp.docx.column_where")], rows)


def _terms(document, request: Request, t: Words) -> None:
    if not request.terms:
        return
    _head(document, t, "rfp.docx.section_terms")
    header = [t(f"rfp.docx.column_{name}") for name in ("id", "question", "condition")]
    _table(document, header, [[q.id, q.question, plain(q.condition) or t("rfp.docx.condition_open")]
                              for q in request.terms])


def _criteria(document, request: Request, t: Words) -> None:
    """The names of the criteria marked `yes`; never a weight, an id or another criterion."""
    shown = [c.name for c in request.criteria if c.shown]
    if not shown:
        return
    _head(document, t, "rfp.docx.section_criteria")
    for name in shown:
        document.add_paragraph(plain(name), style="List Bullet")


def _changes(document, request: Request, t: Words) -> None:
    if request.round < 2:
        return
    rows = [[t.known("rfp.change", plain(change).lower()), item]
            for (change, item), _line in _records(request.path, "changes", ("Change", "Item"))]
    if not rows:
        return
    _head(document, t, "rfp.docx.section_changes")
    _table(document, [t("rfp.docx.column_change"), t("rfp.docx.column_item")], rows)


def _answer(document, request: Request, t: Words) -> None:
    def cell(name: str) -> str:
        return plain(request.context.get(name, ""))

    _head(document, t, "rfp.docx.section_answer")
    document.add_paragraph(t("rfp.docx.answer_form"))
    document.add_paragraph(t("rfp.docx.answer_deadline", date=cell("Answer by"), days=cell("Valid for days")))
    document.add_paragraph(t("rfp.docx.answer_prices", currency=request.currency,
                             amounts=t.known("rfp.amounts", request.amounts)))
    document.add_paragraph(t("rfp.docx.answer_sender"))


def _build(request: Request, lang: str, draft: bool) -> tuple[object, list[str]]:
    """(the document, the fixed texts written into it)."""
    import docx

    t = Words(lang)
    document = docx.Document()
    document.add_heading(t("rfp.docx.title"), level=0)
    document.add_paragraph(t("rfp.docx.status_line", round=request.round, date=plain(request.art.meta.get("date", ""))))
    _basics(document, request, t)
    for section, key in (("background", "rfp.docx.section_background"), ("scope", "rfp.docx.section_scope")):
        _head(document, t, key)
        add_markdown(document, _prose(request.art.sections.get(section, "")))
    _parts(document, request, t)
    _requirements(document, request, t)
    _our_side(document, request, t)
    _terms(document, request, t)
    _criteria(document, request, t)
    _changes(document, request, t)
    _answer(document, request, t)
    clear_word_properties(document)
    if draft:
        mark_draft_word(document, t("rfp.docx.draft"))
    return document, t.used


def build_request_document(request: Request, lang: str, *, draft: bool):
    """The Word file of one request round, in the content language `lang`."""
    return _build(request, lang, draft)[0]
