"""Published Markdown subset and the read-back comparison.

Both trackers take Markdown directly, so nothing is converted: this module only checks that a body stays
inside the subset a tracker renders faithfully, and compares what was sent with what a tracker returns."""
from __future__ import annotations

import re

SUPPORTED = ("paragraphs", "## headings", "one-level bullet lists", "**bold**", "inline `code`",
             "blank lines between blocks")

_CODE_SPAN = re.compile(r"`[^`\n]*`")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[[^\]]*\]\([^)]*\)")
_AUTOLINK = re.compile(r"<(?:[a-zA-Z][a-zA-Z0-9+.-]*:[^>\s]+|[^>\s@]+@[^>\s]+)>")
_HTML = re.compile(r"</?[A-Za-z][^>]*>|<!--")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$|^\s*\|\s*:?-{3,}:?\s*\|?\s*$")
_BULLET = re.compile(r"^([ \t]*)[*+-][ \t]+")
_ORDERED = re.compile(r"^[ \t]*\d+[.)][ \t]+")
_HEADING = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$")


def unsupported(md: str) -> list[str]:
    """Reasons the Markdown leaves the supported subset (empty when it fits). Order of first appearance."""
    reasons: list[str] = []

    def add(reason: str) -> None:
        if reason not in reasons:
            reasons.append(reason)

    lines = md.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    in_fence = False
    for i, raw in enumerate(lines):
        if raw.lstrip().startswith("```"):
            add("code block")
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        line = _CODE_SPAN.sub("", raw)
        if "|" in line and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            add("table")
        if _IMAGE.search(line):
            add("image")
            line = _IMAGE.sub("", line)
        if _LINK.search(line) or _AUTOLINK.search(line):
            add("link")
            line = _AUTOLINK.sub("", _LINK.sub("", line))
        if _HTML.search(line):
            add("html")
        bullet = _BULLET.match(line)
        if bullet and bullet.group(1):
            add("nested list")
        if _ORDERED.match(line):
            add("ordered list")
        if line.lstrip().startswith(">"):
            add("blockquote")
        heading = _HEADING.match(line)
        if heading and len(heading.group(1)) != 2:
            add("heading level")
    return reasons


def normalize(text: str) -> str:
    """Comparison form: LF, one blank line at most, no trailing spaces, no formatting marks.

    Tolerates the variants a tracker may return for the same subset: bullet markers `*`/`+`/`-`,
    `__bold__`, ATX headings of any level, backslash-escaped punctuation, outer blank lines."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    for line in text.split("\n"):
        heading = _HEADING.match(line)
        if heading:
            line = "## " + heading.group(2)
        else:
            line = _BULLET.sub("- ", line, count=1)
        out.append(line.rstrip())
    text = "\n".join(out)
    text = re.sub(r"(?<!\w)__(.+?)__(?!\w)", r"\1", text)
    text = text.replace("**", "").replace("`", "")
    text = re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip("\n")


def roundtrip_ok(sent_md: str, readback_text: str) -> bool:
    """True when what a tracker returned equals what was sent, up to formatting variants."""
    return normalize(sent_md) == normalize(readback_text)
