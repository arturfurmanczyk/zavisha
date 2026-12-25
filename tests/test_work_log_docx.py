"""The report of one period and its Word document (AC-49): saved, reopened and read back."""
from __future__ import annotations

import datetime as dt
import zipfile
from decimal import Decimal
from pathlib import Path

import docx
import pytest
from docx.enum.text import WD_ALIGN_PARAGRAPH

from zavisha_core.estimate_rates import RateSet
from zavisha_core.i18n import text
from zavisha_core.work_log_docx import build_document
from zavisha_core.work_log_report import report_data
from zavisha_core.work_log_spec import WorkLog, load_work_log

NBSP = "\u00a0"
DRAFT = {"en": "DRAFT, the period is not closed", "pl": "WERSJA ROBOCZA, okres niezamknięty"}
NO_DATA = {"en": "no data", "pl": "brak danych"}
EVIDENCE = "commit-evidence-abc1234"

ENTRIES = [
    ("WL-002", "2026-12-03", "Second task", "SPEC-developer", "2.5", "yes", "", ""),
    ("WL-001", "2026-12-01", "First task (WL-099, ROLE-001)", "SPEC-tester", "1.5", "yes", "", ""),
    ("WL-003", "2026-11-20", "Old task", "SPEC-developer", "3", "yes", "", "yes"),
    ("WL-004", "2026-12-05", "Fix of hours", "SPEC-developer", "-1", "yes", "WL-010", ""),
    ("WL-005", "2026-12-02", "Internal talk", "SPEC-developer", "4", "no", "", ""),
]


def _log(root: Path, name: str = "2026-12", entries=ENTRIES, amounts: str = "no", pool: str = "none",
         closed: bool = False, totals: str = "") -> WorkLog:
    path = root / "knowledge" / "work-log" / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    settings = {"Period": name, "Pool hours": pool, "Warn at": "80", "Step": "0.5", "Carry over": "yes",
                "Currency": "PLN", "Amounts in report": amounts, "Rate set": "client",
                "Client rates confirmed": "yes", "Last commit covered": "none"}
    status = "approved" if closed else "draft"
    body = (f"---\nartifact: work-log\nstatus: {status}\n---\n# Work log\n\n"
            "<!-- section: settings -->\n## Settings\n\n| Field | Value |\n|---|---|\n"
            + "".join(f"| {k} | {v} |\n" for k, v in settings.items())
            + "\n<!-- section: entries -->\n## Entries\n\n"
            "| ID | Date | Work | Specialisation | Hours | Billed | Corrects | Earlier | Evidence |\n"
            "|---|---|---|---|---|---|---|---|---|\n"
            + "".join("| " + " | ".join(e) + f" | {EVIDENCE} |\n" for e in entries)
            + "\n<!-- section: totals -->\n## Totals\n\n| Line | Specialisation | Hours |\n|---|---|---|\n" + totals)
    path.write_bytes(body.encode("utf-8"))
    log = load_work_log(path)
    assert isinstance(log, WorkLog), log
    return log


def _previous(root: Path) -> WorkLog:
    entries = [("WL-010", "2026-11-10", "Earlier work", "SPEC-developer", "6", "yes", "", "")]
    return _log(root, "2026-11", entries, pool="10", closed=True,
                totals="| carried over | | 0 |\n| used | | 6 |\n")


def _rates(**rates: str) -> RateSet:
    return RateSet("client", dt.date(2026, 1, 1), "PLN", "net",
                   {f"SPEC-{k}": Decimal(v) for k, v in rates.items()})


def _reopen(report, lang: str, tmp_path: Path):
    """(document, every text of it); no id, evidence or path is anywhere in the file."""
    out = tmp_path / "out.docx"
    build_document(report, lang).save(str(out))
    with zipfile.ZipFile(out) as archive:
        raw = "".join(archive.read(n).decode("utf-8", "ignore") for n in archive.namelist())
    for forbidden in ("WL-", "SPEC-", "ROLE-", EVIDENCE, "knowledge/", "work-log", str(tmp_path)):
        assert forbidden not in raw
    document = docx.Document(str(out))
    found = [p.text for p in document.paragraphs]
    found += [c.text for t in document.tables for row in t.rows for c in row.cells]
    found += [p.text for s in document.sections for p in s.header.paragraphs]
    return document, "\n".join(found)


