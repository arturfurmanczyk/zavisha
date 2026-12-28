"""The comparison of the offers: an Excel workbook with live sums, its recalculation and its export.

It holds names and prices of firms, so it is confidential and goes into the folder `confidential/`. The offers stand in
the order of their letters; no colour and no word marks a best one. A total with a gap reads "at least", and a value
nobody has confirmed makes the whole file a draft. No name, price or word of a firm goes into a message.

The formulas are only of the kinds `estimate_xlsx.py` names, so that `check_comparison` can recalculate them. `openpyxl`
is imported only inside the functions.
"""
from __future__ import annotations

import io
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path

from .config import project_language
from .estimate_xlsx import _INPUT_COLOUR, _fill, _header, _layout, _put, _put_text, _quoted
from .export_files import NewFile, clear_excel_properties, mark_draft_excel, write_files
from .i18n import text
from .results import CheckResult, CheckStatus
from .rfp_offers import OFFERS_REL, Offer, Offers, Value, Version, load_offers, proposed
from .rfp_paths import round_files
from .rfp_spec import Request, load_request, request_files
from .rfp_totals import Total, gaps, settled, totals, weighted

CHECK_ID = "rfp.comparison"
EXPORT_ID = "rfp.compare"
CONFIDENTIAL_REL = "exports/estimates/rfp/{slug}/confidential"

_MONEY = "#,##0.00"
_TOLERANCE = Decimal("0.005")
# The rows of the Summary, the same in every workbook, so that the check finds them without the language.
_IDS_ROW = 7
_TOTAL_ROWS = {"first": 11, "all": 13, "yearly": 15, "years": 17}   # the row under each says what is not counted
_YEARS_CELL = "B6"
_WEIGHTED_ROW = 31
_NOTE_ROW = 33
_SCOPE_LABELS = {"first": "one_off_first", "all": "one_off", "yearly": "yearly"}
_ANSWER_ORDER = ("yes", "partly", "no", "missing", "unclear")
_TOTAL_WHAT = {"first": "one_off_first", "all": "one_off", "yearly": "yearly"}


class _Words:
    def __init__(self, lang: str) -> None:
        self.lang = lang

    def __call__(self, key: str, **values: object) -> str:
        found = text(key if key.startswith("rfp.") else f"rfp.compare.{key}", self.lang)
        return found.format(**values) if values else found


def ordered(offers: Offers) -> list[Offer]:
    """The offers that have a version, in the order of their letters (`OFF-Z` before `OFF-AA`)."""
    return sorted((o for o in offers.offers if o.versions), key=lambda o: (len(o.id), o.id))


def older_weights_changed(request: Request, offers: Offers) -> bool:
    """Whether an offer answers an earlier round whose weights were not those of this one."""
    now = {c.id: c.weight for c in request.criteria}
    files = round_files(Path(request.path).parent)
    for number in {v.round for o in offers.offers for v in o.versions if v.round < request.round}:
        if number not in files:
            continue
        older = load_request(files[number])
        if isinstance(older, Request) and {c.id: c.weight for c in older.criteria} != now:
            return True
    return False


# --- what a cell says ---------------------------------------------------------------------------------

def _state_words(value: Value | None, t: _Words, answer: bool) -> str:
    """The state of a value in words, with the words of the firm where they are the answer."""
    if value is None or value.state == "missing":
        return t("answer_missing" if answer else "state_missing")
    if value.differs:
        return f"{t('rfp.gap.differs')}: {value.words}"
    if value.state == "included":
        return t("state_included", part=value.included_in)
    found = t(f"{'answer' if answer else 'state'}_{value.state}")
    return f"{found}: {value.words}" if value.words else found


def _note(value: Value | None, t: _Words) -> str:
    """Where a value comes from, and who confirmed it."""
    if value is None:
        return ""
    found = []
    if value.origin == "carried":
        found.append(t("from_version", version=value.carried_from))
    elif value.origin == "document":
        found.append(t("read_from_document"))
    elif value.state != "missing":
        found.append(t("read_from_form"))
    if value.calc and value.state == "price":
        found.append(t("computed", calc=value.calc))
    if value.status == "proposed":
        found.append(t("proposed"))
    elif value.status == "confirmed":
        found.append(t("confirmed_by", by=value.by, day=value.day))
    return "; ".join(found)


