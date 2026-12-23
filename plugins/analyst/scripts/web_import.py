# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4", "beautifulsoup4"]
# ///
"""Import a web page or a browser capture as anonymised Markdown:
uv run --script web_import.py fetch|capture --request REQUEST.json [--keep-query] [--allow-ner-download] [--root PATH]

With `fetch` the script downloads the page named in the request file; with `capture` it registers the screens an
agent read in a browser, without contacting the address. Either way the text is anonymised by `privacy.level` from
.zavisha/config.yml and recorded in sources/manifest.yml. The address and the page text travel in the request file
(outside the project), never on the command line; the request file is deleted only after a successful import.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. Prints only check results and the
source id, never the address or page content.
Exit codes: 0 ok, 1 failed, 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core import web_sources  # noqa: E402
from zavisha_core.results import CheckResult, exit_code, format_results  # noqa: E402


def run(command: str, request: Path, root: Path, keep_query: bool = False,
        allow_ner_download: bool = False) -> list[CheckResult]:
    if command == "fetch":
        return web_sources.import_page(request, root, keep_query=keep_query,
                                       allow_download=allow_ner_download)
    if command == "capture":
        return web_sources.import_capture(request, root, keep_query=keep_query,
                                          allow_download=allow_ner_download)
    raise ValueError(f"unknown command: {command!r} (expected 'fetch' or 'capture')")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import a web page or a browser capture into sources/.")
    subparsers = parser.add_subparsers(dest="command", required=True, metavar="{fetch,capture}")
    for name, help_text in (("fetch", "download the page named in the request file"),
                            ("capture", "register the screens recorded in the request file")):
        sub = subparsers.add_parser(name, help=help_text)
        sub.add_argument("--request", required=True,
                         help="request JSON file outside the project naming the address (and, for capture, "
                              "the screens); the address and page text are never given on the command line")
        sub.add_argument("--keep-query", action="store_true",
                         help="record the query part of the address (after '?'); it can hold personal data")
        sub.add_argument("--allow-ner-download", action="store_true",
                         help="level full: the user agreed to download the local NER model (name and size shown first)")
        sub.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    results = run(args.command, Path(args.request), root, args.keep_query, args.allow_ner_download)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
