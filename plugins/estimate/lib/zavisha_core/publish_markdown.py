"""Published Markdown subset and the read-back comparison.

Both trackers take Markdown directly, so nothing is converted: this module only checks that a body stays
inside the subset a tracker renders faithfully, and compares what was sent with what a tracker returns."""
from __future__ import annotations

import re

SUPPORTED = ("paragraphs", "## headings", "one-level bullet lists", "**bold**", "inline `code`",
             "blank lines between blocks")

_ESCAPE = re.compile(r"\\[!-/:-@\[-`{-~]")
_CODE_SPAN = re.compile(r"`[^`\n]*`")
_BOLD = re.compile(r"\*\*[^*\n]+?\*\*")
_IMAGE = re.compile(r"!\[")
_LINK = re.compile(r"\[[^\]]*\]\(|\]\[|^\s*\[[^\]]+\]:")
_AUTOLINK = re.compile(r"<(?:[a-zA-Z][a-zA-Z0-9+.-]*:[^>\s]+|[^>\s@]+@[^>\s]+)>")
_BARE_URL = re.compile(r"(?<![A-Za-z0-9])(?:https?://|www\.)", re.IGNORECASE)
_HTML = re.compile(r"<[?!A-Za-z/]")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|mailto:", re.IGNORECASE)
_ENTITY = re.compile(r"&(?:[A-Za-z][A-Za-z0-9]*|#\d+|#[xX][0-9a-fA-F]+);")
_BLOCK_START = re.compile(r"^(?:([-+*])(?:[ 	]|$)|#{1,6}(?:[ 	]|$)|```|~~~|\||>|\d+[.)](?:[ 	]|$)|\[[ xX]\](?:[ 	]|$))")
_EMPHASIS_STAR = re.compile(r"(?<!\s)\*|\*(?!\s)")  # a star touching a non-space; a lone " * " is literal
_EMPHASIS_UNDERSCORE = re.compile(r"(?<![^\W_])_|_(?![^\W_])")  # not between two letters/digits
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_RULE = re.compile(r"^ {0,3}([-*_])(?: *\1){2,} *$")
_SETEXT = re.compile(r"^ {0,3}(?:=+|-{1,2}) *$")
_BULLET = re.compile(r"^([ \t]*)[*+-][ \t]+")
_FLAT_BULLET = re.compile(r"^-([ \t]+)(.*)$")
_ORDERED = re.compile(r"^[ \t]*\d+[.)](?:[ \t]|$)")
_TASK = re.compile(r"^\[[ xX]\](?:[ \t]|$)")
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")


def _inline_reasons(text: str) -> list[str]:
    """Reasons for one line of inline content (bold and code spans are the only marks allowed)."""
    found: list[str] = []
    text = _CODE_SPAN.sub("", _ESCAPE.sub("", text))
    if _IMAGE.search(text):
        found.append("image")
    if (_LINK.search(text) or _AUTOLINK.search(text) or _BARE_URL.search(text)
            or _EMAIL.search(_AUTOLINK.sub("", text))):
        found.append("link")
    if _HTML.search(_AUTOLINK.sub("", text)):
        found.append("html")
    if _ENTITY.search(text):
        found.append("html entity")
    if "~~" in text:
        found.append("strikethrough")
    text = _BOLD.sub("", text)
    if _EMPHASIS_STAR.search(text) or _EMPHASIS_UNDERSCORE.search(text):
        found.append("emphasis")
    return found


def _bullet_content_reasons(content: str) -> list[str]:
    """Reasons for the text after a flat `- `: a block marker there is a block, never plain inline text."""
    m = _BLOCK_START.match(content)
    if not m:
        return _inline_reasons(content)
    if m.group(1):
        return ["nested list"]
    if content.startswith("#"):
        return ["heading level"]
    if content.startswith(("```", "~~~")):
        return ["code block"]
    if content.startswith("|"):
        return ["table"]
    if content.startswith(">"):
        return ["blockquote"]
    if content.startswith("["):
        return ["task list"]
    return ["ordered list"]


