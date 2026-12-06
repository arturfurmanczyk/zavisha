"""Published Markdown subset check and the read-back comparison (no ADF: both trackers take Markdown)."""
from pathlib import Path
import shutil

import pytest

from zavisha_core import publish_markdown as pm
from zavisha_core import publish_units as pu

REPO = Path(__file__).resolve().parents[1]
I18N = REPO / "core" / "zavisha_core" / "i18n"
FIXTURE = REPO / "tests" / "fixtures" / "publish" / "project"


@pytest.mark.parametrize("md, reason", [
    ("text <b>x</b> more", "html"),
    ("![a](b.png)", "image"),
    ("| a | b |\n|---|---|\n| 1 | 2 |\n", "table"),
    ("- one\n  - nested\n", "nested list"),
    ("see [x](http://y)", "link"),
    ("see <http://y>", "link"),
])
def test_unsupported_markdown_blocks(md, reason):
    assert reason in pm.unsupported(md)


@pytest.mark.parametrize("md, reason", [
    ("an *italic* word", "emphasis"),
    ("an _italic_ word", "emphasis"),
    ("a __bold__ word", "emphasis"),
    ("a ~~struck~~ word", "strikethrough"),
    ("Title\n=====\n", "setext heading"),
    ("Title\n-----\n", "setext heading"),
    ("para\n\n---\n\npara", "rule"),
    ("***", "rule"),
    ("para\n\n    indented code\n", "indented code"),
    ("~~~\ncode\n~~~", "code block"),
    ("```\ncode\n```", "code block"),
    ("see [x][1]\n\n[1]: http://y", "link"),
    ("[1]: http://y", "link"),
    ("go to https://y.example now", "link"),
    ("go to www.example.com now", "link"),
    ("- [ ] todo", "task list"),
    ("- [x] done", "task list"),
    ("- > quoted", "blockquote"),
    ("> quoted", "blockquote"),
    ("1. one\n2. two", "ordered list"),
    ("### Third level", "heading level"),
    ("# First level", "heading level"),
    ("a | b\n--|--\n1 | 2", "table"),
    ("* star bullet", "unknown construct"),
    ("-", "unknown construct"),
    ("  stray indent", "unknown construct"),
])
def test_whitelist_blocks_everything_else(md, reason):
    assert reason in pm.unsupported(md)


@pytest.mark.parametrize("md, reason", [
    ("- -", "nested list"),
    ("- +", "nested list"),
    ("- *", "nested list"),
    ("-     code", "code block"),
    ("-	code", "code block"),
    ("-  two spaces", "unknown construct"),
    ("-    four spaces", "unknown construct"),
    ("- ", "unknown construct"),
    ("- - a", "nested list"),
    ("- + a", "nested list"),
    ("- * a", "nested list"),
    ("- # x", "heading level"),
    ("- ## x", "heading level"),
    ("- ~~~", "code block"),
    ("- ```", "code block"),
    ("- | a |", "table"),
    ("- > q", "blockquote"),
    ("- 1. x", "ordered list"),
    ("- 1) x", "ordered list"),
    ("a\n|-|\n|b|", "table"),
    ("|-|", "table"),
    ("| b |", "table"),
    ("ends with |", "table"),
    ("write to me@example.com now", "link"),
    ("mailto:me@example.com", "link"),
    ("<?php x ?>", "html"),
    ("a <!doctype> b", "html"),
    ("a <span> b", "html"),
    ("line one  \nline two", "hard break"),
    ("line one\\\nline two", "hard break"),
    ("a &copy; b", "html entity"),
    ("a &#169; b", "html entity"),
    ("a &#xA9; b", "html entity"),
])
def test_whitelist_closes_known_gaps(md, reason):
    assert reason in pm.unsupported(md)


