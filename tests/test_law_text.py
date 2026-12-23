"""law_text: one article or annex cut out of the official PDF and XHTML (samples built here, no network)."""
import pymupdf
import pytest

from zavisha_core.law_acts import ActRef, ActState, ActText, LawError
from zavisha_core.law_text import Article, article, articles, normalize_article

# kind: (font, size, rise above the baseline)
STYLES = {"n": ("tiro", 12, 0), "b": ("tibo", 12, 0), "s": ("tiro", 7, 4), "bs": ("tibo", 7, 4),
          "f": ("tiro", 9, 0)}


def b(text):
    return ("b", text)


def pdf(*pages):
    """A PDF act; a page is a list of rows, a row is a list of (kind, text) or plain strings."""
    fonts = {name: pymupdf.Font(name) for name in ("tiro", "tibo")}
    doc = pymupdf.open()
    for number, rows in enumerate(pages, start=1):
        page = doc.new_page()
        writer = pymupdf.TextWriter(page.rect)
        y = 120
        for row in rows:
            x = 72
            for part in [row] if isinstance(row, (str, tuple)) else row:
                kind, text = ("n", part) if isinstance(part, str) else part
                if kind == "margin":
                    writer.append((500, y), text, font=fonts["tiro"], fontsize=8)
                    continue
                name, size, rise = STYLES[kind]
                writer.append((x, y - rise), text, font=fonts[name], fontsize=size)
                x += fonts[name].text_length(text, fontsize=size)
            y += 18
        writer.write_text(page)
        page.insert_text((72, 40), "©Kancelaria Sejmu", fontsize=10)
        page.insert_text((450, 40), f"s. {number}/{len(pages)}", fontsize=10)
        page.insert_text((72, 810), "2026-12-01", fontsize=10)
    data = doc.tobytes()
    doc.close()
    return act("pl", "DU/2014/827", "application/pdf", data)


def act(kind, value, content_type, body):
    return ActText(ActState(ActRef(kind, value), "Akt", True, "v1", "", ()), content_type, body)


def refused(source, number):
    with pytest.raises(LawError) as info:
        article(source, number)
    assert info.value.check_id == "law.article"
    return info.value.message


@pytest.mark.parametrize("given", ["22¹", "22[1]", "art. 22(1)", "art. 22¹", "Art. 22[1]", "Art. 22(1)."])
def test_superscript_is_one_article(given):
    assert normalize_article(given) == "22[1]"


@pytest.mark.parametrize("given, expected", [("6", "6"), ("Art. 3a", "3a"), ("221", "221"), ("22¹ᵃ", "22[1a]"),
                                             ("22¹a", "22[1a]"), ("anx_III", "anx_III"), ("Annex iii", "anx_III"),
                                             ("załącznik nr 2", "anx_2")])
def test_other_numbers_are_normalised(given, expected):
    assert normalize_article(given) == expected


@pytest.mark.parametrize("given", ["", "abc", "art. 5 ust. 1", "5-7", "0", None])
def test_what_is_not_a_number_is_refused(given):
    with pytest.raises(LawError) as info:
        normalize_article(given)
    assert info.value.check_id == "law.article"


def test_article_221_is_not_22_1():
    source = pdf([
        [b("Art. 22."), " Pierwszy przepis o stosunku pracy i jego nawiązaniu."],
        [b("Art. 22"), ("bs", "1"), b("."), " Drugi przepis o danych osoby, o której mowa"],
        ["w art. 22", ("s", "1"), " oraz w dalszych przepisach."],
        [b("Art. 23[1]."), " Trzeci przepis z zapisem w nawiasie."],
        [b("Art. 221."), " Czwarty przepis o substancjach."],
    ])
    assert articles(source) == ["22", "22[1]", "23[1]", "221"]
    assert article(source, "22¹") == Article(
        "22[1]", "Art. 22[1]. Drugi przepis o danych osoby, o której mowa w art. 22[1] oraz w dalszych przepisach.")
    assert article(source, "221").text == "Art. 221. Czwarty przepis o substancjach."
    assert article(source, "23¹").text == "Art. 23[1]. Trzeci przepis z zapisem w nawiasie."


def test_footnote_mark_and_page_header_are_dropped():
    source = pdf(
        [[b("Art. 26."), " Przepis poprzedni, dosyć długi, aby przeważał stopień pisma."],
         [b("Art. 27."), " Konsument może odstąpić od umowy", ("s", "10)"), " zawartej"],
         ["na odległość", ("margin", "Zmiana wejdzie")],
         ("f", "10) Zmiany wymienionej ustawy ogłoszono."),
         ("f", "oraz w innym dzienniku.")],
        [["w terminie 14 dni bez podawania przyczyny."],
         [b("Art. 28."), " Przepis następny, który nie należy do poprzedniego."]])
    assert article(source, "27").text == (
        "Art. 27. Konsument może odstąpić od umowy zawartej na odległość w terminie 14 dni bez podawania przyczyny.")


