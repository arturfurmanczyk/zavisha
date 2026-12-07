# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Preview or apply a Zavisha upgrade: uv run --script upgrade.py [--root PATH] [--apply]

Without --apply prints the unified diff and the notes and writes nothing (exit 0; 2 on an error).
With --apply checks git first (no uncommitted changes in the files it writes; on main/master or a
detached HEAD it creates zavisha/upgrade first, or zavisha/upgrade-2, -3, ... when that branch already
exists from an earlier upgrade), then writes everything or nothing.
Other uncommitted files are left untouched.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.scaffold import apply_changes, create_branch, preflight  # noqa: E402
from zavisha_core.upgrade import actionable, plan_upgrade, render_diff  # noqa: E402

UPGRADE_BRANCH = "zavisha/upgrade"
BRANCH_HINT = f"git switch -c {UPGRADE_BRANCH}"
TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"
BRANCH_CREATED = "the branch is created before writing"


def _branch_exists(root: Path, name: str) -> bool:
    try:
        done = subprocess.run(["git", "--no-optional-locks", "-C", str(root), "rev-parse", "--verify", "--quiet",
                               f"refs/heads/{name}"], capture_output=True, text=True)
    except (OSError, ValueError):
        return False
    return done.returncode == 0


def upgrade_branch(root: Path) -> str:
    """The first of zavisha/upgrade, zavisha/upgrade-2, ... that is not a local branch yet (read-only)."""
    name, n = UPGRADE_BRANCH, 1
    while _branch_exists(root, name):
        n += 1
        name = f"{UPGRADE_BRANCH}-{n}"
    return name


def _name_branch(results, name: str):
    """Say which branch the apply creates instead of the generic preflight wording."""
    return [CheckResult(r.check_id, r.status, r.message.replace(BRANCH_CREATED,
                                                                f"branch '{name}' is created before writing"),
                        r.location) for r in results]


def _relabel(results):
    """scaffold rows are named init.*; this command's rows say upgrade.*."""
    return [CheckResult(r.check_id.replace("init.", "upgrade.", 1), r.status, r.message, r.location)
            for r in results]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Preview or apply a Zavisha upgrade.")
    parser.add_argument("--root", default=None, help="project root (default: CLAUDE_PROJECT_DIR, else cwd)")
    parser.add_argument("--apply", action="store_true", help="write the changes (default: preview only)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve()
    changes, notes = plan_upgrade(root, TEMPLATES_DIR)
    blocked = any(r.status is CheckStatus.ERROR for r in notes) or any(c.action == "error" for c in changes)
    writes = [c.path.as_posix() for c in changes if c.action in ("create", "update")]
    if not args.apply:
        for c in changes:
            if c.action in ("skip", "error"):
                notes = notes + [CheckResult(f"upgrade.{c.action}", CheckStatus.SKIPPED
                                             if c.action == "skip" else CheckStatus.ERROR,
                                             c.reason, c.path.as_posix())]
        diff = render_diff(root, changes)
        if diff:
            sys.stdout.write(diff)
        elif not blocked:
            sys.stdout.write("No changes: managed files match the templates.\n")
        if notes:
            sys.stdout.write("\n" + format_results(notes))
        git = _relabel(preflight(root, command="upgrade", branch_hint=BRANCH_HINT, paths=writes,
                                 allow_branch=True))  # read-only git calls
        git = _name_branch(git, upgrade_branch(root))
        sys.stdout.write("\nBefore writing:\n" + "".join(f"- {r.status.value}: {r.message}\n" for r in git))
        return 2 if blocked else 0
    if blocked:
        errors = notes + [CheckResult("upgrade.error", CheckStatus.ERROR, c.reason, c.path.as_posix())
                          for c in changes if c.action == "error"]
        sys.stdout.write(format_results(errors) + "nothing was written\n")
        return 2
    if not actionable(changes):
        sys.stdout.write("Nothing to apply: managed files match the templates.\n")
        if notes:
            sys.stdout.write("\n" + format_results(notes))
        return 0
    checks = _relabel(preflight(root, command="upgrade", branch_hint=BRANCH_HINT, paths=writes,
                                allow_branch=True))
    if exit_code(checks) != 0:
        sys.stdout.write(format_results(checks))
        return exit_code(checks)
    checks += _relabel([create_branch(root, upgrade_branch(root))])
    if exit_code(checks) != 0:
        sys.stdout.write(format_results(checks))
        return exit_code(checks)
    results = checks + _relabel(apply_changes(root, changes))
    sys.stdout.write(format_results(results))
    if notes:
        sys.stdout.write("\n" + format_results(notes))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
