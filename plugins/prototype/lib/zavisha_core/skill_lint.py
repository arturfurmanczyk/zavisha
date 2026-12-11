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


NEXT_STEPS_HEADING = "## Next steps"
COMMAND_REF_RE = re.compile(r"(?<![\w/])/[a-z0-9-]+:[a-z0-9-]+")


def repo_commands(plugins_root: Path) -> set[str]:
    """Return '/<plugin>:<skill>' for every <plugins_root>/*/skills/*/SKILL.md."""
    plugins_root = Path(plugins_root)
    return {
        f"/{md.parents[2].name}:{md.parent.name}"
        for md in plugins_root.glob("*/skills/*/SKILL.md")
        if md.is_file()
    }


def _next_steps_section(text: str) -> str | None:
    """Text from the '## Next steps' heading to the next '## ' line (or end); None if absent."""
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.rstrip() == NEXT_STEPS_HEADING), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start + 1 : end])


def lint_next_steps(skill_dir: Path, commands: set[str]) -> list[CheckResult]:
    """Check the skill has a '## Next steps' section and that every /plugin:skill in it exists.

    Always returns both checks; refs is reported as failed when the heading is missing.
    """
    skill_md = Path(skill_dir) / "SKILL.md"
    try:
        section = _next_steps_section(skill_md.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        section = None
    present = section is not None
    results = [
        _res(
            "skill.next-steps",
            present,
            "has a '## Next steps' section",
            "SKILL.md has no '## Next steps' section (or cannot be read)",
            skill_md,
        )
    ]
    unknown = sorted({ref for ref in COMMAND_REF_RE.findall(section or "") if ref not in commands})
    results.append(
        _res(
            "skill.next-steps.refs",
            present and not unknown,
            "all command references in Next steps exist",
            "no Next steps section to check" if not present else "unknown command(s) in Next steps: " + ", ".join(unknown),
            skill_md,
        )
    )
    return results


USER_COMMAND_PHRASES = (
    "for the user to run",
    "the human runs it",
    "a human runs it",
    "commit or stash",
    "let the human fix",
    "for a human to run",
    "a human installs",
    "print the command for the user",
    "tell the user to install",
)


APPROVE_COMMANDS = ("/zavisha:approve", "approve.py")


def lint_user_commands(skill_dir: Path) -> list[CheckResult]:
    """Fail when SKILL.md tells the user to run a command themselves (lines naming the approve command are exempt)."""
    skill_md = Path(skill_dir) / "SKILL.md"
    try:
        lines = skill_md.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        lines = []
    hits = [
        i
        for i, ln in enumerate(lines, start=1)
        if any(p in ln.lower() for p in USER_COMMAND_PHRASES)
        and not any(c in ln.lower() for c in APPROVE_COMMANDS)
    ]
    return [
        _res(
            "skill.user-commands",
            not hits,
            "no instruction for the user to run a command",
            "SKILL.md tells the user to run a command (line " + ", ".join(map(str, hits)) + ")",
            skill_md,
        )
    ]
