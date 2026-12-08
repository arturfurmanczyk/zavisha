# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Render user stories and print OpenSpec scenarios (stdout only; nothing is written):
  uv run --script stories.py render PATH [--lang pl]
  uv run --script stories.py scenarios PATH --ids US-001,US-002
Exit codes: 0 all passed, 1 a check failed (for example an unknown role), 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

import zavisha_core  # noqa: E402
from zavisha_core.results import CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.epics import knowledge_epics, load_epics  # noqa: E402
from zavisha_core.stories import load_stories, render, to_scenarios  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render user stories or print OpenSpec scenarios.")
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("render", help="print the review view of the stories")
    r.add_argument("path")
    r.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    r.add_argument("--lang", default="en", help="en (default) or a language with a dictionary, such as pl")
    s = sub.add_parser("scenarios", help="print OpenSpec scenario blocks for the criteria of the given stories")
    s.add_argument("path")
    s.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    s.add_argument("--ids", required=True, help="comma-separated story ids, for example US-001,US-002")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    path = Path(args.path)
    if not path.is_file():
        sys.stderr.write(f"error: {path} not found\n")
        return 2
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    stories, results = load_stories(path, root)
    try:
        if args.command == "render":
            epics = load_epics(path)
            have = {e.id for e in epics}
            if any(s.epic not in have for s in stories if s.epic) and (root / "knowledge").is_dir():
                elsewhere = knowledge_epics(root)
                for eid in sorted({s.epic for s in stories if s.epic} - have):
                    if eid in elsewhere:
                        epics.append(elsewhere[eid][0])
            text = render(stories, args.lang, Path(zavisha_core.__file__).parent / "i18n", epics)
        else:
            ids = list(dict.fromkeys(i.strip() for i in args.ids.split(",") if i.strip()))
            text = to_scenarios(stories, ids)
    except (KeyError, ValueError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    if args.command == "scenarios":
        by_id = {x.id: x for x in stories}
        for i in ids:
            if not by_id[i].criteria:
                sys.stderr.write(f"warning: {i} has no acceptance criteria"+chr(10))
        # only results about the requested stories count (role problems are prefixed with the story id)
        results = [x for x in results if not x.check_id.startswith("stories.")
                   or x.check_id == "stories.load" or x.message.split(":", 1)[0] in ids]
    sys.stdout.write(text)
    problems = [x for x in results if x.status is not CheckStatus.PASSED]
    if problems:
        sys.stderr.write(format_results(problems))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
