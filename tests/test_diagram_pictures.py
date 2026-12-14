"""Picture renderers (draw.io Desktop, mermaid-cli), the diagrams.pictures key and the CLI setup commands."""
from __future__ import annotations

import importlib.util
import os
import stat
import sys
from pathlib import Path

import yaml

from zavisha_core import diagram_pictures as dp
from zavisha_core.config import load_config
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "diagram" / "scripts" / "diagram.py"


def _cli():
    spec = importlib.util.spec_from_file_location("diagram_cli_pictures", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _which(present: dict[str, str]):
    return lambda name: present.get(name)


def _never(_path) -> bool:
    return False


# --- find_renderer --------------------------------------------------------------------------------

def test_find_prefers_drawio_then_mmdc():
    both = _which({"drawio": "/bin/drawio", "mmdc": "/bin/mmdc"})
    r = dp.find_renderer(None, which=both, exists=_never, env={})
    assert (r.name, r.exe) == ("drawio", Path("/bin/drawio"))
    assert dp.find_renderer("auto", which=both, exists=_never, env={}).name == "drawio"
    r = dp.find_renderer("auto", which=_which({"mmdc": "/bin/mmdc"}), exists=_never, env={})
    assert (r.name, r.exe) == ("mmdc", Path("/bin/mmdc"))
    assert dp.find_renderer("auto", which=_which({}), exists=_never, env={}) is None
    mac = "/Applications/draw.io.app/Contents/MacOS/draw.io"
    r = dp.find_renderer("auto", which=_which({"mmdc": "/bin/mmdc"}), exists=lambda p: p.as_posix() == mac, env={})
    assert (r.name, r.exe.as_posix()) == ("drawio", mac)


def test_find_none_when_off():
    both = _which({"draw.io": "/bin/draw.io", "mmdc": "/bin/mmdc"})
    assert dp.find_renderer("off", which=both, exists=lambda p: True, env={"ProgramFiles": "C:/PF"}) is None


def test_find_windows_program_files():
    seen = []
    target = Path("C:/Program Files") / "draw.io" / "draw.io.exe"

    def exists(p):
        seen.append(p)
        return p == target

    r = dp.find_renderer(None, which=_which({}), exists=exists, env={"ProgramFiles": "C:/Program Files"})
    assert (r.name, r.exe) == ("drawio", target)
    local = Path("C:/Users/x/AppData/Local") / "Programs" / "draw.io" / "draw.io.exe"
    r = dp.find_renderer(None, which=_which({}), exists=lambda p: p == local,
                         env={"LOCALAPPDATA": "C:/Users/x/AppData/Local"})
    assert (r.name, r.exe) == ("drawio", local)
    # a candidate whose variable is unset is skipped, never probed as a literal %VAR% path
    dp.find_renderer(None, which=_which({}), exists=lambda p: seen.append(p) or False, env={})
    assert not any("%" in str(p) for p in seen)
    assert "draw.io" in dp.DRAWIO_CANDIDATES and "drawio" in dp.DRAWIO_CANDIDATES


# --- export -----------------------------------------------------------------------------------------

def _stub(tmp_path: Path, name: str, body: str) -> Path:
    """An executable that runs `body` (Python) with the renderer's arguments in sys.argv."""
    script = tmp_path / f"{name}.py"
    script.write_text(body, encoding="utf-8")
    if os.name == "nt":
        exe = tmp_path / f"{name}.cmd"
        exe.write_text(f'@"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    else:
        exe = tmp_path / name
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    return exe


WRITER = """import sys
args = sys.argv[1:]
out = args[args.index("--output") + 1] if "--output" in args else args[args.index("-o") + 1]
open(out, "w", encoding="utf-8").write("picture " + " ".join(args))
"""
FAILER = "import sys\nsys.stderr.write('renderer exploded')\nsys.exit(1)\n"
SILENT = "pass\n"


def test_export_success_and_failure(tmp_path, monkeypatch):
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    src = tmp_path / "d.business.drawio"
    src.write_text("<mxfile/>", encoding="utf-8")
    out = tmp_path / "d.business.png"
    ok = dp.Renderer("drawio", _stub(tmp_path, "drawio", WRITER)).export(src, out)
    assert ok.status is CheckStatus.PASSED, ok
    text = out.read_text(encoding="utf-8")
    assert "--export --format png --output" in text and text.endswith(str(src))
    svg = tmp_path / "d.business.svg"
    assert dp.Renderer("drawio", _stub(tmp_path, "drawio", WRITER)).export(src, svg).status is CheckStatus.PASSED
    assert "--format svg" in svg.read_text(encoding="utf-8")
    mmd = tmp_path / "s.mmd"
    mmd.write_text("flowchart LR\n", encoding="utf-8")
    mout = tmp_path / "s.png"
    r = dp.Renderer("mmdc", _stub(tmp_path, "mmdc", WRITER)).export(mmd, mout)
    assert r.status is CheckStatus.PASSED and mout.read_text(encoding="utf-8").startswith(f"picture -i {mmd} -o")
    bad = dp.Renderer("drawio", _stub(tmp_path, "bad", FAILER)).export(src, tmp_path / "x.png")
    assert bad.status is CheckStatus.UNVERIFIED and "1" in bad.message and "exploded" in bad.message
    # exit 0 without a picture (and a stale picture from an earlier run does not count)
    stale = tmp_path / "stale.png"
    stale.write_bytes(b"old")
    silent = dp.Renderer("drawio", _stub(tmp_path, "silent", SILENT)).export(src, stale)
    assert silent.status is CheckStatus.UNVERIFIED and not stale.exists()
    missing = dp.Renderer("drawio", tmp_path / "nope.exe").export(src, tmp_path / "y.png")
    assert missing.status is CheckStatus.UNVERIFIED


def test_export_timeout_is_unverified(tmp_path, monkeypatch):
    import subprocess

    def slow(cmd, *, timeout, **kw):
        assert timeout == dp.EXPORT_TIMEOUT_S == 60
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(dp, "run_bounded", slow)
    r = dp.Renderer("drawio", Path("/bin/drawio")).export(tmp_path / "a.drawio", tmp_path / "a.png")
    assert r.status is CheckStatus.UNVERIFIED and "60" in r.message


# --- set_pictures -----------------------------------------------------------------------------------

CONFIG = ("# project settings\r\nlanguage: pl   # content\r\nprivacy:\r\n  level: \"off\"\r\n\r\n"
          "publish:\r\n  target: none\r\n")


def _config(root: Path, text: str) -> Path:
    (root / ".zavisha").mkdir(parents=True, exist_ok=True)
    path = root / ".zavisha" / "config.yml"
    path.write_bytes(text.encode("utf-8"))
    return path


def test_set_pictures_keeps_other_config_bytes(tmp_path):
    path = _config(tmp_path, CONFIG)
    results = dp.set_pictures(tmp_path, "auto")
    assert [r.status for r in results] == [CheckStatus.PASSED], results
    after = path.read_bytes().decode("utf-8")
    assert after.startswith(CONFIG) and after[len(CONFIG):] == "diagrams:\r\n  pictures: auto\r\n"
    assert load_config(tmp_path).diagram_pictures == "auto"
    # an existing key is replaced in place, the rest stays byte for byte
    assert dp.set_pictures(tmp_path, "off")[0].status is CheckStatus.PASSED
    again = path.read_bytes().decode("utf-8")
    assert again == CONFIG + "diagrams:\r\n  pictures: \"off\"\r\n"
    assert load_config(tmp_path).diagram_pictures == "off"
    # a diagrams block in the middle, without pictures: the line is inserted into it
    middle = "language: en\ndiagrams:\n  # pictures go here\nvtr: true\n"
    _config(tmp_path, middle)
    assert dp.set_pictures(tmp_path, "auto")[0].status is CheckStatus.PASSED
    assert path.read_text(encoding="utf-8") == "language: en\ndiagrams:\n  # pictures go here\n  pictures: auto\nvtr: true\n"
    # no trailing newline at the end of the file
    _config(tmp_path, "language: en")
    assert dp.set_pictures(tmp_path, "off")[0].status is CheckStatus.PASSED
    assert path.read_text(encoding="utf-8") == "language: en\ndiagrams:\n  pictures: \"off\"\n"
    # a bare off written by hand reads as off, not as false
    _config(tmp_path, "diagrams:\n  pictures: off\n")
    assert load_config(tmp_path).diagram_pictures == "off"


def test_set_pictures_rejects_bad_value(tmp_path):
    path = _config(tmp_path, CONFIG)
    r = dp.set_pictures(tmp_path, "always")
    assert r[0].status is CheckStatus.FAILED and "always" in r[0].message
    assert path.read_bytes().decode("utf-8") == CONFIG
    # a flow-style block is not edited
    _config(tmp_path, "diagrams: {pictures: auto}\n")
    assert dp.set_pictures(tmp_path, "off")[0].status is CheckStatus.FAILED
    assert path.read_text(encoding="utf-8") == "diagrams: {pictures: auto}\n"
    # an unknown key next to pictures fails the schema: nothing is written
    _config(tmp_path, "diagrams:\n  colour: red\n")
    r = dp.set_pictures(tmp_path, "auto")
    assert r[0].status is CheckStatus.FAILED and "colour" in r[0].message
    assert path.read_text(encoding="utf-8") == "diagrams:\n  colour: red\n"
    # no config at all: refused, nothing created
    other = tmp_path / "other"
    other.mkdir()
    r = dp.set_pictures(other, "auto")
    assert r[0].status is CheckStatus.FAILED and "/zavisha:init" in r[0].message
    assert not (other / ".zavisha").exists()


def test_set_pictures_keeps_a_leading_bom(tmp_path):
    path = _config(tmp_path, "﻿language: en\ndiagrams:\n  pictures: auto\n")
    assert dp.set_pictures(tmp_path, "off")[0].status is CheckStatus.PASSED
    assert path.read_bytes().decode("utf-8") == "﻿language: en\ndiagrams:\n  pictures: \"off\"\n"
    first = _config(tmp_path, "﻿diagrams:\n  pictures: off\n")  # the BOM sits on the diagrams line itself
    assert dp.set_pictures(tmp_path, "auto")[0].status is CheckStatus.PASSED
    assert first.read_bytes().decode("utf-8") == "﻿diagrams:\n  pictures: auto\n"
    assert load_config(tmp_path).diagram_pictures == "auto"


def test_set_pictures_refuses_a_quoted_diagrams_key(tmp_path):
    for text in ('"diagrams":\n  pictures: auto\n', "'diagrams':\n  pictures: auto\n"):
        path = _config(tmp_path, text)
        r = dp.set_pictures(tmp_path, "off")
        assert r[0].status is CheckStatus.FAILED and "nothing written" in r[0].message, text
        assert path.read_text(encoding="utf-8") == text


def test_set_pictures_non_utf8_config_is_failed(tmp_path):
    path = _config(tmp_path, "")
    path.write_bytes("language: pl  # zażółć\n".encode("cp1250"))
    r = dp.set_pictures(tmp_path, "auto")
    assert r[0].status is CheckStatus.FAILED and "UTF-8" in r[0].message
    assert path.read_bytes() == "language: pl  # zażółć\n".encode("cp1250")


# --- report (shared by the renderers command and doctor) ---------------------------------------------

def test_pictures_check_states():
    drawio = dp.Renderer("drawio", Path("/x/draw.io"))
    mmdc = dp.Renderer("mmdc", Path("/x/mmdc"))
    assert dp.pictures_check("auto", drawio, "c").status is CheckStatus.PASSED
    assert "draw.io Desktop" in dp.pictures_check("auto", drawio, "c").message
    assert "mermaid-cli" in dp.pictures_check("auto", mmdc, "c").message
    assert dp.pictures_check("off", None, "c").status is CheckStatus.SKIPPED
    for pictures, renderer in ((None, drawio), ("auto", None), (None, None)):
        r = dp.pictures_check(pictures, renderer, "c")
        assert r.status is CheckStatus.UNVERIFIED and "run /diagram:setup" in r.message, (pictures, renderer)


def test_renderer_report_lists_both():
    rows = {r.check_id: r for r in dp.renderer_report(
        "auto", which=_which({"mmdc": "/bin/mmdc"}), exists=_never, env={})}
    assert rows["diagram.renderer.drawio"].status is CheckStatus.SKIPPED
    assert rows["diagram.renderer.mmdc"].status is CheckStatus.PASSED
    assert rows["diagram.pictures"].status is CheckStatus.PASSED
    rows = {r.check_id: r for r in dp.renderer_report(None, which=_which({}), exists=_never, env={})}
    assert rows["diagram.pictures"].status is CheckStatus.UNVERIFIED


# --- CLI --------------------------------------------------------------------------------------------

def test_cli_setup_and_renderers(tmp_path, capsys, monkeypatch):
    cli = _cli()
    _config(tmp_path, "language: en\n")
    assert cli.main(["setup", "--pictures", "off", "--root", str(tmp_path)]) == 0
    assert yaml.safe_load((tmp_path / ".zavisha" / "config.yml").read_text(encoding="utf-8")) == {
        "language": "en", "diagrams": {"pictures": "off"}}
    assert cli.main(["setup", "--pictures", "auto", "--root", str(tmp_path / "none")]) == 1
    capsys.readouterr()
    seen = []
    monkeypatch.setattr(cli, "renderer_report", lambda pictures: seen.append(pictures) or dp.renderer_report(
        "auto", which=_which({"drawio": "/x/drawio"}), exists=_never, env={}))
    assert cli.main(["renderers", "--root", str(tmp_path)]) == 0
    assert seen == ["off"] and "/x/drawio" in capsys.readouterr().out.replace("\\", "/")
    monkeypatch.setattr(cli, "renderer_report", lambda pictures: dp.renderer_report(
        None, which=_which({}), exists=_never, env={}))
    assert cli.main(["renderers", "--root", str(tmp_path)]) == 2
    assert "/diagram:setup" in capsys.readouterr().out


def test_cli_render_uses_config_pictures(tmp_path, monkeypatch):
    cli = _cli()
    seen = []
    monkeypatch.setattr(cli, "find_renderer", lambda pictures: seen.append(pictures))
    monkeypatch.setattr(cli, "render", lambda path, root, renderer, force=False: [])
    cli.main(["render", "x.md", "--root", str(tmp_path)])
    _config(tmp_path, "diagrams:\n  pictures: off\n")
    cli.main(["render", "x.md", "--root", str(tmp_path)])
    assert seen == [None, "off"]


# --- the diagrams.sections key ----------------------------------------------------------------------

def test_set_sections_keeps_other_lines(tmp_path):
    text = "# settings\nlanguage: en   # content\ndiagrams:\n  # how pictures are made\n  pictures: auto\nvtr: true\n"
    path = _config(tmp_path, text)
    results = dp.set_sections(tmp_path, "required")
    assert [r.status for r in results] == [CheckStatus.PASSED], results
    assert "diagrams.sections is required" in results[0].message
    assert path.read_text(encoding="utf-8") == text.replace("  pictures: auto\n", "  pictures: auto\n  sections: required\n")
    assert dp.set_sections(tmp_path, "off")[0].status is CheckStatus.PASSED  # replaced in place, quoted
    assert path.read_text(encoding="utf-8").count('  sections: "off"\n') == 1
    assert load_config(tmp_path).diagram_sections == "off"
    assert load_config(tmp_path).diagram_pictures == "auto"
    # no diagrams block yet: appended; bad value and missing config are refused
    other = _config(tmp_path / "b", "language: en\n")
    assert dp.set_sections(tmp_path / "b", "suggested")[0].status is CheckStatus.PASSED
    assert other.read_text(encoding="utf-8") == "language: en\ndiagrams:\n  sections: suggested\n"
    assert dp.set_sections(tmp_path / "b", "always")[0].status is CheckStatus.FAILED
    assert dp.set_sections(tmp_path / "none", "off")[0].status is CheckStatus.FAILED
    assert dp.SECTIONS_VALUES == ("required", "suggested", "off")


def test_cli_setup_sections(tmp_path, capsys):
    cli = _cli()
    _config(tmp_path, "language: en\n")
    assert cli.main(["setup", "--sections", "required", "--root", str(tmp_path)]) == 0
    assert yaml.safe_load((tmp_path / ".zavisha" / "config.yml").read_text(encoding="utf-8")) == {
        "language": "en", "diagrams": {"sections": "required"}}
    assert cli.main(["setup", "--pictures", "off", "--sections", "off", "--root", str(tmp_path)]) == 0
    assert load_config(tmp_path).diagram_pictures == "off" and load_config(tmp_path).diagram_sections == "off"
    capsys.readouterr()


# A renderer that, like draw.io Desktop, resolves its paths against its own working directory: it fails when the
# input does not exist from there.
STRICT = """import os, sys
args = sys.argv[1:]
src = args[-1] if "--output" in args else args[args.index("-i") + 1]
out = args[args.index("--output") + 1] if "--output" in args else args[args.index("-o") + 1]
if not os.path.exists(src):
    sys.stderr.write("Error: input file/directory not found: " + src)
    sys.exit(1)
open(out, "w", encoding="utf-8").write("picture")
"""


def test_export_with_paths_relative_to_another_directory(tmp_path, monkeypatch):
    """Host rendering passes paths relative to the project root; the renderer runs in the file's folder."""
    folder = tmp_path / "knowledge" / "analysis"
    folder.mkdir(parents=True)
    (folder / "PROC-001.drawio").write_text("<mxfile/>", encoding="utf-8")
    exe = _stub(tmp_path, "drawio", STRICT)
    monkeypatch.chdir(tmp_path)
    src, out = Path("knowledge/analysis/PROC-001.drawio"), Path("knowledge/analysis/PROC-001.png")
    r = dp.Renderer("drawio", exe).export(src, out)
    assert r.status is CheckStatus.PASSED, r
    assert (folder / "PROC-001.png").read_text(encoding="utf-8") == "picture"


def test_host_render_with_relative_paths_writes_pictures(tmp_path, monkeypatch):
    """A process model drawn with a renderer found and the project root as the working directory gets both pictures."""
    import test_diagram_host as tp
    from zavisha_core import diagram_host as dh
    model = tp._model(tmp_path)
    exe = _stub(tmp_path, "drawio", STRICT)
    monkeypatch.setattr(dh, "_renderer", lambda root: dp.Renderer("drawio", exe))
    monkeypatch.chdir(tmp_path)
    results = dh.render_host(model.relative_to(tmp_path), Path("."))
    pictures = [r for r in results if r.check_id == "diagram.picture"]
    assert pictures and all(r.status is CheckStatus.PASSED for r in pictures), results
    for ext in ("png", "svg"):
        assert (model.parent / f"PROC-001.{ext}").read_text(encoding="utf-8") == "picture"
