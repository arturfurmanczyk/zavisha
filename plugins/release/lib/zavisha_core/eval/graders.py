"""Deterministic graders (regex with JavaScript semantics, tool_used) and the run verdict.

Mirrors the native `claude plugin eval` runner: regex graders look at the final response
(`target: last_message`, the only target supported here), `tool_used` counts tool calls, and
graders the native runner marks `withOnly` (`tool_used` of `Skill`, `arm: with-only`) are not
scored in the `without` arm. In a series with both arms they are an indicator only (ruling R27, like the
native runner's with/without ablation): graded in the `with` arm, stored with `indicator: true`, reported
apart and never part of the run verdict. In a series with only the `with` arm they are scored.

`tool_used` honours `input_match` like the native runner: only calls whose `JSON.stringify(input)` matches
`new RegExp(input_match)` count; the inputs come from the `tool_use` blocks in the run's messages.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

from ..child_env import node_env
from ..spec_engine import run_bounded
from .suite import (RunRecord, SuiteCase, _atomic_write, answer_sha, legacy_current, load_records,
                    record_written_at, series_both_arms)

run = run_bounded  # tests replace this hook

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


def grade_regex(items: list[tuple[str, dict, str | dict]], node: str | None = shutil.which("node")
                ) -> dict[str, GraderResult]:
    """Grade (item_id, grader dict, last_message) triples with one node call; keys are item ids. A text
    given as {"json": value} is matched as JSON.stringify(value) (tool_used input_match)."""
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
                "match": g.get("match", "contains"),
                **({"json": t["json"]} if isinstance(t, dict) else {"text": t})} for i, g, t in todo]
    try:
        proc = run([node, str(_SCRIPT)], timeout=NODE_TIMEOUT_S, input=json.dumps(payload), env=node_env())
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


def tool_uses(rec: RunRecord) -> list[tuple[str, dict]]:
    """(name, input) of every tool call, in order, from the assistant messages of the run."""
    out: list[tuple[str, dict]] = []
    for m in rec.messages:
        if m.get("role") != "assistant" or not isinstance(m.get("content"), list):
            continue
        for b in m["content"]:
            if isinstance(b, dict) and b.get("type") == "tool_use":
                out.append((str(b.get("name")), b.get("input") if isinstance(b.get("input"), dict) else {}))
    return out


def input_match_items(rec: RunRecord, g: dict, prefix: str) -> list[tuple[str, dict, dict]]:
    """Regex items (item id, grader, {"json": input}) for the calls of g['tool'] when g has input_match."""
    pattern = g.get("input_match")
    if not isinstance(pattern, str):
        return []
    rx = {"name": str(g.get("name", "tool_used")), "pattern": pattern, "flags": "", "match": "contains"}
    return [(f"{prefix}::input::{i}", rx, {"json": inp})
            for i, (name, inp) in enumerate(tool_uses(rec)) if name == g.get("tool")]


def grade_tool_used(rec: RunRecord, g: dict, input_results: dict[str, GraderResult] | None = None,
                    prefix: str = "tu") -> GraderResult:
    """Number of calls to g['tool'] (only those whose input matches g['input_match'], if set) must lie in
    [min, max] (min defaults to 1, max to unbounded). `input_results` holds the node results of
    `input_match_items(rec, g, prefix)`; without it the inputs are matched here with one node call."""
    name = str(g.get("name", "tool_used"))
    tool = g.get("tool")
    if not isinstance(tool, str):
        return _result(name, "error", "tool_used grader has no tool")
    lo, hi = g.get("min", 1), g.get("max")
    if isinstance(g.get("input_match"), str):
        items = input_match_items(rec, g, prefix)
        if input_results is None:
            input_results = grade_regex(items) if items else {}
        hits = [input_results.get(i) for i, _, _ in items]
        bad = next((h for h in hits if h is None or h.status == "error"), "none")
        if bad != "none":
            return _result(name, "error", "input_match could not be checked: "
                           + (bad.explanation if bad is not None else "no result"))
        n = sum(1 for h in hits if h.status == "passed")
        what = f"{tool} called {n} time(s) with input matching {g['input_match']}"
    else:
        n = sum(1 for t in rec.tool_calls if t == tool)
        what = f"{tool} called {n} time(s)"
    ok = n >= lo and (hi is None or n <= hi)
    return _result(name, "passed" if ok else "failed", f"{what}, expected {lo}..{'inf' if hi is None else hi}")


def is_with_only(g: dict) -> bool:
    arm = g.get("arm")
    if arm == "both":
        return False
    return arm == "with-only" or (g.get("type") == "tool_used" and g.get("tool") == "Skill")


def scored_graders(graders: list[dict], arm: str, *, both_arms: bool) -> list[dict]:
    """Graders that count in this arm. With-only ones are skipped in `without`, and in a series with both
    arms (`both_arms`) in `with` too, where they are an indicator (R27); a list left empty keeps them all."""
    if arm != "without" and not both_arms:
        return list(graders)
    kept = [g for g in graders if not is_with_only(g)]
    return kept or list(graders)


def indicator_graders(graders: list[dict], arm: str, *, both_arms: bool) -> list[dict]:
    """With-only graders graded in the `with` arm of a two-arm series but never scored (R27)."""
    scored = {id(g) for g in scored_graders(graders, arm, both_arms=both_arms)}
    if arm == "without":
        return []
    return [g for g in graders if id(g) not in scored]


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


def graders_digest(graders: list[dict]) -> str:
    """Digest of the deterministic grader definitions a grade file was made with (Task 15: graders may change
    after results are seen; a grade file of other definitions is stale and graded again)."""
    det = [g for g in graders if g.get("type") != "llm"]
    return hashlib.sha256(json.dumps(det, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _det_graders(sc: SuiteCase, arm: str, both_arms: bool) -> list[tuple[dict, bool]]:
    gs = [(g, False) for g in scored_graders(sc.case.graders, arm, both_arms=both_arms)]
    return gs + [(g, True) for g in indicator_graders(sc.case.graders, arm, both_arms=both_arms)]


def current_det_digest(sc: SuiteCase, arm: str, both_arms: bool) -> str:
    return graders_digest([{**g, "indicator": ind} for g, ind in _det_graders(sc, arm, both_arms)])


def _stored_digest(path: Path) -> str | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data.get("graders_digest") if isinstance(data, dict) else None


def _det_current(series_dir: Path, rec: RunRecord, digest: str) -> bool:
    """The run's deterministic grade file was made with these grader definitions and on this answer (its
    `answer_sha`; a file from before answer digests counts unless the run's record was written after it)."""
    path = series_dir / "grades" / "deterministic" / f"{rec.key.custom_id}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        given_at = path.stat().st_mtime
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict) or data.get("graders_digest") != digest:
        return False
    if data.get("answer_sha") is not None:
        return data["answer_sha"] == answer_sha(rec.last_message)
    return legacy_current(given_at, record_written_at(series_dir, rec.key.custom_id))


