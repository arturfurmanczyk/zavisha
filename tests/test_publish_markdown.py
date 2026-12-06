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
