"""proto.py brand: values from a foreign page become plain, readable design tokens with the place they were read."""
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from zavisha_core.results import CheckStatus
from zavisha_core.web_address import WebError

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "prototype"
TEMPLATE = PLUGIN / "templates" / "brand.md"
NOW = datetime(2026, 12, 23, tzinfo=timezone.utc)
SITE = "https://client.example/start"

_spec = importlib.util.spec_from_file_location("proto_brand", PLUGIN / "scripts" / "proto_brand.py")
pb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pb)


def write(root, source=SITE, method="browser", **tokens):
    values = {n.replace("_", "-"): {"value": v, "from": "main page"} for n, v in tokens.items()}
    return pb.write_brand(root, json.dumps({"source": source, "method": method, "tokens": values}), TEMPLATE, NOW)


def status(results):
    return {r.check_id.rsplit(".", 1)[1]: r.status for r in results}


def fill_notes(root):
    notes = root / pb.BRAND / "brand.md"
    notes.write_text(notes.read_text(encoding="utf-8").replace(pb.PLACEHOLDER, "None."), encoding="utf-8")


def test_the_tokens_are_the_ones_of_the_starter():
    starter = (PLUGIN / "templates" / "app" / "tokens.css").read_text(encoding="utf-8")
    assert dict(re.findall(r"--([\w-]+): (.+);", starter)) == {n: d for n, (_, d) in pb.TOKENS.items()}


def test_values_become_tokens_css_and_a_record(tmp_path):
    results = write(tmp_path, source=SITE + "?utm=1#top", color_primary="rgb(10, 104, 71)",
                    font_family='"Client Sans", Arial', radius="24px", shadow="rgba(0, 0, 0, 0.2) 0px 2px 4px 0px")
    assert status(results) == {"tokens": CheckStatus.PASSED, "css": CheckStatus.PASSED,
                               "contrast": CheckStatus.PASSED, "notes": CheckStatus.FAILED}
    css = (tmp_path / pb.BRAND / "tokens.css").read_text(encoding="utf-8")
    for line in ("--color-primary: #0a6847;", '--font-family: "Client Sans", Arial, sans-serif;', "--radius: 24px;",
                 "--shadow: 0px 2px 4px 0px rgba(0, 0, 0, 0.2);", "--color-bg: #ffffff;"):
        assert line in css, line
    token = json.loads((tmp_path / pb.BRAND / "tokens.json").read_text(encoding="utf-8"))["color-primary"]
    assert token["$type"] == "color" and token["$value"]["hex"] == "#0a6847" and token["$description"] == "main page"
    notes = (tmp_path / pb.BRAND / "brand.md").read_text(encoding="utf-8")
    assert f"- Source: `{SITE}`\n" in notes and "2026-12-23" in notes
    assert "neutral default used: color-bg, " in notes
    fill_notes(tmp_path)
    assert all(r.status is CheckStatus.PASSED for r in pb.check_brand(tmp_path))


def test_second_call_changes_only_the_named_token_and_keeps_the_notes(tmp_path):
    write(tmp_path, color_primary="#0a6847", radius="2px")
    fill_notes(tmp_path)
    results = write(tmp_path, radius="8px")
    assert all(r.status is CheckStatus.PASSED for r in results)
    css = (tmp_path / pb.BRAND / "tokens.css").read_text(encoding="utf-8")
    assert "--radius: 8px;" in css and "--color-primary: #0a6847;" in css


def test_another_source_starts_again(tmp_path):
    write(tmp_path, color_primary="#0a6847")
    fill_notes(tmp_path)
    write(tmp_path, source="https://other.example/", radius="8px")
    assert "#0a6847" not in (tmp_path / pb.BRAND / "tokens.css").read_text(encoding="utf-8")
    assert pb.PLACEHOLDER in (tmp_path / pb.BRAND / "brand.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("token, value", [
    ("color-primary", "url(https://evil.example/x)"), ("color-primary", "red; } body { display: none"),
    ("color-primary", "rgba(0, 0, 0, 0.5)"), ("color-primary", "rgb(300, 0, 0)"), ("color-primary", None),
    ("font-family", 'x"; } @import url("https://evil.example/x.css")'), ("font-family", "a*/b"), ("font-family", ""),
    ("radius", "50%"), ("radius", "calc(1px + 1px)"), ("space-3", "-4px"), ("font-size-base", "2px"),
    ("line-height", "normal"), ("shadow", "0 0 4px url(x) #000"), ("shadow", "0 0 4000px #000000"), ("radius", True),
])
def test_a_value_that_is_not_plain_is_refused_and_nothing_is_written(tmp_path, token, value):
    with pytest.raises(ValueError) as error:
        write(tmp_path, **{token.replace("-", "_"): value})
    assert token in str(error.value) and "evil" not in str(error.value)
    assert not (tmp_path / pb.BRAND).exists()


@pytest.mark.parametrize("value, css", [
    ("none", "0px 0px 0px 0px rgba(0, 0, 0, 0)"), ("inset 0 1px 2px #000", "inset 0px 1px 2px 0px rgba(0, 0, 0, 1)"),
    ("rgba(0, 0, 0, 0.1) 0px 1px 2px 0px, rgb(1, 2, 3) 0px 9px 9px 0px", "0px 1px 2px 0px rgba(0, 0, 0, 0.1)"),
])
def test_shadows(tmp_path, value, css):
    write(tmp_path, shadow=value)
    assert f"--shadow: {css};" in (tmp_path / pb.BRAND / "tokens.css").read_text(encoding="utf-8")