@pytest.mark.parametrize("md", [
    "Tom & Jerry",
    "a | b in the middle",
    "- a\n- b",
    "x <3 y",
    "ends with a backslash\\",
    "a `&copy;` and `<b>` literally",
])
def test_whitelist_keeps_these_clean(md):
    assert pm.unsupported(md) == []


@pytest.mark.parametrize("md", [
    "use snake_case here",
    "see orders_v2.md for details",
    "**Source:** orders_v2.md (US-001, S-001)",
    r"a literal \*star\* and \_under\_",
    "5 * 3 = 15",
    "## Acceptance criteria\n\n- **AC-1** **Given** a `cart_v2` **When** pay\n- two",
])
def test_whitelist_allows_the_subset(md):
    assert pm.unsupported(md) == []


def test_literal_pipe_is_not_a_table():
    assert pm.unsupported("Use a | b as a separator.\n\n**Source:** a.md (US-1)\n") == []


def test_inline_code_hides_markup():
    assert pm.unsupported("Write `<b>` and `[x](y)` literally.") == []


def test_supported_subset_is_clean(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(FIXTURE, root)
    units, _ = pu.load_units(root, "en", I18N)
    assert units
    for unit in units:
        assert pm.unsupported(unit.body) == [], unit.id


def test_normalize_ignores_formatting_marks():
    assert pm.normalize("**Given** a `cart`  \r\n\r\n\r\n\r\nis full  \n") == "Given a cart\n\nis full"


SENT = ("**As a** buyer, **I want** x.\n\n**Priority:** Must\n\n## Acceptance criteria\n\n"
        "- **AC-1** **Given** a `cart` **When** pay **Then** done\n- **AC-2** second\n\n"
        "**Source:** orders.md (US-001, S-001)\n")


def test_roundtrip_ok_accepts_tracker_variants():
    variants = [
        SENT.replace("- **AC", "* **AC"),
        SENT.replace("- **AC", "+ **AC"),
        SENT.replace("**As a**", "__As a__"),
        SENT.replace("\n", "\r\n"),
        SENT.replace("\n\n", "\n\n\n\n"),
        "\n\n" + SENT + "\n\n",
        SENT.replace("## Acceptance", "### Acceptance"),
        SENT.replace("I want** x.", "I want** x\\."),
        SENT.replace("S-001", "S\\-001"),
    ]
    for v in variants:
        assert pm.roundtrip_ok(SENT, v), v
    assert pm.roundtrip_ok(SENT, SENT)


@pytest.mark.parametrize("changed", [
    SENT.replace("- **AC-2** second\n", ""),
    SENT.replace("pay", "refund"),
    SENT.replace("## Acceptance criteria\n\n", ""),
])
def test_roundtrip_ok_rejects_changed_content(changed):
    assert not pm.roundtrip_ok(SENT, changed)


def test_normalize_folds_a_tracker_autolink():
    # live ClickUp (Task 13): a file name that looks like a domain comes back as a link to itself
    assert pm.roundtrip_ok("**Source:** orders.md (US-001)",
                           "**Source:** [orders.md](http://orders.md) (US-001)")
    assert pm.roundtrip_ok("see example.com", "see [example.com](https://example.com/)")
    # a real link with other text or another target is a change, never folded
    assert not pm.roundtrip_ok("**Source:** orders.md", "**Source:** [orders.md](http://evil.example)")
    assert not pm.roundtrip_ok("orders.md", "[orders](http://orders.md)")


def test_normalize_keeps_a_real_trailing_hash():
    assert not pm.roundtrip_ok("## Learn C#", "## Learn C")
    assert pm.roundtrip_ok("## Learn C#", "## Learn C#")
    assert pm.roundtrip_ok("## Title", "## Title ##")
    assert pm.roundtrip_ok("## Title", "### Title")


def test_roundtrip_rejects_flat_versus_nested_list():
    assert not pm.roundtrip_ok("- a\n- b\n", "- a\n  - b\n")
    assert not pm.roundtrip_ok("- a\n- b\n", "  - a\n  - b\n")