def _price_kind(version: Version, t: _Words) -> str:
    read = version.price_kind_read
    if version.price_kind != "missing":
        return t(f"rfp.form.price_{version.price_kind.replace(' ', '_')}")
    if read is not None and (read.differs or read.state == "unclear"):
        return _state_words(read, t, False)
    return t("price_kind_missing")


def _valid_until(version: Version, t: _Words) -> str:
    if version.valid_until is not None:
        return version.valid_until.isoformat()
    return _state_words(version.valid_until_read, t, False)


def _number_of(value: Value | None) -> Decimal | None:
    """The number a price cell holds: only a price that the totals count."""
    if value is None or value.state != "price" or value.amount is None or value.amount < 0 or value.differs:
        return None
    return value.amount


def _changed(old: Version, new: Version) -> list[str]:
    """What the newest version says differently from the one before it."""
    def said(value: Value | None) -> tuple:
        return ("missing",) if value is None else (value.state, value.amount, value.hours, value.included_in,
                                                   value.differs, value.words if value.state != "price" else "")

    found = []
    for name in ("parts", "answers", "terms"):
        before, after = getattr(old, name), getattr(new, name)
        found += [k for k in sorted({*before, *after}) if said(before.get(k)) != said(after.get(k))]
    before = {e.name.casefold(): said(e.value) for e in old.extras}
    found += [f"EXTRA-{n}" for n, e in enumerate(new.extras, 1) if before.get(e.name.casefold()) != said(e.value)]
    if {(e.kind, e.text, e.part) for e in old.exclusions} != {(e.kind, e.text, e.part) for e in new.exclusions}:
        found.append("EXCL")
    if old.price_kind != new.price_kind:
        found.append("price-kind")
    if old.valid_until != new.valid_until:
        found.append("valid-until")
    return found


def _what(what: str, version: Version, request: Request, t: _Words) -> str:
    """A target of a gap with the name it has in the request or the offer."""
    names = {**{p.id: p.name for p in request.parts}, **{r.id: r.text for r in request.requirements},
             **{q.id: q.question for q in request.terms}}
    if what in names:
        return f"{what} {names[what]}"
    if what.startswith("EXTRA-") and 0 < int(what[6:]) <= len(version.extras):
        return f"{what} {version.extras[int(what[6:]) - 1].name}"
    if what == "price-kind":
        return t("price_kind")
    if what == "valid-until":
        return t("valid_until")
    if what == "years":
        return t("total_years", years=request.running_years)
    if what == "own":
        return t("rfp.form.your_total")
    if what == "later":
        return t("rfp.release.later")
    return t(_TOTAL_WHAT[what]) if what in _TOTAL_WHAT else what


# --- the sheets ---------------------------------------------------------------------------------------

def _start(sheet, t: _Words, titles: list[str] | None = None) -> None:
    """Every sheet says in its first row that it is confidential."""
    _put_text(sheet, 1, 1, t("confidential"))
    if titles:
        _header(sheet, 2, titles)


