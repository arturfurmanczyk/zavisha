# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Read-only project diagnosis: uv run --script diagnose.py [--root PATH] [--json]"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.diagnosis import diagnose, to_json, to_markdown  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diagnose a project (read-only).")
    parser.add_argument("--root", default=".")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    d = diagnose(Path(args.root).resolve())
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(to_json(d) + "\n" if args.json else to_markdown(d))
    return 0


if __name__ == "__main__":
    sys.exit(main())
