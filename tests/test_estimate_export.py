"""Export of the Word file and the workbook (AC-19): ignored folder only, drafts marked, nothing replaced silently."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import docx
import openpyxl
import pytest

from zavisha_core import estimate_export
from zavisha_core.artifact import parse_text
from zavisha_core.estimate_cost_case import refresh
from zavisha_core.estimate_digest import content_digest, set_meta
from zavisha_core.estimate_export import export
from zavisha_core.estimate_market import MARKET_REL
from zavisha_core.estimate_rates import RATES_REL
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.spec_engine import run_bounded

NBSP = "\u00a0"
SECRET = "987.65"
OUT = "exports/estimates/demo"
SOURCE = "knowledge/estimates/demo"
RATES = f"""sets:
  base: {{date: 2026-12-01, currency: PLN, amounts: net, rates: {{ROLE-001: "{SECRET}"}}}}
  old: {{date: 2026-11-01, currency: PLN, amounts: net, rates: {{ROLE-001: "100"}}}}
"""
FRONT = """---
artifact: {artifact}
layer: product
version: "0.1"
date: 2026-12-01
owner: ROLE-002
review_by: 2027-06-01
status: draft
ai_generated: true
sources:
  - S-001
inputs: []
---
"""


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


ESTIMATE = FRONT.format(artifact="estimate") + "".join([
    _table("context", "| Field | Value |",
           ["| Estimated | Portal |", "| Currency | PLN |", "| Amounts | net |", "| Running years | 3 |",
            "| Hours per day | 8 |", "| Rate set | base |"]),
    _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |",
           ["| WI-001 | Order form | build | first | REQ-001 | S-001 |"]),
    _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |",
           ["| ROLE-001 | WI-001 | 4 / 8 / 12 | depends on form size | 4 / 8 / 12 | confirmed | ROLE-002 |"]),
    _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source |",
           ["| COST-001 | Licence | yearly | first | 10 | 20 | 30 | vendor page |"]),
    _table("totals", "| Scope | Hours | Low | Likely | High |",
           [f"| {scope} | {hours} | {'4 | 8 | 12' if hours == 'own' and scope != 'later' else '0 | 0 | 0'} |"
            for scope in ("first", "later", "all") for hours in ("own", "business", "yearly")]),
])
COST_CASE = FRONT.format(artifact="cost-case") + "# Cost case\n\n" + "".join(
    f"<!-- section: {s} -->\n## {s}\n\nWritten by hand.\n\n"
    for s in ("decision", "cost-options", "range-drivers", "round-changes"))
CONFIRMED = "| 4 / 8 / 12 | confirmed | ROLE-002 |"
PROPOSED = "|  | proposed |  |"


@pytest.fixture(autouse=True)
def no_outer_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True,
                          encoding="utf-8").stdout


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))
    return path


def _replace(path: Path, old: str, new: str) -> None:
    content = path.read_bytes().decode("utf-8")
    assert old in content
    _write(path, content.replace(old, new, 1))


def _seal(path: Path) -> None:
    """Approved, with the digest of its content."""
    content = set_meta(path.read_bytes().decode("utf-8"), "status", "approved")
    _write(path, set_meta(content, "digest", f'"{content_digest(parse_text(content, path))}"'))


def _round(root: Path, number: int, estimate: str, approved: tuple[str, ...]) -> None:
    _write(root / SOURCE / f"estimate-r{number}.md", estimate)
    case = _write(root / SOURCE / f"cost-case-r{number}.md", COST_CASE)
    assert [r.status for r in refresh(case)] == [CheckStatus.PASSED]
    for name in approved:
        _seal(root / SOURCE / f"{name}-r{number}.md")


def _project(tmp_path: Path, estimate: str = ESTIMATE, approved: tuple[str, ...] = ("estimate", "cost-case"),
             lang: str = "en", ignore: str = ".zavisha/estimate/\nexports/estimates/\n") -> Path:
    root = tmp_path.resolve() / "p"
    root.mkdir()
    _git(root, "init")
    _write(root / ".gitignore", ignore)
    _write(root / ".zavisha" / "config.yml", f"language: {lang}\n")
    _write(root / RATES_REL, RATES)
    _round(root, 1, estimate, approved)
    return root


def _tree(root: Path) -> dict[Path, bytes | None]:
    return {p: p.read_bytes() if p.is_file() else None for p in root.rglob("*")
            if ".git" not in p.relative_to(root).parts}


def _names(root: Path) -> list[str]:
    return sorted(p.name for p in (root / OUT).iterdir())


def _word(path: Path) -> str:
    document = docx.Document(str(path))
    cells = [c.text for table in document.tables for row in table.rows for c in row.cells]
    return "\n".join([p.text for p in document.paragraphs] + cells)


def _refused(root: Path, check_id: str = "estimate.export", **options) -> list[CheckResult]:
    """Export; a failed `check_id` is named, no rate is shown and no file or folder differs."""
    before = _tree(root)
    results = export(root, "demo", options.pop("number", 1), **options)
    assert check_id in {r.check_id for r in results if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)}, results
    assert results[-1].check_id == "estimate.export" and "could not finish" not in results[-1].message
    assert not any(r.status is CheckStatus.PASSED for r in results)
    assert SECRET not in repr(results)
    assert _tree(root) == before
    return results


# --- what is written -----------------------------------------------------------------------------------

# AC-19
def test_ac_19_approved_files_are_written_to_the_ignored_folder_only(tmp_path):
    root = _project(tmp_path)
    before = _tree(root)
    results = export(root, "demo", 1)

    assert [(r.check_id, r.status) for r in results] == [("estimate.export", CheckStatus.PASSED)] * 2
    assert "confidential" in results[1].message and "holds rates" in results[1].message
    assert "confidential" not in results[0].message
    assert SECRET not in repr(results)
    assert _names(root) == ["cost-case-r1.docx", "estimate-r1.xlsx"]
    assert {p: v for p, v in _tree(root).items() if "exports" not in p.parts} == before
    assert "exports" not in _git(root, "status", "--porcelain", "--untracked-files=all")

    word = _word(root / OUT / "cost-case-r1.docx")
    assert f"3{NBSP}981 / 7{NBSP}961 / 11{NBSP}942 PLN" in word  # hours times the rate, and three years of the licence
    assert "DRAFT" not in word
    workbook = openpyxl.load_workbook(root / OUT / "estimate-r1.xlsx")
    assert str(workbook["Rates"]["B5"].value) == SECRET
    assert workbook["Summary"]["C1"].value is None


# AC-19
@pytest.mark.parametrize("lang, prefix, words", [("en", "DRAFT-", "DRAFT, not approved"),
                                                 ("pl", "ROBOCZE-", "WERSJA ROBOCZA, niezatwierdzona")])
@pytest.mark.parametrize("approved, word_draft, sheet_draft", [
    ((), True, True), (("estimate",), True, False), (("cost-case",), True, True),
])
def test_ac_19_drafts_are_marked_in_the_name_and_inside(tmp_path, lang, prefix, words, approved, word_draft,
                                                        sheet_draft):
    root = _project(tmp_path, approved=approved, lang=lang)
    results = export(root, "demo", 1)
    assert [r.status for r in results] == [CheckStatus.PASSED] * 2
    word = f"{prefix if word_draft else ''}cost-case-r1.docx"
    sheet = f"{prefix if sheet_draft else ''}estimate-r1.xlsx"
    assert _names(root) == sorted([word, sheet])
    assert docx.Document(str(root / OUT / word)).paragraphs[0].text == words
    first = openpyxl.load_workbook(root / OUT / sheet).worksheets[0]
    assert first["C1"].value == (words if sheet_draft else None)
    assert first.oddHeader.center.text == (words if sheet_draft else None)


# AC-19
def test_ac_19_proposed_rows_are_allowed_in_a_draft_only(tmp_path):
    root = _project(tmp_path, ESTIMATE.replace(CONFIRMED, PROPOSED), approved=())
    assert [r.status for r in export(root, "demo", 1)] == [CheckStatus.PASSED] * 2
    assert _names(root) == ["DRAFT-cost-case-r1.docx", "DRAFT-estimate-r1.xlsx"]
    _seal(root / SOURCE / "estimate-r1.md")  # the label and the digest alone do not make it approved
    _refused(root, "estimate.confirmed", kinds=("xlsx",))


# AC-19
@pytest.mark.parametrize("kind, name", [("docx", "cost-case-r1.docx"), ("xlsx", "estimate-r1.xlsx")])
def test_ac_19_one_kind_writes_one_file(tmp_path, kind, name):
    root = _project(tmp_path)
    export(root, "demo", 1, kinds=(kind,))
    assert _names(root) == [name]


# --- refused sources -----------------------------------------------------------------------------------

# AC-19
@pytest.mark.parametrize("name, kinds", [("estimate", ("xlsx",)), ("estimate", ("docx",)), ("cost-case", ("docx",))])
def test_ac_19_file_that_differs_from_its_digest_is_refused(tmp_path, name, kinds):
    root = _project(tmp_path)
    path = root / SOURCE / f"{name}-r1.md"
    sealed = path.read_bytes().decode("utf-8")
    old, new = ("Order form", "Order farm") if name == "estimate" else ("Written by hand.", "Written later.")
    _replace(path, old, new)
    _refused(root, "estimate.frozen", kinds=kinds)
    _replace(path, "status: approved", "status: draft")  # a sent draft carries a digest too
    _refused(root, "estimate.frozen", kinds=kinds)
    _write(path, "\n".join(line for line in sealed.split("\n") if not line.startswith("digest:")))
    _refused(root, "estimate.frozen", kinds=kinds)


# AC-19
@pytest.mark.parametrize("kind", ["docx", "xlsx"])
@pytest.mark.parametrize("name, old, new, check_id", [
    ("estimate", "| 10 | 20 | 30 |", "| 30 | 20 | 10 |", "estimate.range"),
    ("estimate", "| first | own | 4 | 8 | 12 |", "| first | own | 4 | 8 | 13 |", "estimate.totals"),
    ("estimate", "<!-- section: effort -->", "The team costs 150 PLN/h.\n\n<!-- section: effort -->",
     "estimate.no-rates"),
    ("cost-case", "Written by hand.", "The team costs 150 PLN/h.", "estimate.no-rates"),
    ("cost-case", "{{money.first.total}}", "5", "cost-case.source"),
])
def test_ac_19_draft_with_a_failed_check_is_refused_before_git_is_asked(tmp_path, kind, name, old, new, check_id):
    if name == "cost-case" and kind == "xlsx":
        pytest.skip("the workbook does not use the cost case")
    root = _project(tmp_path, approved=())
    _replace(root / SOURCE / f"{name}-r1.md", old, new)
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        return run_bounded(cmd, **kwargs)

    _refused(root, check_id, kinds=(kind,), run=run)
    assert calls == []


# AC-19
def test_ac_19_source_changed_during_the_export_is_refused(tmp_path, monkeypatch):
    root = _project(tmp_path)
    path = root / SOURCE / "estimate-r1.md"
    real = estimate_export.check_workbook

    def sneaky(*args):
        path.write_bytes(path.read_bytes() + b"\nsneaked in\n")
        return real(*args)

    monkeypatch.setattr(estimate_export, "check_workbook", sneaky)
    results = export(root, "demo", 1)
    assert [r.status for r in results] == [CheckStatus.FAILED] and "changed" in results[0].message
    assert not (root / "exports").exists()


# AC-19
@pytest.mark.parametrize("options", [{"number": 7}, {"number": 0}, {"kinds": ()}, {"kinds": ("pdf",)}])
def test_ac_19_unknown_round_or_kind_is_refused(tmp_path, options):
    _refused(_project(tmp_path), **options)


# --- the target ----------------------------------------------------------------------------------------

# AC-19
@pytest.mark.parametrize("slug", ["", ".", "..", "../demo", "demo/../../x", "a/b", "a\\b", "Demo", "-demo", "de mo",
                                  "demo\n", "C:"])
def test_ac_19_bad_slug_is_refused(tmp_path, slug):
    root = _project(tmp_path)
    before = _tree(tmp_path)
    results = export(root, slug, 1)
    assert [(r.check_id, r.status) for r in results] == [("estimate.export", CheckStatus.FAILED)]
    assert "slug" in results[0].message
    assert _tree(tmp_path) == before


# AC-19
@pytest.mark.parametrize("ignore", ["", "exports/estimates/*\n!exports/estimates/demo/\n",
                                    "exports/estimates/demo/*\n!exports/estimates/demo/*.xlsx\n"])
def test_ac_19_target_that_git_does_not_ignore_is_refused(tmp_path, ignore):
    _refused(_project(tmp_path, ignore=ignore), "estimate.git-ignored")


# AC-19
@pytest.mark.parametrize("target", ["outside", "p/exports/estimates/other", "p/knowledge/other"])
def test_ac_19_linked_folder_is_refused(tmp_path, target):
    root = _project(tmp_path)
    folder = tmp_path.resolve() / target
    folder.mkdir(parents=True)
    link = root / OUT
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(folder, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        try:
            import _winapi
            _winapi.CreateJunction(str(folder), str(link))
        except (ImportError, AttributeError, OSError):
            pytest.skip("links cannot be made here")
    results = export(root, "demo", 1, overwrite=True)
    assert "estimate.git-ignored" in {r.check_id for r in results if r.status is CheckStatus.FAILED}
    assert list(folder.iterdir()) == []


# AC-19
def test_ac_19_linked_file_is_refused(tmp_path):
    root = _project(tmp_path)
    outside = _write(tmp_path / "outside.xlsx", "old")
    (root / OUT).mkdir(parents=True)
    try:
        os.symlink(outside, root / OUT / "estimate-r1.xlsx")
    except (OSError, NotImplementedError):
        pytest.skip("links cannot be made here")
    _refused(root, "estimate.git-ignored", overwrite=True)
    assert outside.read_bytes() == b"old"


# AC-19
def test_ac_19_existing_file_is_replaced_only_when_asked(tmp_path):
    root = _project(tmp_path)
    old = _write(root / OUT / "estimate-r1.xlsx", "old")
    before = _tree(root)
    results = export(root, "demo", 1)
    assert [(r.check_id, r.status, r.message) for r in results] == [
        ("estimate.export", CheckStatus.UNVERIFIED, "already exists; ask the user")]
    assert results[0].location == str(old)
    assert _tree(root) == before  # the other file is not written either

    assert [r.status for r in export(root, "demo", 1, overwrite=True)] == [CheckStatus.PASSED] * 2
    assert _names(root) == ["cost-case-r1.docx", "estimate-r1.xlsx"]
    assert "Rates" in openpyxl.load_workbook(old).sheetnames


# --- a draft and a final file of one round have two names ----------------------------------------------

def _current(new: str, old: str) -> str:
    return f"; {new} is the current file; {old} is older and stays, it may hold rates typed by hand"


# AC-19
@pytest.mark.parametrize("lang, prefix", [("en", "DRAFT-"), ("pl", "ROBOCZE-")])
@pytest.mark.parametrize("first_is_draft", [True, False])
def test_ac_19_after_a_draft_and_a_final_file_the_current_one_is_named(tmp_path, lang, prefix, first_is_draft):
    root = _project(tmp_path, approved=() if first_is_draft else ("estimate", "cost-case"), lang=lang)
    assert all("current file" not in r.message for r in export(root, "demo", 1))
    names = ["cost-case-r1.docx", "estimate-r1.xlsx"]
    olds = [prefix + n if first_is_draft else n for n in names]
    news = [n if first_is_draft else prefix + n for n in names]
    for old in olds:
        _write(root / OUT / old, "typed by hand")
    _round(root, 1, ESTIMATE, ("estimate", "cost-case") if first_is_draft else ())

    results = export(root, "demo", 1)

    assert [r.status for r in results] == [CheckStatus.PASSED] * 2
    for result, new, old in zip(results, news, olds):
        assert result.message.startswith(f"{new} is written") and result.message.endswith(_current(new, old))
        assert result.location == str(root / OUT / new)
    assert SECRET not in repr(results)
    assert _names(root) == sorted(olds + news)
    assert all((root / OUT / old).read_bytes() == b"typed by hand" for old in olds)


# AC-19
def test_ac_19_only_the_other_name_of_the_same_round_and_kind_is_named(tmp_path):
    root = _project(tmp_path, approved=())
    export(root, "demo", 1, kinds=("docx",))
    _write(root / OUT / "DRAFT-estimate-r2.xlsx", "another round")
    _round(root, 1, ESTIMATE, ("estimate", "cost-case"))

    word, sheet = export(root, "demo", 1)

    assert word.message.endswith(_current("cost-case-r1.docx", "DRAFT-cost-case-r1.docx"))
    assert "current file" not in sheet.message


# --- rates ---------------------------------------------------------------------------------------------

# AC-19
@pytest.mark.parametrize("name", ["", "<rate set>", "no data", None])
def test_ac_19_without_a_set_name_or_a_rates_file_money_is_no_data(tmp_path, name):
    estimate = ESTIMATE if name is None else ESTIMATE.replace("| Rate set | base |", f"| Rate set | {name} |")
    root = _project(tmp_path, estimate)
    if name is None:
        (root / RATES_REL).unlink()
    results = export(root, "demo", 1)
    assert [r.status for r in results] == [CheckStatus.UNVERIFIED, CheckStatus.PASSED, CheckStatus.PASSED]
    assert "no data" in results[0].message
    assert "confidential" in results[2].message
    word = _word(root / OUT / "cost-case-r1.docx")
    assert "no data" in word and "PLN" not in word
    assert openpyxl.load_workbook(root / OUT / "estimate-r1.xlsx")["Rates"]["B5"].value == "no data"


# AC-19
@pytest.mark.parametrize("old, new, named", [
    ("| Rate set | base |", "| Rate set | other |", "no set"),
    ("| Currency | PLN |", "| Currency | EUR |", "currency"),
    ("| Amounts | net |", "| Amounts | gross |", "net or gross"),
])
def test_ac_19_rate_set_that_does_not_fit_is_refused(tmp_path, old, new, named):
    results = _refused(_project(tmp_path, ESTIMATE.replace(old, new)))
    assert named in results[-1].message


# AC-19
@pytest.mark.parametrize("content", [f'sets: {{base: "{SECRET}\n', ""])
def test_ac_19_broken_rates_file_is_refused(tmp_path, content):
    root = _project(tmp_path)
    _write(root / RATES_REL, content)
    _refused(root, "estimate.rates")


# AC-19
def test_ac_19_round_before_is_compared_with_its_own_rates(tmp_path):
    root = _project(tmp_path, ESTIMATE.replace("| Rate set | base |", "| Rate set | old |"))
    _round(root, 2, ESTIMATE, ())
    assert [r.status for r in export(root, "demo", 2)] == [CheckStatus.PASSED] * 2
    word = _word(root / OUT / "DRAFT-cost-case-r2.docx")
    assert "Change of the total from scope: 0 / 0 / 0 PLN" in word
    assert f"Change of the total from rates: 3{NBSP}551 / 7{NBSP}101 / 10{NBSP}652 PLN" in word
    assert "Changes" in openpyxl.load_workbook(root / OUT / "DRAFT-estimate-r2.xlsx").sheetnames

    _replace(root / SOURCE / "estimate-r1.md", "Order form", "Order farm")
    _refused(root, "estimate.frozen", number=2, overwrite=True)


# --- all or nothing ------------------------------------------------------------------------------------

def _old_files(root: Path) -> None:
    for name in ("cost-case-r1.docx", "estimate-r1.xlsx"):
        _write(root / OUT / name, f"old {name}")


# AC-19
@pytest.mark.parametrize("old", [False, True])
@pytest.mark.parametrize("error, status, named", [(PermissionError, CheckStatus.FAILED, "close it"),
                                                  (OSError, CheckStatus.ERROR, "cannot be written")])
def test_ac_19_failure_of_the_second_file_undoes_the_first(tmp_path, monkeypatch, old, error, status, named):
    root = _project(tmp_path)
    if old:
        _old_files(root)
    real, replaced = os.replace, []

    def locked(source, target):
        if Path(target).suffix == ".xlsx":
            raise error(f"in use: {SECRET}")
        real(source, target)
        replaced.append(Path(target).name)

    monkeypatch.setattr(estimate_export.os, "replace", locked)
    results = _refused(root, overwrite=old)
    assert [r.status for r in results] == [status]
    assert named in results[0].message and "estimate-r1.xlsx" in results[0].message
    assert replaced[0] == "cost-case-r1.docx"  # the first file really was in place before


# AC-19
def test_ac_19_old_file_that_cannot_be_put_back_is_kept_and_named(tmp_path, monkeypatch):
    root = _project(tmp_path)
    _old_files(root)
    real, calls = os.replace, []

    def locked(source, target):
        calls.append(target)
        if len(calls) > 1:
            raise PermissionError("in use")
        real(source, target)

    monkeypatch.setattr(estimate_export.os, "replace", locked)
    results = export(root, "demo", 1, overwrite=True)
    assert [r.status for r in results] == [CheckStatus.ERROR]
    kept = [name for name in _names(root) if name not in ("cost-case-r1.docx", "estimate-r1.xlsx")]
    assert len(kept) == 1 and kept[0] in results[0].message
    assert (root / OUT / kept[0]).read_bytes() == b"old cost-case-r1.docx"


# AC-19
@pytest.mark.parametrize("old", [False, True])
def test_ac_19_workbook_that_fails_its_check_leaves_nothing(tmp_path, monkeypatch, old):
    root = _project(tmp_path)
    if old:
        _old_files(root)
    seen = []

    def failing(path, est, rates, *market):
        seen.append(path)
        assert path.parent == root / OUT and path.is_file()
        return [CheckResult("estimate.workbook", CheckStatus.FAILED, "Summary!C11 differs", str(path))]

    monkeypatch.setattr(estimate_export, "check_workbook", failing)
    results = _refused(root, "estimate.workbook", overwrite=old)
    assert len(seen) == 1 and seen[0].name != "estimate-r1.xlsx"
    assert results[0].location == str(root / OUT / "estimate-r1.xlsx")


# AC-19
@pytest.mark.parametrize("error", [RuntimeError, KeyError])
def test_ac_19_builder_that_breaks_leaves_nothing_and_shows_no_rate(tmp_path, monkeypatch, error):
    def broken(*_args, **_kwargs):
        raise error(SECRET)

    monkeypatch.setattr(estimate_export, "build_workbook", broken)
    assert error.__name__ in _refused(_project(tmp_path))[-1].message


# --- market rates ----------------------------------------------------------------------------------------

def _observation(number: int, typical: str, country: str = "PL") -> str:
    return (f"- {{id: MR-{number:03d}, code: ROLE-001, kind: client-price, typical: '{typical}', per: hour, "
            f"currency: PLN, amounts: net, country: {country}, source_type: report, publisher: Publisher {number}, "
            f"url: 'https://example.com/{number}', published: '2026-06', place: table, read: '2026-12-20'}}\n")


def _market(root: Path, *rows: str) -> None:
    _write(root / MARKET_REL, "observations:\n" + "".join(rows))


# MR-AC-8
def test_mr_ac_8_the_workbook_of_a_project_with_market_rates_has_their_sheet(tmp_path):
    root = _project(tmp_path)
    _market(root, *(_observation(n, typical) for n, typical in ((1, "100"), (2, "200"), (3, "300"))))

    results = export(root, "demo", 1)

    assert [r.status for r in results] == [CheckStatus.PASSED] * 2
    assert "market" not in results[1].message and SECRET not in repr(results)
    assert "Market rates" in openpyxl.load_workbook(root / OUT / "estimate-r1.xlsx").sheetnames


# MR-AC-10
def test_mr_ac_10_the_word_file_does_not_load_the_market_file(tmp_path):
    root = _project(tmp_path)
    _market(root, "- broken: [\n")

    assert [r.status for r in export(root, "demo", 1, kinds=("docx",))] == [CheckStatus.PASSED]
    _market(root, *(_observation(n, "100") for n in (1, 2, 3)))
    export(root, "demo", 1, kinds=("docx",), overwrite=True)
    word = _word(root / OUT / "cost-case-r1.docx")
    assert "Market rates" not in word and "example.com" not in word


# MR-AC-8
@pytest.mark.parametrize("content", ["- broken: [\n", "observations:\n- {id: MR-001}\n", ""])
def test_mr_ac_8_a_malformed_market_file_is_refused(tmp_path, content):
    root = _project(tmp_path)
    _write(root / MARKET_REL, content)

    _refused(root, "estimate.market-rates")


def test_without_a_chosen_country_the_export_says_so(tmp_path):
    root = _project(tmp_path)
    _market(root, _observation(1, "100"), _observation(2, "200", "DE"))

    word, sheet = export(root, "demo", 1)

    assert [word.status, sheet.status] == [CheckStatus.PASSED] * 2
    assert "a country must be chosen" in sheet.message and "a country" not in word.message
    assert "Market rates" not in openpyxl.load_workbook(root / OUT / "estimate-r1.xlsx").sheetnames


def test_a_market_file_changed_during_the_export_is_refused(tmp_path, monkeypatch):
    root = _project(tmp_path)
    _market(root, _observation(1, "100"))
    real = estimate_export.check_workbook

    def sneaky(*args, **options):
        _market(root, _observation(1, "101"))
        return real(*args, **options)

    monkeypatch.setattr(estimate_export, "check_workbook", sneaky)

    results = export(root, "demo", 1)

    assert [r.status for r in results] == [CheckStatus.FAILED] and "market-rates.yml changed" in results[0].message
    assert not (root / OUT).exists()
