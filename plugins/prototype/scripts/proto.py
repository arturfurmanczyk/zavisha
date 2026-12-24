# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Clickable prototype helper:
  uv run --script proto.py new "<title>" [--root PATH]
  uv run --script proto.py check <app_dir> --screens <screens.yml> [--root PATH]
  uv run --script proto.py serve <app_dir> [--port 8765] [--root PATH]
  uv run --script proto.py brand - [--root PATH]
  uv run --script proto.py brand-picture [--root PATH]
  uv run --script proto.py brand-check [--root PATH]
  uv run --script proto.py source (- | sources/<file>.md) [--root PATH]
  uv run --script proto.py debrief <S-NNN> --ref proto/<slug> [--root PATH]
  uv run --script proto.py shots <S-NNN> <screen-id>... [--root PATH]
  uv run --script proto.py debrief-check <S-NNN> [--root PATH]
  uv run --script proto.py publish-setup <project> --ref proto/<slug> [--allow-wrangler-download] [--root PATH]
  uv run --script proto.py publish <project> --ref proto/<slug> [--allow-wrangler-download] [--root PATH]
  uv run --script proto.py verify <project> [--root PATH]
  uv run --script proto.py take-down <project> --confirmed [--allow-wrangler-download] [--root PATH]
  uv run --script proto.py published [--root PATH]

Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. A relative <app_dir> or
--screens path is resolved against the project root.
new    creates an `explore` change record and prints its directory.
check  prints one table row per check (screen map, illustration marker, mock data).
serve  serves <app_dir> on 127.0.0.1 only and prints the address. It refuses (exit 2) an <app_dir> outside
       the project root, an <app_dir> with an HTML file lacking the illustration marker, and a busy port.
brand  reads the client's look as JSON from standard input ({source, method, tokens: {name: {value, from}}}) and writes
       prototype/brand/ (tokens.json, tokens.css, brand.md); a second call for the same source changes only the
       tokens it names.
brand-picture  saves a picture of the client's page as prototype/brand/source.png.
brand-check  checks prototype/brand/: plain values, readable contrast, notes filled in.
source reads demo notes from standard input (-), anonymises them at the project's privacy level and registers them
       as S-NNN, or registers an already anonymised file of sources/. Prints check rows and, last, the id.
debrief creates prototype/debrief/<S-NNN>/ (findings.md, screens.yml) for the prototype shown in the demo.
shots  saves pictures of the shown screens with the Edge or Chrome of this machine, offline, without a branch switch.
debrief-check  checks the record: findings, quotes, assumptions, pictures, personal data.
publish-setup  checks the committed prototype, creates an empty Cloudflare Pages project, records it in
       prototype/deployments.yml and prints the command with which the user sets the password.
publish  deploys the committed prototype inside a script that asks for the password, records the address and checks
       that no file answers without the password.
verify  repeats that check for every recorded address of the project.
take-down  deletes the recorded project at Cloudflare (--confirmed: the user agreed to this deletion).
published  lists the recorded projects.
Exit codes: 0 all passed, 1 a check failed, 2 error or refused to serve (message on stderr).
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "scripts"))
sys.path.insert(0, str(PLUGIN / "lib"))

import yaml  # noqa: E402

import proto_brand  # noqa: E402
import proto_debrief  # noqa: E402
import proto_publish  # noqa: E402
from zavisha_core.changes import new_change  # noqa: E402
from zavisha_core.config import ConfigError  # noqa: E402
from zavisha_core.prototype import check_app, check_markers  # noqa: E402
from zavisha_core.results import CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.sources import SourceError  # noqa: E402
from zavisha_core.web_address import WebError  # noqa: E402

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


def _brand(args: argparse.Namespace, root: Path) -> int:
    if args.cmd == "brand":
        text = sys.stdin.buffer.read().decode("utf-8-sig")
        results = proto_brand.write_brand(root, text, PLUGIN / "templates" / "brand.md", datetime.now(timezone.utc))
    else:
        results = proto_brand.take_picture(root) if args.cmd == "brand-picture" else proto_brand.check_brand(root)
    sys.stdout.write(format_results(results))
    return exit_code(results)


