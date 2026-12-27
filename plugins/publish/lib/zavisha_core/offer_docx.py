"""The Word file of an offer, which goes to the client.

It is built from a fixed list of sections and columns: whatever is not named here stays out, so that a new part of the
offer is internal until it is added. The file holds no internal id: a role is shown by its name from the project's
knowledge. `docx` is imported inside the functions. No message holds a name of a party, a rate or an amount.
"""
from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from .analysis_checks import _plain, is_placeholder, table_rows
from .bpmn import lane_names
from .commercial_terms import topics
from .estimate_digest import is_frozen
from .estimate_docx import _clean, _inline, _space_after_tables, _table, _without_comments, _write_blocks
from .estimate_people import display_name, split_code
from .estimate_spec import Estimate, format_number
from .export_files import clear_word_properties, mark_draft_word
from .i18n import text, with_translations
from .offer_letterhead import kept_text, open_document
from .offer_price import (FIXED_PRICE, ONCE, TIME_AND_MATERIAL, YEARLY, OfferPrice, as_prices, client_hours, cost_kind,
                          cost_rows, line_hours)
from .offer_private import PrivateOffer
from .offer_spec import LEFT_OUT, Offer, load_offer
from .work_log_docx import _cell, _money, _shape

if TYPE_CHECKING:
    import docx.document

# The sections of the offer whose own text goes out, each with the key of its heading. `terms` is built from its table;
# `price` is built here from numbers; `stages` and `scope` from their rows.
_TEXT_SECTIONS = {"need": "section_need", "client-part": "section_client_part", "excluded": "section_excluded",
                  "assumptions": "section_assumptions"}
# What the template says to the writer of an offer; it never goes out.
_HINTS = ("What the client wants to achieve, in their own words.",
          "What the client provides, with the hours of their own people when the estimate has them.",
          "What the price does not include.", "What the price rests on.")
_PARTY_FIELDS = (("name", "party_name"), ("address", "address"), ("tax_number", "tax_number"), ("contact", "contact"))
_NO_DATA = "no data"
_PLACEHOLDER_RE = re.compile(r"\{\{([^{}\n]*)\}\}")
_ROLE_RE = re.compile(r"(?:ROLE|STK)-[0-9]+")


def _bare(cell: str) -> str:
    return cell.strip().strip("*`").strip()


def role_names(root: Path) -> dict[str, str]:
    """ROLE- id -> name of the `roles` table of `domain.md`; STK- id -> the `Role` column of a `stakeholders` table
    (never the stakeholder's own name, which can be a person's)."""
    found = dict(lane_names(root))
    knowledge = Path(root) / "knowledge"
    for path in sorted(knowledge.rglob("stakeholders.md")) if knowledge.is_dir() else []:
        for row in table_rows(path, "stakeholders"):
            header = [cell.strip().lower() for cell in row.header or []]
            if "role" not in header or is_placeholder(row):
                continue
            at = header.index("role")
            ident = _plain(row.cells[0])
            name = _plain(row.cells[at]) if at < len(row.cells) else ""
            if ident.startswith("STK-") and name and not _ROLE_RE.search(name):
                found.setdefault(ident, name)
    return found


