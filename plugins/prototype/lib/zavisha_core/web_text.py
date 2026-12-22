"""Turn a downloaded web page into safe Markdown.

beautifulsoup4 is imported inside the function that needs it, so this module loads without it. The tree is walked
with an explicit stack, so deeply nested markup cannot raise RecursionError. The returned text is always
neutralised: page text can never create our ``<!-- page: N -->`` markers.
"""
from __future__ import annotations

import codecs
import re

MIN_TEXT = 200

_DROP = {"script", "style", "noscript", "template", "svg", "iframe", "head", "input", "select", "option",
         "textarea", "datalist", "optgroup"}
_BLOCK = {"p", "div", "section", "article", "header", "footer", "main", "nav", "aside", "blockquote", "address",
          "figure", "figcaption", "dl", "dt", "dd", "hr", "details", "summary", "fieldset", "legend", "body",
          "html", "center", "caption", "form", "menu"}
_HEADINGS = {f"h{i}": i for i in range(1, 7)}
_META_CHARSET = re.compile(rb"""<meta[^>]+?charset\s*=\s*["']?\s*([A-Za-z0-9_.:\-]+)""", re.I)
_ESCAPED_LT = re.compile(r"&(?:lt|LT)(?:;|(?![A-Za-z0-9=]))|&#0*60(?:;|(?![0-9]))|&#[xX]0*3[cC](?:;|(?![0-9A-Fa-f]))")
_LT = "\ue000"  # stands for an escaped "<" while parsing, so visible "&lt;code&gt;" is not taken for a broken tag
_TOUCHING_LINKS = re.compile(r"(</(?:a|button)\s*>)(?=<(?:a|button)\b)", re.I)  # menus separate links by style only
_HIDDEN_STYLE = ("display:none", "visibility:hidden")


def neutralise(text: str) -> str:
    return text.replace("<!--", "&lt;!--")


def has_text(markdown: str) -> bool:
    return sum(1 for c in markdown if not c.isspace()) >= MIN_TEXT


# --- decoding -------------------------------------------------------------------------------------------------

def _try(body: bytes, name: object) -> str | None:
    if not isinstance(name, str):
        return None
    name = name.strip().strip("\"'").strip()
    if not name:
        return None
    try:
        info = codecs.lookup(name)
        if not getattr(info, "_is_text_encoding", True):
            return None
        return body.decode(info.name, errors="strict")
    except Exception:  # unknown codec, non-text codec, undecodable bytes, embedded NUL in name ...
        return None


def _decode(body: bytes, charset: str | None, sniff_meta: bool) -> str:
    text: str | None = None
    if body.startswith(codecs.BOM_UTF8):
        body = body[len(codecs.BOM_UTF8):]
        text = _try(body, "utf-8")
    elif body.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = _try(body, "utf-16")
    if text is None:
        text = _try(body, charset)
    if text is None and sniff_meta:
        for m in _META_CHARSET.finditer(body[:65536]):
            text = _try(body, m.group(1).decode("ascii", "ignore"))
            if text is not None:
                break
    if text is None:
        text = _try(body, "utf-8")
    if text is None:
        text = body.decode("cp1250", errors="replace")
    return text.lstrip("\ufeff").replace("\x00", "")


# --- rendering ------------------------------------------------------------------------------------------------

