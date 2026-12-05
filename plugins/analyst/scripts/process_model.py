# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Process flow table to BPMN 2.0 + Mermaid: uv run --script process_model.py PATH [--root PATH]

Validates the `flow` table of a process-model artifact. When no check fails it writes PROC-NNN.bpmn next to
the model file and replaces its `diagram` section with a Mermaid block; on failure nothing is written.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Exit codes: 0 all passed, 1 a check failed, 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core.bpmn import render  # noqa: E402
from zavisha_core.results import exit_code, format_results  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render a process-model flow table to BPMN 2.0 and Mermaid.")
    parser.add_argument("path", help="knowledge/analysis/processes/PROC-NNN-model.md")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    results = render(Path(args.path), root)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
