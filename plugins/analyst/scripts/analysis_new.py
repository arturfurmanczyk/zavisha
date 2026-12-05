# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Create an analysis artifact from its template: uv run --script analysis_new.py TYPE [--slug S] [--proc PROC-NNN] [--int INT-NNN] [--root PATH]

Types: interview-plan, interview-transcript, stakeholders, process-model, process-card, user-stories,
requirements-spec, assumptions. Writes knowledge/analysis/..., lists the file in knowledge/index.md, creates
knowledge/index.md and knowledge/domain.md when missing, and never overwrites an existing file.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. Prints the new path, then check results.
Exit codes: 0 ok, 1 failed (for example the file exists), 2 error.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core.analysis_spec import ARTIFACTS, create_artifact  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402


def run(type_name: str, root: Path, slug: str | None = None, proc_id: str | None = None,
        int_id: str | None = None, now: date | None = None) -> tuple[Path, list[CheckResult]]:
    return create_artifact(root, type_name, PLUGIN / "templates" / "analysis", now or date.today(),
                           slug=slug, proc_id=proc_id, int_id=int_id,
                           knowledge_templates=PLUGIN / "templates" / "knowledge")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create an analysis artifact from its template.")
    parser.add_argument("type", choices=sorted(ARTIFACTS))
    parser.add_argument("--slug", default=None, help="file name for user-stories (default: stories)")
    parser.add_argument("--proc", default=None, help="PROC-NNN for process-model and process-card")
    parser.add_argument("--int", dest="int_id", default=None, help="INT-NNN to pair a transcript with its plan")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        path, results = run(args.type, root, args.slug, args.proc, args.int_id)
    except OSError as exc:
        sys.stdout.write(format_results([CheckResult(
            "analysis.create", CheckStatus.ERROR,
            f"cannot create the artifact under {root}: {type(exc).__name__}: {exc}")]))
        return 2
    print(path)
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