class _Writer:
    """What the parts of the document share."""

    def __init__(self, document, offer: Offer, est: Estimate, private: PrivateOffer, amounts: dict[str, Decimal],
                 lang: str, draft: bool, names: dict[str, str]) -> None:
        self.document = document
        self.offer = offer
        self.est = est
        self.private = private
        self.amounts = amounts
        self.lang = lang
        self.draft = draft
        self.root = offer.path.resolve().parents[3]
        self.speaks_of_ai = _bare(offer.context.get("AI", "")).lower() == "yes"
        self.names = names

    def word(self, key: str) -> str:
        return text(f"offer.docx.{key}", self.lang)

    def missing(self, what: str) -> str:
        """The words for something not given yet; only a draft may say so."""
        if not self.draft:
            raise ValueError(f"not filled in: {what}")
        return self.word("to_be_filled")

    def context(self, field: str) -> str:
        return _bare(self.offer.context.get(field, "")) or self.missing(field)

    def heading(self, value: str, level: int = 1) -> None:
        self.document.add_heading(_clean(value), level=level)

    def paragraph(self, value: str) -> None:
        self.document.add_paragraph(_clean(value))

    def bullet(self, source: str) -> None:
        _inline(self.document.add_paragraph(style="List Bullet"), source)

    def table(self, head: list[str], rows: list[list[str]], widths: tuple[float, ...], numbers: int = 0,
              total: bool = False) -> None:
        """`head` are keys of fixed words; the cells are Markdown. `widths` are shares of the width of the page."""
        _table(self.document, [[self.word(key) if key else "" for key in head], *rows])
        section = self.document.sections[-1]
        page = (section.page_width - section.left_margin - section.right_margin) / 360000  # EMU to centimetres
        _shape(self.document, tuple(page * share / sum(widths) for share in widths), numbers, total)
        if total:  # a price and its sum belong on one page
            for row in self.document.tables[-1].rows[:-1]:
                for cell in row.cells:
                    cell.paragraphs[0].paragraph_format.keep_with_next = True

    def amount(self, name: str) -> Decimal:
        if name not in self.amounts:
            raise ValueError(f"the price has no amount for '{name}'; compute the price again")
        return self.amounts[name]

    def money(self, value: Decimal, exact: bool = False) -> str:
        return _money(value, self.lang, exact)

    def per_year(self, value: str, kind: str) -> str:
        return f"{value} {self.word('per_year')}" if kind == YEARLY else value

    def labelled(self, kind: str, yearly: bool) -> None:
        """A sub-heading that tells one-off work from yearly work, when there is yearly work."""
        if yearly:
            self.heading(self.word("one_off" if kind == ONCE else "yearly"), 2)

    # --- the parts -------------------------------------------------------------------------------------

    def parties(self) -> None:
        self.heading(self.word("parties"))
        rows = []
        for name, key in _PARTY_FIELDS:
            values = [getattr(party, name).strip() for party in (self.private.seller, self.private.client)]
            if not any(values) and name != "name" and not self.draft:
                continue
            shown = [_cell(v) if v else (self.missing(f"{who} {name}") if self.draft or name == "name" else "")
                     for v, who in zip(values, ("seller", "client"))]
            rows.append([self.word(key), *shown])
        self.table(["", "seller", "client"], rows, (3, 6.5, 6.5))

    def dates(self) -> None:
        self.paragraph(f"{self.word('offer_date')}: {self.context('Offer date')}")
        self.paragraph(f"{self.word('valid_until')}: {self.context('Valid until')}")
        number = self.offer.round
        if number > 1:
            previous = load_offer(self.offer.path.with_name(f"offer-r{number - 1}.md"))
            date = _bare(previous.context.get("Offer date", "")) if isinstance(previous, Offer) else ""
            if not date:
                raise ValueError(f"version {number - 1}, which this one replaces, cannot be read or has no date")
            self.paragraph(self.word("replaces").format(number=number, old=number - 1, date=date))

    def written(self, section: str) -> list[str]:
        """The lines of a section as its writer left them: without comments, the heading and the template's hints."""
        body = self.offer.art.sections.get(section, "")
        lines = _without_comments(body)
        first = next((i for i, line in enumerate(lines) if line.strip()), None)
        if first is not None and lines[first].lstrip().startswith("## "):
            del lines[first]
        hints = with_translations(_HINTS)
        lines = ["" if line.strip() in hints else line for line in lines]
        return lines if any(line.strip() for line in lines) else []

    def text_section(self, section: str) -> None:
        lines = self.written(section)
        if lines:
            self.heading(self.word(_TEXT_SECTIONS[section]))
            _write_blocks(self.document, lines, with_translations(_HINTS))

    def scope(self) -> None:
        self.heading(self.word("section_scope"))
        for stage in self.offer.stages:
            self.heading(self.word("stage").format(number=stage.number, name=stage.name), 2)
            for result in self.offer.results:
                if result.stage == stage.number:
                    self.bullet(result.text)

    def price(self) -> None:
        self.heading(self.word("section_price"))
        kind = _bare(self.offer.context.get("Amounts", "")).lower()
        if kind not in ("net", "gross"):
            raise ValueError("the offer does not say whether its amounts are net or gross")
        self.paragraph(self.word("amounts_line").format(amounts=self.word(kind), currency=self.context("Currency")))
        if self.offer.settlement == FIXED_PRICE:
            self.stages()
        elif self.offer.settlement == TIME_AND_MATERIAL:
            self.hours()
        else:
            raise ValueError(f"the settlement is not chosen: {FIXED_PRICE} or {TIME_AND_MATERIAL}")
        self.passed_on()

    def stages(self) -> None:
        yearly = any(stage.kind == YEARLY for stage in self.offer.stages)
        for kind, total in ((ONCE, "total"), (YEARLY, "total_yearly")):
            chosen = [stage for stage in self.offer.stages if stage.kind == kind]
            if not chosen:
                continue
            self.labelled(kind, yearly)
            rows = []
            for stage in chosen:
                value = self.amount(f"price.stage.{stage.number}")
                shown = self.per_year(self.money(value), kind) if value else self.word("included")
                rows.append([_cell(self.word("stage").format(number=stage.number, name=stage.name)), shown])
            rows.append([self.word(total), self.per_year(self.money(self.amount(f"price.{kind}")), kind)])
            self.table(["column_stage", "column_price"], rows, (11, 5), 1, total=True)

    def _line_name(self, code: str) -> str:
        base = split_code(code)[0]
        if _ROLE_RE.fullmatch(base):
            return self.names[base]
        return display_name(code if self.speaks_of_ai else base, self.root, self.lang)

    def hours(self) -> None:
        hours = line_hours(self.offer, self.est)
        yearly = any(kind == YEARLY for _, kind in hours)
        head = ["column_specialisation", "column_rate", "column_hours_from", "column_hours_to", "column_amount_from",
                "column_amount_to"]
        for kind, part in ((ONCE, ""), (YEARLY, "yearly.")):
            rows = []
            low = high = Decimal(0)
            for (code, row_kind), value in hours.items():
                if row_kind != kind:
                    continue
                first = self.amount(f"from.{part}{code}")
                last = self.amount(f"to.{part}{code}")
                low, high = low + first, high + last
                rows.append([_cell(self._line_name(code)), self.money(self.amount(f"rate.{code}"), exact=True),
                             _hours(value.low, self.lang), _hours(value.high, self.lang), self.money(first),
                             self.money(last)])
            if not rows:
                continue
            self.labelled(kind, yearly)
            total = self.word("total_yearly" if kind == YEARLY else "total")
            rows.append([total, "", "", "", self.money(low), self.money(high)])
            self.table(head, rows, (4.4, 2.5, 1.8, 1.8, 2.7, 2.7), 5, total=True)
        self.paragraph(self.word("forecast"))

    def passed_on(self) -> None:
        rows = {}
        for cost, answer in cost_rows(self.offer, self.est):
            if answer.treatment == "passed-on":
                key = _bare(cost.id)
                value = self.money(self.amount(f"cost.{key}"))
                rows.setdefault(key, [_cell(cost.name), self.per_year(value, cost_kind(cost))])
        if rows:
            self.heading(self.word("passed_on"), 2)
            self.table(["column_cost", "column_forecast_amount"], list(rows.values()), (11, 5), 1)

    def client_part(self) -> None:
        lines = self.written("client-part")
        bought = list(dict.fromkeys(cost.name for cost, answer in cost_rows(self.offer, self.est)
                                    if answer.treatment == "client-pays"))
        hours = [(kind, client_hours(self.offer, self.est, yearly=kind == YEARLY)) for kind in (ONCE, YEARLY)]
        if not lines and not bought and not any(found for _, found in hours):
            return
        self.heading(self.word(_TEXT_SECTIONS["client-part"]))
        _write_blocks(self.document, lines, with_translations(_HINTS))
        if bought:
            self.heading(self.word("client_buys"), 2)
            for name in bought:
                self.bullet(_cell(name))
        rows = [[_cell(self.names[code]) + (f" ({self.word('per_year')})" if kind == YEARLY else ""),
                 _hours(value.low, self.lang), _hours(value.high, self.lang)]
                for kind, found in hours for code, value in found.items()]
        if rows:
            self.heading(self.word("client_hours"), 2)
            self.table(["column_specialisation", "column_hours_from", "column_hours_to"], rows, (10, 3, 3), 2)

    def terms(self) -> None:
        names = {topic.key: topic.name for topic in topics(self.lang, request=False) if topic.key != "ai"}
        names["other"] = self.word("topic_other")
        rows = []
        for term in self.offer.terms:
            if term.topic not in names:
                raise ValueError(f"line {term.line}: the offer has no such topic of its terms")
            value = term.text.strip()
            if _bare(value).lower() == LEFT_OUT:
                continue
            if _bare(value).lower() in ("", _NO_DATA):
                value = self.missing(f"the term '{term.topic}'")
            rows.append([names[term.topic], value])
        if rows:
            self.heading(self.word("section_terms"))
            self.table(["column_topic", "column_text"], rows, (4, 12))