def test_unreadable_colours_fail_the_contrast_check(tmp_path):
    results = write(tmp_path, color_primary="#ffd500", color_primary_text="#ffffff")
    message = next(r.message for r in results if r.check_id.endswith("contrast"))
    assert "color-primary-text on color-primary is 1.4:1" in message


def test_origin_must_be_a_plain_line_without_personal_data(tmp_path):
    for origin in ("", "a | b", "see ![x](https://evil.example/p.png)", "a\\b", "x https://evil.example", "<!-- generated: end -->", "asked jan@client.pl", None):
        data = {"source": SITE, "method": "browser", "tokens": {"radius": {"value": "2px", "from": origin}}}
        with pytest.raises(ValueError, match="'from'"):
            pb.write_brand(tmp_path, json.dumps(data), TEMPLATE, NOW)


def test_source_must_be_an_address_a_registered_source_or_a_project_file(tmp_path):
    (tmp_path / "raw").mkdir()
    (tmp_path / "raw" / "book.txt").write_text("x", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "book.css").write_text("x", encoding="utf-8")
    (tmp_path / "sources").mkdir()
    (tmp_path / "sources" / "manifest.yml").write_text("sources:\n  - id: S-004\n", encoding="utf-8")
    for source in ("raw/book.txt", "docs/../raw/book.txt", "../x", "S-005", "my memory", "", None):
        with pytest.raises(ValueError):
            write(tmp_path, source=source, method="files", radius="2px")
    with pytest.raises(WebError):
        write(tmp_path, source="https://user:secret@client.example/", radius="2px")
    for source in ("docs/book.css", "S-004", "S-004#page-3"):
        assert write(tmp_path, source=source, method="files", radius="2px")


def test_an_address_cannot_put_markup_into_the_record(tmp_path):
    write(tmp_path, source="https://client.example/![x](https:/evil)`<img/src=x>", radius="2px")
    line = next(x for x in (tmp_path / pb.BRAND / "brand.md").read_text(encoding="utf-8").splitlines() if "Source:" in x)
    assert line == "- Source: `https://client.example/%21%5Bx%5D(https:/evil)%60%3Cimg/src=x%3E`"


def test_many_fonts_and_huge_numbers_do_not_lock_the_files(tmp_path):
    write(tmp_path, font_family=", ".join(f"Font {i}" for i in range(12)))
    write(tmp_path, radius="2px")
    assert "Font 10\", sans-serif;" in (tmp_path / pb.BRAND / "tokens.css").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="radius"):
        write(tmp_path, radius="9" * 350 + "px")


def test_hand_edits_are_seen(tmp_path):
    write(tmp_path, radius="2px")
    sheet = tmp_path / pb.BRAND / "tokens.css"
    sheet.write_text(sheet.read_text(encoding="utf-8") + "@import url(x);", encoding="utf-8")
    assert status(pb.check_brand(tmp_path))["css"] is CheckStatus.FAILED
    path = tmp_path / pb.BRAND / "tokens.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"px"', '"vw"'), encoding="utf-8")
    assert status(pb.check_brand(tmp_path)) == {"tokens": CheckStatus.FAILED}


def test_picture_uses_the_next_browser_and_refuses_a_private_address(tmp_path):
    write(tmp_path, radius="2px")
    calls = []

    def run(command, timeout):
        calls.append(command)
        if command[0] == "good":
            Path(next(a for a in command if a.startswith("--screenshot=")).split("=", 1)[1]).write_bytes(b"png")

    result = pb.take_picture(tmp_path, [Path("silent"), Path("good")], run, lambda host, port: ["93.184.216.34"])
    assert result[0].status is CheckStatus.PASSED and len(calls) == 2 and calls[1][-1] == SITE
    assert (tmp_path / pb.BRAND / "source.png").read_bytes() == b"png"
    assert pb.take_picture(tmp_path, [], run, lambda *a: [])[0].status is CheckStatus.UNVERIFIED
    write(tmp_path, source="http://127.0.0.1/", radius="2px")
    with pytest.raises(WebError):
        pb.take_picture(tmp_path, [Path("good")], run)


def test_cli_writes_and_checks(tmp_path):
    def cli(*args, text=None):
        return subprocess.run([sys.executable, str(PLUGIN / "scripts" / "proto.py"), *args, "--root", str(tmp_path)],
                              input=text, capture_output=True, text=True, encoding="utf-8")
    data = {"source": SITE, "method": "browser", "tokens": {"radius": {"value": "2px", "from": "main button"}}}
    assert cli("brand", "-", text=json.dumps(data)).returncode == 1  # the notes are still empty
    fill_notes(tmp_path)
    assert cli("brand-check").returncode == 0
    broken = cli("brand", "-", text="{")
    assert broken.returncode == 2 and broken.stderr.startswith("error: ")


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_the_page_script_parses_and_only_reads():
    script = PLUGIN / "references" / "read-styles.js"
    assert subprocess.run(["node", "--check", str(script)], capture_output=True).returncode == 0
    text = script.read_text(encoding="utf-8")
    for word in ("fetch(", "XMLHttpRequest", "document.cookie", "localStorage", "innerHTML", "sendBeacon", ".value"):
        assert word not in text, word
    names = set(re.findall(r'set\("([\w-]+)"', text))
    assert names and names <= set(pb.TOKENS)
