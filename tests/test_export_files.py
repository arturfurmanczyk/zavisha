"""Several files are written all or none; their properties are empty and a draft says so."""
from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

import docx
import openpyxl
import pytest
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from openpyxl.packaging.custom import StringProperty

from zavisha_core import estimate_export
from zavisha_core.export_files import (NewFile, clear_excel_properties, clear_word_properties, mark_draft_excel,
                                       mark_draft_word, write_files)
from zavisha_core.results import CheckResult, CheckStatus

from test_estimate_export import _git, _tree, no_outer_repository  # noqa: F401 (a fixture for every test)

OPEN, CLOSED = "exports/demo/to-send/a.docx", "exports/demo/confidential/b.xlsx"
SECRET = "987.65"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path.resolve() / "p"
    root.mkdir()
    _git(root, "init")
    (root / ".gitignore").write_text("exports/\n", encoding="utf-8")
    return root


def _files(root: Path) -> list[NewFile]:
    return [NewFile(root / OPEN, b"first"), NewFile(root / CLOSED, b"second")]


def _passes(path: Path) -> list[CheckResult]:
    return []


def _write(root: Path, files=None, overwrite=False, check=_passes, sources=None) -> list[CheckResult]:
    return write_files(root, _files(root) if files is None else files, overwrite, check, sources or {})


def _refused(root: Path, *args, **options) -> list[CheckResult]:
    """Nothing in the project differs, and no text of an exception is shown."""
    before = _tree(root)
    results = _write(root, *args, **options)
    assert _tree(root) == before
    assert results and all(r.status is not CheckStatus.PASSED for r in results), results
    assert SECRET not in repr(results)
    return results


# OFF-AC-14 (S-5)
def test_files_in_two_new_folders_are_written_together(root):
    seen = []
    results = _write(root, check=lambda path: seen.append((path.suffix, path.read_bytes())) or [])
    assert [(r.status, r.location) for r in results] == [(CheckStatus.PASSED, str(root / OPEN)),
                                                         (CheckStatus.PASSED, str(root / CLOSED))]
    assert (root / OPEN).read_bytes() == b"first" and (root / CLOSED).read_bytes() == b"second"
    assert seen == [(".docx", b"first"), (".xlsx", b"second")]
    assert [p.name for p in (root / "exports").rglob("*") if p.is_file()] == ["b.xlsx", "a.docx"]


# S-5: the plain case
def test_one_file_in_a_folder_that_is_there(root):
    (root / "exports").mkdir()
    assert [r.status for r in _write(root, [NewFile(root / "exports/a.docx", b"x")])] == [CheckStatus.PASSED]


# RFP-AC-9
@pytest.mark.parametrize("ignore", ["", "exports/demo/to-send/\n"])
def test_a_target_git_does_not_ignore_is_refused(root, ignore):
    (root / ".gitignore").write_text(ignore, encoding="utf-8")
    _refused(root)


# RFP-AC-5
@pytest.mark.parametrize("status", [CheckStatus.FAILED, CheckStatus.UNVERIFIED, CheckStatus.ERROR])
@pytest.mark.parametrize("old", [False, True])
def test_when_the_second_file_fails_its_check_neither_is_there(root, status, old):
    if old:
        for file in _files(root):
            file.target.parent.mkdir(parents=True)
            file.target.write_bytes(b"old")

    def check(path: Path) -> list[CheckResult]:
        return [CheckResult("x", status, "found", "paragraph 3")] if path.suffix == ".xlsx" else []

    results = _refused(root, overwrite=old, check=check)
    assert "b.xlsx: paragraph 3" in [r.location for r in results]


def test_every_file_is_checked_so_that_the_user_sees_all_codes_at_once(root):
    results = _refused(root, check=lambda path: [CheckResult("x", CheckStatus.FAILED, path.suffix, str(path))])
    assert [(r.message, r.location) for r in results[:2]] == [(".docx", str(root / OPEN)),
                                                              (".xlsx", str(root / CLOSED))]


