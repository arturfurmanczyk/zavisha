"""The owner's own Word file as letterhead of an offer. Every document here is made up in the test."""
from __future__ import annotations

import io
import subprocess
import zipfile

import pytest

docx = pytest.importorskip("docx")

from docx.enum.style import WD_STYLE_TYPE  # noqa: E402
from docx.shared import Cm, Pt  # noqa: E402

from zavisha_core import offer_letterhead as lh  # noqa: E402
from zavisha_core.estimate_docx import _write_blocks  # noqa: E402
from zavisha_core.results import CheckStatus  # noqa: E402

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"


@pytest.fixture(autouse=True)
def no_outer_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def root(tmp_path):
    project = tmp_path / "p"
    project.mkdir()
    subprocess.run(["git", "init"], cwd=project, check=True, capture_output=True)
    (project / ".gitignore").write_bytes(b".zavisha/\n")
    return project


def _letter(*texts, **options):
    """A made-up offer of last month, with a header, a footer, margins and its own heading font."""
    document = docx.Document()
    section = document.sections[0]
    section.left_margin = Cm(3.5)
    section.header.paragraphs[0].text = "Example Alfa header"
    section.footer.paragraphs[0].text = "Example Alfa footer"
    document.styles["Heading 1"].font.name = "Courier New"
    document.styles["Heading 1"].font.size = Pt(19)
    for text in texts or ("Dear Example Beta,", "Kind regards"):
        document.add_paragraph(text)
    return document


def _save(document, path):
    document.save(str(path))
    return path


def _rezip(source, target, change=None, add=None, drop=()):
    """Copy a zip, changing, adding or dropping parts."""
    with zipfile.ZipFile(source) as old, zipfile.ZipFile(target, "w") as new:
        for info in old.infolist():
            if info.filename in drop:
                continue
            data = old.read(info.filename)
            if change and info.filename in change:
                data = change[info.filename](data.decode("utf-8")).encode("utf-8")
            new.writestr(info.filename, data)
        for name, data in (add or {}).items():
            new.writestr(name, data)
    return target


def _relate(source_rels, kind, target, external=False):
    mode = ' TargetMode="External"' if external else ""
    relation = f'<Relationship Id="rId99" Type="{REL}{kind}" Target="{target}"{mode}/>'
    return lambda text: text.replace("</Relationships>", relation + "</Relationships>")


def _take(root, source, **options):
    target = lh.letterhead_path(root, "shop", 1)
    return target, lh.take_letterhead(source, target, **options)


def test_path(tmp_path):
    expected = tmp_path / ".zavisha" / "estimate" / "offers" / "shop-r2-letterhead.docx"
    assert lh.letterhead_path(tmp_path, "shop", 2) == expected


# OFF-AC-13
def test_take_copies_the_file_and_leaves_the_owners_file_alone(root, tmp_path):
    source = _save(_letter(), tmp_path / "old.docx")
    before = source.read_bytes()
    target, results = _take(root, source)
    assert [r.status for r in results] == [CheckStatus.PASSED]
    assert target.read_bytes() == before == source.read_bytes()
    assert lh.letterhead_digest(target) == lh.letterhead_digest(source)


def test_digest_changes_with_the_file(tmp_path):
    first = _save(_letter("one"), tmp_path / "a.docx")
    second = _save(_letter("two"), tmp_path / "b.docx")
    assert lh.letterhead_digest(first) != lh.letterhead_digest(second)


def test_take_refuses_a_target_git_would_keep(root, tmp_path):
    (root / ".gitignore").write_bytes(b"")
    target, results = _take(root, _save(_letter(), tmp_path / "old.docx"))
    assert results[0].status is CheckStatus.FAILED
    assert not target.exists()


def test_take_refuses_a_target_outside_the_offers_folder(tmp_path):
    source = _save(_letter(), tmp_path / "old.docx")
    target = tmp_path / "elsewhere.docx"
    assert lh.take_letterhead(source, target)[0].status is CheckStatus.FAILED
    assert not target.exists()


