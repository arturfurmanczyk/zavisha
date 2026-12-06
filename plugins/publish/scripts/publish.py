# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Publish specs and stories to a tracker: uv run --script publish.py <command> [options]

Commands:
  setup   validate the tracker container and the identity field, print (or with --write store) the config.
          Reads the raw result of the tracker's custom-field tool (ClickUp clickup_get_custom_fields, Jira
          getJiraIssueTypeMetaWithFields) from stdin. Never calls a tracker itself.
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

import yaml  # noqa: E402

from zavisha_core.publish_config import (  # noqa: E402
    IDENTITY_FIELD_NAME,
    merged_publish,
    parse_container,
    render_block,
    validate_identity_field,
    validate_publish,
    write_publish_block,
)
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402


def _existing_publish(config_path: Path) -> tuple[dict | None, CheckResult | None]:
    if not config_path.is_file():
        return None, None
    try:
        data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        return None, CheckResult("publish.setup.config", CheckStatus.ERROR, f"config is not valid YAML: {exc}")
    block = data.get("publish") if isinstance(data, dict) else None
    if block is not None and not isinstance(block, dict):
        return None, CheckResult("publish.setup.config", CheckStatus.ERROR, "existing 'publish' is not a mapping")
    return block, None


def run_setup(args: argparse.Namespace) -> tuple[list[CheckResult], str]:
    config_path = Path(args.root) / ".zavisha" / "config.yml"
    container, bad = parse_container(args.target, args.container or [])
    if bad:
        return [bad], ""
    try:
        stream = sys.stdin
        raw = stream.buffer.read().decode("utf-8-sig") if hasattr(stream, "buffer") else stream.read()
        fields_json = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return [CheckResult("publish.setup.input", CheckStatus.ERROR,
                            f"stdin is not JSON (pipe the custom-field tool result): {exc}")], ""
    identity = validate_identity_field(args.target, fields_json, args.identity)
    if identity.status is not CheckStatus.PASSED:
        return [identity], ""
    existing, bad = _existing_publish(config_path)
    if bad:
        return [identity, bad], ""
    block = merged_publish(existing, args.target, container, args.identity)
    bad = validate_publish(block)
    if bad:
        return [identity, bad], ""
    shown = render_block(block)
    if not args.write:
        return [identity, CheckResult("publish.setup.preview", CheckStatus.PASSED,
                                      "config change printed, nothing written (add --write to store it)")], shown
    return [identity, write_publish_block(config_path, block)], shown


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zavisha publish.")
    sub = parser.add_subparsers(dest="command", required=True)
    setup = sub.add_parser("setup", help="validate destination and identity field, print or write the config")
    setup.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    setup.add_argument("--target", required=True, choices=["clickup", "jira"])
    setup.add_argument("--container", action="append", metavar="KEY=VALUE",
                       help="clickup: list_id, workspace_id; jira: cloud_id, project_key, issue_type")
    setup.add_argument("--identity", required=True, metavar="FIELD_ID", help="id of the text identity field")
    setup.add_argument("--write", action="store_true", help="write the publish block to .zavisha/config.yml")
    args = parser.parse_args(argv)
    args.root = str(Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve())
    sys.stdout.reconfigure(encoding="utf-8")
    results, shown = run_setup(args)
    sys.stdout.write(format_results(results))
    code = exit_code(results)
    if shown and code == 0:
        sys.stdout.write("\nConfig change (.zavisha/config.yml):\n\n" + shown)
        sys.stdout.write(f"\nThe identity field is created by a human in the tracker (no adapter creates it):\n"
                         f"name it '{IDENTITY_FIELD_NAME}', type text (ClickUp short text; Jira text field, single line).\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