def _table(document, number: int) -> list[list[str]]:
    return [[c.text for c in row.cells] for row in document.tables[number].rows]


# AC-49
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac49_rows_kinds_and_sums_without_amounts(tmp_path, lang):
    previous = _previous(tmp_path)
    log = _log(tmp_path)
    report = report_data(tmp_path, log, [previous, log], None, lang)
    assert [(r.number, r.date, r.kind) for r in report.rows] == [
        (1, "2026-11-20", "earlier"), (2, "2026-12-01", "work"), (3, "2026-12-03", "work"),
        (4, "2026-12-05", "correction")]
    assert report.rows[3].corrected_date == "2026-11-10"
    assert (report.work, report.earlier, report.corrections, report.total) == (
        Decimal("4"), Decimal("3"), Decimal("-1"), Decimal("6"))
    assert report.amount_total is None and not report.amounts
    document, all_text = _reopen(report, lang, tmp_path)
    assert "2026-12" in document.core_properties.title
    assert document.core_properties.author == ""
    assert DRAFT[lang] in all_text
    words = {"en": ("Correction of 2026-11-10: Fix of hours", "from an earlier period", "Total hours: 6", "2.5"),
             "pl": ("Korekta wpisu z 2026-11-10: Fix of hours", "z wcześniejszego okresu", "Razem godzin: 6", "2,5")}
    for expected in words[lang]:
        assert expected in all_text
    assert _table(document, 0)[2][2] == "First task"
    assert _table(document, 0)[1][2] == f"Old task ({words[lang][1]})"
    lines = [p.text for p in document.paragraphs]
    for line in {"en": ("Of which from an earlier period: 3", "Of which corrections: -1"),
                 "pl": ("W tym z wcześniejszego okresu: 3", "W tym korekty: -1")}[lang]:
        assert line in lines
    assert _table(document, 1)[1][0] == {"en": "developer", "pl": "programista"}[lang]
    assert "PLN" not in all_text and "Internal talk" not in all_text
    assert {"en": "Pool of hours", "pl": "Pula godzin"}[lang] not in all_text


# AC-49
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac49_sections_are_headings_of_the_same_level(tmp_path, lang):
    log = _log(tmp_path, pool="10")
    report = report_data(tmp_path, log, [log], None, lang)
    document = _reopen(report, lang, tmp_path)[0]
    headings = [(p.text, p.style.name) for p in document.paragraphs
                if p.style.name == "Title" or p.style.name.startswith("Heading")]
    assert headings[0] == (document.core_properties.title, "Title")
    assert headings[1:] == [(text(f"work_report.{key}", lang), "Heading 1")
                            for key in ("work_done", "per_specialisation", "pool")]


# AC-49
def test_ac49_not_billed_only_with_the_option_and_never_counted(tmp_path):
    log = _log(tmp_path)
    report = report_data(tmp_path, log, [log], None, "en", include_not_billed=True)
    assert [r.kind for r in report.rows][2] == "not billed"
    assert report.total == Decimal("6")
    assert "Internal talk (not billed)" in _reopen(report, "en", tmp_path)[1]


# AC-49
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac49_amounts_are_exact_and_rounded_half_up(tmp_path, lang):
    entries = [("WL-001", "2026-12-01", "A", "SPEC-developer", "0.5", "yes", "", ""),
               ("WL-002", "2026-12-02", "B", "SPEC-tester", "0.5", "yes", "", "")]
    log = _log(tmp_path, entries=entries, amounts="yes")
    report = report_data(tmp_path, log, [log], _rates(developer="2000.01", tester="2000.01", analyst="999"), lang)
    assert report.amount_total == Decimal("2000.010")
    document, all_text = _reopen(report, lang, tmp_path)
    mark = "," if lang == "pl" else "."
    rows = _table(document, 1)
    assert rows[1][3] == f"1{NBSP}000{mark}01"
    assert rows[-1][3] == f"2{NBSP}000{mark}01"
    assert {"en": "Amounts are net, in PLN.", "pl": "Kwoty netto, waluta: PLN."}[lang] in all_text
    assert "999" not in all_text