# OFF-AC-13
@pytest.mark.parametrize("marked", [True, False])
def test_offer_goes_to_its_place_and_the_look_survives(root, tmp_path, marked):
    texts = ("Dear Example Beta,", "{{offer}}", "Kind regards") if marked else ("Dear Example Beta,", "Kind regards")
    target, results = _take(root, _save(_letter(*texts), tmp_path / "old.docx"))
    assert results[0].status is CheckStatus.PASSED
    document, anchor = lh.open_document(target)
    first = document.add_heading("Offer", level=1)
    document.add_paragraph("Body of the offer")
    anchor.move(document, first)
    document.save(str(tmp_path / "out.docx"))
    out = docx.Document(str(tmp_path / "out.docx"))
    order = [p.text for p in out.paragraphs]
    if marked:
        assert order == ["Dear Example Beta,", "Offer", "Body of the offer", "Kind regards"]
    else:
        assert order == ["Dear Example Beta,", "Kind regards", "Offer", "Body of the offer"]
    assert out.element.body[-1].tag == f"{{{W}}}sectPr"
    section = out.sections[0]
    assert section.header.paragraphs[0].text == "Example Alfa header"
    assert section.footer.paragraphs[0].text == "Example Alfa footer"
    assert section.left_margin == pytest.approx(Cm(3.5), abs=635)  # Word keeps twentieths of a point
    assert out.styles["Heading 1"].font.name == "Courier New"
    assert out.styles["Heading 1"].font.size == Pt(19)


def test_tables_move_with_the_offer(tmp_path):
    source = _save(_letter("{{offer}}", "after"), tmp_path / "old.docx")
    document, anchor = lh.open_document(source)
    first = document.add_paragraph("start")
    document.add_table(rows=1, cols=1).style = "Table Grid"
    anchor.move(document, first)
    tags = [child.tag.rsplit("}", 1)[1] for child in document.element.body]
    assert tags == ["p", "tbl", "p", "sectPr"]


def test_offer_marker_that_ends_a_section_keeps_the_section(tmp_path):
    letter = _letter("{{offer}}")
    letter.add_section()
    letter.add_paragraph("second section")
    marker = letter.paragraphs[0]
    assert marker.text == "{{offer}}"
    from docx.oxml.ns import qn

    holder = letter.paragraphs[1]._p
    if holder.pPr is not None and holder.pPr.find(qn("w:sectPr")) is not None:
        marker._p.get_or_add_pPr().append(holder.pPr.find(qn("w:sectPr")))
    document, anchor = lh.open_document(_save(letter, tmp_path / "old.docx"))
    anchor.move(document, document.add_paragraph("offer"))
    assert len(document.sections) == 2
    assert "{{offer}}" not in [p.text for p in document.paragraphs]


# OFF-AC-13
def test_kept_text_is_all_of_last_months_body(tmp_path):
    letter = _letter("Dear Example Beta,", "{{offer}}", "  ", "Kind regards")
    letter.add_table(rows=1, cols=2).rows[0].cells[0].text = "Old price 100"
    document, anchor = lh.open_document(_save(letter, tmp_path / "old.docx"))
    document.add_paragraph("new block")
    assert lh.kept_text(document, anchor) == ("Dear Example Beta,", "Kind regards", "Old price 100")


def test_plain_look_without_a_letterhead():
    document, anchor = lh.open_document(None)
    assert lh.kept_text(document, anchor) == ()
    first = document.add_paragraph("offer")
    anchor.move(document, first)
    assert [p.text for p in document.paragraphs] == ["offer"]


MARKDOWN = ["# Title", "## One", "### Two", "#### Three", "- a", "    - b", "        - c", "",
            "1. x", "    1. y", "        1. z", "", "| h |", "| --- |", "| v |"]