def _runner_results(series_dir: Path, custom_id: str) -> dict[str, dict]:
    """grader name -> result row the native runner reported (grades/native/<custom_id>.json); {} when absent."""
    try:
        data = json.loads((series_dir / "grades" / "native" / f"{custom_id}.json").read_text(encoding="utf-8"))
        return {str(r["name"]): r for r in data["results"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def grade_series_deterministic(series_dir: Path, cases: dict[str, SuiteCase], *,
                               both_arms: bool | None = None, native: bool = False) -> int:
    """Grade every done record whose grades/deterministic/<custom_id>.json is missing or was made with other
    grader definitions (`graders_digest`); return how many were graded.

    `both_arms` defaults to the series' own arms (series.json, else the arms of its records). Indicator
    graders (R27) are graded too and stored with `indicator: true`.

    `native=True` grades the imported native answers (the `native/` sub-series) the same way, so a changed
    regex applies to them too. A native record keeps no tool calls, so a `tool_used` row is the runner's own
    result (marked `source: runner`, left out when the runner did not report it), and a record without a
    stored answer is skipped: the report then keeps using the runner's results for it."""
    series_dir = Path(series_dir)
    if both_arms is None:
        both_arms = series_both_arms(series_dir)
    pending: list[tuple[RunRecord, list[tuple[dict, bool]], str]] = []
    for rec in load_records(series_dir).values():
        k = rec.key
        sc = cases.get(f"{k.plugin}/{k.skill}/{k.case}")
        if rec.status != "done" or sc is None or (native and not rec.last_message):
            continue
        digest = current_det_digest(sc, k.arm, both_arms)
        if _det_current(series_dir, rec, digest):
            continue
        pending.append((rec, _det_graders(sc, k.arm, both_arms), digest))
    regex_items: list[tuple[str, dict, object]] = []
    for rec, gs, _ in pending:
        for g, _ in gs:
            prefix = f"{rec.key.custom_id}::{g['name']}"
            if g.get("type") == "regex":
                regex_items.append((prefix, g, rec.last_message))
            elif g.get("type") == "tool_used" and not native:
                regex_items += input_match_items(rec, g, prefix)
    regex = grade_regex(regex_items) if regex_items else {}  # type: ignore[arg-type]
    for rec, gs, digest in pending:
        rows: list[dict] = []
        runner = _runner_results(series_dir, rec.key.custom_id) if native else {}
        for g, indicator in gs:
            t = g.get("type")
            prefix = f"{rec.key.custom_id}::{g['name']}"
            if t == "tool_used" and native:
                if g["name"] in runner:
                    row = runner[g["name"]]
                    rows.append({"name": g["name"], "status": row.get("status"),
                                 "explanation": str(row.get("explanation", "")), "critical": bool(row.get("critical")),
                                 "source": "runner", **({"indicator": True} if indicator else {})})
                continue
            if t == "regex":
                r = regex[prefix]
            elif t == "tool_used":
                r = grade_tool_used(rec, g, regex, prefix)
            elif t != "llm":
                r = _result(g["name"], "error", f"unsupported grader type: {t}")
            else:
                continue
            rows.append({**asdict(r), **({"indicator": True} if indicator else {})})
        path = series_dir / "grades" / "deterministic" / f"{rec.key.custom_id}.json"
        _atomic_write(path, json.dumps({"run": rec.key.id, "graders_digest": digest,
                                        "answer_sha": answer_sha(rec.last_message), "results": rows},
                                       ensure_ascii=False, indent=2) + "\n")
    return len(pending)
