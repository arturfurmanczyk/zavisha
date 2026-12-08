# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Human-only skill attestation, typed from the repository root:
  uv run --script plugins/zavisha/scripts/skill_attest.py attest --plugin <p> --skill <s>
      --report <eval-results>/<plan>/<series>/report.json --version <the plugin version in plugin.json> --by <name>

Type it yourself, like the approval script: in the Claude Code CLI with the '!' prefix, in the desktop app or
an IDE in a terminal. Agents are blocked from it. It writes plugins/<p>/evals/<s>/attestation.yml only when the
skill is release ready in that report, every case of the skill ran in the series, and the skill is unchanged
since the series evaluated it. --plugins-root defaults to ./plugins of the current folder (the repository root);
it never writes into an installed plugin copy.

Exit codes: 0 written; 1 refused (below the bar, partial series, skill changed, unreadable report, bad input);
2 no plugins folder found.
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.eval.release import AttestationRefused, attest  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Attest that a skill passed the release bar (human-only).")
    sub = parser.add_subparsers(dest="command", required=True)
    a = sub.add_parser("attest", help="write plugins/<plugin>/evals/<skill>/attestation.yml")
    a.add_argument("--plugin", required=True)
    a.add_argument("--skill", required=True)
    a.add_argument("--report", required=True, help="report.json of a series that evaluated this skill")
    a.add_argument("--version", required=True, help="plugin version the attestation is for: the version in the plugin's plugin.json, e.g. 1.1.0")
    a.add_argument("--by", required=True, help="name of the person who decides")
    a.add_argument("--plugins-root", default=None,
                   help="the repository's plugins folder (default: ./plugins, so run from the repository root)")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    root = Path(args.plugins_root) if args.plugins_root else Path.cwd() / "plugins"
    if not root.is_dir():
        print("error: no plugins folder here; run the command from the repository root (the folder holding "
              "plugins/) or give --plugins-root <repository>/plugins. Nothing was written.", file=sys.stderr)
        return 2
    try:
        path = attest(root, args.plugin, args.skill, Path(args.report), args.version, args.by,
                      datetime.now(timezone.utc))
    except AttestationRefused as exc:
        results = [exc.result]
    else:
        results = [CheckResult(f"attest.{args.plugin}.{args.skill}", CheckStatus.PASSED,
                               f"written {path.name} for version {args.version}",
                               path.relative_to(root).as_posix())]
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
