"""The Excel form a firm fills in, and the reading of the filled form.

The firm writes only in yellow cells. When the form comes back, its code and every fixed cell are compared with a form
built again from the request; anything changed, added or unreadable is refused or named, so a form is never half read.
Sheets are protected without a password, to prevent mistakes only. `openpyxl` is imported only inside the functions.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from .config import project_language
from .estimate_spec import format_number, parse_number
from .export_files import clear_excel_properties, mark_draft_excel
from .i18n import languages, text
from .results import CheckResult, CheckStatus
from .rfp_docx import Words, plain
from .rfp_offers import Exclusion, Extra, Value, Version
from .rfp_spec import Request, form_code

CHECK_ID = "rfp.form"
EXTRA_ROWS = 10
EXCLUSION_ROWS = 20
_YELLOW = "FFF2CC"
_SHEETS = ("how", "prices", "requirements", "terms", "assumptions")
_AMBIGUOUS_RE = re.compile(r"[1-9][0-9]{0,2}[.,][0-9]{3}")
_MAX_PROBLEMS = 10
_TOTALS = ("first", "later", "all", "yearly", "years")   # the keys of `Version.firm_totals`


@dataclass
class _Form:
    """The workbook and what the program needs to read it back."""
    book: object = None
    used: list[str] = field(default_factory=list)                    # fixed texts written
    inputs: set[tuple[str, str]] = field(default_factory=set)        # (sheet, cell) the firm writes in
    fields: dict[str, tuple[str, str]] = field(default_factory=dict)  # name of a value to its cell
    totals: dict[tuple[str, str], str] = field(default_factory=dict)  # (sheet, cell) of a sum to its key


# --- building -------------------------------------------------------------------------------------------

def _put(sheet, cell: str, value: str, bold: bool = False):
    """A text of the request or a fixed one. It is typed as a string, so it never becomes a formula."""
    from openpyxl.styles import Alignment, Font

    target = sheet[cell]
    value = plain(value)
    if value:
        target.value = value
        target.data_type = "s"
    target.alignment = Alignment(vertical="top", wrap_text=True)
    if bold:
        target.font = Font(bold=True)
    return target


def _input(form: _Form, sheet, cell: str, name: str | None = None, number_format: str | None = None) -> None:
    from openpyxl.styles import Alignment, PatternFill, Protection

    target = sheet[cell]
    target.fill = PatternFill(fill_type="solid", start_color=_YELLOW, end_color=_YELLOW)
    target.protection = Protection(locked=False)
    target.alignment = Alignment(vertical="top", wrap_text=True)
    if number_format:
        target.number_format = number_format
    form.inputs.add((sheet.title, cell))
    if name:
        form.fields[name] = (sheet.title, cell)


def _choice(sheet, cells: list[str], formula: str) -> None:
    from openpyxl.worksheet.datavalidation import DataValidation

    if not cells:
        return
    rule = DataValidation(type="list", formula1=formula, allow_blank=True)
    sheet.add_data_validation(rule)
    for cell in cells:
        rule.add(cell)


def _listed(form: _Form, sheet, cells: list[str], words: list[str]) -> None:
    said = ",".join(words)
    form.used.append(said)
    _choice(sheet, cells, f'"{said}"')


def _how(form: _Form, sheet, request: Request, t: Words) -> None:
    amounts = t.known("rfp.amounts", request.amounts)
    _put(sheet, "A1", t("rfp.form.title"), bold=True)
    rules = [t("rfp.form.rule_yellow"), t("rfp.form.rule_fixed"), t("rfp.form.rule_empty"),
             t("rfp.form.rule_price", currency=request.currency, amounts=amounts), t("rfp.form.rule_exclusions"),
             t("rfp.form.rule_save")]
    for row, rule in enumerate(rules, 3):
        _put(sheet, f"A{row}", rule)
    row = 4 + len(rules)
    for name in ("firm_name", "offer_date", "valid_until"):
        _put(sheet, f"A{row}", t(f"rfp.form.{name}"), bold=True)
        _input(form, sheet, f"B{row}", name)
        row += 1
    for name, value in (("currency", request.currency), ("amounts", amounts), ("code", form_code(request))):
        _put(sheet, f"A{row}", t(f"rfp.form.{name}"), bold=True)
        _put(sheet, f"B{row}", value)
        row += 1
    sheet.column_dimensions["A"].width = 60
    sheet.column_dimensions["B"].width = 30


def _prices(form: _Form, sheet, request: Request, t: Words) -> None:
    _put(sheet, "A1", t("rfp.form.sheet_prices"), bold=True)
    _put(sheet, "A3", t("rfp.form.price_kind"), bold=True)
    _input(form, sheet, "B3", "price_kind")
    _listed(form, sheet, ["B3"], [t(f"rfp.form.price_{k}") for k in ("fixed", "estimate", "time_and_materials")])
    names = ("id", "part", "payment", "release", "included", "included_in", "hours", "price", "remark")
    for column, name in zip("ABCDEFGHI", names):
        _put(sheet, f"{column}5", t(f"rfp.form.column_{name}"), bold=True)
    included, others = [], []
    for row, part in enumerate(request.parts, 6):
        for column, value in zip("ABCD", (part.id, part.name, t.known("rfp.payment", part.payment),
                                          t.known("rfp.release", part.release))):
            _put(sheet, f"{column}{row}", value)
        for column, name in zip("EFGHI", ("included", "included_in", "hours", "price", "remark")):
            _input(form, sheet, f"{column}{row}", f"{part.id}.{name}")
        included.append(f"E{row}")
        others.append(f"F{row}")
    last_part = 5 + len(request.parts)
    _listed(form, sheet, included, [t(f"rfp.form.{w}") for w in ("yes", "no", "in_another_part")])
    if request.parts:
        _choice(sheet, others, f"$A$6:$A${last_part}")

    head = last_part + 2
    _put(sheet, f"A{head}", t("rfp.form.extra_costs"), bold=True)
    for column, name in zip("BCDGHI", ("cost", "payment", "release", "hours", "price", "remark")):
        _put(sheet, f"{column}{head + 1}", t(f"rfp.form.column_{name}"), bold=True)
    kinds, releases = [], []
    for number in range(EXTRA_ROWS):
        row = head + 2 + number
        for column, name in zip("BCDGHI", ("cost", "payment", "release", "hours", "price", "remark")):
            _input(form, sheet, f"{column}{row}", f"extra{number}.{name}")
        kinds.append(f"C{row}")
        releases.append(f"D{row}")
    _listed(form, sheet, kinds, [t(f"rfp.payment.{w}") for w in ("one-off", "yearly")])
    _listed(form, sheet, releases, [t(f"rfp.release.{w}") for w in ("first", "later")])

    last = head + 1 + EXTRA_ROWS
    amounts, payments, when = (f"${c}$6:${c}${last}" for c in "HCD")

    def one_off(release: str) -> str:
        return f'SUMIFS({amounts},{payments},"{t("rfp.payment.one-off")}",{when},"{t("rfp.release." + release)}")'

    yearly = f'SUMIFS({amounts},{payments},"{t("rfp.payment.yearly")}")'
    row = last + 2
    cells = {key: f"H{row + number}" for number, key in enumerate(_TOTALS)}
    formulas = {"first": one_off("first"), "later": one_off("later"), "all": f"{cells['first']}+{cells['later']}",
                "yearly": yearly, "years": f"{cells['all']}+{request.running_years}*{cells['yearly']}"}
    labels = {"first": t("rfp.form.total_one_off_first"), "later": t("rfp.form.total_one_off_later"),
              "all": t("rfp.form.total_one_off"), "yearly": t("rfp.form.total_yearly"),
              "years": t("rfp.form.total_years", years=request.running_years)}
    for key, cell in cells.items():
        _put(sheet, f"B{cell[1:]}", labels[key], bold=True)
        sheet[cell] = f"={formulas[key]}"
        sheet[cell].number_format = "#,##0.00"
        form.totals[(sheet.title, cell)] = key
    own = row + len(_TOTALS)
    _put(sheet, f"B{own}", t("rfp.form.your_total"), bold=True)
    _input(form, sheet, f"H{own}", "own_total")
    for column, width in zip("ABCDEFGHI", (12, 40, 14, 18, 18, 16, 14, 16, 40)):
        sheet.column_dimensions[column].width = width


def _requirements(form: _Form, sheet, request: Request, t: Words) -> None:
    names = ("id", "requirement", "priority", "measure", "answer", "remark")
    for column, name in zip("ABCDEF", names):
        _put(sheet, f"{column}1", t(f"rfp.form.column_{name}"), bold=True)
    answers = []
    for row, need in enumerate(request.requirements, 2):
        for column, value in zip("ABCD", (need.id, need.text, t.known("rfp.priority", need.priority), need.measure)):
            _put(sheet, f"{column}{row}", value)
        _input(form, sheet, f"E{row}", f"{need.id}.answer")
        _input(form, sheet, f"F{row}", f"{need.id}.remark")
        answers.append(f"E{row}")
    _listed(form, sheet, answers, [t(f"rfp.form.{w}") for w in ("yes", "partly", "no")])
    for column, width in zip("ABCDEF", (12, 70, 16, 30, 14, 40)):
        sheet.column_dimensions[column].width = width


def _terms(form: _Form, sheet, request: Request, t: Words) -> None:
    for column, name in zip("ABCD", ("id", "question", "condition", "your_answer")):
        _put(sheet, f"{column}1", t(f"rfp.form.column_{name}"), bold=True)
    for row, term in enumerate(request.terms, 2):
        for column, value in zip("ABC", (term.id, term.question, term.condition)):
            _put(sheet, f"{column}{row}", value)
        _input(form, sheet, f"D{row}", f"{term.id}.answer")
    for column, width in zip("ABCD", (12, 60, 30, 60)):
        sheet.column_dimensions[column].width = width


def _assumptions(form: _Form, sheet, request: Request, t: Words) -> None:
    for column, name in zip("ABC", ("kind", "text", "about_part")):
        _put(sheet, f"{column}1", t(f"rfp.form.column_{name}"), bold=True)
    rows = range(2, 2 + EXCLUSION_ROWS)
    for number, row in enumerate(rows):
        for column, name in zip("ABC", ("kind", "text", "part")):
            _input(form, sheet, f"{column}{row}", f"excl{number}.{name}")
    _listed(form, sheet, [f"A{r}" for r in rows], [t("rfp.form.assumption"), t("rfp.form.exclusion")])
    if request.parts:
        title = t("rfp.form.sheet_prices").replace("'", "''")
        _choice(sheet, [f"C{r}" for r in rows], f"'{title}'!$A$6:$A${5 + len(request.parts)}")
    for column, width in zip("ABC", (24, 90, 16)):
        sheet.column_dimensions[column].width = width


def _build(request: Request, lang: str, draft: bool) -> _Form:
    import openpyxl

    t = Words(lang)
    form = _Form(openpyxl.Workbook())
    form.book.remove(form.book.active)
    for name, fill in zip(_SHEETS, (_how, _prices, _requirements, _terms, _assumptions)):
        sheet = form.book.create_sheet(t(f"rfp.form.sheet_{name}"))
        fill(form, sheet, request, t)
        sheet.protection.sheet = True
        sheet.page_setup.orientation = "landscape"
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.fitToHeight = 0
    clear_excel_properties(form.book)
    if draft:
        mark_draft_excel(form.book, t("rfp.form.draft"))
    form.used += t.used
    return form


def build_form(request: Request, lang: str, *, draft: bool):
    """The form of one request round, in the content language `lang`."""
    return _build(request, lang, draft).book


# --- reading --------------------------------------------------------------------------------------------

def _all_words(key: str) -> dict[str, str]:
    """The fixed text in every language, by language."""
    return {lang: text(key, lang) for lang in languages()}


def _code_cell(book) -> tuple[str, str, str, str] | None:
    """(language, sheet, cell of the label, code) of a form; None for a workbook that is no form."""
    labels = {said: lang for lang, said in _all_words("rfp.form.code").items()}
    for sheet in book.worksheets:
        for row in range(1, min(sheet.max_row, 1000) + 1):
            said = sheet.cell(row, 1).value
            if isinstance(said, str) and said.strip() in labels:
                code = sheet.cell(row, 2).value
                return labels[said.strip()], sheet.title, f"B{row}", str(code or "").strip()
    return None


def _open(path: Path, data_only: bool = False):
    import openpyxl

    return openpyxl.load_workbook(path, data_only=data_only)


def is_form(path: Path) -> bool:
    """True for a workbook that carries the label of the code of a form, also one that was changed since."""
    path = Path(path)
    if path.suffix.lower() != ".xlsx" or not path.is_file():
        return False
    try:
        return _code_cell(_open(path)) is not None
    except Exception:  # a file that cannot be read is no form; reading it as a document says why
        return False


def _refusal(message: str, location: object) -> CheckResult:
    return CheckResult(CHECK_ID, CheckStatus.FAILED, message, str(location))


def _same(actual: object, expected: object) -> bool:
    return isinstance(actual, (str, int, float)) and " ".join(str(actual).split()) == " ".join(str(expected).split())


def _formula(value: str) -> str:
    return re.sub(r"[\s$]", "", value).casefold()


def _number_cell(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = Decimal(repr(value))
    return number if number.is_finite() else None


def _amount(value: object, request: Request) -> Decimal | None:
    """The number of a cell; None when it cannot be read as one number, `1.500` among them."""
    number = _number_cell(value)
    if number is None and isinstance(value, str):
        currencies = [request.currency, *(["zł"] if request.currency == "PLN" else [])]
        words = "|".join(map(re.escape, currencies))
        body = re.sub(rf"(?i)^(?:{words})(?![^\W\d_])\s*|\s*(?<![^\W\d_])(?:{words})$", "",
                      value.replace("\u00a0", " ").replace("\u202f", " ").strip(), count=1).strip()
        if _AMBIGUOUS_RE.fullmatch(body):
            return None
        try:
            number = parse_number(body)
        except ValueError:
            return None
    return number if number is not None and number >= 0 else None


class _Reader:
    def __init__(self, form: _Form, book, cached, request: Request, lang: str) -> None:
        self.form, self.book, self.cached, self.request, self.lang = form, book, cached, request, lang
        self.unread: list[str] = []

    def raw(self, name: str) -> object:
        sheet, cell = self.form.fields[name]
        value = self.book[sheet][cell].value
        return value.strip() or None if isinstance(value, str) else value

    def said(self, name: str) -> str:
        value = self.raw(name)
        if value is None:
            return ""
        number = _number_cell(value)
        return format_number(number) if number is not None else str(value)

    def number(self, name: str) -> tuple[Decimal | None, bool]:
        """(the number, whether the cell holds something that is none). A formula counts with its stored value only."""
        value = self.raw(name)
        if value is None:
            return None, False
        if isinstance(value, str) and value.startswith("="):
            sheet, cell = self.form.fields[name]
            value = self.cached[sheet][cell].value
        number = _amount(value, self.request)
        return number, number is None

    def pick(self, name: str, words: dict[str, str]) -> str | None:
        """The key of the listed word in a cell; "" for an empty cell, None for another text."""
        said = self.said(name).casefold()
        if not said:
            return ""
        return next((key for key, word in words.items() if word.casefold() == said), None)

    def word(self, key: str) -> str:
        return text(key, self.lang)

    def words(self, raw: str, remark: str) -> str:
        return "; ".join(filter(None, (raw, remark)))

    def part(self, part_id: str, hours_name: str, price_name: str, remark_name: str,
             included: str | None, named: str) -> Value:
        """A part or an extra cost. `included` is `yes`, `no`, `in_another_part`, "" or None for another text."""
        price, bad_price = self.number(price_name)
        hours, bad_hours = self.number(hours_name)
        remark = self.said(remark_name)
        priced = price is not None or bad_price
        if bad_hours:
            remark = self.words(remark, f"{self.word('rfp.form.column_hours')}: {self.said(hours_name)}")

        def unclear(*raw: str) -> Value:
            return Value("unclear", words=self.words(", ".join(filter(None, raw)), remark))

        if included is None or (included in ("yes", "") and named):
            return unclear(self.said(f"{part_id}.included"), named, self.said(price_name))
        if included == "no":
            return unclear(self.said(f"{part_id}.included"), self.said(price_name)) if priced \
                else Value("not-offered", words=remark)
        if included == "in_another_part":
            known = {p.id for p in self.request.parts}
            if priced or named == part_id or named not in known:
                return unclear(self.word("rfp.form.in_another_part"), named, self.said(price_name))
            return Value("included", included_in=named, hours=hours, words=remark)
        if bad_price:
            return unclear(self.said(price_name))
        if price is None:
            return Value("missing", words=remark)
        return Value("price", amount=price, hours=hours, words=remark)

    def parts(self) -> dict[str, Value]:
        choices = {key: self.word(f"rfp.form.{key}") for key in ("yes", "no", "in_another_part")}
        return {p.id: self.part(p.id, f"{p.id}.hours", f"{p.id}.price", f"{p.id}.remark",
                                self.pick(f"{p.id}.included", choices), self.said(f"{p.id}.included_in"))
                for p in self.request.parts}

    def extras(self) -> tuple[Extra, ...]:
        payments = {key: self.word(f"rfp.payment.{key}") for key in ("one-off", "yearly")}
        releases = {key: self.word(f"rfp.release.{key}") for key in ("first", "later")}
        found = []
        for number in range(EXTRA_ROWS):
            prefix = f"extra{number}"
            columns = ("cost", "payment", "release", "hours", "price", "remark")
            if not any(self.said(f"{prefix}.{name}") for name in columns):
                continue
            value = self.part(prefix, f"{prefix}.hours", f"{prefix}.price", f"{prefix}.remark", "", "")
            found.append(Extra(self.said(f"{prefix}.cost") or "?", self.pick(f"{prefix}.payment", payments) or "",
                               self.pick(f"{prefix}.release", releases) or "", value))
        return tuple(found)

    def answers(self) -> dict[str, Value]:
        choices = {key: self.word(f"rfp.form.{key}") for key in ("yes", "partly", "no")}
        found = {}
        for need in self.request.requirements:
            state = self.pick(f"{need.id}.answer", choices)
            remark = self.said(f"{need.id}.remark")
            if state is None:
                found[need.id] = Value("unclear", words=self.words(self.said(f"{need.id}.answer"), remark))
            else:
                found[need.id] = Value(state or "missing", words=remark)
        return found

    def terms(self) -> dict[str, Value]:
        found = {}
        for term in self.request.terms:
            said = self.said(f"{term.id}.answer")
            found[term.id] = Value("yes", words=said) if said else Value("missing")
        return found

    def exclusions(self) -> tuple[Exclusion, ...]:
        kinds = {key: self.word(f"rfp.form.{key}") for key in ("assumption", "exclusion")}
        known = {p.id for p in self.request.parts}
        found = []
        for number in range(EXCLUSION_ROWS):
            said = self.said(f"excl{number}.text")
            if not said:
                continue
            part = self.said(f"excl{number}.part")
            if part and part not in known:
                said, part = f"{said} ({part})", ""
            # a row without a kind counts as an exclusion: it then stands beside the total
            found.append(Exclusion(said, part, self.pick(f"excl{number}.kind", kinds) or "exclusion"))
        return tuple(found)

    def price_kind(self) -> str:
        keys = {"fixed": "fixed", "estimate": "estimate", "time and materials": "time_and_materials"}
        choices = {kind: self.word(f"rfp.form.price_{key}") for kind, key in keys.items()}
        kind = self.pick("price_kind", choices)
        if kind is None:
            self.unread.append(self.cell_name("price_kind"))
        return kind or "missing"

    def cell_name(self, name: str) -> str:
        sheet, cell = self.form.fields[name]
        return f"{sheet}!{cell}"

    def valid_until(self) -> dt.date | None:
        value = self.raw("valid_until")
        if value is None:
            return None
        if isinstance(value, dt.datetime):
            return value.date()
        if isinstance(value, dt.date):
            return value
        said = str(value)
        match = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", said)
        try:
            if match:
                return dt.date(int(match[3]), int(match[2]), int(match[1]))
            return dt.date.fromisoformat(said)
        except ValueError:
            self.unread.append(self.cell_name("valid_until"))
            return None


def _compare(form: _Form, book, request: Request) -> tuple[list[CheckResult], dict[str, Decimal]]:
    """What in the filled form differs from the one the request gives, and the sums the firm typed over ours."""
    problems: list[CheckResult] = []
    stated: dict[str, Decimal] = {}
    expected = {sheet.title: sheet for sheet in form.book.worksheets}
    names = set(book.sheetnames)
    for title in expected:
        if title not in names:
            problems.append(_refusal(f"the sheet '{title}' is missing or renamed", title))
    for title in book.sheetnames:
        if title not in expected:
            problems.append(_refusal(f"the sheet '{title}' is not part of the form", title))
    if problems:
        return problems, stated
    for title, ours in expected.items():
        theirs = book[title]
        fixed = {cell.coordinate: cell.value for row in ours.iter_rows() for cell in row
                 if cell.value is not None and (title, cell.coordinate) not in form.inputs}
        for cell, value in fixed.items():
            actual = theirs[cell].value
            key = form.totals.get((title, cell))
            if key is None:
                if not _same(actual, value):
                    problems.append(_refusal("a fixed cell was changed", f"{title}!{cell}"))
            elif actual is not None and not (isinstance(actual, str) and _formula(actual) == _formula(value)):
                number = _amount(actual, request)
                if number is None and isinstance(actual, str) and not actual.startswith("="):
                    number = _stated(actual)
                if number is None:
                    problems.append(_refusal("a sum of the form was changed", f"{title}!{cell}"))
                else:
                    stated[key] = number
        for row in theirs.iter_rows():
            for cell in row:
                if (cell.value is not None and str(cell.value).strip() and cell.coordinate not in fixed
                        and (title, cell.coordinate) not in form.inputs):
                    problems.append(_refusal("there is text outside the yellow cells", f"{title}!{cell.coordinate}"))
    return problems[:_MAX_PROBLEMS], stated


def _stated(said: str) -> Decimal | None:
    try:
        return parse_number(said.replace("\u00a0", " ").strip())
    except ValueError:
        return None


def _left_out(path: Path, book) -> list[str]:
    """What a firm put into the form that no value holds: comments, pictures, drawings."""
    found = [f"comment {sheet.title}!{cell.coordinate}" for sheet in book.worksheets
             for row in sheet.iter_rows() for cell in row if cell.comment is not None]
    with zipfile.ZipFile(path) as archive:
        if any(name.startswith(("xl/media/", "xl/drawings/drawing", "xl/embeddings/")) for name in archive.namelist()):
            found.append("picture or drawing")
    return found


def read_form(path: Path, request: Request) -> Version | list[CheckResult]:
    """The values of a filled form of this request round, or why it is refused.

    The version has number 0 and is received today: whoever adds it to an offer gives both."""
    path = Path(path)
    try:
        data = path.read_bytes()
        book = _open(path)
        cached = _open(path, data_only=True)
        found = _code_cell(book)
    except Exception as exc:  # the text of the exception may quote the file
        return [_refusal(f"the file cannot be read ({type(exc).__name__})", path.name)]
    if found is None:
        return [_refusal("this is not a form of a request", path.name)]
    lang, sheet, cell, code = found
    preferred = project_language(request.path)
    if text("rfp.form.code", preferred) == text("rfp.form.code", lang):
        lang = preferred
    drafts = set(_all_words("rfp.form.draft").values())
    if any(c.value in drafts for s in book.worksheets for c in s[1]):
        return [_refusal("the form is a draft and was not to be filled in; send the approved one", path.name)]
    if code != form_code(request):
        return [_refusal(f"unknown code: the form is not of round {request.round} of this request", f"{sheet}!{cell}")]
    form = _build(request, lang, False)
    problems, stated = _compare(form, book, request)
    if problems:
        return problems
    reader = _Reader(form, book, cached, request, lang)
    own, bad_own = reader.number("own_total")
    if own is not None:
        stated["own"] = own
    elif bad_own:
        reader.unread.append(reader.cell_name("own_total"))
    price_kind, valid_until = reader.price_kind(), reader.valid_until()
    return Version(
        0, dt.date.today(), request.round, digests={"form": hashlib.sha256(data).hexdigest()}, price_kind=price_kind,
        parts=reader.parts(), extras=reader.extras(), exclusions=reader.exclusions(), answers=reader.answers(),
        terms=reader.terms(), unread=tuple([*reader.unread, *_left_out(path, book)]), valid_until=valid_until,
        firm_totals=stated)