class _Prices:
    """The sheet of prices; it remembers where each offer's column stands, for the sums of the Summary."""

    def __init__(self, sheet, request: Request, compared: list[Offer], t: _Words) -> None:
        from openpyxl.utils import get_column_letter

        self.title, self.columns, self.part_rows = sheet.title, {}, {}
        _start(sheet, t, [t("column_id"), t("column_part"), t("column_payment"), t("column_release"),
                          *(f"{o.id} {t(k)}" for o in compared
                            for k in ("column_price", "column_hours", "column_remark"))])
        for index, offer in enumerate(compared):
            self.columns[offer.id] = get_column_letter(5 + 3 * index)
        row = 3
        versions = {o.id: settled(request, o.versions[-1]) for o in compared}
        for part in request.parts:
            self.part_rows[part.id] = row
            self._head(sheet, row, part.id, part.name, part.payment, part.release, t)
            for index, offer in enumerate(compared):
                self._value(sheet, row, 5 + 3 * index, versions[offer.id].parts.get(part.id), t)
            row += 1
        if any(v.extras for v in versions.values()):
            _put_text(sheet, row, 1, t("extra_costs"))
            row += 1
            for index, offer in enumerate(compared):
                for number, extra in enumerate(versions[offer.id].extras, 1):
                    self._head(sheet, row, f"EXTRA-{number}", extra.name, extra.kind, extra.release, t)
                    self._value(sheet, row, 5 + 3 * index, extra.value, t)
                    row += 1
        self.last = max(row - 1, 3)
        _layout(sheet, (12, 36, 12, 14, *(18, 10, 34) * len(compared)), "E3")

    @staticmethod
    def _head(sheet, row: int, ident: str, name: str, payment: str, release: str, t: _Words) -> None:
        for column, value in ((1, ident), (2, name),
                              (3, t(f"rfp.payment.{payment}") if payment in ("one-off", "yearly") else payment),
                              (4, t(f"rfp.release.{release}") if release in ("first", "later") else release)):
            _put_text(sheet, row, column, value)

    @staticmethod
    def _value(sheet, row: int, column: int, value: Value | None, t: _Words) -> None:
        number = _number_of(value)
        if number is None:
            _put_text(sheet, row, column, _state_words(value, t, False))
        else:
            _put(sheet, row, column, number, _MONEY)
        if value is not None and value.hours is not None:
            _put(sheet, row, column + 1, value.hours, "#,##0.00")
        _put_text(sheet, row, column + 2, _note(value, t))

    def total(self, offer: str, scope: str, t: _Words) -> str:
        """The formula of a one-off or yearly total of one offer."""
        def part(payment: str, release: str) -> str:
            sheet = _quoted(self.title)
            letter = self.columns[offer]
            span = f"{sheet}!{letter}3:{letter}{self.last}"
            return (f"SUMIFS({span}, {sheet}!C3:C{self.last}, \"{t(f'rfp.payment.{payment}')}\", "
                    f"{sheet}!D3:D{self.last}, \"{t(f'rfp.release.{release}')}\")")

        if scope == "first":
            return "=" + part("one-off", "first")
        payment = "yearly" if scope == "yearly" else "one-off"
        return f"={part(payment, 'first')} + {part(payment, 'later')}"


def _at_least(total: Total, t: _Words) -> str:
    if not total.without:
        return _MONEY
    if not total.priced:  # the cell keeps its formula and shows these words instead of a zero
        words = t("no_price").replace('"', "")
        return ";".join([f'"{words}"'] * 3)
    prefix = t("at_least").split("{value}")[0].replace('"', "")
    return f'"{prefix}"{_MONEY}'


def _without(total: Total, t: _Words) -> str:
    """What "at least" leaves out, from the sentence `at least {value}, without: {parts}`."""
    if not total.without:
        return ""
    return t("at_least_without").split("{value}")[1].lstrip(", ").format(parts=", ".join(total.without))


