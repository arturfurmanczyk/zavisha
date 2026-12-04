"""Eval cases in Claude Code's native plugin-eval format (case.yaml, schema 1.1)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..results import CheckResult, CheckStatus

CASE_TYPES = ("hard", "valid", "incomplete", "injection")
SCHEMA_VERSION = "1.1"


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
    tags = data.get("tags")
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise bad("tags must be a list including exactly one of " + ", ".join(CASE_TYPES))
    types = [t for t in tags if t in CASE_TYPES]
    if len(types) != 1:
        raise bad("tags must include exactly one of " + ", ".join(CASE_TYPES))
    return EvalCase(name, types[0], list(tags), prompt, graders, path.parent)


def load_cases(skill_eval_dir: Path) -> list[EvalCase]:
    paths = sorted(Path(skill_eval_dir).glob("*/case.yaml"))
    return sorted((_load_case(p) for p in paths), key=lambda c: c.id)


def check_case_coverage(cases: list[EvalCase]) -> list[CheckResult]:
    present = {c.type for c in cases}
    return [
        CheckResult(
            f"cases.{t}",
            CheckStatus.PASSED if t in present else CheckStatus.FAILED,
            f"{t} case present" if t in present else f"missing a '{t}' case",
        )
        for t in CASE_TYPES
    ]
