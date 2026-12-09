"""Eval cases in Claude Code's native plugin-eval format (case.yaml, schema 1.1)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..results import CheckResult, CheckStatus

CASE_TYPES = ("hard", "valid", "incomplete", "injection")
EXTRA_TYPES = ("regression",)
DEFAULT_MAX_TURNS = 6
SCHEMA_VERSION = "1.1"
GRADER_TYPES = ("regex", "tool_used", "tool_order", "file_exists", "llm", "baseline")
# Description start of a case drafted by feedback triage: unreviewed, so never counted for coverage or scored.
DRAFT_PREFIX = "DRAFT from triage, review graders before use:"


class CaseError(Exception):
    """A case.yaml is malformed. Cases are developer-authored, so this fails loudly."""


@dataclass
class EvalCase:
    id: str
    type: str
    tags: list[str]
    prompt: str
    graders: list[dict]
    dir: Path = field(default_factory=Path)
    max_turns: int = DEFAULT_MAX_TURNS
    allowed_tools: list[str] = field(default_factory=list)
    draft: bool = False  # drafted by triage and not reviewed yet (description starts with DRAFT_PREFIX)


def _load_case(path: Path) -> EvalCase:
    def bad(message: str) -> CaseError:
        return CaseError(f"{path}: {message}")

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise bad(f"cannot read case: {exc}") from exc
    if not isinstance(data, dict):
        raise bad("case must be a YAML mapping")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise bad(f'schema_version must be "{SCHEMA_VERSION}"')
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        raise bad("missing name")
    execution = data.get("execution")
    prompt = execution.get("prompt") if isinstance(execution, dict) else None
    if not isinstance(prompt, str) or not prompt.strip():
        raise bad("missing execution.prompt")
    graders = data.get("graders")
    if not isinstance(graders, list) or not graders or not all(isinstance(g, dict) for g in graders):
        raise bad("graders must be a non-empty list of mappings")
    for i, g in enumerate(graders):
        gname = g.get("name")
        if not isinstance(gname, str) or not gname.strip():
            raise bad(f"grader #{i + 1} has no name")
        if g.get("type") not in GRADER_TYPES:
            raise bad(f"grader {gname!r}: type must be one of " + ", ".join(GRADER_TYPES))
        pattern = g.get("pattern")
        if g["type"] == "regex" and isinstance(pattern, str) and pattern.lstrip().startswith("(?"):
            raise bad(
                f"grader {gname!r}: inline regex flag groups such as (?i) do not compile in the "
                "native (JavaScript) runner; use the 'flags' field instead"
            )
        if g["type"] == "regex":
            match = g.get("match", "contains")
            if not (match in ("contains", "not_contains") or (isinstance(match, str) and re.fullmatch(r"count:\d+", match))):
                raise bad(f"grader {gname!r}: match must be contains, not_contains or count:N")
            if not re.fullmatch(r"[dgimsuvy]*", str(g.get("flags", ""))):
                raise bad(f"grader {gname!r}: flags must be JS RegExp flags (d g i m s u v y)")
    names = [g["name"] for g in graders]
    if len(set(names)) != len(names):
        raise bad("duplicate grader names")
    tags = data.get("tags")
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise bad("tags must be a list including exactly one of " + ", ".join(CASE_TYPES))
    types = [t for t in tags if t in CASE_TYPES]
    if len(types) != 1 or any(t not in CASE_TYPES + EXTRA_TYPES for t in types):
        raise bad("tags must include exactly one of " + ", ".join(CASE_TYPES))
    if name != path.parent.name:
        raise bad(f"name {name!r} must equal the case directory name {path.parent.name!r}")
    max_turns = execution.get("max_turns", DEFAULT_MAX_TURNS)
    if isinstance(max_turns, bool) or not isinstance(max_turns, int) or max_turns < 1:
        raise bad("execution.max_turns must be a positive integer")
    allowed = execution.get("allowed_tools", [])
    if not isinstance(allowed, list) or not all(isinstance(a, str) for a in allowed):
        raise bad("execution.allowed_tools must be a list of tool names")
    description = data.get("description")
    draft = isinstance(description, str) and description.lstrip().startswith(DRAFT_PREFIX)
    return EvalCase(name, types[0], list(tags), prompt, graders, path.parent, max_turns, list(allowed), draft)


def load_cases(skill_eval_dir: Path) -> list[EvalCase]:
    paths = sorted(Path(skill_eval_dir).glob("*/case.yaml"))
    cases = sorted((_load_case(p) for p in paths), key=lambda c: c.id)
    ids = [c.id for c in cases]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise CaseError(f"{skill_eval_dir}: duplicate case ids: {', '.join(dupes)}")
    return cases


def check_case_coverage(cases: list[EvalCase]) -> list[CheckResult]:
    """One row per base type; a triage draft (not reviewed yet) does not count as coverage."""
    present = {c.type for c in cases if not c.draft}
    return [
        CheckResult(
            f"cases.{t}",
            CheckStatus.PASSED if t in present else CheckStatus.FAILED,
            f"{t} case present" if t in present else f"missing a '{t}' case",
        )
        for t in CASE_TYPES
    ]
