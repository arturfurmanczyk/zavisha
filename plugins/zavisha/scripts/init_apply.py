# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Plan or apply Zavisha init: uv run --script init_apply.py --config <answers.yml> [--root PATH] [--apply]

Without --apply prints the planned changes and writes nothing. With --apply checks git first
(feature branch, clean tree), then writes everything or nothing.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import yaml  # noqa: E402

from zavisha_core.config import ConfigError, language_support  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402
from zavisha_core.scaffold import apply_changes, plan_init, preflight  # noqa: E402

TEMPLATES_DIR = Path(__file__).resolve().parents[1] / "templates"


def _cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def _preview(changes) -> str:
    lines = ["| action | path | reason |", "| --- | --- | --- |"]
    lines += [f"| {c.action} | {_cell(c.path.as_posix())} | {_cell(c.reason)} |" for c in changes]
    return "\n".join(lines) + "\n"


def _language_notes(answers: dict) -> str:
    """One line per language setting, saying how well Zavisha supports it."""
    language = answers.get("language", "en")
    lines = []
    for key, value in (("language", language), ("publish_language", answers.get("publish_language", language))):
        if language_support(value) == "full":
            lines.append(f"- {key}: {value} (full support)")
        else:
            lines.append(f"- {key}: {value} (basic support: written in {value}, headings and terms in English, "
                         "vague-word check unverified)")
    conversation = answers.get("conversation_language", "auto")
    lines.append(f"- conversation_language: {conversation}"
                 + (" (the user's language, English when unclear)" if conversation == "auto" else ""))
    return "\n".join(["", "Languages:", *lines]) + "\n"


def _root(arg: str | None) -> Path:
    return Path(arg or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve()


def _load_answers(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read answers file: {exc}") from exc
    return {} if data is None else data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Plan or apply Zavisha init in a project.")
    parser.add_argument("--config", required=True, help="answers.yml (same shape as .zavisha/config.yml)")
    parser.add_argument("--root", default=None, help="project root (default: CLAUDE_PROJECT_DIR, else cwd)")
    parser.add_argument("--apply", action="store_true", help="write the changes (default: preview only)")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    root = _root(args.root)
    try:
        answers = _load_answers(Path(args.config))
        changes = plan_init(root, answers, TEMPLATES_DIR)
    except ConfigError as exc:
        results = [CheckResult("init.config", CheckStatus.ERROR, f"{exc}; nothing was written", args.config)]
        sys.stdout.write(format_results(results))
        return exit_code(results)
    if not args.apply:
        sys.stdout.write(_preview(changes) + _language_notes(answers))
        return 2 if any(c.action == "error" for c in changes) else 0
    checks = preflight(root)
    if exit_code(checks) != 0:
        sys.stdout.write(format_results(checks))
        return exit_code(checks)
    results = checks + apply_changes(root, changes)
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
