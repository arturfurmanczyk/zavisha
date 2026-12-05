# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Print the confirmation sheet of an interview transcript (stdout only; nothing is written or sent):
  uv run --script confirmation.py PATH [--root PATH] [--lang pl]
Exit codes: 0 printed, 2 the file is missing or is not an interview transcript.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

import zavisha_core  # noqa: E402
from zavisha_core.confirmation import render  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the confirmation sheet of an interview transcript.")
    parser.add_argument("path")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    parser.add_argument("--lang", default="en", help="en (default) or a language with a dictionary, such as pl")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    path = Path(args.path)
    if not path.is_file():
        sys.stderr.write(f"error: {path} not found\n")
        return 2
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    try:
        text = render(path, root, args.lang, Path(zavisha_core.__file__).parent / "i18n")
    except (KeyError, ValueError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
