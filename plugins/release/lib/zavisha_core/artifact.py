"""Knowledge artifacts: Markdown with YAML frontmatter and section markers."""
from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field
from pathlib import Path

from .results import CheckResult, CheckStatus

SECTION_RE = re.compile(r"<!--\s*section:\s*([a-z0-9-]+)\s*-->")
REQUIRED_FIELDS = ("layer", "version", "date", "owner", "review_by", "status", "ai_generated", "sources")
STATUSES = ("draft", "approved")
LAYERS = ("product", "domain", "architecture")
# Template placeholders for `owner`: allowed in a draft, refused once the artifact is approved.
OWNER_PLACEHOLDERS = frozenset({"tbd", "todo", "?", "-", "n/a", "none", "unknown"})


@dataclass
class Artifact:
    path: Path
    meta: dict
    body: str
    sections: dict[str, str]
    duplicate_sections: list[str] = field(default_factory=list)


def _error(path: Path, message: str, line: int | None = None) -> CheckResult:
    location = f"{path}:{line}" if line else str(path)
    return CheckResult("artifact.parse", CheckStatus.ERROR, message, location)


def _split_sections(body: str) -> tuple[dict[str, str], list[str]]:
    sections: dict[str, str] = {}
    duplicates: list[str] = []
    matches = list(SECTION_RE.finditer(body))
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        sid = m.group(1)
        if sid in sections:
            if sid not in duplicates:
                duplicates.append(sid)
            continue
        sections[sid] = body[m.end():end]
    return sections, duplicates


def parse_artifact(path: Path) -> Artifact | CheckResult:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return _error(path, f"cannot read artifact: {exc}")
    return parse_text(text, path)


def parse_text(text: str, path: Path) -> Artifact | CheckResult:
    """Parse artifact text (as if it were stored at path). Never raises.

    PyYAML is imported here, not at module level, so the guard hooks (standard library only, plain `python`) can
    import modules that import this one without it."""
    import yaml

    path = Path(path)
    lines = text.lstrip("\ufeff").splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return _error(path, "missing frontmatter: file must start with '---'", 1)
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return _error(path, "unterminated frontmatter: closing '---' not found", 1)
    try:
        meta = yaml.safe_load("".join(lines[1:end]))
    except (yaml.YAMLError, ValueError, OverflowError, TypeError) as exc:
        mark = getattr(exc, "problem_mark", None)
        line = mark.line + 2 if mark is not None else None  # +1 for 1-based, +1 for opening '---'
        return _error(path, f"invalid YAML frontmatter: {exc}", line)
    if not isinstance(meta, dict):
        return _error(path, "frontmatter must be a YAML mapping", 1)
    body = "".join(lines[end + 1:])
    sections, duplicates = _split_sections(body)
    return Artifact(path, meta, body, sections, duplicates)


def _blank(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def validate_metadata(artifact: Artifact) -> list[CheckResult]:
    meta = artifact.meta
    loc = str(artifact.path)
    results: list[CheckResult] = []

    def add(name: str, ok: bool, ok_msg: str, fail_msg: str) -> None:
        results.append(
            CheckResult(
                f"meta.{name}",
                CheckStatus.PASSED if ok else CheckStatus.FAILED,
                ok_msg if ok else fail_msg,
                loc,
            )
        )

    approved = meta.get("status") == "approved"
    for name in REQUIRED_FIELDS:
        value = meta.get(name)
        if name == "sources":
            ok = isinstance(value, list) and (bool(value) or not approved)
            add(name, ok, "sources present",
                "sources must be a list" + (" and non-empty when approved" if approved else ""))
        elif name == "ai_generated":
            add(name, isinstance(value, bool), "ai_generated is boolean",
                "ai_generated must be true or false")
        elif name == "status":
            add(name, value in STATUSES, f"status is {value}",
                f"status must be one of {', '.join(STATUSES)}")
        elif name == "layer":
            add(name, value in LAYERS, f"layer is {value}",
                f"layer must be one of {', '.join(LAYERS)}")
        elif name in ("date", "review_by"):
            ok = isinstance(value, (datetime.date, datetime.datetime)) or (
                isinstance(value, str) and not _blank(value))
            add(name, ok, f"{name} present", f"{name} is missing or empty")
        elif name == "owner" and approved and isinstance(value, str) \
                and value.strip().lower() in OWNER_PLACEHOLDERS:
            add(name, False, "", f"owner is a placeholder ('{value.strip()}'); name the real owner before approval")
        else:
            add(name, not _blank(value) and not isinstance(value, (list, dict, bool)),
                f"{name} present", f"{name} is missing or empty")
    if approved:
        add("verified_by", not _blank(meta.get("verified_by")),
            "verified_by present", "verified_by is required when status is approved")
    return results


def required_sections(artifact: Artifact, section_ids: list[str]) -> list[CheckResult]:
    loc = str(artifact.path)
    results: list[CheckResult] = []
    for sid in section_ids:
        content = artifact.sections.get(sid)
        if content is None:
            results.append(CheckResult(f"section.{sid}", CheckStatus.FAILED,
                                       f"required section '{sid}' is missing", loc))
        elif not content.strip():
            results.append(CheckResult(f"section.{sid}", CheckStatus.FAILED,
                                       f"required section '{sid}' is empty", loc))
        else:
            results.append(CheckResult(f"section.{sid}", CheckStatus.PASSED,
                                       f"section '{sid}' present", loc))
    for sid in artifact.duplicate_sections:
        results.append(CheckResult(f"section.{sid}", CheckStatus.FAILED,
                                   f"duplicate section '{sid}' (first occurrence kept)", loc))
    return results