def test_small_print_that_may_be_a_footnote_is_refused():
    source = pdf([[b("Art. 1."), " Przepis, po którym na dole strony stoi drobny druk."],
                  ("f", "dalszy ciąg czegoś z poprzedniej strony")],
                 [[b("Art. 2."), " Przepis zwykły, który stoi na następnej stronie."]])
    assert "footnotes" in refused(source, "1")
    assert article(source, "2").text.startswith("Art. 2. Przepis zwykły")


def test_chapter_title_ends_the_article():
    source = pdf([[b("Art. 4."), " Ostatni przepis rozdziału."],
                  b("Rozdział 2"),
                  b("Obowiązki przedsiębiorcy"),
                  [b("Art. 5."), " Pierwszy przepis rozdziału."]])
    assert article(source, "4").text == "Art. 4. Ostatni przepis rozdziału."


@pytest.mark.parametrize("second", [
    [b("Art. 5."), " Inne brzmienie."],
    [b("„Art. 5."), " Inne brzmienie.”"],
    ["„Art. 5. Inne brzmienie.”"],
])
def test_two_matches_are_refused(second):  # RF-2
    first = [b("Art. 5."), " Przepis własny tej ustawy."]
    change = [b("Art. 40."), " W innej ustawie wprowadza się zmianę:"]
    for source in (pdf([first, change, second]), pdf([change, second, first])):
        assert "2 places" in refused(source, "5")
        assert article(source, "40").text.startswith("Art. 40. W innej ustawie")


def test_article_only_inside_a_quoted_act_is_refused():  # RF-2
    source = pdf([[b("Art. 1."), " W innej ustawie dodaje się przepisy:"],
                  [b("„Art. 7."), " Pierwszy dodany przepis."],
                  [b("Art. 8."), " Drugi dodany przepis.”."],
                  [b("Art. 2."), " Ustawa wchodzi w życie po 14 dniach."]])
    assert articles(source) == ["1", "2"]
    assert "quoted" in refused(source, "7")
    assert "quoted" in refused(source, "8")
    assert article(source, "1").text.endswith("Drugi dodany przepis.”.")


def test_quotation_that_never_closes_is_refused():  # RF-2
    source = pdf([[b("Art. 1."), " Dodaje się wyrazy „w brzmieniu bez końca cytatu."],
                  [b("Art. 2."), " Ustawa wchodzi w życie po 14 dniach."]])
    refused(source, "1")
    refused(source, "2")


def test_repealed_article_is_refused():
    source = pdf([[b("Art. 4."), " Przepis obowiązujący, który ma zwykłą treść."],
                  [b("Art. 5."), " (uchylony)"],
                  [b("Art. 6–8."), " (uchylone)"],
                  [b("Art. 9."), " Drugi przepis obowiązujący, także ze zwykłą treścią."]])
    assert articles(source) == ["4", "5", "6", "7", "8", "9"]
    for number in ("5", "6", "7", "8"):
        assert "repealed" in refused(source, number)
    assert article(source, "4").text == "Art. 4. Przepis obowiązujący, który ma zwykłą treść."


@pytest.mark.parametrize("heading, numbers", [
    ("Art. 6 i 7.", ["6", "7"]),
    ("Art. 6–8a.", ["6", "7", "8", "8a"]),
    ("Art. 6a–8.", ["6a", "7", "8"]),
    ("Art. 3a–3c.", ["3a", "3b", "3c"]),
    ("Art. 22[1]–22[3].", ["22[1]", "22[2]", "22[3]"]),
])
def test_every_article_of_a_range_heading_is_listed(heading, numbers):
    source = pdf([[b("Art. 1."), " Przepis obowiązujący, który ma zwykłą treść i zwykły stopień pisma."],
                  [b(heading), " (uchylone)"],
                  [b("Art. 90."), " Drugi przepis obowiązujący, także ze zwykłą treścią."]])
    assert articles(source) == ["1", *numbers, "90"]
    for number in numbers:
        assert "repealed" in refused(source, number)


def test_missing_article_and_unreadable_pdf_are_refused():
    source = pdf([[b("Art. 4."), " Jedyny przepis tej ustawy, zapisany dłuższym zdaniem niż nagłówek strony."]])
    assert "not found" in refused(source, "44")
    assert "raw/" in refused(act("pl", "DU/2014/827", "application/pdf", b"%PDF-broken"), "4")


