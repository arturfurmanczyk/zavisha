"""Upgrade: preview how workshop-managed files differ from the current plugin templates.

`plan_upgrade` reuses `plan_init` with the project's own configuration and keeps only the changes to files the
workshop manages (the Zavisha block in CLAUDE.md and .gitignore, the permission rules in .claude/settings.json,
and `zavisha-managed: true` agents). Knowledge files are never changed; a template section the file lacks is
only reported as a suggestion. Applying goes through `scaffold.apply_changes` (all or nothing).
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path

import yaml

from .artifact import Artifact, parse_text
from .config import ConfigError
from .results import CheckResult, CheckStatus
from .scaffold import Change, _read, plan_init
from .templates_spec import TEMPLATE_SECTIONS

MANAGED_FILES = ("CLAUDE.md", ".claude/settings.json", ".gitignore")
AGENT_PREFIX = ".claude/agents/zavisha-"
LAYER_FILES = ("product", "domain", "architecture")
CONFIG_REL = ".zavisha/config.yml"  # locations in rows are relative to the project


def _no_config(message: str, location: str | None = None) -> tuple[list[Change], list[CheckResult]]:
    return [], [CheckResult("upgrade.config", CheckStatus.ERROR, message, location)]


_VIA_LINK = re.compile(r" \(via link '(.+)'\)$")


def _requested_path(change: Change) -> str:
    """The path plan_init was asked for: a link is resolved in change.path, but the reason names the asked path."""
    m = _VIA_LINK.search(change.reason)
    return m.group(1) if m else change.path.as_posix()


def _is_managed_path(rel: str) -> bool:
    return rel in MANAGED_FILES or (rel.startswith(AGENT_PREFIX) and rel.endswith(".md"))


def _template_sections(template_text: str, name: str) -> list[str]:
    parsed = parse_text(template_text, Path(f"{name}.md"))
    if isinstance(parsed, Artifact):
        return list(parsed.sections)
    return list(TEMPLATE_SECTIONS.get(name, []))


def _section_suggestions(root: Path, templates_dir: Path) -> list[CheckResult]:
    results: list[CheckResult] = []
    for name in LAYER_FILES:
        rel = f"knowledge/{name}.md"
        path = root / rel
        if not path.is_file():
            continue
        try:
            wanted = _template_sections(_read(templates_dir / "knowledge" / f"{name}.md"), name)
            text = _read(path)
        except (OSError, UnicodeDecodeError) as exc:
            results.append(CheckResult("upgrade.knowledge-section", CheckStatus.UNVERIFIED,
                                       f"cannot compare sections: {exc}", rel))
            continue
        art = parse_text(text, path)
        if not isinstance(art, Artifact):
            results.append(CheckResult("upgrade.knowledge-section", CheckStatus.UNVERIFIED,
                                       f"cannot compare sections: {art.message}", rel))
            continue
        for sid in wanted:
            if sid not in art.sections:
                results.append(CheckResult(
                    "upgrade.knowledge-section", CheckStatus.UNVERIFIED,
                    f"the new template has section '{sid}' (<!-- section: {sid} -->); add it by hand, "
                    "knowledge files are never changed by upgrade", rel))
    return results


def plan_upgrade(root: Path, templates_dir: Path) -> tuple[list[Change], list[CheckResult]]:
    """Changes that bring managed files up to the templates, plus notes. Pure: writes nothing, never raises."""
    try:
        return _plan_upgrade(Path(root), Path(templates_dir))
    except Exception as exc:  # noqa: BLE001 - the promise is: never raises
        return _no_config(f"cannot plan the upgrade: {type(exc).__name__}: {exc}")


def _plan_upgrade(root: Path, templates_dir: Path) -> tuple[list[Change], list[CheckResult]]:
    path = root / ".zavisha" / "config.yml"
    if not path.is_file():
        return _no_config("no .zavisha/config.yml; run /zavisha:init first", CONFIG_REL)
    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return _no_config(f"cannot read .zavisha/config.yml: {exc}", CONFIG_REL)
    if config is None:
        config = {}
    if (isinstance(config, dict) and isinstance(config.get("privacy"), dict)
            and config["privacy"].get("level") is False):
        config["privacy"]["level"] = "off"  # YAML 1.1 reads a bare off as false
    try:
        planned = plan_init(root, config, templates_dir)
        notes = _section_suggestions(root, templates_dir)
    except (ConfigError, OSError, UnicodeDecodeError, ValueError) as exc:
        return _no_config(f"cannot plan the upgrade: {exc}", CONFIG_REL)
    changes: list[Change] = []
    for change in planned:
        asked = _requested_path(change)  # decide on the requested path, not the one behind a link
        if not _is_managed_path(asked):
            continue  # config.yml and knowledge/ are never touched
        if change.action in ("create", "update", "error"):
            changes.append(change)
        elif change.action == "skip" and asked.startswith(AGENT_PREFIX) and "user-owned" in change.reason:
            changes.append(change)  # shown with its reason, never written
    return changes, notes


def actionable(changes: list[Change]) -> list[Change]:
    """The changes that would write (create/update) or block (error); skips are information only."""
    return [c for c in changes if c.action in ("create", "update", "error")]


def _diff_lines(text: str) -> list[str]:
    lines = text.splitlines(keepends=True)
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += "\n\\ No newline at end of file\n"
    return lines


def render_diff(root: Path, changes: list[Change]) -> str:
    """Unified diff of every create/update against the current file content."""
    root = Path(root)
    out: list[str] = []
    for change in changes:
        if change.action not in ("create", "update"):
            continue
        rel = change.path.as_posix()
        old = ""
        if (root / change.path).is_file():
            try:
                old = _read(root / change.path)
            except (OSError, UnicodeDecodeError):
                old = ""
        diff = difflib.unified_diff(
            _diff_lines(old), _diff_lines(change.content or ""),
            fromfile="/dev/null" if change.action == "create" else f"a/{rel}", tofile=f"b/{rel}")
        out.append("".join(diff))
    return "".join(out)
