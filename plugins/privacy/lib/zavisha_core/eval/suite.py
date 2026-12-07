"""Eval suite discovery, run keys and run records."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from .cases import EvalCase, load_cases

Arm = Literal["with", "without"]


@dataclass(frozen=True)
class SuiteCase:
    plugin: str
    skill: str
    case: EvalCase


@dataclass(frozen=True)
class RunKey:
    plugin: str
    skill: str
    case: str
    arm: Arm
    n: int

    @property
    def id(self) -> str:
        return f"{self.plugin}/{self.skill}/{self.case}/{self.arm}/{self.n}"

    @property
    def custom_id(self) -> str:
        return "r" + hashlib.sha256(self.id.encode("utf-8")).hexdigest()[:40]


@dataclass
class RunRecord:
    key: RunKey
    executor: Literal["batch", "native", "ollama"]
    model: str
    status: Literal["pending", "done", "error"]
    turns: int
    stop: str | None
    last_message: str
    tool_calls: list[str]
    messages: list[dict]
    usage: dict[str, int]
    cost_usd: float
    error: str | None
    retries: int = 0


def discover(plugins_root: Path, plugins: list[str] | None = None,
             skills: list[str] | None = None) -> list[SuiteCase]:
    found: list[SuiteCase] = []
    for evals in sorted(Path(plugins_root).glob("*/evals")):
        plugin = evals.parent.name
        if plugins is not None and plugin not in plugins:
            continue
        for skill_dir in sorted(p for p in evals.iterdir() if p.is_dir()):
            skill = skill_dir.name
            if skills is not None and skill not in skills:
                continue
            found += [SuiteCase(plugin, skill, c) for c in load_cases(skill_dir)]
    return sorted(found, key=lambda s: (s.plugin, s.skill, s.case.id))


def run_keys(cases: list[SuiteCase], runs: int, arms: list[Arm]) -> list[RunKey]:
    return [RunKey(c.plugin, c.skill, c.case.id, arm, n)
            for c in cases for arm in arms for n in range(1, runs + 1)]


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".tmp", delete=False)
    try:
        with fd:
            fd.write(text.encode("utf-8"))
        os.replace(fd.name, path)
    except BaseException:
        Path(fd.name).unlink(missing_ok=True)
        raise


def save_record(series_dir: Path, rec: RunRecord) -> Path:
    path = Path(series_dir) / "runs" / f"{rec.key.custom_id}.json"
    _atomic_write(path, json.dumps(asdict(rec), ensure_ascii=False, indent=2) + "\n")
    return path


def load_records(series_dir: Path) -> dict[str, RunRecord]:
    records: dict[str, RunRecord] = {}
    for path in sorted((Path(series_dir) / "runs").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        rec = RunRecord(**{**data, "key": RunKey(**data["key"])})
        records[rec.key.id] = rec
    return records


def series_both_arms(series_dir: Path) -> bool:
    """True when the series runs both arms: `arms` of its series.json, else the arms of its run records.
    With-only graders are an indicator in such a series and scored in a `with`-only one (R27)."""
    meta = Path(series_dir) / "series.json"
    try:
        arms = json.loads(meta.read_text(encoding="utf-8")).get("arms")
    except (OSError, ValueError, AttributeError):
        arms = None
    if isinstance(arms, list):
        return {"with", "without"} <= set(arms)
    found = {rec.key.arm for rec in load_records(series_dir).values()}
    return {"with", "without"} <= found