def _hours(value: Decimal, lang: str) -> str:
    shown = format_number(value)
    return shown.replace(".", ",") if lang == "pl" else shown


def _role_codes(offer: Offer, est: Estimate) -> list[str]:
    """Every role that the file will name."""
    found = [code for code, _ in line_hours(offer, est)] if offer.settlement == TIME_AND_MATERIAL else []
    for yearly in (False, True):
        found += client_hours(offer, est, yearly=yearly)
    return list(dict.fromkeys(code for code in found if _ROLE_RE.fullmatch(code)))


def _fill(paragraphs, writer: _Writer) -> None:
    """Put the parties and named amounts into the new text. It is already split into runs, so that a `|` or `*` of a
    name stays text."""

    def value(match: re.Match) -> str:
        name = match.group(1).strip()
        if name in ("client", "seller"):
            found = getattr(writer.private, name).name.strip()
            return _clean(found) if found else writer.missing(f"the name of the {name}")
        if name.startswith("amount.") and name[len("amount."):] in writer.private.settings.amounts:
            return writer.money(writer.private.settings.amounts[name[len("amount."):]], exact=True)
        raise ValueError(f"the offer has an unknown placeholder: {{{{{name}}}}}")

    for paragraph in paragraphs:
        for run in paragraph.runs:
            if "{{" not in run.text:
                continue
            if "{{" in _PLACEHOLDER_RE.sub("", run.text):
                raise ValueError("the offer has a '{{' that is not a placeholder")
            run.text = _PLACEHOLDER_RE.sub(value, run.text)


