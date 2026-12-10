# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Clickable prototype helper:
  uv run --script proto.py new "<title>" [--root PATH]
  uv run --script proto.py check <app_dir> --screens <screens.yml> [--root PATH]
  uv run --script proto.py serve <app_dir> [--port 8765] [--root PATH]

Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. A relative <app_dir> or
--screens path is resolved against the project root.
new    creates an `explore` change record and prints its directory.
check  prints one table row per check (screen map, illustration marker, mock data).
serve  serves <app_dir> on 127.0.0.1 only and prints the address. It refuses (exit 2) an <app_dir> outside
       the project root, an <app_dir> with an HTML file lacking the illustration marker, and a busy port.
Exit codes: 0 all passed, 1 a check failed, 2 error or refused to serve (message on stderr).
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import yaml  # noqa: E402

from zavisha_core.changes import new_change  # noqa: E402
from zavisha_core.prototype import check_app, check_markers  # noqa: E402
from zavisha_core.results import CheckStatus, exit_code, format_results  # noqa: E402

HOST = "127.0.0.1"


class _LocalServer(ThreadingHTTPServer):
    # No address reuse: on Windows SO_REUSEADDR would let a second server share a busy port.
    allow_reuse_address = False


def make_server(app_dir: Path, port: int) -> ThreadingHTTPServer:
    """A static file server for app_dir bound to 127.0.0.1 only; port 0 picks a free port."""
    handler = partial(SimpleHTTPRequestHandler, directory=str(app_dir))
    return _LocalServer((HOST, port), handler)


def _root(args: argparse.Namespace) -> Path:
    return Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve()


def _under(root: Path, value: str) -> Path:
    return (root / value).resolve()  # an absolute value replaces root


def _serve(args: argparse.Namespace, root: Path) -> int:
    if not 1 <= args.port <= 65535:
        raise ValueError(f"port must be between 1 and 65535, got {args.port}")
    app_dir = _under(root, args.app_dir)
    if not app_dir.is_relative_to(root):
        raise ValueError(f"{app_dir} is outside the project root {root}")
    if not app_dir.is_dir():
        raise ValueError(f"{app_dir} is not a directory")
    failed = [r for r in check_markers(app_dir) if r.status is not CheckStatus.PASSED]
    if failed:
        sys.stderr.write("error: refusing to serve a prototype without the illustration marker\n"
                         + format_results(failed))
        return 2
    try:
        server = make_server(app_dir, args.port)
    except OSError as exc:
        raise ValueError(f"port {args.port} is busy, use --port ({exc.strerror or exc})") from exc
    with server:
        sys.stdout.write(f"http://{HOST}:{server.server_address[1]}/\n")
        sys.stdout.flush()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Clickable prototype helper.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    new = sub.add_parser("new", help="create an explore change record")
    new.add_argument("title")
    check = sub.add_parser("check", help="run the prototype checks")
    check.add_argument("app_dir")
    check.add_argument("--screens", required=True, help="screen map (screens.yml)")
    serve = sub.add_parser("serve", help="serve the prototype on 127.0.0.1")
    serve.add_argument("app_dir")
    serve.add_argument("--port", type=int, default=8765)
    for p in (new, check, serve):
        p.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    root = _root(args)
    try:
        if args.cmd == "new":
            sys.stdout.write(f"{new_change(root, args.title, 'explore', datetime.now(timezone.utc))}\n")
        elif args.cmd == "check":
            app_dir = _under(root, args.app_dir)
            if not app_dir.is_dir():
                raise ValueError(f"{app_dir} is not a directory")
            results = check_app(app_dir, _under(root, args.screens), root)
            sys.stdout.write(format_results(results))
            return exit_code(results)
        else:
            return _serve(args, root)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