def _summary(sheet, request: Request, offers: Offers, compared: list[Offer], prices: _Prices, points: dict,
             t: _Words) -> None:
    from openpyxl.utils import get_column_letter

    _put_text(sheet, 1, 1, t("title"))
    _put_text(sheet, 2, 1, t("confidential"))
    for row, key, value in ((3, "rfp.docx.round", str(request.round)), (4, "rfp.docx.currency", request.currency),
                            (5, "rfp.docx.amounts", t(f"rfp.amounts.{request.amounts}"))):
        _put_text(sheet, row, 1, t(key))
        _put_text(sheet, row, 2, value)
    _put_text(sheet, 6, 1, t("rfp.docx.running_years"))
    _put(sheet, 6, 2, request.running_years)
    labels = {_IDS_ROW: t("offer"), 8: t("firm"), 9: t("version", version="").strip(), 10: t("request_round"),
              _TOTAL_ROWS["first"]: t("one_off_first"), _TOTAL_ROWS["all"]: t("one_off"),
              _TOTAL_ROWS["yearly"]: t("yearly"),
              _TOTAL_ROWS["years"]: t("total_years", years=request.running_years), 20: t("price_kind"),
              **{22 + i: t(f"answers_{state}") for i, state in enumerate(_ANSWER_ORDER)},
              27: t("gaps_count"), 28: t("valid_until"), 30: t("changed_values")}
    if points:
        labels[_WEIGHTED_ROW] = t("weighted")
    for row, label in labels.items():
        _put_text(sheet, row, 1, label)
    for index, offer in enumerate(compared):
        column = 2 + index
        letter = get_column_letter(column)
        version = offer.versions[-1]
        _put_text(sheet, _IDS_ROW, column, offer.id)
        _put_text(sheet, 8, column, offer.name)
        _put_text(sheet, 9, column, str(version.number))
        found = totals(request, version)
        comparable = found["all"].comparable
        _put_text(sheet, 10, column, str(version.round) if comparable else t("answers_round", round=version.round))
        for scope, row in _TOTAL_ROWS.items():
            total = found[scope]
            if not comparable:
                _put_text(sheet, row, column, t("no_totals"))
                continue
            formula = (f"={letter}{_TOTAL_ROWS['all']} + {letter}{_TOTAL_ROWS['yearly']}*{_YEARS_CELL}"
                       if scope == "years" else prices.total(offer.id, scope, t))
            _put(sheet, row, column, formula, _at_least(total, t))
            _put_text(sheet, row + 1, column, _without(total, t))
        exclusions = found["all"].exclusions
        if exclusions:
            _put_text(sheet, 19, column, t("with_exclusions", count=exclusions))
        _put_text(sheet, 20, column, _price_kind(version, t))
        if version.price_kind in ("estimate", "time and materials"):
            _put_text(sheet, 21, column, t("not_fixed"))
        states = [version.answers[r.id].state if r.id in version.answers else "missing" for r in request.requirements]
        for number, state in enumerate(_ANSWER_ORDER):
            _put(sheet, 22 + number, column, states.count(state))
        _put(sheet, 27, column, len(gaps(request, version)))
        _put_text(sheet, 28, column, _valid_until(version, t))
        read = [*version.parts.values(), *version.answers.values(), *version.terms.values(),
                *(e.value for e in version.extras), *(e.source for e in version.exclusions),
                version.price_kind_read, version.valid_until_read]
        confirmed = sum(1 for v in read if v is not None and v.status == "confirmed")
        _put_text(sheet, 29, column, t("confirmed_by_person", count=confirmed))
        if len(offer.versions) > 1:
            _put_text(sheet, 30, column, ", ".join(_changed(offer.versions[-2], version)))
        if offer.id in points:
            _put(sheet, _WEIGHTED_ROW, column, points[offer.id], "0.##")
    if older_weights_changed(request, offers):
        _put_text(sheet, _NOTE_ROW, 1, t("weights_changed"))
    _layout(sheet, (40, *(34 for _ in compared)), "B8")


def _answers(sheet, request: Request, compared: list[Offer], rows: Iterable, name: str, heads: list[str],
             t: _Words) -> None:
    """Requirements or terms side by side: the fixed columns, then the answer and its note per offer."""
    _start(sheet, t, [*heads, *(f"{o.id} {t(k)}" for o in compared for k in ("column_remark", "column_place"))])
    for row, (ident, *fixed) in enumerate(rows, start=3):
        for column, value in enumerate((ident, *fixed), start=1):
            _put_text(sheet, row, column, value)
        for index, offer in enumerate(compared):
            value = getattr(offer.versions[-1], name).get(ident)
            column = len(heads) + 1 + 2 * index
            _put_text(sheet, row, column, _state_words(value, t, True))
            note = _note(value, t)
            if value is not None and value.place:
                note = f"{note}; {value.place}" if note else value.place
            _put_text(sheet, row, column + 1, note)
    _layout(sheet, (12, *(36 for _ in heads[1:]), *(34, 30) * len(compared)), "B3")


def _requirement_rows(request: Request, compared: list[Offer], t: _Words) -> list[tuple]:
    """`must` requirements that any offer does not meet come first."""
    def troubled(requirement) -> bool:
        states = [o.versions[-1].answers.get(requirement.id) for o in compared]
        return requirement.priority == "must" and any(
            v is None or v.state in ("no", "partly", "missing") for v in states)

    rows = sorted(request.requirements, key=lambda r: not troubled(r))
    return [(r.id, r.text, t(f"rfp.priority.{r.priority}") if r.priority in ("must", "should", "could")
             else r.priority) for r in rows]


