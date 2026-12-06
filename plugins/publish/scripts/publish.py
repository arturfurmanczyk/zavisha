# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Publish specs and stories to a tracker: uv run --script publish.py <command> [options]

Commands:
  setup   validate the tracker container and the identity field, print (or with --write store) the config.
          Reads the raw result of the tracker's custom-field tool (ClickUp clickup_get_custom_fields, Jira
          getJiraIssueTypeMetaWithFields) from stdin. Never calls a tracker itself.
  fetch-list  start a fresh observation run (drops a leftover current-op.json); print the read/search calls to run (JSON items
          {"unit_id", "kind", "call": {"tool", "arguments"}}).
  observe --unit ID   store one observation; stdin {"kind": ..., "result": ..., "error": ...}. Prints
          `next_calls` to run first when the result is incomplete (for example another search page).
  plan    build and save a plan from this run's observations; print the table and plan_id.
  next --plan ID      mark the next create/update in_flight, write runs/current-op.json, print the call
          and, for an update, the read-back call (`readback`).
  readback --op ID    stdin: the raw write result of a create; print the read call for the new item.
  record --op ID      stdin {"write": ..., "readback": ...}; published, unverified or still in_flight.
  adopt --unit ID [--accept]  stdin {"kind": "search"|"read"|"candidates", "result": ...}; take over the tracker
          item (or its absence when no remote id is known). Differing content is recorded as unverified unless
          --accept (a human keeps the tracker's form). Absence of an interrupted create (no remote id) is adopted
          only after two absent searches at least 60 seconds apart; the first is refused as unverified.
  import --unit ID    stdin {"result": <tracker read result>, "error": ...}; when the tracker content differs from the
          ledger, write it masked (privacy.level) to sources/tracker/ and register a new S-NNN source (kind
          tracker). Never touches the ledger or knowledge/; level full without NER fails and writes nothing.
  status  ledger entries (with `read_call` when a remote id is known), in_flight and unverified operations, orphans.
Python never calls a tracker: the skill runs every printed call with its MCP server and pipes the result back.
Every command takes --root and --json.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
Exit codes: 0 ok, 1 something failed (plan: conflict, blocked or undetermined items), 2 unverified or error.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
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
from zavisha_core import publish_apply as apply  # noqa: E402
from zavisha_core import tracker_import  # noqa: E402
from zavisha_core.adapters.tracker import adapter_for  # noqa: E402
from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.paths import DEFAULT_I18N_DIR  # noqa: E402
from zavisha_core.publish_config import destination  # noqa: E402
from zavisha_core.publish_ledger import load_ledger  # noqa: E402
from zavisha_core.publish_units import load_units  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402


def _now() -> datetime:
    return datetime.now(timezone.utc)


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


def _read_stdin() -> tuple[object, CheckResult | None]:
    try:
        stream = sys.stdin
        raw = stream.buffer.read().decode("utf-8-sig") if hasattr(stream, "buffer") else stream.read()
        return json.loads(raw), None
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return None, CheckResult("publish.input", CheckStatus.ERROR, f"stdin is not JSON: {exc}")


def _context(root: Path):
    """(destination, adapter, units, unit load rows, ledger) or an error result."""
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        return CheckResult("publish.config", CheckStatus.ERROR, str(exc))
    dest = destination(cfg)
    if isinstance(dest, CheckResult):
        return dest
    adapter = adapter_for(dest.target)
    units, rows = load_units(root, cfg.publish_language, DEFAULT_I18N_DIR, content_lang=cfg.language)
    ledger = load_ledger(root)
    if isinstance(ledger, CheckResult):
        return ledger
    return dest, adapter, units, rows, ledger


def run_import(args: argparse.Namespace) -> apply.Outcome:
    data, bad = _read_stdin()
    if bad:
        return apply.Outcome([bad])
    return tracker_import.import_tracker(Path(args.root), args.unit, data, _now())


def run_apply(args: argparse.Namespace) -> apply.Outcome:
    root = Path(args.root)
    ctx = _context(root)
    if isinstance(ctx, CheckResult):
        return apply.Outcome([ctx])
    dest, adapter, units, rows, ledger = ctx
    now = _now()
    cmd = args.command
    if cmd == "fetch-list":
        return apply.fetch_list(root, units, ledger, dest, adapter, now)
    if cmd == "plan":
        return apply.plan(root, units, rows, ledger, dest, adapter, now)
    if cmd == "next":
        return apply.next_op(root, args.plan, units, ledger, dest, adapter, now)
    if cmd == "status":
        return apply.status(root, units, ledger, dest, adapter)
    data, bad = _read_stdin()
    if bad:
        return apply.Outcome([bad])
    if cmd == "observe":
        return apply.observe(root, dest, adapter, args.unit, data, now)
    if cmd == "readback":
        return apply.readback(root, args.op, data, ledger, dest, adapter)
    if cmd == "record":
        return apply.record(root, args.op, data, units, ledger, dest, adapter, now)
    return apply.adopt(root, args.unit, data, units, ledger, dest, adapter, now, accept=args.accept)


def _results_json(results: list[CheckResult]) -> list[dict]:
    return [{"check_id": r.check_id, "status": r.status.value, "message": r.message, "location": r.location}
            for r in results]


def main(argv: list[str] | None = None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    common.add_argument("--json", action="store_true", help="print one JSON object instead of the table")
    parser = argparse.ArgumentParser(description="Zavisha publish.")
    sub = parser.add_subparsers(dest="command", required=True)
    setup = sub.add_parser("setup", parents=[common],
                           help="validate destination and identity field, print or write the config")
    setup.add_argument("--target", required=True, choices=["clickup", "jira"])
    setup.add_argument("--container", action="append", metavar="KEY=VALUE",
                       help="clickup: list_id, workspace_id; jira: cloud_id, project_key, issue_type")
    setup.add_argument("--identity", required=True, metavar="FIELD_ID", help="id of the text identity field")
    setup.add_argument("--write", action="store_true", help="write the publish block to .zavisha/config.yml")
    sub.add_parser("fetch-list", parents=[common], help="start an observation run, print read/search calls")
    sub.add_parser("observe", parents=[common], help="store one observation from stdin").add_argument(
        "--unit", required=True)
    sub.add_parser("plan", parents=[common], help="build and save a plan; never writes to the tracker")
    sub.add_parser("next", parents=[common], help="mark the next write in_flight and print its call").add_argument(
        "--plan", required=True)
    sub.add_parser("readback", parents=[common], help="print the read call for the item a write created").add_argument(
        "--op", required=True)
    sub.add_parser("record", parents=[common], help="record a write result and its read-back").add_argument(
        "--op", required=True)
    adopt = sub.add_parser("adopt", parents=[common], help="take over the tracker item found by identity")
    adopt.add_argument("--unit", required=True)
    adopt.add_argument("--accept", action="store_true",
                       help="record the item as published even when its content differs (human choice)")
    sub.add_parser("import", parents=[common], help="import tracker-side content as a new masked source").add_argument(
        "--unit", required=True)
    sub.add_parser("status", parents=[common], help="ledger state, in_flight operations, orphans")
    args = parser.parse_args(argv)
    args.root = str(Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd()).resolve())
    sys.stdout.reconfigure(encoding="utf-8")
    if args.command == "setup":
        results, shown = run_setup(args)
        code = exit_code(results)
        if args.json:
            sys.stdout.write(json.dumps({"command": "setup", "exit_code": code, "results": _results_json(results),
                                         "config": shown}, ensure_ascii=False, indent=2) + "\n")
            return code
        sys.stdout.write(format_results(results))
        if shown and code == 0:
            sys.stdout.write("\nConfig change (.zavisha/config.yml):\n\n" + shown)
            sys.stdout.write(f"\nThe identity field is created by a human in the tracker (no adapter creates it):\n"
                             f"name it '{IDENTITY_FIELD_NAME}', type text (ClickUp short text; Jira text field, "
                             "single line).\n")
        return code
    outcome = run_import(args) if args.command == "import" else run_apply(args)
    code = outcome.exit_code
    if args.json:
        sys.stdout.write(json.dumps({"command": args.command, "exit_code": code,
                                     "results": _results_json(outcome.results), **outcome.payload},
                                    ensure_ascii=False, indent=2) + "\n")
        return code
    sys.stdout.write(format_results(outcome.results))
    if outcome.payload.get("plan_id"):
        sys.stdout.write(f"\nplan_id: {outcome.payload['plan_id']}\n")
    if args.command == "import" and outcome.payload.get("source_id"):
        sys.stdout.write(f"\nsource_id: {outcome.payload['source_id']}\npath: {outcome.payload['path']}\n")
        return code
    shown = {k: v for k, v in outcome.payload.items() if k not in ("plan_id", "items") and v not in (None, [], {})}
    if shown:
        sys.stdout.write("\n" + json.dumps(shown, ensure_ascii=False, indent=2) + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