# AC-49
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac49_missing_rate_gives_a_partial_sum(tmp_path, lang):
    log = _log(tmp_path, amounts="yes")
    report = report_data(tmp_path, log, [log], _rates(developer="100"), lang)
    tester = {"en": "tester", "pl": "tester"}[lang]
    assert report.missing == (tester,)
    assert report.amount_total == Decimal("450")
    document, all_text = _reopen(report, lang, tmp_path)
    assert NO_DATA[lang] in _table(document, 1)[2]
    assert {"en": "There is no rate for: tester.", "pl": "Brak stawki dla: tester."}[lang] in all_text


# AC-49
def test_ac49_amounts_need_the_named_rate_set(tmp_path):
    log = _log(tmp_path, amounts="yes")
    with pytest.raises(ValueError):
        report_data(tmp_path, log, [log], None, "en")
    other = RateSet("other", dt.date(2026, 1, 1), "PLN", "net", {})
    with pytest.raises(ValueError):
        report_data(tmp_path, log, [log], other, "en")


# AC-49
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac49_pool_with_carry_over_and_hours_above_it(tmp_path, lang):
    previous = _previous(tmp_path)
    entries = [("WL-011", "2026-12-01", "Big task", "SPEC-developer", "15", "yes", "", "")]
    log = _log(tmp_path, entries=entries, pool="10", amounts="yes")
    report = report_data(tmp_path, log, [previous, log], _rates(developer="10"), lang)
    assert (report.state.carried, report.state.above, report.amount_total) == (4, 1, 150)
    paragraphs = [p.text for p in _reopen(report, lang, tmp_path)[0].paragraphs]
    expected = {"en": ["Agreed: 10", "Carried over: 4", "Used: 15", "Above the pool: 1"],
                "pl": ["Uzgodnione: 10", "Przeniesione: 4", "Wykorzystane: 15", "Ponad pulę: 1"]}[lang]
    for line in expected:
        assert line in paragraphs


# AC-49
@pytest.mark.parametrize("lang", ["en", "pl"])
def test_ac49_closed_period_has_no_draft_mark(tmp_path, lang):
    log = _log(tmp_path, closed=True, totals="| carried over | | 0 |\n")
    report = report_data(tmp_path, log, [log], None, lang)
    assert report.closed
    assert DRAFT[lang] not in _reopen(report, lang, tmp_path)[1]


# AC-49: a rounded rate would not multiply out to the amount beside it.
def test_ac49_a_rate_is_shown_exactly_and_gross_is_named(tmp_path):
    entries = [("WL-001", "2026-12-01", "A", "SPEC-developer", "100", "yes", "", "")]
    log = _log(tmp_path, entries=entries, amounts="yes")
    rates = RateSet("client", dt.date(2026, 1, 1), "PLN", "gross", {"SPEC-developer": Decimal("33.333")})
    document, all_text = _reopen(report_data(tmp_path, log, [log], rates, "en"), "en", tmp_path)
    assert _table(document, 1)[1][2:] == ["33.333", f"3{NBSP}333.30"]
    assert "Amounts are gross, in PLN." in all_text


# AC-49: the description gets the most room, numbers stand on the right and the total stands out.
def test_ac49_tables_are_easy_to_read(tmp_path):
    log = _log(tmp_path, amounts="yes")
    report = report_data(tmp_path, log, [log], _rates(developer="100", tester="200"), "en")
    work, sums = _reopen(report, "en", tmp_path)[0].tables
    widths = [cell.width.cm for cell in work.rows[1].cells]
    assert max(widths) == widths[2] and sum(widths) < 15.5  # it fits between the margins
    assert [c.paragraphs[0].alignment for c in work.rows[1].cells] == [None] * 4 + [WD_ALIGN_PARAGRAPH.RIGHT]
    assert [c.paragraphs[0].alignment for c in sums.rows[1].cells] == [None] + [WD_ALIGN_PARAGRAPH.RIGHT] * 3
    assert sums.rows[-1].cells[0].paragraphs[0].runs[0].bold
