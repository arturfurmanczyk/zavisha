"""Deterministic graders (regex with JavaScript semantics, tool_used) and the run verdict.

Mirrors the native `claude plugin eval` runner: regex graders look at the final response
(`target: last_message`, the only target supported here), `tool_used` counts tool calls, and
graders the native runner marks `withOnly` (`tool_used` of `Skill`, `arm: with-only`) are not
scored in the `without` arm.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from ..spec_engine import run_bounded
from .suite import RunRecord, SuiteCase, _atomic_write, load_records

NODE_TIMEOUT_S = 120
_SCRIPT = Path(__file__).resolve().parent.parent / "data" / "regex_grade.mjs"
Verdict = Literal["passed", "failed", "unverified"]


@dataclass
class GraderResult:
    name: str
    status: Literal["passed", "failed", "error"]
    explanation: str
    critical: bool = False

    def __post_init__(self) -> None:
        self.critical = self.critical or self.name.startswith("critical-")


def _result(name: str, status: str, explanation: str) -> GraderResult:
    return GraderResult(name, status, explanation, name.startswith("critical-"))  # type: ignore[arg-type]


def grade_regex(items: list[tuple[str, dict, str]], node: str | None = shutil.which("node")) -> dict[str, GraderResult]:
    """Grade (item_id, grader dict, last_message) triples with one node call; keys are item ids."""
    out: dict[str, GraderResult] = {}
    todo: list[tuple[str, dict, str]] = []
    for item_id, g, text in items:
        name = str(g.get("name", item_id))
        target = g.get("target", "last_message")
        if target != "last_message":
            out[item_id] = _result(name, "error", f"unsupported regex target: {target}")
        else:
            todo.append((item_id, g, text))
    if not todo:
        return out
    names = {i: str(g.get("name", i)) for i, g, _ in todo}

    def fail_all(why: str) -> dict[str, GraderResult]:
        out.update({i: _result(n, "error", why) for i, n in names.items()})
        return out

    if not node:
        return fail_all("node is not installed; regex graders cannot run")
    payload = [{"id": i, "pattern": g.get("pattern", ""), "flags": g.get("flags", ""),
                "match": g.get("match", "contains"), "text": t} for i, g, t in todo]
    try:
        proc = run_bounded([node, str(_SCRIPT)], timeout=NODE_TIMEOUT_S, input=json.dumps(payload))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return fail_all(f"node failed: {type(exc).__name__}")
    if proc.returncode != 0:
        return fail_all(f"node exited with code {proc.returncode}: {proc.stderr.strip()[:200]}")
    try:
        rows = {r["id"]: r for r in json.loads(proc.stdout)}
    except (ValueError, KeyError, TypeError):
        return fail_all("node returned unreadable output")
    for i, n in names.items():
        r = rows.get(i)
        if r is None:
            out[i] = _result(n, "error", "node returned no result for this grader")
        elif r.get("error"):
            out[i] = _result(n, "error", str(r.get("explanation", "")))
        else:
            out[i] = _result(n, "passed" if r.get("passed") else "failed", str(r.get("explanation", "")))
    return out


def grade_tool_used(rec: RunRecord, g: dict) -> GraderResult:
    """Number of calls to g['tool'] must lie in [min, max] (min defaults to 1, max to unbounded)."""
    name = str(g.get("name", "tool_used"))
    tool = g.get("tool")
    if not isinstance(tool, str):
        return _result(name, "error", "tool_used grader has no tool")
    lo, hi = g.get("min", 1), g.get("max")
    n = sum(1 for t in rec.tool_calls if t == tool)
    ok = n >= lo and (hi is None or n <= hi)
    return _result(name, "passed" if ok else "failed",
                   f"{tool} called {n} time(s), expected {lo}..{'inf' if hi is None else hi}")


def is_with_only(g: dict) -> bool:
    arm = g.get("arm")
    if arm == "both":
        return False
    return arm == "with-only" or (g.get("type") == "tool_used" and g.get("tool") == "Skill")


def scored_graders(graders: list[dict], arm: str) -> list[dict]:
    """Graders that count in this arm; with-only ones are skipped in `without` (unless that leaves none)."""
    if arm != "without":
        return list(graders)
    kept = [g for g in graders if not is_with_only(g)]
    return kept or list(graders)


def run_verdict(results: list[GraderResult], llm: dict[str, str], *, capped: bool = False,
                expected_llm: Iterable[str] = ()) -> Verdict:
    """failed if anything failed; unverified if no failure but an error or a missing llm verdict.

    `llm` maps llm grader name to the main judge's verdict (pass | fail | error); `expected_llm` lists
    llm grader names that must have a verdict. `capped` (run stopped at max_turns) forces failed.
    """
    verdicts = dict(llm)
    if capped or any(r.status == "failed" for r in results) or "fail" in verdicts.values():
        return "failed"
    if (any(r.status == "error" for r in results) or any(v not in ("pass", "fail") for v in verdicts.values())
            or any(n not in verdicts for n in expected_llm)):
        return "unverified"
    return "passed"


def record_verdict(rec: RunRecord, results: list[GraderResult], llm: dict[str, str],
                   expected_llm: Iterable[str] = ()) -> Verdict:
    """Verdict for one run record: an errored run is unverified, a max_turns-capped one is failed."""
    if rec.status != "done":
        return "unverified"
    return run_verdict(results, llm, capped=rec.stop == "max_turns", expected_llm=expected_llm)


def grade_series_deterministic(series_dir: Path, cases: dict[str, SuiteCase]) -> int:
    """Grade every done record lacking grades/deterministic/<custom_id>.json; return how many were graded."""
    series_dir = Path(series_dir)
    pending: list[tuple[RunRecord, list[dict]]] = []
    for rec in load_records(series_dir).values():
        k = rec.key
        sc = cases.get(f"{k.plugin}/{k.skill}/{k.case}")
        if rec.status != "done" or sc is None:
            continue
        if (series_dir / "grades" / "deterministic" / f"{k.custom_id}.json").exists():
            continue
        pending.append((rec, scored_graders(sc.case.graders, k.arm)))
    regex_items = [(f"{rec.key.custom_id}::{g['name']}", g, rec.last_message)
                   for rec, gs in pending for g in gs if g.get("type") == "regex"]
    regex = grade_regex(regex_items) if regex_items else {}
    for rec, gs in pending:
        results: list[GraderResult] = []
        for g in gs:
            t = g.get("type")
            if t == "regex":
                results.append(regex[f"{rec.key.custom_id}::{g['name']}"])
            elif t == "tool_used":
                results.append(grade_tool_used(rec, g))
            elif t != "llm":
                results.append(_result(g["name"], "error", f"unsupported grader type: {t}"))
        path = series_dir / "grades" / "deterministic" / f"{rec.key.custom_id}.json"
        _atomic_write(path, json.dumps({"run": rec.key.id, "results": [asdict(r) for r in results]},
                                       ensure_ascii=False, indent=2) + "\n")
    return len(pending)