def _gap_sheet(sheet, request: Request, offers: Offers, compared: list[Offer], t: _Words) -> None:
    _start(sheet, t, [t("offer"), t("column_what"), t("column_why"), t("column_words"), t("column_place"),
                      t("column_remark"), t("column_question_written")])
    row = 3

    def line(*cells: str) -> None:
        nonlocal row
        for column, value in enumerate(cells, start=1):
            _put_text(sheet, row, column, value)
        row += 1

    for offer in compared:
        version = offer.versions[-1]
        written = {q.about for q in offers.questions
                   if (q.offer, q.version) == (offer.id, version.number) and not q.removed}
        shown = settled(request, version)
        values = {**shown.parts, **shown.answers, **shown.terms,
                  **{f"EXTRA-{n}": e.value for n, e in enumerate(shown.extras, 1)},
                  "price-kind": shown.price_kind_read, "valid-until": shown.valid_until_read}
        for what, why in gaps(request, version):
            value = values.get(what)
            words = "" if value is None else value.quote or value.words
            asked = any(about == what or about.startswith(f"{what}:") for about in written)
            line(offer.id, _what(what, version, request, t), t(f"rfp.gap.{why}"), words,
                 "" if value is None else value.place, _note(value, t),
                 t("question_yes" if asked else "question_no"))
        for kind, label in (("assumption", "assumptions"), ("exclusion", "exclusions")):
            for entry in version.exclusions:
                if entry.kind != kind:
                    continue
                source = entry.source
                note = _note(source, t)
                if entry.carried_from:
                    note = t("from_version", version=entry.carried_from)
                line(offer.id, f"{t(label)} {entry.part}".strip(), "", entry.text,
                     "" if source is None else source.place, note)
    _layout(sheet, (10, 44, 36, 48, 20, 30, 16), "B3")


def _points_sheet(sheet, request: Request, offers: Offers, compared: list[Offer], t: _Words) -> dict[str, str]:
    """Yellow cells for points and a live weighted sum per offer; returns offer id -> formula for the Summary.

    A missing point makes the sum "incomplete". The formulas guard one cell at a time, so two hidden columns per offer
    carry the sum from row to row: the first is the sum so far, or the word, when the point of this row is there."""
    from openpyxl.utils import get_column_letter

    criteria = [c for c in request.criteria if c.weight is not None]
    _start(sheet, t, [t("column_id"), t("column_criterion"), t("column_weight"),
                      *(f"{o.id} {t(k)}" for o in compared for k in ("column_points", "column_remark"))])
    incomplete = t("incomplete")
    # The formulas take no number written into them, so the 5 of "points out of 5" stands in a hidden cell.
    most = get_column_letter(4 + 2 * len(compared) + 1)
    _put(sheet, 3, 4 + 2 * len(compared) + 1, 5)
    sheet.column_dimensions[most].hidden = True
    hidden = 4 + 2 * len(compared) + 2
    results = {}
    for index, offer in enumerate(compared):
        version = offer.versions[-1].number
        given = {s.criterion: s for s in offers.scores if (s.offer, s.version) == (offer.id, version)}
        points = get_column_letter(4 + 2 * index)
        guard, total = get_column_letter(hidden + 2 * index), get_column_letter(hidden + 2 * index + 1)
        for row, criterion in enumerate(criteria, start=3):
            score = given.get(criterion.id)
            cell = sheet.cell(row=row, column=4 + 2 * index)
            if score is not None:
                _put(sheet, row, 4 + 2 * index, score.points, "0.0")
                _put_text(sheet, row, 5 + 2 * index, t("points_by", by=score.by, day=score.day))
            _fill(cell, _INPUT_COLOUR)
            share = f"C{row}*{points}{row}/{most}3"
            if row == 3:
                _put(sheet, row, hidden + 2 * index + 1, f'=IF(ISNUMBER({points}{row}), {share}, "{incomplete}")')
            else:
                _put(sheet, row, hidden + 2 * index,
                     f'=IF(ISNUMBER({points}{row}), {total}{row - 1}, "{incomplete}")')
                _put(sheet, row, hidden + 2 * index + 1,
                     f'=IF(ISNUMBER({guard}{row}), {guard}{row} + {share}, "{incomplete}")')
        results[offer.id] = f"={_quoted(sheet.title)}!{total}{2 + len(criteria)}"
        for column in (guard, total):
            sheet.column_dimensions[column].hidden = True
    for row, criterion in enumerate(criteria, start=3):
        _put_text(sheet, row, 1, criterion.id)
        _put_text(sheet, row, 2, criterion.name)
        _put(sheet, row, 3, criterion.weight)
    _put_text(sheet, 4 + len(criteria), 2, t("points_note"))
    _layout(sheet, (12, 36, 10, *(16, 34) * len(compared)), "D3")
    return results


