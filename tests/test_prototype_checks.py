from __future__ import annotations

import json
from pathlib import Path

import pytest

from zavisha_core.prototype import (
    MARKER_ATTR, Screen, check_app, check_markers, check_mock_data, check_screen_map, load_screen_map,
)
from zavisha_core.results import CheckStatus


def _by_id(results, check_id):
    return next(r for r in results if r.check_id == check_id)


def _screen(**kw):
    base = dict(id="home", name="Home", purpose="Start", source="docs/spec.md", assumption=False)
    base.update(kw)
    return Screen(**base)


def test_valid_map_passes(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "spec.md").write_text("x", encoding="utf-8")
    res = check_screen_map([_screen(), _screen(id="cart", source=None, assumption=True)], tmp_path)
    assert {r.check_id for r in res} == {"prototype.screens.ids", "prototype.screens.sources"}
    assert all(r.status is CheckStatus.PASSED for r in res)


def test_screen_without_source_or_assumption_fails(tmp_path):
    res = check_screen_map([_screen(id="orphan", source=None)], tmp_path)
    r = _by_id(res, "prototype.screens.sources")
    assert r.status is CheckStatus.FAILED and "orphan" in r.message


def test_missing_source_path_fails_even_if_assumption(tmp_path):
    res = check_screen_map([_screen(id="ghost", source="docs/nope.md", assumption=True)], tmp_path)
    r = _by_id(res, "prototype.screens.sources")
    assert r.status is CheckStatus.FAILED and "ghost" in r.message and "docs/nope.md" in r.message


def test_duplicate_and_bad_ids_fail(tmp_path):
    res = check_screen_map([_screen(id="a", source=None, assumption=True),
                            _screen(id="a", source=None, assumption=True),
                            _screen(id="Bad_Id", source=None, assumption=True)], tmp_path)
    r = _by_id(res, "prototype.screens.ids")
    assert r.status is CheckStatus.FAILED and "a" in r.message and "Bad_Id" in r.message


def test_html_without_marker_is_named(tmp_path):
    (tmp_path / "good.html").write_text(f"<body {MARKER_ATTR}>x</body>", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "bad.html").write_text("<body>x</body>", encoding="utf-8")
    r = _by_id(check_markers(tmp_path), "prototype.marker")
    assert r.status is CheckStatus.FAILED
    assert "sub/bad.html" in r.message and "good.html" not in r.message


def test_markers_pass(tmp_path):
    (tmp_path / "a.html").write_text(f"<html {MARKER_ATTR}></html>", encoding="utf-8")
    assert _by_id(check_markers(tmp_path), "prototype.marker").status is CheckStatus.PASSED


def test_marker_only_in_a_comment_or_text_fails(tmp_path):
    (tmp_path / "comment.html").write_text(f"<!-- <div {MARKER_ATTR}> --><body>x</body>", encoding="utf-8")
    (tmp_path / "text.html").write_text(f"<body>{MARKER_ATTR}</body>", encoding="utf-8")
    r = _by_id(check_markers(tmp_path), "prototype.marker")
    assert r.status is CheckStatus.FAILED
    assert "comment.html" in r.message and "text.html" in r.message


def test_marker_in_a_tag_after_a_comment_passes(tmp_path):
    (tmp_path / "a.html").write_text(f'<!-- note -->\n<div class="m" {MARKER_ATTR}="true">PROTOTYP</div>',
                                     encoding="utf-8")
    assert _by_id(check_markers(tmp_path), "prototype.marker").status is CheckStatus.PASSED


@pytest.mark.parametrize("html", [
    f'<a title="{MARKER_ATTR}">x</a>',
    f"<script>x='<div {MARKER_ATTR}>'</script>",
])
def test_marker_name_in_an_attribute_value_or_a_script_fails(tmp_path, html):
    (tmp_path / "a.html").write_text(html, encoding="utf-8")
    assert _by_id(check_markers(tmp_path), "prototype.marker").status is CheckStatus.FAILED


@pytest.mark.parametrize("html", [
    f'<div onclick="if(a>b)" {MARKER_ATTR}>x</div>',
    f'<script>s="<!--"</script><div {MARKER_ATTR}>x</div>',
])
def test_marker_after_a_quoted_gt_or_a_comment_opener_in_a_script_passes(tmp_path, html):
    (tmp_path / "a.html").write_text(html, encoding="utf-8")
    assert _by_id(check_markers(tmp_path), "prototype.marker").status is CheckStatus.PASSED