class _Renderer:
    def __init__(self) -> None:
        self.out: list[tuple[str, str]] = []
        self.cur: list[str] = []
        self.lists: list[list[object]] = []
        self.pending: str | None = None
        self.heading = 0
        self.pre_depth = 0
        self.pre_buf: list[str] = []
        self.tables: list[dict] = []

    # output
    def put(self, kind: str, text: str, plain: str | None = None) -> None:
        if self.tables:
            self._cell_add(re.sub(r"\s+", " ", plain if plain is not None else text).strip())
        else:
            self.out.append((kind, text))

    def _cell_add(self, text: str) -> None:
        if not text:
            return
        t = self.tables[-1]
        if t["cell"] is not None:
            t["cell"].append(text)
        else:
            t["rows"].append([text])

    def flush(self) -> None:
        raw = "".join(self.cur)
        self.cur = []
        lines = [re.sub(r"\s+", " ", ln).strip() for ln in raw.split("\x00")]
        lines = [ln for ln in lines if ln]
        if not lines:
            return
        if self.tables:
            self._cell_add(" ".join(lines))
            return
        depth = len(self.lists)
        if self.heading:
            self.out.append(("h", "#" * self.heading + " " + " ".join(lines)))
        elif depth:
            indent = "  " * (depth - 1)
            first = indent + (self.pending if self.pending else "  ")
            rest = indent + "  "
            self.out.append(("li", "\n".join([first + lines[0]] + [rest + ln for ln in lines[1:]])))
            self.pending = None
        else:
            self.out.append(("p", "\n".join(lines)))

    # tables
    def _close_cell(self) -> None:
        t = self.tables[-1]
        if t["cell"] is not None:
            if t["row"] is None:
                t["row"] = []
            t["row"].append(" ".join(t["cell"]))
            t["cell"] = None

    def _close_row(self) -> None:
        t = self.tables[-1]
        if t["row"] is not None:
            t["rows"].append(t["row"])
            t["row"] = None

    # events
    def text(self, s: str) -> None:
        if self.pre_depth:
            self.pre_buf.append(s.replace("\x00", ""))
        else:
            self.cur.append(s.replace("\x00", ""))

    def enter(self, name: str) -> None:
        if name == "br":
            if self.pre_depth:
                self.pre_buf.append("\n")
            else:
                self.cur.append("\x00")
        elif name in _HEADINGS:
            self.flush()
            self.heading = _HEADINGS[name]
        elif name in ("ul", "ol"):
            self.flush()
            self.lists.append([name == "ol", 0])
        elif name == "li":
            self.flush()
            if self.lists:
                self.lists[-1][1] += 1
                self.pending = f"{self.lists[-1][1]}. " if self.lists[-1][0] else "- "
            else:
                self.pending = "- "
        elif name == "pre":
            self.flush()
            if self.pre_depth == 0:
                self.pre_buf = []
            self.pre_depth += 1
        elif name == "table":
            self.flush()
            self.tables.append({"rows": [], "row": None, "cell": None})
        elif self.tables and name == "tr":
            self.flush()
            self._close_cell()
            self._close_row()
            self.tables[-1]["row"] = []
        elif self.tables and name in ("td", "th"):
            self.flush()
            self._close_cell()
            t = self.tables[-1]
            if t["row"] is None:
                t["row"] = []
            t["cell"] = []
        elif name in _BLOCK:
            self.flush()

    def exit(self, name: str) -> None:
        if name in _HEADINGS:
            self.flush()
            self.heading = 0
        elif name in ("ul", "ol"):
            self.flush()
            if self.lists:
                self.lists.pop()
            self.pending = None
        elif name == "li":
            self.flush()
            self.pending = None
        elif name == "pre":
            if self.pre_depth:
                self.pre_depth -= 1
                if self.pre_depth == 0:
                    plain = "".join(self.pre_buf).replace("\r\n", "\n").replace("\r", "\n")
                    self.pre_buf = []
                    plain = plain.strip("\n")
                    if plain.strip():
                        self.put("pre", "```\n" + plain + "\n```", plain)
        elif name == "table":
            self.flush()
            if self.tables:
                self._close_cell()
                self._close_row()
                rows = self.tables.pop()["rows"]
                if self.tables:
                    self._cell_add(" ".join(c for r in rows for c in r if c))
                else:
                    from .sources import _table
                    md = _table(rows)
                    if md:
                        self.out.append(("table", md))
        elif self.tables and name == "tr":
            self.flush()
            self._close_cell()
            self._close_row()
        elif self.tables and name in ("td", "th"):
            self.flush()
            self._close_cell()
        elif name in _BLOCK:
            self.flush()

    def result(self) -> str:
        self.flush()
        while self.tables:
            self._close_cell()
            self._close_row()
            rows = self.tables.pop()["rows"]
            from .sources import _table
            md = _table(rows)
            if md:
                self.out.append(("table", md))
        parts: list[str] = []
        prev = None
        for kind, text in self.out:
            if prev is not None:
                parts.append("\n" if prev == "li" and kind == "li" else "\n\n")
            parts.append(text)
            prev = kind
        return "".join(parts)


def _hidden(node) -> bool:
    if node.has_attr("hidden"):
        return True
    style = node.get("style")
    if isinstance(style, (list, tuple)):
        style = " ".join(style)
    if isinstance(style, str):
        squeezed = re.sub(r"\s+", "", style.lower())
        return any(h in squeezed for h in _HIDDEN_STYLE)
    return False


def _render_html(html: str) -> str:
    from bs4 import BeautifulSoup, NavigableString, Tag

    html = _TOUCHING_LINKS.sub(r"\1 ", html)
    soup = BeautifulSoup(_ESCAPED_LT.sub(_LT, html.replace(_LT, "")), "html.parser")
    r = _Renderer()
    stack: list[tuple[str | None, object]] = [(None, iter(list(soup.contents)))]
    while stack:
        name, it = stack[-1]
        try:
            node = next(it)  # type: ignore[call-overload]
        except StopIteration:
            stack.pop()
            if name is not None:
                r.exit(name)
            continue
        if isinstance(node, Tag):
            tag = (node.name or "").lower()
            if tag in _DROP or _hidden(node):
                continue
            r.enter(tag)
            stack.append((tag, iter(list(node.contents))))
        elif type(node) is NavigableString:
            # an unterminated start tag (e.g. '<a href="...') arrives as text: cut it off
            r.text(re.sub(r"(?s)<[A-Za-z/!?].*\Z", "", str(node)))
        # comments, doctype, CDATA, processing instructions: dropped
    return r.result().replace(_LT, "<")


def _fallback(html: str) -> str:
    import html as html_lib

    html = re.sub(r"(?is)<(script|style|noscript|template|svg|iframe|head)\b.*?</\1\s*>", " ", html)
    html = re.sub(r"(?s)<!--.*?-->", " ", html)
    html = re.sub(r"(?s)<[A-Za-z/!?][^>]*(?:>|\Z)", " ", html)
    return re.sub(r"[ \t]+", " ", html_lib.unescape(html)).strip()


def to_markdown(body: bytes, content_type: str, charset: str | None) -> str:
    try:
        plain = (content_type or "").strip().lower() == "text/plain"
        text = _decode(bytes(body), charset, sniff_meta=not plain)
        if plain:
            return neutralise(text)
        try:
            md = _render_html(text)
        except Exception:  # includes RecursionError and a missing parser library
            md = _fallback(text)
        return neutralise(md)
    except Exception:
        return ""
