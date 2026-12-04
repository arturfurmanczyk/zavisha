"""Lint a skill directory: structure, frontmatter, no answers inside, card present."""
from __future__ import annotations

import re
from pathlib import Path

from .artifact import Artifact, parse_text
from .results import CheckResult, CheckStatus

NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
ANSWER_NAMES = ("case.yaml", "case.yml")
ANSWER_PREFIXES = ("expected", "answer")


def _res(check_id: str, ok: bool, ok_msg: str, fail_msg: str, loc: Path) -> CheckResult:
    return CheckResult(
        check_id, CheckStatus.PASSED if ok else CheckStatus.FAILED, ok_msg if ok else fail_msg, str(loc)
    )


def _answer_files(skill_dir: Path) -> list[Path]:
    return [
        p
        for p in sorted(skill_dir.rglob("*"))
        if p.is_file()
        and (p.name.lower() in ANSWER_NAMES or p.name.lower().startswith(ANSWER_PREFIXES))
    ]


def lint_skill(skill_dir: Path, evals_root: Path | None = None) -> list[CheckResult]:
    """skill_dir is <plugin>/skills/<skill>; evals default to <plugin>/evals."""
    skill_dir = Path(skill_dir)
    if evals_root is None:
        evals_root = skill_dir.resolve().parents[1] / "evals"
    skill_md = skill_dir / "SKILL.md"
    results: list[CheckResult] = []

    exists = skill_md.is_file()
    results.append(_res("skill.file", exists, "SKILL.md exists", "SKILL.md not found", skill_md))

    meta: dict = {}
    parse_error = ""
    if exists:
        try:
            parsed = parse_text(skill_md.read_text(encoding="utf-8"), skill_md)
        except (OSError, UnicodeDecodeError) as exc:
            parse_error = f"cannot read SKILL.md: {exc}"
        else:
            if isinstance(parsed, Artifact):
                meta = parsed.meta
            else:
                parse_error = parsed.message
    else:
        parse_error = "SKILL.md not found"

    name = meta.get("name")
    name_ok = (
        isinstance(name, str) and name == skill_dir.name and bool(NAME_RE.match(name)) and len(name) <= 64
    )
    results.append(
        _res(
            "skill.name",
            name_ok,
            "name matches directory and pattern",
            parse_error
            or f"name {name!r} must equal directory name {skill_dir.name!r}, match "
            "^[a-z0-9]+(-[a-z0-9]+)*$ and be at most 64 chars",
            skill_md,
        )
    )

    desc = meta.get("description")
    desc_ok = isinstance(desc, str) and 1 <= len(desc) <= 1024 and "Do not use" in desc
    results.append(
        _res(
            "skill.description",
            desc_ok,
            "description is 1-1024 chars and has 'Do not use'",
            parse_error or "description must be 1-1024 chars and contain 'Do not use'",
            skill_md,
        )
    )

    answers = _answer_files(skill_dir) if skill_dir.is_dir() else []
    results.append(
        _res(
            "skill.no-answers",
            not answers,
            "no case or answer files inside the skill",
            "answer/case files must live under the plugin's evals/, found: "
            + ", ".join(p.relative_to(skill_dir).as_posix() for p in answers),
            skill_dir,
        )
    )

    card = Path(evals_root) / skill_dir.name / "card.md"
    results.append(_res("skill.card", card.is_file(), "card.md exists", "card.md not found", card))
    return results