def _stripped(tmp_path):
    """A letter without heading, title, list and table styles and without numbering."""
    letter = _letter("Dear Example Beta,")
    for style in list(letter.styles):
        if style.name.startswith(("List", "Heading", "Title", "Table Grid")):
            style.element.getparent().remove(style.element)
    plain = _save(letter, tmp_path / "with-numbering.docx")
    return _rezip(plain, tmp_path / "stripped.docx", drop=("word/numbering.xml",), change={
        "word/_rels/document.xml.rels": lambda text: _without(text, "numbering.xml"),
        "[Content_Types].xml": lambda text: _without(text, "/word/numbering.xml")})


def _without(text, part):
    import re

    return re.sub(rf'<(?:Relationship|Override) [^>]*{re.escape(part)}"[^>]*/>', "", text)


def _num_ids(document):
    numbering = document.part.numbering_part.element
    return {num.numId for num in numbering.num_lst}


# OFF-AC-13
def test_a_file_without_styles_and_numbering_takes_the_offer(root, tmp_path):
    source = _stripped(tmp_path)
    with zipfile.ZipFile(source) as archive:
        assert "word/numbering.xml" not in archive.namelist()
    target, results = _take(root, source)
    assert results[0].status is CheckStatus.PASSED
    document, anchor = lh.open_document(target)
    start = len(document.paragraphs)
    _write_blocks(document, MARKDOWN)
    anchor.move(document, document.paragraphs[start])
    document.save(str(tmp_path / "out.docx"))
    out = docx.Document(str(tmp_path / "out.docx"))
    names = [p.style.name for p in out.paragraphs]
    for name in ("Title", "Heading 1", "Heading 2", "Heading 3", "List Bullet", "List Bullet 2", "List Bullet 3",
                 "List Number", "List Number 2", "List Number 3"):
        assert name in names
        if name.startswith("List"):
            num_pr = out.styles[name].element.pPr.numPr
            assert num_pr.numId.val in _num_ids(out)
    assert out.tables[-1].style.name == "Table Grid"


def test_every_style_the_writer_uses_is_added_once(tmp_path):
    document, _ = lh.open_document(_stripped(tmp_path))
    ids = [style.style_id for style in document.styles]
    assert len(ids) == len(set(ids))


def test_a_style_id_already_taken_is_not_taken_twice(tmp_path):
    letter = _letter("x")
    letter.styles["List Bullet"].element.getparent().remove(letter.styles["List Bullet"].element)
    other = letter.styles.add_style("Own style", WD_STYLE_TYPE.PARAGRAPH)
    other.element.styleId = "ListBullet"
    document, _ = lh.open_document(_save(letter, tmp_path / "old.docx"))
    assert document.styles["List Bullet"].style_id != "ListBullet"
    assert document.styles["Own style"].style_id == "ListBullet"


def test_a_list_style_without_numbering_gets_one(tmp_path):
    from docx.oxml.ns import qn

    letter = _letter("x")
    for name in ("List Bullet", "List Number"):
        properties = letter.styles[name].element.pPr
        properties.remove(properties.find(qn("w:numPr")))
    document, _ = lh.open_document(_save(letter, tmp_path / "old.docx"))
    _write_blocks(document, ["- a", "", "3. b"])
    for name in ("List Bullet", "List Number"):
        assert document.styles[name].element.pPr.numPr.numId.val in _num_ids(document)


def test_a_list_style_that_inherits_its_numbering_gets_it_as_its_own(tmp_path):
    from docx.oxml.ns import qn

    letter = _letter("x")
    style = letter.styles["List Number 2"]
    num_pr = style.element.pPr.find(qn("w:numPr"))
    inherited = num_pr.numId.val
    style.element.pPr.remove(num_pr)
    base = letter.styles.add_style("Own numbers", WD_STYLE_TYPE.PARAGRAPH)
    base.element.get_or_add_pPr().get_or_add_numPr().get_or_add_numId().val = inherited
    style.base_style = base
    document, _ = lh.open_document(_save(letter, tmp_path / "old.docx"))
    assert document.styles["List Number 2"].element.pPr.numPr.numId.val == inherited