def build_comparison(request: Request, offers: Offers, lang: str, *, own=None):
    """The workbook of the offers that have a version. With `own` (`rfp_own_estimate.OwnEstimate`) a sheet with the own
    estimate is added; without it nothing of an estimate is in the workbook."""
    import openpyxl

    t = _Words(lang)
    compared = ordered(offers)
    weights = any(c.weight is not None for c in request.criteria)
    book = openpyxl.Workbook()
    summary = book.active
    summary.title = t("sheet_summary")
    keys = ("sheet_prices", "sheet_requirements", "sheet_terms", "sheet_gaps", *(("sheet_points",) if weights else ()))
    sheets = {key: book.create_sheet(t(key)) for key in keys}
    prices = _Prices(sheets["sheet_prices"], request, compared, t)
    heads = [t("column_id"), t("column_requirement"), t("column_priority")]
    _answers(sheets["sheet_requirements"], request, compared, _requirement_rows(request, compared, t), "answers",
             heads, t)
    heads = [t("column_id"), t("column_question"), t("column_condition")]
    _answers(sheets["sheet_terms"], request, compared, [(q.id, q.question, q.condition) for q in request.terms],
             "terms", heads, t)
    _gap_sheet(sheets["sheet_gaps"], request, offers, compared, t)
    points = _points_sheet(sheets["sheet_points"], request, offers, compared, t) if weights else {}
    _summary(summary, request, offers, compared, prices, points, t)
    if own is not None:
        from .rfp_own_estimate import add_own_sheet

        add_own_sheet(book, request, compared, own, prices.title, prices.columns, prices.part_rows, lang)
    draft = any(proposed(o.versions[-1]) for o in compared)
    if draft:
        mark_draft_excel(book, t("draft"))
    mark = t("confidential") if own is None else t("rfp.own.confidential")
    header = f"{mark} | {t('draft')}" if draft else mark
    for sheet in book.worksheets:
        sheet.oddHeader.center.text = header.replace("&", "&&")
    clear_excel_properties(book)
    return book


# --- the recalculation --------------------------------------------------------------------------------

def _close(found: object, wanted: Decimal) -> bool:
    return isinstance(found, Decimal) and abs(found - wanted) < _TOLERANCE


def _problems(book, request: Request, offers: Offers, own) -> list[str]:
    from openpyxl.utils import get_column_letter

    from .estimate_xlsx_check import evaluate

    values = evaluate(book)
    summary = book.worksheets[0]
    title = summary.title
    problems = []

    def check(address: str, ok: bool) -> None:
        if not ok:
            problems.append(f"{title}!{address} does not give what the program computes")

    compared = ordered(offers)
    weights = any(c.weight is not None for c in request.criteria)
    for index, offer in enumerate(compared):
        letter = get_column_letter(2 + index)
        version = offer.versions[-1]
        check(f"{letter}{_IDS_ROW}", summary[f"{letter}{_IDS_ROW}"].value == offer.id)
        for scope, total in totals(request, version).items():
            row = _TOTAL_ROWS[scope]
            address = f"{letter}{row}"
            cell = summary[address]
            if not total.comparable:
                check(address, cell.data_type != "f" and isinstance(cell.value, str))
                continue
            check(address, cell.data_type == "f" and _close(values[title, address], total.value))
            said = str(summary[f"{letter}{row + 1}"].value or "")
            check(f"{letter}{row + 1}", bool(said) == bool(total.without) and all(i in said for i in total.without))
        if weights:
            address = f"{letter}{_WEIGHTED_ROW}"
            wanted = weighted(request, offers.scores, offer.id, version.number)
            found = values.get((title, address))
            check(address, isinstance(found, str) if wanted is None else _close(found, wanted))
    if own is None:
        if len(book.worksheets) != (6 if weights else 5):
            problems.append("the workbook holds a sheet that does not belong to it")
    else:
        from .rfp_own_estimate import own_problems

        problems += own_problems(book, request, offers, own, values)
    return problems


