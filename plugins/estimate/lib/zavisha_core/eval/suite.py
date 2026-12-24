"""Eval suite discovery, run keys and run records."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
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
    turn_usage: list[dict[str, int]] = field(default_factory=list)  # usage of each applied turn (I3 estimates)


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


def answer_sha(text: str) -> str:
    """Short digest of a run's answer (its last message): a stored vote, verdict or grade counts only for the
    answer it was given on, so a run whose answer was replaced (a native case run again) is graded again."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def record_written_at(series_dir: Path, custom_id: str) -> float | None:
    """When the run's record was last written (file time), None when there is none. For grades kept from before
    answer digests existed: such a grade counts only when it is not older than the record."""
    try:
        return (Path(series_dir) / "runs" / f"{custom_id}.json").stat().st_mtime
    except OSError:
        return None


def legacy_current(given_at: float | None, written_at: float | None) -> bool:
    """A grade without an answer digest still counts unless its run's record was written after it (one second of
    slack for times kept to the second)."""
    return given_at is None or written_at is None or given_at + 1 > written_at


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


ATTESTATION_FILE = "attestation.yml"  # written by release.attest into evals/<skill>/; not part of the cases


def tree_digest(folder: Path, exclude: tuple[str, ...] = ()) -> str | None:
    """SHA-256 over the sorted relative paths and bytes of every file under `folder` (bytecode caches
    left out, and top-level files named in `exclude`); None when the folder does not exist. The skill
    digest rule of the attestation (Task 16)."""
    folder = Path(folder)
    if not folder.is_dir():
        return None
    h = hashlib.sha256()
    files = sorted((p.relative_to(folder).as_posix(), p) for p in folder.rglob("*")
                   if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
                   and p.relative_to(folder).as_posix() not in exclude)
    for rel, path in files:
        data = path.read_bytes()
        h.update(f"{rel}\0{len(data)}\0".encode("utf-8"))
        h.update(data)
    return h.hexdigest()


def evaluated_digests(plugins_root: Path, cases: list[SuiteCase]) -> dict[str, dict[str, str | None]]:
    """{"skills": {"<plugin>/<skill>": digest of skills/<skill>/}, "cases": {...: digest of evals/<skill>/}}
    for the skills of `cases` (I5: what a series evaluated, so an attestation can prove it later)."""
    root = Path(plugins_root)
    pairs = sorted({(c.plugin, c.skill) for c in cases})
    return {"skills": {f"{p}/{s}": tree_digest(root / p / "skills" / s) for p, s in pairs},
            "cases": {f"{p}/{s}": tree_digest(root / p / "evals" / s, (ATTESTATION_FILE,)) for p, s in pairs}}
