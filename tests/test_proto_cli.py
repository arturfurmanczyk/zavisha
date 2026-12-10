"""proto.py: new, check and serve. The script runs as a subprocess under the test interpreter; serve is only
exercised up to its refusals (it never starts a long-running server here), the bind itself through make_server."""
import importlib.util
import socket
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "prototype" / "scripts" / "proto.py"
MARKED = '<html data-zavisha-prototype="true"><body>PROTOTYPE</body></html>'
SCREENS = """screens:
  - id: home
    name: Home
    purpose: Start page
    source: null
    assumption: true
"""

_spec = importlib.util.spec_from_file_location("proto_script", SCRIPT)
proto = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(proto)


def run(*args, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True,
                          encoding="utf-8", cwd=cwd, timeout=60)


def make_app(root: Path, html: str = MARKED) -> Path:
    app = root / "app"
    app.mkdir()
    (app / "index.html").write_text(html, encoding="utf-8")
    return app


def test_new_creates_explore_record(tmp_path):
    done = run("new", "Order export prototype", "--root", tmp_path)
    assert done.returncode == 0, done.stderr
    directory = Path(done.stdout.strip())
    assert directory.parent == tmp_path / ".zavisha" / "changes"
    assert "explore" in (directory / "change.md").read_text(encoding="utf-8")


def test_new_rejects_title_without_letters(tmp_path):
    done = run("new", "---", "--root", tmp_path)
    assert done.returncode == 2 and "error" in done.stderr


def test_check_exit_codes(tmp_path):
    app = make_app(tmp_path)
    screens = tmp_path / "screens.yml"
    screens.write_text(SCREENS, encoding="utf-8")
    ok = run("check", app, "--screens", screens, "--root", tmp_path)
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert "prototype.marker" in ok.stdout
    (app / "bad.html").write_text("<html></html>", encoding="utf-8")
    failed = run("check", app, "--screens", screens, "--root", tmp_path)
    assert failed.returncode == 1 and "bad.html" in failed.stdout
    missing = run("check", app, "--screens", tmp_path / "nope.yml", "--root", tmp_path)
    assert missing.returncode == 2 and missing.stderr.startswith("error:")


def test_check_malformed_screens_is_error(tmp_path):
    app = make_app(tmp_path)
    screens = tmp_path / "screens.yml"
    screens.write_text("screens: [", encoding="utf-8")
    done = run("check", app, "--screens", screens, "--root", tmp_path)
    assert done.returncode == 2 and done.stderr.startswith("error:")


def test_serve_refuses_outside_root(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "index.html").write_text(MARKED, encoding="utf-8")
    done = run("serve", outside, "--root", root)
    assert done.returncode == 2 and "outside the project root" in done.stderr


def test_serve_refuses_relative_escape(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (tmp_path / "elsewhere").mkdir()
    done = run("serve", "../elsewhere", "--root", root)
    assert done.returncode == 2 and "outside the project root" in done.stderr


def test_serve_refuses_without_marker(tmp_path):
    app = make_app(tmp_path, "<html></html>")
    done = run("serve", app, "--root", tmp_path)
    assert done.returncode == 2
    assert "refusing to serve" in done.stderr and "prototype.marker" in done.stderr


def test_serve_busy_port_message(tmp_path):
    app = make_app(tmp_path)
    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen()
        port = blocker.getsockname()[1]
        done = run("serve", app, "--port", port, "--root", tmp_path)
    assert done.returncode == 2
    assert f"port {port} is busy, use --port" in done.stderr


def test_serve_rejects_port_out_of_range(tmp_path):
    app = make_app(tmp_path)
    for port in ("99999", "-1", "0"):
        done = run("serve", app, "--port", port, "--root", tmp_path)
        assert done.returncode == 2, port
        assert "port must be between 1 and 65535" in done.stderr and "Traceback" not in done.stderr


def test_serve_binds_localhost_only(tmp_path):
    app = make_app(tmp_path)
    server = proto.make_server(app, 0)
    try:
        assert server.server_address[0] == "127.0.0.1"
    finally:
        server.server_close()