@pytest.mark.parametrize("html", [
    f"<body>x</body><!--\n<div {MARKER_ATTR}>\n-->",
    f"<body>x</body><!-- open\n<p>y</p>\n<div {MARKER_ATTR}>",
])
def test_marker_in_a_multiline_or_unclosed_comment_fails(tmp_path, html):
    (tmp_path / "a.html").write_text(html, encoding="utf-8")
    assert _by_id(check_markers(tmp_path), "prototype.marker").status is CheckStatus.FAILED


def test_badly_encoded_or_malformed_html_does_not_stop_the_check(tmp_path):
    (tmp_path / "bytes.html").write_bytes(b"<p>\xff\xfe</p><div " + MARKER_ATTR.encode() + b">x</div>")
    (tmp_path / "section.html").write_text(f"<div {MARKER_ATTR}>x</div><![bad[x]]><p>y</p>", encoding="utf-8")
    (tmp_path / "unmarked.html").write_text("<![bad[x]]><p>y</p>", encoding="utf-8")
    r = _by_id(check_markers(tmp_path), "prototype.marker")
    assert r.status is CheckStatus.FAILED and "unmarked.html" in r.message
    assert "bytes.html" not in r.message and "section.html" not in r.message


def _data(tmp_path, payload):
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "data" / "users.json").write_text(json.dumps(payload), encoding="utf-8")


def test_real_pesel_in_mock_data_fails_without_value(tmp_path):
    _data(tmp_path, {"pesel": "44051401359"})
    r = _by_id(check_mock_data(tmp_path), "prototype.mock-data")
    assert r.status is CheckStatus.FAILED
    assert "pesel: 1" in r.message and "users.json" in r.message
    assert "44051401359" not in r.message


def test_example_emails_pass(tmp_path):
    _data(tmp_path, {"a": "anna@example.com", "b": "jan@shop.test"})
    assert _by_id(check_mock_data(tmp_path), "prototype.mock-data").status is CheckStatus.PASSED


def test_real_email_and_phone_fail_without_values(tmp_path):
    _data(tmp_path, {"a": "anna.kowalska@gmail.com", "p": "+48 601 234 567"})
    r = _by_id(check_mock_data(tmp_path), "prototype.mock-data")
    assert r.status is CheckStatus.FAILED
    assert "email" in r.message and "phone" in r.message
    assert "gmail" not in r.message and "601" not in r.message


def test_invalid_checksum_number_passes(tmp_path):
    _data(tmp_path, {"n": "44051401350"})
    assert _by_id(check_mock_data(tmp_path), "prototype.mock-data").status is CheckStatus.PASSED


def test_no_data_dir_passes(tmp_path):
    assert _by_id(check_mock_data(tmp_path), "prototype.mock-data").status is CheckStatus.PASSED


def test_load_screen_map_and_missing_key(tmp_path):
    p = tmp_path / "screens.yml"
    p.write_text("screens:\n  - {id: home, name: Home, purpose: Start, source: null, assumption: true}\n",
                 encoding="utf-8")
    assert load_screen_map(p) == [Screen("home", "Home", "Start", None, True)]
    p.write_text("screens:\n  - {id: a, name: A, purpose: P, source: null, assumption: true}\n"
                 "  - {id: b, name: B, assumption: true}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="1"):
        load_screen_map(p)


def test_check_app_runs_all(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / "i.html").write_text(f"<html {MARKER_ATTR}></html>", encoding="utf-8")
    sm = tmp_path / "screens.yml"
    sm.write_text("screens:\n  - {id: home, name: H, purpose: P, source: null, assumption: true}\n",
                  encoding="utf-8")
    res = check_app(app, sm, tmp_path)
    assert {r.check_id for r in res} == {"prototype.screens.ids", "prototype.screens.sources",
                                         "prototype.marker", "prototype.mock-data"}
    assert all(r.status is CheckStatus.PASSED for r in res)


@pytest.mark.parametrize("blank", ["", "   "])
def test_blank_source_is_treated_as_missing(tmp_path, blank):
    r = _by_id(check_screen_map([_screen(id="blank", source=blank)], tmp_path), "prototype.screens.sources")
    assert r.status is CheckStatus.FAILED and "blank" in r.message
    ok = _by_id(check_screen_map([_screen(id="blank", source=blank, assumption=True)], tmp_path),
                "prototype.screens.sources")
    assert ok.status is CheckStatus.PASSED


@pytest.mark.parametrize("value", ['"false"', "1", "null"])
def test_assumption_must_be_a_real_bool(tmp_path, value):
    p = tmp_path / "screens.yml"
    p.write_text("screens:\n  - {id: a, name: A, purpose: P, source: null, assumption: true}\n"
                 f"  - {{id: b, name: B, purpose: P, source: null, assumption: {value}}}\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"screens\[1\].*assumption"):
        load_screen_map(p)