def test_a_file_without_page_size_takes_a_table(tmp_path):
    import re

    source = _save(_letter(), tmp_path / "old.docx")
    bare = _rezip(source, tmp_path / "bare.docx",
                  change={"word/document.xml": lambda text: re.sub(r"<w:pg(Sz|Mar) [^>]*/>", "", text)})
    document, _ = lh.open_document(bare)
    document.add_table(rows=1, cols=2)


# --- refusals ---------------------------------------------------------------------------------------------------

def _refused(root, source):
    target, results = _take(root, source)
    assert [r.status for r in results] == [CheckStatus.FAILED]
    assert not target.exists()
    assert source.name not in results[0].message + str(results[0].location)
    return results[0].message


def _broken(tmp_path, **changes):
    source = _save(_letter(), tmp_path / "plain.docx")
    return _rezip(source, tmp_path / "Secretname.docx", **changes)


@pytest.mark.parametrize("name", ["old.docm", "old.dotx", "old.doc", "old.pdf"])
def test_refuses_another_kind_of_file_by_name(root, tmp_path, name):
    assert "not a .docx" in _refused(root, _save(_letter(), tmp_path / name))


def test_refuses_what_is_no_zip(root, tmp_path):
    source = tmp_path / "old.docx"
    source.write_bytes(b"plain text")
    assert "not a .docx" in _refused(root, source)


def test_refuses_a_missing_file(root, tmp_path):
    target, results = _take(root, tmp_path / "nothing.docx")
    assert results[0].status is CheckStatus.FAILED and not target.exists()


def test_refuses_more_than_20_mb(root, tmp_path):
    source = _broken(tmp_path, add={"word/media/big.bin": b"\0" * (lh.MAX_BYTES + 1)})
    assert "20 MB" in _refused(root, source)


@pytest.mark.parametrize("kind", ["template", "macro"])
def test_refuses_another_kind_of_content(root, tmp_path, kind):
    other = {"template": "wordprocessingml.template.main+xml",
             "macro": "ms-word.document.macroEnabled.main+xml"}[kind]
    source = _broken(tmp_path, change={"[Content_Types].xml": lambda text: text.replace(
        "wordprocessingml.document.main+xml", other)})
    _refused(root, source)


@pytest.mark.parametrize("part, reason", [
    ("word/vbaProject.bin", "macros"),
    ("word/embeddings/oleObject1.bin", "embedded files"),
    ("customXml/item2.xml", "custom XML"),
])
def test_refuses_a_forbidden_part(root, tmp_path, part, reason):
    assert reason in _refused(root, _broken(tmp_path, add={part: b"<a/>"}))


@pytest.mark.parametrize("kind, reason", [
    ("oleObject", "embedded files"), ("package", "embedded files"), ("aFChunk", "embedded files"),
    ("customXml", "custom XML"), ("vbaProject", "macros"),
])
def test_refuses_a_forbidden_relationship(root, tmp_path, kind, reason):
    change = {"word/_rels/document.xml.rels": _relate("", kind, "other.bin")}
    assert reason in _refused(root, _broken(tmp_path, change=change))


def test_refuses_a_list_of_sources_that_holds_one(root, tmp_path):
    change = {"customXml/item1.xml": lambda text: text.replace("/>", "><b:Source/></b:Sources>")}
    assert "custom XML" in _refused(root, _broken(tmp_path, change=change))


def _in_body(xml):
    return lambda text: text.replace("<w:body>", "<w:body>" + xml)