def unsupported(md: str) -> list[str]:
    """Reasons the Markdown leaves the supported subset (empty when it fits), in order of first appearance.

    A whitelist: every line must be blank, a `## ` heading, a flat `- ` bullet or a paragraph, and inline
    marks are limited to `**bold**` and `code`. Anything else gives a reason; an unclassified line gives
    "unknown construct"."""
    reasons: list[str] = []

    def add(*new: str) -> None:
        for reason in new:
            if reason not in reasons:
                reasons.append(reason)

    lines = md.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        prev = lines[i - 1] if i else ""
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            add("code block")
            continue
        bare = _ESCAPE.sub("", stripped)
        if (bare.startswith("|") or bare.endswith("|") or (_TABLE_SEP.match(bare) and "|" in bare)
                or ("|" in line and "|" in nxt and _TABLE_SEP.match(nxt))):
            add("table")
            continue
        if i + 1 < len(lines) and (line.endswith("  ") or line.endswith("\\")):
            add("hard break")
        bullet = _BULLET.match(line)
        if bullet and bullet.group(1):
            add("nested list")
            continue
        if line[0] in " \t":
            add("indented code" if line.startswith("\t") or len(line) - len(line.lstrip(" ")) >= 4
                else "unknown construct")
            continue
        if _RULE.match(line):
            add("rule")
            if prev.strip() and not _BULLET.match(prev) and not _HEADING.match(prev):
                add("setext heading")
            continue
        if _SETEXT.match(line):
            if prev.strip() and not _BULLET.match(prev):
                add("setext heading")
            else:
                add("unknown construct")
            continue
        if _ORDERED.match(line):
            add("ordered list")
            continue
        if line.startswith(">"):
            add("blockquote")
            continue
        heading = _HEADING.match(line)
        if heading:
            if len(heading.group(1)) != 2:
                add("heading level")
            add(*_inline_reasons(heading.group(2)))
            continue
        flat = _FLAT_BULLET.match(line)
        if flat:
            gap, content = flat.group(1), flat.group(2)
            if gap != " ":
                columns = len(gap.replace("	", "    "))
                add("code block" if "	" in gap or columns >= 5 else "unknown construct")
            elif not content.strip():
                add("unknown construct")
            else:
                add(*_bullet_content_reasons(content))
            continue
        if bullet or stripped == "-":
            add("unknown construct")  # `*` / `+` markers or an empty item
            continue
        add(*_inline_reasons(line))
    return reasons


def normalize(text: str) -> str:
    """Comparison form: LF, one blank line at most, no trailing spaces, no formatting marks.

    Tolerates the variants a tracker may return for the same subset: bullet markers `*`/`+`/`-`,
    `__bold__`, ATX headings of any level (closing hashes only after whitespace), backslash-escaped punctuation, outer
    blank lines. Leading indentation is kept, so a nested list never equals a flat one."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    for line in text.split("\n"):
        heading = _HEADING.match(line)
        if heading:
            line = "## " + heading.group(2)
        else:
            line = _BULLET.sub(lambda m: m.group(1) + "- ", line, count=1)
        out.append(line.rstrip())
    text = "\n".join(out)
    # A tracker autolink of plain text that looks like a domain (`orders.md` -> `[orders.md](http://orders.md)`,
    # seen live in ClickUp) is the same text; only a link whose target is exactly its own text is folded.
    text = re.sub(r"\[([^\]\n]+)\]\(https?://\1/?\)", r"\1", text)
    text = re.sub(r"(?<!\w)__(.+?)__(?!\w)", r"\1", text)
    text = text.replace("**", "").replace("`", "")
    text = re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip("\n")


def roundtrip_ok(sent_md: str, readback_text: str) -> bool:
    """True when what a tracker returned equals what was sent, up to formatting variants."""
    return normalize(sent_md) == normalize(readback_text)
