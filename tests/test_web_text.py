import pytest

pytest.importorskip("bs4")

from zavisha_core.web_text import MIN_TEXT, has_text, neutralise, to_markdown  # noqa: E402


def md(html, charset=None, ctype="text/html"):
    body = html if isinstance(html, bytes) else html.encode("utf-8")
    return to_markdown(body, ctype, charset)


def test_headings_paragraphs_nested_lists_and_pre():
    out = md("<h1>Title</h1><p>Para  one</p><h3>Sub</h3>"
             "<ul><li>a<ul><li>b</li></ul></li><li>c</li></ul>"
             "<ol><li>x</li><li>y</li></ol><pre>l1\n  l2</pre>")
    assert "# Title" in out
    assert "### Sub" in out
    assert "Para one" in out
    assert "- a\n  - b\n- c" in out
    assert "1. x\n2. y" in out
    assert "l1\n  l2" in out
    assert "# Title\n\nPara one" in out


def test_table_becomes_markdown_table():
    out = md("<table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>")
    assert "| A | B |" in out
    assert "| --- | --- |" in out
    assert "| 1 | 2 |" in out


def test_link_text_kept_addresses_dropped():
    out = md('<p><a href="https://x.test/?token=SECRET">click</a><img src="https://i.test/a.png" alt="ALT"></p>')
    assert "click" in out
    assert "SECRET" not in out and "x.test" not in out and "i.test" not in out and "ALT" not in out


@pytest.mark.parametrize("fragment", [
    "<script>BAD</script>",
    "<style>BAD</style>",
    "<noscript>BAD</noscript>",
    "<template>BAD</template>",
    "<svg><text>BAD</text></svg>",
    "<iframe>BAD</iframe>",
    "<head><title>BAD</title></head>",
    "<!-- BAD -->",
    "<![CDATA[BAD]]>",
    "<input value='BAD'>",
    "<select><option>BAD</option></select>",
    "<textarea>BAD</textarea>",
    "<div hidden>BAD<b>x</b></div>",
    "<div style='color:red; DISPLAY : None'>BAD</div>",
    "<div style='Visibility:Hidden'>BAD<p>more</p></div>",
])
def test_dropped_elements_and_comments(fragment):
    out = md("<html><body><p>keep</p>" + fragment + "</body></html>")
    assert "BAD" not in out
    assert "keep" in out


def test_aria_hidden_kept():
    assert "shown" in md('<div aria-hidden="true">shown</div>')


def test_page_markers_neutralised():
    for src in ("<p>a <!-- page: 2 --> b</p>", "<p>&lt;!-- page: 2 --&gt;</p>", "<p>&lt;!<b></b>--</p>",
                "<p><span>&lt;!</span><span>--</span> page: 2 --&gt;</p>"):
        assert "<!--" not in md(src)
    assert "<!--" not in md(b"x <!-- page: 2 --> y", ctype="text/plain")
    assert "&lt;!-- page: 2" in md(b"<!-- page: 2 -->", ctype="text/plain")
    assert neutralise("<!--<!--") == "&lt;!--&lt;!--"


def test_charset_header_then_meta_then_utf8_then_fallback():
    text = "Zażółć gęślą jaźń"
    cp = text.encode("cp1250")
    assert text in md(cp, charset="windows-1250")
    # header wrong (cannot decode strictly) -> meta
    meta = b'<meta charset="windows-1250"><p>' + cp + b"</p>"
    assert text in md(meta, charset="utf-8")
    meta2 = b'<meta http-equiv="Content-Type" content="text/html; charset=iso-8859-2"><p>' + text.encode("iso-8859-2")
    assert text in md(meta2)
    # nothing declared -> utf-8
    assert text in md(text.encode("utf-8"))
    assert text in md(b"\xef\xbb\xbf" + text.encode("utf-8"))
    assert "\ufeff" not in md(b"\xef\xbb\xbf" + text.encode("utf-8"))
    # invalid utf-8, nothing declared -> cp1250
    assert text in md(b"<p>" + cp + b"</p>")


def test_polish_windows_1250_and_iso_8859_2():
    text = "Zażółć gęślą jaźń ĄĘŚĆŹŻŁÓŃ"
    assert text in md(text.encode("cp1250"), charset="windows-1250")
    assert text in md(text.encode("iso-8859-2"), charset="iso-8859-2")
    assert text in md(b'<meta charset="iso-8859-2">' + text.encode("iso-8859-2"))


@pytest.mark.parametrize("name", ["rot13", "base64", "nonsense", "", "utf-8\x00", "hex", "zlib"])
def test_unknown_charset_never_raises(name):
    out = md(b"<p>hello \xff\xfe world</p>", charset=name)
    assert "hello" in out
    assert "world" in md(b'<meta charset="%s"><p>world</p>' % name.encode("latin-1", "ignore"))
    assert isinstance(to_markdown(b"\x00\xff\xfe<<>", "text/html", name), str)
    assert isinstance(to_markdown(b"", "text/plain", None), str)


def test_deep_nesting_does_not_raise():
    html = "<div>" * 5000 + "deep inner text" + "</div>" * 5000
    assert "deep inner text" in md(html)


def test_plain_paragraph_is_not_a_heading():
    assert md("<p>just text</p>") == "just text"
    assert md("<h2>T</h2><p>after</p>") == "## T\n\nafter"


def test_inline_tags_inside_table_cell_stay_in_cell():
    out = md("<table><tr><td>a <b>bold</b> c</td><td>d</td></tr></table>")
    assert "| a bold c |" in out or "a bold c" in out
    assert "a bold c" in out
    assert "| bold |" not in out


def test_invalid_input_returns_empty_string():
    assert to_markdown(None, "text/html", None) == ""  # type: ignore[arg-type]


def test_has_text_threshold():
    assert MIN_TEXT == 200
    assert not has_text("a" * 199)
    assert has_text("a" * 200)
    assert not has_text(" ".join("a" * 199) + " " * 50)
    assert not has_text("a " * 99 + "\n\n  ")
    assert has_text("a b\n" * 100)


def test_escaped_angle_brackets_stay_visible_text():
    out = md("<p>Use &lt;code&gt; here, x&#60;y and a&#x3C;b.</p><pre>&lt;div&gt;x&lt;/div&gt;</pre>")
    assert "Use <code> here, x<y and a<b." in out
    assert "<div>x</div>" in out
    assert "<!--" not in md("<p>&lt;!-- page: 9 --&gt;</p>")


def test_unterminated_tag_never_leaks_an_attribute(monkeypatch):
    import zavisha_core.web_text as web_text

    page = '<p>hi &lt;b&gt;</p><a href="https://x.test/?token=SECRET"'
    assert "SECRET" not in md(page)

    def broken(_html):
        raise RecursionError

    monkeypatch.setattr(web_text, "_render_html", broken)
    out = md(page)
    assert "SECRET" not in out and "hi <b>" in out


def test_links_that_touch_in_the_markup_are_separate_words():
    assert "Help Book now" in md('<nav><a href="/h">Help</a><a href="/b">Book now</a></nav>')
    assert "wordy" in md("<p><b>word</b>y</p>")
