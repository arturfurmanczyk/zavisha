# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Diagrams: uv run --script diagram.py {new --type T --slug S | sketch --slug S [--audience A] | render PATH | check PATH
                                      | renderers | setup --pictures auto|off} [--root PATH]

new and sketch create knowledge/diagrams/... from a template and list it in knowledge/index.md (never overwrite).
render writes the Mermaid and draw.io files next to the artifact, then PNG and SVG pictures through draw.io Desktop
(or mermaid-cli) as `diagrams.pictures` in .zavisha/config.yml allows (missing key: auto); check verifies the
artifact and its generated files. renderers lists the picture renderers found on this computer (read-only);
setup writes only diagrams.pictures into .zavisha/config.yml. Nothing is installed.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. Nothing leaves the computer.
Exit codes: 0 all passed, 1 a check failed, 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core.artifact import Artifact, parse_artifact  # noqa: E402
from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.diagram_pictures import PICTURES_VALUES, find_renderer, renderer_report, set_pictures  # noqa: E402
from zavisha_core.diagram_model import DIAGRAM_TYPES  # noqa: E402
from zavisha_core.diagram_spec import (  # noqa: E402
    SKETCH_AUDIENCES, check_diagram_artifact, create_diagram, create_sketch, render)
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402

TEMPLATES = PLUGIN / "templates" / "diagram"


def _check(path: Path, root: Path) -> list[CheckResult]:
    art = parse_artifact(path) if path.is_file() else None
    if art is None:
        return [CheckResult("diagram.file", CheckStatus.ERROR, "file not found", str(path))]
    if not isinstance(art, Artifact):
        return [art]
    if art.meta.get("artifact") not in ("diagram", "diagram-sketch"):
        return [CheckResult("diagram.file", CheckStatus.ERROR,
                            f"artifact '{art.meta.get('artifact')}' is not a diagram or a diagram-sketch", str(path))]
    return check_diagram_artifact(art, root)


def _pictures_setting(root: Path) -> tuple[str | None, list[CheckResult]]:
    """diagrams.pictures from the project config (None: no file or no key, behaves as auto)."""
    try:
        return load_config(root).diagram_pictures, []
    except ConfigError as exc:
        return "off", [CheckResult("diagram.config", CheckStatus.UNVERIFIED,
                                   f"{exc}; pictures are skipped until the config is valid",
                                   str(root / ".zavisha" / "config.yml"))]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create, render and check diagrams.")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new", help="create a diagram from its template")
    new.add_argument("--type", required=True, choices=list(DIAGRAM_TYPES))
    new.add_argument("--slug", required=True)
    sketch = sub.add_parser("sketch", help="create a quick sketch")
    sketch.add_argument("--slug", required=True)
    sketch.add_argument("--audience", default="business", choices=list(SKETCH_AUDIENCES))
    for name in ("render", "check"):
        p = sub.add_parser(name)
        p.add_argument("path")
    sub.add_parser("renderers", help="list the picture renderers found on this computer")
    setup = sub.add_parser("setup", help="write diagrams.pictures into .zavisha/config.yml")
    setup.add_argument("--pictures", required=True, choices=list(PICTURES_VALUES))
    for p in sub.choices.values():  # also accept --root after the subcommand
        p.add_argument("--root", dest="sub_root", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    root = Path(args.sub_root or args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.command == "new":
            path, results = create_diagram(root, args.type, args.slug, TEMPLATES, date.today())
            if any(r.status is CheckStatus.PASSED for r in results):
                print(path)
        elif args.command == "sketch":
            path, results = create_sketch(root, args.slug, args.audience, TEMPLATES, date.today())
            if any(r.status is CheckStatus.PASSED for r in results):
                print(path)
        elif args.command == "render":
            pictures, results = _pictures_setting(root)
            results = results + render(Path(args.path), root, find_renderer(pictures))
        elif args.command == "renderers":
            pictures, results = _pictures_setting(root)
            results = results + renderer_report(pictures)
        elif args.command == "setup":
            results = set_pictures(root, args.pictures)
        else:
            results = _check(Path(args.path), root)
    except OSError as exc:
        results = [CheckResult("diagram.io", CheckStatus.ERROR,
                               f"cannot read or write under {root}: {type(exc).__name__}: {exc}")]
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