# RFP-AC-5
def test_a_check_that_breaks_leaves_nothing(root):
    def check(path: Path):
        raise ValueError(SECRET)

    assert _refused(root, check=check)[-1].status is CheckStatus.ERROR


# RFP-AC-5
def test_a_file_changed_by_its_check_is_not_written(root):
    _refused(root, check=lambda path: path.write_bytes(b"other") and [])


# RFP-AC-9
def test_an_old_file_is_kept_unless_the_user_agrees(root):
    (root / CLOSED).parent.mkdir(parents=True)
    (root / CLOSED).write_bytes(b"old")
    assert [(r.status, r.location) for r in _refused(root)] == [(CheckStatus.UNVERIFIED, str(root / CLOSED))]
    assert {r.status for r in _write(root, overwrite=True)} == {CheckStatus.PASSED}
    assert (root / CLOSED).read_bytes() == b"second"


# RFP-AC-5
@pytest.mark.parametrize("old", [False, True])
@pytest.mark.parametrize("error, named", [(PermissionError, "close it"), (OSError, "cannot be written")])
def test_a_file_open_in_another_program_is_named_and_both_stay(root, monkeypatch, old, error, named):
    if old:
        for file in _files(root):
            file.target.parent.mkdir(parents=True)
            file.target.write_bytes(b"old")
    real = os.replace

    def locked(source, target):
        if Path(target).suffix == ".xlsx":
            raise error(SECRET)
        real(source, target)

    monkeypatch.setattr(estimate_export.os, "replace", locked)
    results = _refused(root, overwrite=old)
    assert named in results[0].message and "b.xlsx" in results[0].message


# RFP-AC-5
@pytest.mark.parametrize("gone", [False, True])
def test_a_source_changed_during_the_export_is_refused(root, gone):
    source = root / "source.md"
    source.write_bytes(b"old")

    def check(path: Path) -> list[CheckResult]:
        source.unlink(missing_ok=True) if gone else source.write_bytes(b"new")
        return []

    results = _write(root, check=check, sources={source: b"old"})
    assert [r.status for r in results] == [CheckStatus.FAILED] and "source.md" in results[0].message
    assert not (root / "exports").exists()


# RFP-AC-9
def test_a_target_outside_the_project_or_through_a_link_is_refused(root, tmp_path):
    _refused(root, [NewFile(tmp_path / "a.docx", b"x")])
    _refused(root, [NewFile(root / "exports/../../a.docx", b"x")])
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "exports").mkdir()
    try:
        (root / "exports/demo").symlink_to(outside, target_is_directory=True)
    except OSError:
        import _winapi
        _winapi.CreateJunction(str(outside), str(root / "exports/demo"))
    assert all(r.status is not CheckStatus.PASSED for r in _write(root))
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("names", [[], ["exports/a.docx", "exports/A.docx"]])
def test_no_file_or_one_target_twice_is_refused(root, names):
    _refused(root, [NewFile(root / name, b"x") for name in names])


def test_a_folder_in_place_of_a_file_is_refused(root):
    (root / OPEN).mkdir(parents=True)
    _refused(root, overwrite=True)


def test_the_content_of_a_file_is_not_shown():
    assert SECRET not in repr(NewFile(Path("a.docx"), SECRET.encode()))


# --- properties ----------------------------------------------------------------------------------------

_CUSTOM = (b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
           b'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"><property fmtid="{0}" '
           b'pid="2" name="Client"><vt:lpwstr>Example Alfa</vt:lpwstr></property></Properties>')
_COMPANY = (b'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
            b'<Company>Example Alfa</Company></Properties>')


