# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Change records and model choice:
  uv run --script change.py new "<title>" --way team|explore|full [--root PATH]
  uv run --script change.py log <change_dir> --stage S --task=T --model=M --result=R [--root PATH]
  uv run --script change.py model --stage S [--mechanical] [--final] [--failed-rounds N] [--root PATH]
  uv run --script change.py phase-files <change_dir> [--root PATH]   (dor.md and dod.md in the content language)
  uv run --script change.py engine-check [--root PATH]   (exit 1 on a spec engine conflict; the specify stage must not start)

Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Values that may start with '-' must use the --option=value form. A relative <change_dir> is resolved
against the project root.
Exit codes: 0 ok, 1 engine conflict, 2 error (message on stderr).
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.changes import WAYS, log_progress, model_for, new_change, write_phase_files  # noqa: E402
from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.doctor import engine_conflict  # noqa: E402


def _root(args: argparse.Namespace) -> Path:
    return Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zavisha change records and model choice.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    new = sub.add_parser("new", help="create a change record")
    new.add_argument("title")
    new.add_argument("--way", required=True, choices=WAYS)
    log = sub.add_parser("log", help="append a progress line")
    log.add_argument("change_dir")
    log.add_argument("--stage", required=True)
    log.add_argument("--task", required=True)
    log.add_argument("--model", required=True)
    log.add_argument("--result", required=True)
    model = sub.add_parser("model", help="print the model for a stage")
    model.add_argument("--stage", required=True)
    model.add_argument("--mechanical", action="store_true")
    model.add_argument("--final", action="store_true", help="final review of the whole change")
    model.add_argument("--failed-rounds", type=int, default=0,
                       help="failed fix rounds so far; 2 or more escalates one tier (round 3 is the last)")
    phase = sub.add_parser("phase-files", help="write dor.md and dod.md into a change directory")
    phase.add_argument("change_dir")
    check = sub.add_parser("engine-check", help="exit 1 when the spec engine directories conflict")
    for p in (new, log, model, phase, check):
        p.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.cmd == "new":
            sys.stdout.write(f"{new_change(_root(args), args.title, args.way, datetime.now())}\n")
        elif args.cmd == "log":
            log_progress(_root(args) / args.change_dir, args.stage, args.task, args.model, args.result, datetime.now())
        elif args.cmd == "phase-files":
            written = write_phase_files(_root(args) / args.change_dir)
            sys.stdout.write("".join(f"wrote {p.name}\n" for p in written) or "dor.md and dod.md already exist\n")
        elif args.cmd == "engine-check":
            message = engine_conflict(_root(args), load_config(_root(args)))
            if message:
                sys.stdout.write(f"engine conflict: {message}\nrun /zavisha:doctor; do not start the specify stage\n")
                return 1
            sys.stdout.write("no engine conflict\n")
        else:
            cfg = load_config(_root(args))
            value = model_for(cfg, args.stage, args.mechanical, args.failed_rounds, args.final)
            sys.stdout.write(f"model: {value}\nsubagents: {str(cfg.subagents).lower()}\nphased: {str(cfg.phased).lower()}\n")
    except (ValueError, ConfigError, OSError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