@pytest.mark.parametrize("xml, reason", [
    ('<w:p><w:r><w:commentReference w:id="0"/></w:r></w:p>', "comments"),
    ('<w:p><w:ins w:id="1" w:author="a"><w:r><w:t>new</w:t></w:r></w:ins></w:p>', "tracked changes"),
    ('<w:p><w:del w:id="1" w:author="a"><w:r><w:delText>old</w:delText></w:r></w:del></w:p>', "tracked changes"),
    ('<w:p><w:pPr><w:pPrChange w:id="1" w:author="a"><w:pPr/></w:pPrChange></w:pPr></w:p>', "tracked changes"),
    ('<w:p><w:r><w:instrText> INCLUDETEXT "c:/x.docx" </w:instrText></w:r></w:p>', "outside content"),
    ('<w:p><w:fldSimple w:instr="DDEAUTO excel x"/></w:p>', "outside content"),
])
def test_refuses_what_the_body_holds(root, tmp_path, xml, reason):
    assert reason in _refused(root, _broken(tmp_path, change={"word/document.xml": _in_body(xml)}))


def test_a_page_number_field_is_fine(root, tmp_path):
    xml = '<w:p><w:fldSimple w:instr="PAGE"/></w:p>'
    target, results = _take(root, _broken(tmp_path, change={"word/document.xml": _in_body(xml)}))
    assert results[0].status is CheckStatus.PASSED


def test_refuses_a_comments_part_with_a_comment(root, tmp_path):
    comments = f'<w:comments xmlns:w="{W}"><w:comment w:id="0"/></w:comments>'
    assert "comments" in _refused(root, _broken(tmp_path, add={"word/comments.xml": comments.encode()}))


def test_refuses_tracked_changes_in_a_header(root, tmp_path):
    change = {"word/header1.xml": lambda text: text.replace(
        "</w:hdr>", '<w:p><w:ins w:id="1" w:author="a"/></w:p></w:hdr>')}
    assert "tracked changes" in _refused(root, _broken(tmp_path, change=change))


def test_refuses_a_document_type_declaration(root, tmp_path):
    change = {"word/document.xml": lambda text: text.replace("?>", '?><!DOCTYPE a [<!ENTITY x "y">]>', 1)}
    _refused(root, _broken(tmp_path, change=change))


@pytest.mark.parametrize("rels, kind, target", [
    ("word/_rels/document.xml.rels", "hyperlink", "https://example.com/"),
    ("word/_rels/document.xml.rels", "attachedTemplate", "file:///C:/t.dotm"),
    ("word/_rels/document.xml.rels", "image", "https://example.com/logo.png"),
    ("word/_rels/header1.xml.rels", "image", "https://example.com/logo.png"),
    ("word/_rels/header1.xml.rels", "hyperlink", "file:///C:/price.xlsx"),
    ("word/_rels/header1.xml.rels", "hyperlink", r"\\server\share\x"),
])
def test_refuses_an_outside_target(root, tmp_path, rels, kind, target):
    changes = {}
    add = {}
    if rels.endswith("header1.xml.rels"):
        empty = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>'
        add[rels] = _relate("", kind, target, external=True)(empty)
    else:
        changes[rels] = _relate("", kind, target, external=True)
    assert "outside content" in _refused(root, _broken(tmp_path, change=changes, add=add))


@pytest.mark.parametrize("target", ["https://example.com/", "mailto:office@example.com"])
def test_a_web_or_mail_link_in_header_or_footer_is_fine(root, tmp_path, target):
    empty = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"></Relationships>'
    add = {f"word/_rels/{name}.xml.rels": _relate("", "hyperlink", target, external=True)(empty)
           for name in ("header1", "footer1")}
    _, results = _take(root, _broken(tmp_path, add=add))
    assert results[0].status is CheckStatus.PASSED, results[0].message


def test_a_refusal_keeps_the_earlier_copy(root, tmp_path):
    target, _ = _take(root, _save(_letter(), tmp_path / "old.docx"))
    before = target.read_bytes()
    _, results = _take(root, _broken(tmp_path, add={"word/vbaProject.bin": b"x"}))
    assert results[0].status is CheckStatus.FAILED
    assert target.read_bytes() == before
    assert list(target.parent.iterdir()) == [target]
