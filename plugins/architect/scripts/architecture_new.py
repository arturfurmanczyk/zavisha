# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Create an architect artifact from its template: uv run --script architecture_new.py TYPE [--slug S] [--root PATH]

Types: solution-concept, adr, interface-spec, impact-analysis, as-is-architecture, tech-debt. Writes
knowledge/architecture/..., lists the file in knowledge/index.md, creates knowledge/index.md and
knowledge/architecture.md when missing, adds an ADR row to architecture.md, and never overwrites a file.
--slug is required for solution-concept, adr, interface-spec and impact-analysis.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. Prints the new path, then check results.
Exit codes: 0 ok, 1 failed (for example the file exists or --slug is missing), 2 error.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core.architecture_spec import ARCH_ARTIFACTS, create_arch_artifact  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402


def run(type_name: str, root: Path, slug: str | None = None, now: date | None = None) -> tuple[Path, list[CheckResult]]:
    return create_arch_artifact(root, type_name, PLUGIN / "templates" / "architecture", now or date.today(),
                                slug=slug, knowledge_templates=PLUGIN / "templates" / "knowledge")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create an architect artifact from its template.")
    parser.add_argument("type", choices=sorted(ARCH_ARTIFACTS))
    parser.add_argument("--slug", default=None, help="file name; required for all types except as-is-architecture and tech-debt")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        path, results = run(args.type, root, args.slug)
    except OSError as exc:
        sys.stdout.write(format_results([CheckResult(
            "architecture.create", CheckStatus.ERROR,
            f"cannot create the artifact under {root}: {type(exc).__name__}: {exc}")]))
        return 2
    print(path)
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
