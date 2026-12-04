# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Anonymise a text file: uv run --script anonymize.py IN --out OUT [--level off|rules|full] [--root PATH]

Project root: --root, else $CLAUDE_PROJECT_DIR, else the current directory. The level defaults to
`privacy.level` from .zavisha/config.yml. The pseudonym map lives outside the project
($ZAVISHA_SECRETS_DIR or ~/.secrets/zavisha/<project-slug>/). Prints only counts per type and check
results, never file content or pseudonyms.
Exit codes: 0 ok, 1 failed (level full), 2 unverified or error.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.pii import anonymize_text  # noqa: E402
from zavisha_core.pseudonyms import PseudonymError, PseudonymMap  # noqa: E402
from zavisha_core.results import CheckResult, CheckStatus, exit_code, format_results  # noqa: E402

FULL_MESSAGE = "level full is planned in plan 04; rerun with --level rules if acceptable"


def _err(message: str, location: str | None = None) -> list[CheckResult]:
    return [CheckResult("privacy.anonymize", CheckStatus.ERROR, message, location)]


def _show(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix() if path.is_relative_to(root) else path.name


def _quarantine(src: Path, root: Path) -> Path:
    qdir = root / "raw" / "_quarantine"
    qdir.mkdir(parents=True, exist_ok=True)
    dest, n = qdir / src.name, 1
    while dest.exists():
        dest, n = qdir / f"{src.stem}-{n}{src.suffix}", n + 1
    if src.is_relative_to(root / "raw"):
        shutil.move(src, dest)
    else:  # never delete a file outside raw/
        shutil.copy2(src, dest)
    return dest


def run(src: Path, out: Path, level: str | None, root: Path) -> list[CheckResult]:
    root = root.resolve()
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        return _err(str(exc), ".zavisha/config.yml")
    level = level or cfg.privacy_level
    src, out = src.resolve(), out.resolve()
    if not src.is_file():
        return _err("input file not found", _show(src, root))
    if out == src:
        return _err("the output file must not be the input file", _show(src, root))

    try:
        return _apply(src, out, level, root, cfg)
    except OSError as exc:
        return _err(f"file operation failed: {exc.strerror or type(exc).__name__}", _show(out, root))


def _apply(src: Path, out: Path, level: str, root: Path, cfg) -> list[CheckResult]:
    if level == "full":
        dest = _quarantine(src, root)
        return [CheckResult("privacy.level", CheckStatus.FAILED, FULL_MESSAGE, _show(dest, root))]
    if level == "off":
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out)
        return [CheckResult("privacy.level", CheckStatus.UNVERIFIED, "privacy level off; file copied unchanged",
                            _show(out, root))]

    try:
        text = src.read_bytes().decode("utf-8")  # keep line endings as they are
    except UnicodeDecodeError:
        return _err("input is not UTF-8 text; convert it first", _show(src, root))
    try:
        pmap = PseudonymMap.for_project(root)
        pmap.load()
        masked, results = anonymize_text(text, cfg, pmap)
        pmap.save()
    except PseudonymError as exc:
        return _err(str(exc))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(masked, encoding="utf-8", newline="")
    return [CheckResult(r.check_id, r.status, r.message, r.location or _show(out, root)) for r in results]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Anonymise a text file with stable pseudonyms.")
    parser.add_argument("input")
    parser.add_argument("--out", required=True)
    parser.add_argument("--level", choices=("off", "rules", "full"), default=None,
                        help="default: privacy.level from the project config")
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    args = parser.parse_args(argv)
    root = Path(args.root or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    results = run(Path(args.input), Path(args.out), args.level, root)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(format_results(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
