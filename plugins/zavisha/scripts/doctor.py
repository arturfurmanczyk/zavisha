# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Read-only health check of the Zavisha setup: uv run --script doctor.py [--root PATH] [--json]

Checks tools, spec engine pin, judge, Ollama, privacy level full (NER worker, offline only), Whisper, code
review and drift. Never installs, pulls, downloads or deletes anything; a failed row carries the command for
the human to run.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Exit codes: 0 ok, 1 something failed, 2 unverified or error.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.doctor import run_doctor, to_payload  # noqa: E402
from zavisha_core.results import exit_code, format_results  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zavisha doctor (read-only).")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve()
    results = run_doctor(root)
    code = exit_code(results)
    sys.stdout.reconfigure(encoding="utf-8")
    if args.json:
        sys.stdout.write(json.dumps(to_payload(results, code), indent=2, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(format_results(results))
    return code


if __name__ == "__main__":
    sys.exit(main())