def _source(args: argparse.Namespace, root: Path) -> int:
    now = datetime.now(timezone.utc)
    if args.notes != "-":
        source_id, results = proto_debrief.register_file(_under(root, args.notes), root, now), []
    else:
        source_id, results = proto_debrief.import_notes(sys.stdin.buffer.read().decode("utf-8-sig"), root, now)
    if results:
        sys.stdout.write(format_results(results))
    if source_id is None:
        return exit_code(results) or 2
    sys.stdout.write(f"{source_id}\n")
    return 0


def _debrief(args: argparse.Namespace, root: Path) -> int:
    if args.cmd == "debrief":
        directory = proto_debrief.new_record(root, args.source, args.ref, PLUGIN / "templates" / "findings.md",
                                             datetime.now(timezone.utc))
        sys.stdout.write(f"{directory}\n")
        return 0
    results = (proto_debrief.take_shots(root, args.source, args.screens) if args.cmd == "shots"
               else proto_debrief.check_record(root, args.source))
    sys.stdout.write(format_results(results))
    return exit_code(results)


def _publishing(args: argparse.Namespace, root: Path) -> int:
    now, templates = datetime.now(timezone.utc), PLUGIN / "templates"
    if args.cmd == "published":
        results = proto_publish.list_recorded(root)
    elif args.cmd == "verify":
        results = proto_publish.verify_recorded(root, args.project)
    elif args.cmd == "take-down" and not args.confirmed:
        raise ValueError("deleting a project cannot be undone; ask the user first, then add --confirmed")
    else:
        wrangler = proto_publish.Wrangler(args.allow_wrangler_download)
        if args.cmd == "take-down":
            results = proto_publish.take_down(root, args.project, now, wrangler)
        else:
            step = proto_publish.setup if args.cmd == "publish-setup" else proto_publish.publish
            results = step(root, args.ref, args.project, templates, now, wrangler)
    sys.stdout.write(format_results(results))
    return exit_code(results)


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
    brand = sub.add_parser("brand", help="write the client's look as design tokens")
    brand.add_argument("values", choices=["-"], help="- for JSON on standard input")
    brand_picture = sub.add_parser("brand-picture", help="save a picture of the client's page")
    brand_check = sub.add_parser("brand-check", help="check the client's look")
    source = sub.add_parser("source", help="register the demo notes as a source")
    source.add_argument("notes", help="- for standard input, or an anonymised .md file in sources/")
    debrief = sub.add_parser("debrief", help="create the record of one demo")
    debrief.add_argument("source", help="source id of the demo notes (S-NNN)")
    debrief.add_argument("--ref", required=True, help="the shown prototype branch (proto/<slug>)")
    shots = sub.add_parser("shots", help="save pictures of the shown screens")
    shots.add_argument("source")
    shots.add_argument("screens", nargs="+", metavar="screen-id")
    debrief_check = sub.add_parser("debrief-check", help="check the record of one demo")
    debrief_check.add_argument("source")
    publish_setup = sub.add_parser("publish-setup", help="create the empty Cloudflare Pages project")
    publish = sub.add_parser("publish", help="publish the prototype behind the password")
    verify = sub.add_parser("verify", help="check that the published prototype asks for the password")
    take_down = sub.add_parser("take-down", help="delete the published project")
    published = sub.add_parser("published", help="list the recorded projects")
    for p in (publish_setup, publish, verify, take_down):
        p.add_argument("project", help="Cloudflare Pages project name")
    for p in (publish_setup, publish):
        p.add_argument("--ref", required=True, help="the prototype branch (proto/<slug>)")
    for p in (publish_setup, publish, take_down):
        p.add_argument("--allow-wrangler-download", action="store_true",
                       help="the user agreed to download the pinned wrangler from npm")
    take_down.add_argument("--confirmed", action="store_true", help="the user agreed to this deletion")
    for p in (new, check, serve, brand, brand_picture, brand_check, source, debrief, shots, debrief_check,
              publish_setup, publish, verify, take_down, published):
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
        elif args.cmd == "serve":
            return _serve(args, root)
        elif args.cmd in ("brand", "brand-picture", "brand-check"):
            return _brand(args, root)
        elif args.cmd == "source":
            return _source(args, root)
        elif args.cmd in ("debrief", "shots", "debrief-check"):
            return _debrief(args, root)
        else:
            return _publishing(args, root)
    except (ValueError, OSError, yaml.YAMLError, ConfigError, SourceError, WebError, proto_publish.PublishError,
            subprocess.TimeoutExpired) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