def _new_paragraphs(document, first) -> list:
    """The paragraphs from `first` to the end of the body, those of tables too."""
    from docx.text.paragraph import Paragraph

    found = []
    block = first._element
    while block is not None and not block.tag.endswith("}sectPr"):
        found += [Paragraph(p, document._body) for p in block.iter(first._element.tag)]
        block = block.getnext()
    return found


def build_offer(offer: Offer, est: Estimate, private: PrivateOffer, price: OfferPrice | None, lang: str, *,
                letterhead: Path | None, draft: bool) -> tuple[docx.document.Document, tuple[str, ...]]:
    """The offer as a Word document, and the text that stays from the letterhead.

    `est` is `source_estimate(offer)`. A frozen offer takes its amounts from the private file, any other from `price`.
    Raises ValueError, without an amount, for a role without a name, an unknown placeholder, an amount that is not
    there, or (not in a draft) something not filled in."""
    frozen = is_frozen(offer.art)
    if not frozen and price is None:
        raise ValueError("there is no price")
    amounts = dict(private.prices) if frozen else as_prices(price)
    root = offer.path.resolve().parents[3]
    names = role_names(root)
    nameless = [code for code in _role_codes(offer, est) if code not in names]
    if nameless:
        raise ValueError("the project's knowledge gives no name for the role (domain.md roles, or the Role column of "
                         f"stakeholders.md): {', '.join(sorted(nameless))}")

    document, anchor = open_document(letterhead)
    writer = _Writer(document, offer, est, private, amounts, lang, draft, names)

    title = _bare(offer.context.get("Title", ""))
    heading = document.add_heading(level=0)
    _inline(heading, title if title and title != "<title>" else writer.word("title"))

    writer.parties()
    writer.dates()
    writer.text_section("need")
    writer.scope()
    writer.price()
    writer.client_part()
    writer.text_section("excluded")
    writer.text_section("assumptions")
    writer.terms()
    if writer.speaks_of_ai:
        writer.paragraph(writer.word("ai"))

    _fill(_new_paragraphs(document, heading), writer)
    _space_after_tables(document)
    anchor.move(document, heading)
    if draft:
        mark_draft_word(document, text("offer.docx.draft", lang))
    clear_word_properties(document)
    document.core_properties.title = ""
    return document, kept_text(document, anchor)