def _saved(document) -> dict[str, bytes]:
    buffer = io.BytesIO()
    document.save(buffer)
    with zipfile.ZipFile(buffer) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _letterhead():
    """A document with an author, a company and a custom property."""
    document = docx.Document()
    core = document.core_properties
    core.author = core.last_modified_by = core.comments = core.title = core.keywords = "Example Alfa"
    core.last_printed = core.created
    package = document.part.package
    for relation in package.rels.values():
        if relation.reltype == RELATIONSHIP_TYPE.EXTENDED_PROPERTIES:
            relation.target_part._blob = _COMPANY
    custom = Part(PackURI("/docProps/custom.xml"),
                  "application/vnd.openxmlformats-officedocument.custom-properties+xml", _CUSTOM, package)
    package.relate_to(custom, RELATIONSHIP_TYPE.CUSTOM_PROPERTIES)
    return document


# OFF-AC-13 (S-6)
def test_a_word_file_has_no_author_company_or_custom_property():
    document = _letterhead()
    assert sum(b"Example Alfa" in data for data in _saved(document).values()) == 3
    clear_word_properties(document)
    parts = _saved(document)
    assert not any(b"Example Alfa" in data or b"python-docx" in data for data in parts.values())
    assert not {"docProps/custom.xml", "docProps/thumbnail.jpeg"} & set(parts)
    assert b"lastPrinted" not in parts["docProps/core.xml"]
    clear_word_properties(document)  # a second time changes nothing and breaks nothing


# RFP-AC-5
def test_an_excel_file_has_no_creator_company_or_custom_property():
    workbook = openpyxl.Workbook()
    properties = workbook.properties
    properties.creator = properties.lastModifiedBy = properties.description = properties.title = "Example Alfa"
    workbook.custom_doc_props.append(StringProperty(name="Client", value="Example Alfa"))
    assert any(b"Example Alfa" in data for data in _saved(workbook).values())
    clear_excel_properties(workbook)
    parts = _saved(workbook)
    assert not any(b"Example Alfa" in data for data in parts.values())
    assert b"creator" not in parts["docProps/core.xml"] and b"Company" not in parts["docProps/app.xml"]
    assert "docProps/custom.xml" not in parts


# --- the mark of a draft -------------------------------------------------------------------------------

# RFP-AC-7
def test_a_word_draft_is_marked_in_every_header_and_keeps_the_letterhead():
    from docx.enum.section import WD_SECTION

    document = docx.Document()
    first = document.sections[0]
    first.header.paragraphs[0].text = "Letterhead"
    first.different_first_page_header_footer = True
    second = document.add_section(WD_SECTION.NEW_PAGE)
    second.header.is_linked_to_previous = False
    document.settings.odd_and_even_pages_header_footer = True
    mark_draft_word(document, "DRAFT, not approved")
    texts = [[p.text for p in header.paragraphs] for section in document.sections
             for header in (section.header, section.first_page_header, section.even_page_header)]
    assert texts[0] == ["DRAFT, not approved", "Letterhead"]
    assert [text.count("DRAFT, not approved") for text in texts] == [1] * 6
    assert second.first_page_header.is_linked_to_previous


# RFP-AC-7
def test_an_excel_draft_is_marked_on_every_sheet_and_overwrites_no_cell():
    workbook = openpyxl.Workbook()
    first = workbook.active
    first["A1"], first["C1"] = "Title", "Note"
    first.merge_cells("A1:B1")
    workbook.create_sheet("Other")["A1"] = "x"
    mark_draft_excel(workbook, "DRAFT & more")
    assert (first["A1"].value, first["C1"].value, first["D1"].value) == ("Title", "Note", "DRAFT & more")
    assert [sheet.oddHeader.center.text for sheet in workbook] == ["DRAFT && more"] * 2
    buffer = io.BytesIO()
    workbook.save(buffer)
    assert openpyxl.load_workbook(buffer).worksheets[0]["D1"].value == "DRAFT & more"


def test_the_mark_of_an_excel_draft_stands_where_the_estimate_puts_it():
    workbook = openpyxl.Workbook()
    mark_draft_excel(workbook, "DRAFT")
    assert workbook.active["C1"].value == "DRAFT"
