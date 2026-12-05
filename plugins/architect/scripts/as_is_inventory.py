# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Deterministic code inventory: uv run --script as_is_inventory.py [--root PATH] [--json]

Detects the technology profile (magento2, python, jsts, monorepo) and lists modules, entry points,
integrations and data stores with evidence (`path:LINE`). Secret files (SECRET_PATTERNS) are listed as
excluded and never opened. Without a known profile the result is `unverified`. Exit code is always 0.
Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))

from zavisha_core.tech_profiles import inventory  # noqa: E402


def build(root: Path) -> dict:
    inv = inventory(root)
    data = inv.to_dict()
    if not inv.profiles:
        data.update(result="unverified", reason="no known technology profile")
    elif inv.truncated:
        data.update(result="unverified", reason="file limit reached, inventory is partial")
    else:
        data.update(result="passed", reason="")
    return data


def render(data: dict) -> str:
    out = ["# Code inventory", "", f"Result: {data['result']}" + (f" ({data['reason']})" if data["reason"] else ""),
           f"Profiles: {', '.join(data['profiles']) or 'none'}", ""]

    def section(title: str, items: list[str]) -> None:
        out.append(f"## {title}")
        out.extend(f"- {i}" for i in items) if items else out.append("- none")
        out.append("")

    section("Modules", [f"{m['name']} ({m['kind']}, {m['path']}) depends on: {', '.join(m['depends_on']) or '-'}"
                        f" [{m['evidence']}]" for m in data["modules"]])
    section("Entry points", data["entry_points"])
    section("Integrations", data["integrations"])
    section("Data stores", data["data_stores"])
    section("Excluded (secret files, not read)", data["excluded"])
    if data["notes"]:
        section("Notes", data["notes"])
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or ".")
    data = build(root)
    print(json.dumps(data, indent=2, ensure_ascii=False) if args.json else render(data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