OFFICIAL_JOURNAL = """<?xml version="1.0" encoding="UTF-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Akt</title></head><body>
<div class="eli-container">
<div class="eli-subdivision" id="cpt_II"><p class="oj-ti-section-1">ROZDZIAŁ II</p>
<div class="eli-subdivision" id="art_5"><p class="oj-ti-art">Artykuł 5</p><p class="oj-normal">Sąsiad przed.</p></div>
<div class="eli-subdivision" id="art_6"><p class="oj-ti-art">Artykuł 6</p>
<div class="eli-title" id="art_6.tit_1"><p class="oj-sti-art">Zgodność przetwarzania</p></div>
<div id="006.001"><p class="oj-normal">1.   Przetwarzanie jest zgodne
z prawem, gdy:</p>
<table><col width="4%"/><tbody><tr><td><p class="oj-normal">a)</p></td>
<td><p class="oj-normal">osoba wyraziła zgodę;<br/></p></td></tr></tbody></table></div></div>
<div class="eli-subdivision" id="art_7"><p class="oj-ti-art">Artykuł 7</p><p class="oj-normal">Sąsiad po.</p></div>
</div></div>
<div class="eli-container"><div class="eli-subdivision" id="anx_III"><p class="oj-doc-ti">ZAŁĄCZNIK III</p>
<p class="oj-normal">Systemy wysokiego ryzyka &amp; inne</p></div></div>
</body></html>"""

CONSOLIDATED = """<html xmlns="http://www.w3.org/1999/xhtml"><body>
<div class="eli-subdivision" id="art_5"><p class="title-article-norm">Artykuł 5</p>
<p class="modref"><a href="#">▼M1</a></p><p class="norm">—————</p></div>
<div class="eli-subdivision" id="art_6"><p class="title-article-norm">Artykuł 6</p>
<div class="eli-title"><p class="stitle-article-norm">Zgodność przetwarzania</p></div>
<p class="modref"><a href="#">▼B</a></p>
<div class="norm"><span class="no-parag">1.  </span><div class="norm inline-element">Przetwarzanie jest zgodne z prawem, gdy:
<div class="grid-container grid-list"><div class="grid-list-column-1"><span>a) </span></div>
<div class="grid-list-column-2"><p class="norm"><a href="#">►M1</a> osoba wyraziła zgodę; <a href="#">◄</a></p></div></div></div></div></div>
<div class="eli-subdivision" id="art_6a"><p class="title-article-norm">Artykuł 6a</p><p class="norm">Sąsiad po.</p></div>
<div class="eli-subdivision" id="anx_III"><p class="title-annex-1">ZAŁĄCZNIK III</p>
<p class="norm">Systemy wysokiego ryzyka &amp; inne</p></div>
</body></html>"""


def eu(text):
    return act("eu", "32016R0679", "application/xhtml+xml", text.encode("utf-8"))


@pytest.mark.parametrize("sample, numbers", [(OFFICIAL_JOURNAL, ["5", "6", "7", "anx_III"]),
                                             (CONSOLIDATED, ["5", "6", "6a", "anx_III"])])
def test_eu_article_and_annex(sample, numbers):
    source = eu(sample)
    assert articles(source) == numbers
    assert article(source, "6") == Article("6", "Artykuł 6\nZgodność przetwarzania\n"
                                                "1. Przetwarzanie jest zgodne z prawem, gdy:\na) osoba wyraziła zgodę;")
    assert article(source, "anx_III").text == "ZAŁĄCZNIK III\nSystemy wysokiego ryzyka & inne"


def test_eu_article_left_out_is_refused():
    assert "repealed" in refused(eu(CONSOLIDATED), "5")


def test_eu_article_left_out_with_its_title_is_refused():
    titled = CONSOLIDATED.replace('<p class="modref"><a href="#">▼M1</a></p>',
                                  '<div class="eli-title"><p>Tytuł usunięty</p></div>')
    assert "repealed" in refused(eu(titled), "5")


@pytest.mark.parametrize("title", ["Załącznik Nr 1 do ustawy", "Załącznik 1", "ZAŁĄCZNIK III"])
def test_annex_title_ends_the_last_article(title):
    source = pdf([[b("Art. 9."), " Ostatni przepis obowiązujący, także ze zwykłą treścią."],
                  title, "Tabela z załącznika, która nie jest częścią artykułu."])
    assert article(source, "9").text == "Art. 9. Ostatni przepis obowiązujący, także ze zwykłą treścią."


def test_eu_annex_of_a_consolidated_version_has_no_class():
    plain = CONSOLIDATED.replace('<div class="eli-subdivision" id="anx_III">', '<div id="anx_III">')
    assert article(eu(plain), "anx_III").text == "ZAŁĄCZNIK III\nSystemy wysokiego ryzyka & inne"


def test_eu_number_in_two_places_is_refused():  # RF-2
    quoted = '<div class="eli-subdivision" id="art_7"><p>Artykuł 7</p><p>Inny akt.</p></div>'
    source = eu(OFFICIAL_JOURNAL.replace("Sąsiad przed.</p>", f"Sąsiad przed.</p>{quoted}"))
    assert "2 places" in refused(source, "7")


def test_act_without_identifiers_is_refused_with_advice():
    source = eu("<html><body><p>Artykuł 6</p><p>Treść.</p></body></html>")
    assert "raw/" in refused(source, "6")
    with pytest.raises(LawError):
        articles(source)


def test_page_marker_in_the_text_is_neutralised():
    source = eu(OFFICIAL_JOURNAL.replace("Sąsiad po.", "&lt;!-- page: 1 --&gt;"))
    assert "<!--" not in article(source, "7").text
