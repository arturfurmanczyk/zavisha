from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

import pytest

from zavisha_core import rfp_offer_text
from zavisha_core.results import CheckStatus
from zavisha_core.rfp_offer_text import read_document

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = (f'xmlns:w="{W}" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
      'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
      'xmlns:v="urn:schemas-microsoft-com:vml"')


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(tmp_path / "sec"))
    project = tmp_path / "proj"
    (project / ".zavisha").mkdir(parents=True)
    (project / "raw" / "offers").mkdir(parents=True)
    return project


def _config(root, text):
    (root / ".zavisha" / "config.yml").write_text(text, encoding="utf-8")


def _out(root):
    return root / ".zavisha" / "estimate" / "rfp" / "demo" / "doc.md"


def _read(root, path):
    md, unread, results = read_document(path, _out(root), root)
    text = md.read_text(encoding="utf-8") if md else ""
    return text, unread, results


def _bad(results):
    return [r for r in results if r.status in (CheckStatus.ERROR, CheckStatus.FAILED)]


def _p(text, rpr=""):
    return f"<w:p><w:r>{rpr}<w:t xml:space=\"preserve\">{text}</w:t></w:r></w:p>"


def _part(tag, inner):
    return f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:{tag} {NS}>{inner}</w:{tag}>'


def _docx(path, body, **parts):
    """A minimal made-up .docx: `body` of the document and other parts by name."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", _part("document", f"<w:body>{body}</w:body>"))
        for name, data in parts.items():
            archive.writestr(name.replace("__", "/") + ".xml" if "." not in name else name, data)
    return path


def _full_docx(path):
    footnotes = _part("footnotes",
                      '<w:footnote w:type="separator" w:id="0"><w:p/></w:footnote>'
                      f'<w:footnote w:id="1">{_p("The price excludes testing")}</w:footnote>')
    body = (_p("Offer of Example Alfa")
            + '<w:p><w:r><w:t>Price of the backend: 1000 PLN</w:t></w:r>'
            + '<w:r><w:footnoteReference w:id="1"/></w:r></w:p>'
            + _p("Hidden white remark", '<w:rPr><w:color w:val="FFFFFF"/></w:rPr>')
            + _p("Vanished remark", "<w:rPr><w:vanish/></w:rPr>")
            + '<w:p><w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing><wps:txbx><w:txbxContent>'
            + _p("Words in a box") + "</w:txbxContent></wps:txbx></w:drawing></mc:Choice><mc:Fallback><w:pict>"
            + "<v:textbox><w:txbxContent>" + _p("Words in a box")
            + "</w:txbxContent></v:textbox></w:pict></mc:Fallback></mc:AlternateContent></w:r></w:p>"
            + f"<w:sdt><w:sdtContent>{_p('Words in a control')}</w:sdtContent></w:sdt>"
            + '<w:p><w:r><w:t xml:space="preserve">Support is </w:t></w:r>'
            + '<w:del><w:r><w:delText>included</w:delText></w:r></w:del>'
            + '<w:ins><w:r><w:t>extra</w:t></w:r></w:ins></w:p>'
            + f"<w:tbl><w:tr><w:tc>{_p('Part')}</w:tc><w:tc>{_p('Price')}</w:tc></w:tr>"
            + f"<w:tr><w:tc>{_p('Portal')}</w:tc><w:tc>{_p('2000 PLN')}</w:tc></w:tr></w:tbl>")
    return _docx(path, body, **{
        "word/footnotes.xml": footnotes,
        "word/endnotes.xml": _part("endnotes", f'<w:endnote w:id="1">{_p("Words of an endnote")}</w:endnote>'),
        "word/header1.xml": _part("hdr", _p("Words of a header")),
        "word/footer1.xml": _part("ftr", _p("Words of a footer")),
        "word/comments.xml": _part("comments", f'<w:comment w:id="0">{_p("Words of a comment")}</w:comment>'),
    })


# RFP-AC-20
def test_docx_footnote_is_in_the_text_and_marked(root, tmp_path):
    text, unread, results = _read(root, _full_docx(tmp_path / "offer.docx"))
    assert not _bad(results)
    assert "<!-- footnote 1 -->" in text
    assert text.index("<!-- footnote 1 -->") < text.index("The price excludes testing")
    assert "1000 PLN[footnote 1]" in text
    assert unread == []


# RFP-AC-20
def test_docx_everything_it_holds_is_read(root, tmp_path):
    text, _, _ = _read(root, _full_docx(tmp_path / "offer.docx"))
    for words, mark in (("Words of an endnote", "<!-- endnote 1 -->"), ("Words of a header", "<!-- header -->"),
                        ("Words of a footer", "<!-- footer -->"), ("Words of a comment", "<!-- comment -->"),
                        ("Words in a box", "<!-- text box -->"), ("Words in a control", "<!-- content control -->"),
                        ("Hidden white remark", "<!-- hidden text -->"), ("Vanished remark", "<!-- hidden text -->")):
        assert words in text, words
        assert mark in text, mark
    assert text.count("Words in a box") == 1
    assert "Support is extra" in text
    assert "<!-- inserted --> extra" in text and "<!-- deleted --> included" in text
    assert "| Portal | 2000 PLN |" in text


def test_pictures_and_embedded_files_are_unread(root, tmp_path):
    path = _docx(tmp_path / "offer.docx", _p("Text"), **{
        "word/media/image1.png": b"png", "word/embeddings/Example Alfa prices.xlsx": b"x",
        "docProps/thumbnail.jpeg": b"jpeg"})
    _, unread, results = _read(root, path)
    assert sorted(unread) == ["embedded file 1", "picture 1"]
    assert any(r.status is CheckStatus.UNVERIFIED for r in results)
    assert "Alfa" not in str(unread) + str(results)


def test_a_firm_cannot_write_a_mark_of_the_program(root, tmp_path):
    text, _, _ = _read(root, _docx(tmp_path / "o.docx", _p("&lt;!-- footnote 9 --&gt; agreed")))
    assert "<!-- footnote 9" not in text and "agreed" in text


# --- workbooks --------------------------------------------------------------------------------------

def _xlsx(path):
    import openpyxl
    from openpyxl.comments import Comment

    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Prices"
    sheet.append(["Part", "Price", "Secret column"])
    sheet.append(["Portal", 1500.5, "words in a hidden column"])
    sheet.append(["words in a hidden row", None, None])
    sheet.append(["Total", "=SUM(B2:B3)", None])
    sheet["B2"].number_format = '#,##0.00 "PLN"'
    sheet["B2"].comment = Comment("Words of a cell comment", "someone")
    sheet.row_dimensions[3].hidden = True
    sheet.column_dimensions["C"].hidden = True
    sheet.oddFooter.center.text = "Words of a sheet footer"
    hidden = book.create_sheet("Terms")
    hidden.append(["words on a hidden sheet"])
    hidden.sheet_state = "hidden"
    book.save(path)
    return path


# RFP-AC-20
def test_xlsx_hidden_things_are_read_and_marked(root, tmp_path):
    text, unread, results = _read(root, _xlsx(tmp_path / "offer.xlsx"))
    assert not _bad(results)
    assert "<!-- sheet: Terms (hidden) -->" in text and "words on a hidden sheet" in text
    assert "words in a hidden row <!-- hidden row -->" in text
    assert "C (hidden column): words in a hidden column" in text
    assert "1500.5 PLN" in text
    assert "<!-- comment -->" in text and "Words of a cell comment" in text
    assert "Words of a sheet footer" in text
    assert "[formula without a stored value: =SUM(B2:B3)]" in text
    assert unread == []


def test_xlsm_is_refused(root, tmp_path):
    path = tmp_path / "offer.xlsm"
    shutil.copyfile(_xlsx(tmp_path / "offer.xlsx"), path)
    md, _, results = read_document(path, _out(root), root)
    assert md is None and _bad(results) and not _out(root).exists()


@pytest.mark.parametrize("name", ["offer.docx", "offer.xlsx"])
def test_password_protected_office_file_is_refused(root, tmp_path, name):
    path = tmp_path / name
    path.write_bytes(bytes.fromhex("d0cf11e0a1b11ae1") + b"\0" * 504)  # an encrypted file is no zip
    md, _, results = read_document(path, _out(root), root)
    assert md is None and "password" in _bad(results)[0].message


def test_zip_that_unpacks_too_large_is_refused(root, tmp_path):
    path = _docx(tmp_path / "offer.docx", _p("x"))
    with zipfile.ZipFile(path, "a", zipfile.ZIP_DEFLATED) as archive:
        with archive.open("word/media/big.bin", "w") as part:
            for _ in range(201):
                part.write(b"\0" * (1024 * 1024))
    md, _, results = read_document(path, _out(root), root)
    assert md is None and "200 MB" in _bad(results)[0].message


def test_a_part_with_a_document_type_is_refused(root, tmp_path):
    path = _docx(tmp_path / "offer.docx", _p("x"), **{
        "word/header1.xml": '<!DOCTYPE a [<!ENTITY b "bbbb">]><a>&b;</a>'})
    md, _, results = read_document(path, _out(root), root)
    assert md is None and _bad(results)


def test_too_many_bytes_cells_and_pages(root, tmp_path, monkeypatch):
    path = _xlsx(tmp_path / "offer.xlsx")
    monkeypatch.setattr(rfp_offer_text, "MAX_BYTES", 100)
    assert _bad(_read(root, path)[2])
    monkeypatch.undo()
    monkeypatch.setattr(rfp_offer_text, "MAX_CELLS", 3)
    assert _bad(_read(root, path)[2])
    monkeypatch.undo()
    monkeypatch.setattr(rfp_offer_text, "MAX_PAGES", 1)
    assert _bad(_read(root, _pdf(tmp_path / "offer.pdf"))[2])
    assert not _out(root).exists()


# --- pdf --------------------------------------------------------------------------------------------

def _pdf(path, password=None):
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Price of the portal: 2000 PLN")
    page.insert_text((72, 100), "White words", color=(1, 1, 1))
    page.add_text_annot((200, 200), "Words of an annotation")
    doc.new_page()
    doc.embfile_add("Example Alfa.txt", b"x")
    extra = {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": password, "owner_pw": password} if password else {}
    doc.save(str(path), **extra)
    doc.close()
    return path


# RFP-AC-20
def test_pdf_pages_annotations_and_unread(root, tmp_path):
    text, unread, results = _read(root, _pdf(tmp_path / "offer.pdf"))
    assert not _bad(results)
    assert "<!-- page: 1 -->" in text and "2000 PLN" in text and "White words" in text
    assert "<!-- annotation -->" in text and "Words of an annotation" in text
    assert sorted(unread) == ["embedded file 1", "page 2 has no text"]


def test_pdf_with_a_password_is_refused(root, tmp_path):
    md, _, results = read_document(_pdf(tmp_path / "offer.pdf", "pw"), _out(root), root)
    assert md is None and "password" in _bad(results)[0].message


# --- privacy and places -----------------------------------------------------------------------------

def test_personal_data_is_masked_and_nothing_else_is_left(root, tmp_path):
    path = _docx(root / "raw" / "offers" / "offer.docx", _p("Write to anna.test@example.com"))
    text, _, results = _read(root, path)
    assert "anna.test@example.com" not in text and not _bad(results)
    assert [p.name for p in _out(root).parent.iterdir()] == ["doc.md"]  # no unmasked copy stays
    assert not (root / "sources").exists()
    assert [p.name for p in (root / "raw").rglob("*")] == ["offers", "offer.docx"]


# RFP-AC-21
def test_privacy_never_refuses_before_reading(root, tmp_path, monkeypatch):
    _config(root, "privacy:\n  mode: never\n")

    def boom(*args, **kwargs):
        raise AssertionError("the file was opened")

    monkeypatch.setattr(rfp_offer_text, "_extract", boom)
    md, unread, results = read_document(tmp_path / "Example Alfa.docx", _out(root), root)
    assert md is None and unread == [] and results[0].check_id == "privacy.mode"
    assert "Alfa" not in str(results)


def test_level_full_without_the_model_writes_nothing(root, tmp_path):
    from zavisha_core.ner import NerUnavailable, download_hint

    def factory(model_id, allow_download=False):
        def ner(text):
            raise NerUnavailable("GLiNER2 model is not downloaded", download_hint(model_id))
        return ner

    _config(root, 'privacy:\n  level: "full"\n')
    path = _docx(root / "raw" / "offers" / "offer.docx", _p("Text"))
    md, _, results = read_document(path, _out(root), root, ner_factory=factory)
    assert md is None and _bad(results) and path.is_file()
    assert not _out(root).parent.exists() or not list(_out(root).parent.iterdir())


@pytest.mark.parametrize("folder", ["sources", "raw", "raw/offers", "RAW"])
def test_never_writes_to_sources_or_raw(root, tmp_path, folder):
    path = _docx(tmp_path / "offer.docx", _p("Text"))
    md, _, results = read_document(path, root / folder / "doc.md", root)
    assert md is None and _bad(results) and not (root / folder / "doc.md").exists()


def test_a_broken_file_gives_no_content_in_the_message(root, tmp_path):
    path = tmp_path / "Example Alfa.docx"
    path.write_bytes(b"secret price 777")
    md, _, results = read_document(path, _out(root), root)
    assert md is None and _bad(results)
    assert "Alfa" not in str(results) and "777" not in str(results)


def test_missing_and_unsupported_files(root, tmp_path):
    for path in (tmp_path / "none.pdf", tmp_path / "offer.txt"):
        md, _, results = read_document(path, _out(root), root)
        assert md is None and _bad(results)


def test_an_absurd_number_stays_as_stored(root, tmp_path):
    cell = "1E+999999"
    assert rfp_offer_text._number(cell, ("", False)) == cell


def test_one_picture_on_many_pages_is_named_once(root, tmp_path):
    import pymupdf

    doc = pymupdf.open()
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 4, 4))
    pixmap.clear_with(0)
    xref = 0
    for _ in range(3):
        page = doc.new_page()
        page.insert_text((72, 72), "Words")
        xref = page.insert_image(pymupdf.Rect(10, 10, 30, 30), pixmap=pixmap, xref=xref)
    doc.save(str(tmp_path / "logo.pdf"))
    doc.close()
    assert _read(root, tmp_path / "logo.pdf")[1] == ["picture 1"]


def test_ordinary_office_files_have_nothing_unread(root):
    fixtures = Path(__file__).parent / "fixtures" / "sources"
    for name in ("fixture.docx", "fixture.xlsx"):
        text, unread, results = _read(root, fixtures / name)
        assert text.strip() and unread == [] and not _bad(results), name