def check_comparison(path: Path, request: Request, offers: Offers, own=None) -> list[CheckResult]:
    """Load the saved workbook, recalculate it and compare every total and weighted sum with `rfp_totals`."""
    import openpyxl

    def result(status: CheckStatus, message: str) -> CheckResult:
        return CheckResult(CHECK_ID, status, message, str(path))

    try:
        book = openpyxl.load_workbook(path)
    except Exception as exc:  # openpyxl raises many kinds of errors for a damaged file
        return [result(CheckStatus.ERROR, f"the workbook cannot be read ({type(exc).__name__})")]
    try:
        problems = _problems(book, request, offers, own)
    except (ValueError, KeyError, IndexError) as exc:
        problems = [str(exc) if type(exc) is ValueError else f"the workbook is not as built ({type(exc).__name__})"]
    if problems:
        return [result(CheckStatus.FAILED, problem) for problem in problems]
    return [result(CheckStatus.PASSED, "the formulas give the totals of the program")]


# --- the export ---------------------------------------------------------------------------------------

def _result(status: CheckStatus, message: str, location: object = None) -> list[CheckResult]:
    return [CheckResult(EXPORT_ID, status, message, None if location is None else str(location))]


def approved_request(root: Path, slug: str) -> Request | CheckResult:
    """The newest approved round: offers are read and compared against it."""
    for _number, path in sorted(request_files(root, slug).items(), reverse=True):
        request = load_request(path)
        if isinstance(request, CheckResult):
            return request
        if str(request.art.meta.get("status", "")).strip() == "approved":
            return request
    return CheckResult(EXPORT_ID, CheckStatus.FAILED, "there is no approved round of this request", slug)


def export_comparison(root: Path, slug: str, *, with_own_estimate: bool = False,
                      overwrite: bool = False) -> list[CheckResult]:
    """Write `comparison-rN.xlsx`, and on request also `comparison-with-own-estimate-rN.xlsx`; all or none."""
    root = Path(root)
    request = approved_request(root, slug)
    if isinstance(request, CheckResult):
        return [request]
    sources = {request.path: request.path.read_bytes()}
    offers_path = root / OFFERS_REL / slug / "offers.yml"
    if offers_path.is_file():
        sources[offers_path] = offers_path.read_bytes()
    offers = load_offers(root, slug)
    if isinstance(offers, CheckResult):
        return [offers]
    if not ordered(offers):
        return _result(CheckStatus.FAILED, "there is no offer to compare yet", slug)
    own = None
    if with_own_estimate:
        from .rfp_own_estimate import own_parts, own_sources

        own = own_parts(root, request)
        if isinstance(own, CheckResult):
            return [own]
        sources |= own_sources(root, request)
    lang = project_language(root)
    folder = root / CONFIDENTIAL_REL.format(slug=slug)
    wanted = [(f"comparison-r{request.round}.xlsx", None)]
    if own is not None:
        wanted.append((f"comparison-with-own-estimate-r{request.round}.xlsx", own))
    files, expected = [], {}
    try:
        for name, extra in wanted:
            buffer = io.BytesIO()
            build_comparison(request, offers, lang, own=extra).save(buffer)
            files.append(NewFile(folder / name, buffer.getvalue()))
            expected[buffer.getvalue()] = extra
    except Exception as exc:  # the text of the exception may hold a price or a name
        return _result(CheckStatus.ERROR, f"the workbook cannot be built ({type(exc).__name__})", slug)

    def check(path: Path) -> list[CheckResult]:
        return check_comparison(path, request, offers, expected[path.read_bytes()])

    return write_files(root, files, overwrite, check, sources)

