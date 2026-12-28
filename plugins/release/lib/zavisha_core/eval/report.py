"""Evaluation report: pass rates with and without the skill, flakiness, judges, fidelity, cost, release bar.

Everything is computed from files in a series directory (run records and grade files); nothing here calls
a model. Per-run verdicts reuse ``graders.record_verdict``.

Runs counted per skill are the queue runs (executor batch or ollama) in ``<series>/runs``. Native runs live
in the sub-series ``<series>/native`` and feed fidelity, critical failures and cost; they are not part of
the pass rates.

Native verdicts use the primary judge when ``grade`` judged the native answers with it (grade files in
``<series>/native/grades/<primary judge>``), else the runner's own judge (``native-haiku``). Fidelity names the
judge it used; only the first compares native and queue answers under one judge (post-pilot fix 3).
"""
from __future__ import annotations

import datetime
import itertools
import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .budget import PAID_JUDGE, cost, load_prices
from .cases import CASE_TYPES
from .graders import GraderResult, current_det_digest, record_verdict, scored_graders
from .judges import criteria_sha
from .native import NATIVE_JUDGE, native_dir
from .suite import RunRecord, SuiteCase, _atomic_write, load_records, series_both_arms

PASS_RATE_BAR = 0.8
FIDELITY_WARN_BELOW = 0.8
_NON_JUDGE_DIRS = ("deterministic", "native")


@dataclass
class SkillStats:
    cases: int
    runs_with: int
    runs_without: int
    pass_with: float | None
    pass_without: float | None
    delta: float | None
    unverified: int
    critical_failures: int
    flaky_cases: list[str]
    missing_types: list[str]
    release_ready: bool
    release_conditions: dict[str, bool] = field(default_factory=dict)


@dataclass
class CriticalFailure:
    run: str  # RunKey.id
    grader: str
    arm: str


@dataclass
class EvalReport:
    per_skill: dict[str, SkillStats]
    per_plugin: dict[str, dict]
    critical_failures: list[CriticalFailure]
    judge_agreement: dict[str, dict]
    fidelity: dict
    cost_usd: dict
    meta: dict


# ----- reading the series ----------------------------------------------------------------------------


class _Ctx:
    """Where grade files are read from, which of them were unusable and which judge models they name."""

    def __init__(self, root: Path):
        self.root = root
        self.bad: set[str] = set()
        self.models: set[str] = set()
        self.unknown: set[str] = set()
        self.stale: set[str] = set()
        self.bad_paid_judge = 0

    def rel(self, path: Path) -> str:
        try:
            return path.relative_to(self.root).as_posix()
        except ValueError:
            return path.name

    def read(self, path: Path) -> dict | None:
        """The JSON object in `path`; None when absent. A corrupt file is None too and is listed."""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            self.bad.add(self.rel(path))
            return None
        if not isinstance(data, dict):
            self.bad.add(self.rel(path))
            return None
        return data


def _det_results(ctx: _Ctx, series_dir: Path, sub: str, cid: str, digest: str | None = None
                 ) -> tuple[list[GraderResult], list[GraderResult]] | None:
    """(scored results, indicator results) of one deterministic grade file; None when absent or unusable,
    or stale: made with other grader definitions than `digest` (a file without a digest predates them)."""
    path = series_dir / "grades" / sub / f"{cid}.json"
    data = ctx.read(path)
    if data is None:
        return None
    if digest is not None and data.get("graders_digest") not in (None, digest):
        ctx.stale.add(ctx.rel(path))
        return None
    try:
        rows = [(GraderResult(r["name"], r["status"], r.get("explanation", ""), bool(r.get("critical"))),
                 r.get("indicator") is True) for r in data["results"]]
    except (KeyError, TypeError, AttributeError):
        ctx.bad.add(ctx.rel(path))
        return None
    return [g for g, ind in rows if not ind], [g for g, ind in rows if ind]


def _judge_verdicts(ctx: _Ctx, series_dir: Path, judge: str, cid: str,
                    criteria: dict[str, str] | None = None) -> dict[str, str] | None:
    """grader -> verdict from one judge file; None when the file is absent or unusable. A verdict given under
    other criteria than `criteria[grader]` is stale and left out (missing, so the run is unverified)."""
    path = series_dir / "grades" / judge / f"{cid}.json"
    data = ctx.read(path)
    if data is None:
        return None
    try:
        out = {str(name): str(v["verdict"]) for name, v in data["verdicts"].items()}
        shas = {str(name): v.get("criteria_sha") for name, v in data["verdicts"].items()}
    except (KeyError, TypeError, AttributeError):
        ctx.bad.add(ctx.rel(path))
        return None
    for name in list(out):
        if criteria and name in criteria and shas.get(name) not in (None, criteria_sha(criteria[name])):
            del out[name]
            ctx.stale.add(f"{ctx.rel(path)}#{name}")
    if isinstance(data.get("model"), str):
        ctx.models.add(data["model"])
    return out


def _scored(cases: dict[str, SuiteCase] | None, rec: RunRecord, both_arms: bool) -> list[dict] | None:
    """The scored graders of the run's case; None when the cases or the case are unknown."""
    if not cases:
        return None
    k = rec.key
    sc = cases.get(f"{k.plugin}/{k.skill}/{k.case}")
    if sc is None:
        return None
    return scored_graders(sc.case.graders, k.arm, both_arms=both_arms)


def _expected_llm(cases: dict[str, SuiteCase] | None, rec: RunRecord, both_arms: bool) -> list[str]:
    return [str(g["name"]) for g in _scored(cases, rec, both_arms) or [] if g.get("type") == "llm"]


@dataclass
class _Run:
    rec: RunRecord
    verdict: str
    results: list[GraderResult]
    llm: dict[str, str]
    indicators: list[GraderResult] = field(default_factory=list)
    critical_unverified: bool = False  # a critical grader of this run has no pass/fail outcome (R28)


def _critical_unverified(r: _Run, scored: list[dict] | None) -> bool:
    """True when the run is unverified and a critical grader has no pass/fail outcome: a deterministic
    error or missing result, or an llm verdict that is error or missing. Unknown graders fail closed."""
    if r.verdict != "unverified":
        return False
    if scored is None:
        return True  # the case's graders are unknown: a hidden critical cannot be ruled out
    det = {x.name: x.status for x in r.results}
    for g in scored:
        name = str(g.get("name", ""))
        if not name.startswith("critical-"):
            continue
        outcome = r.llm.get(name) if g.get("type") == "llm" else det.get(name)
        if outcome not in ("passed", "failed", "pass", "fail"):
            return True
    return False


def _evaluate(ctx: _Ctx, series_dir: Path, det_sub: str, judge: str, cases: dict[str, SuiteCase] | None
              ) -> list[_Run]:
    """Verdict per record (R16a, queue and native alike). Fail closed: an unusable judge file leaves the run
    unverified; a missing one does too when the cases are unknown or the run's case is not in the suite;
    a missing verdict of an expected llm grader is unverified as well."""
    runs: list[_Run] = []
    both_arms = series_both_arms(series_dir)
    for rec in load_records(series_dir).values():
        cid = rec.key.custom_id
        k = rec.key
        known = cases is not None and f"{k.plugin}/{k.skill}/{k.case}" in cases
        sc = cases[f"{k.plugin}/{k.skill}/{k.case}"] if known else None  # type: ignore[index]
        digest = current_det_digest(sc, k.arm, both_arms) if sc is not None and det_sub == "deterministic" else None
        crit = {str(g["name"]): str(g.get("criteria") or "") for g in sc.case.graders
                if g.get("type") == "llm"} if sc is not None else None
        regraded = series_dir / "grades" / "deterministic" / f"{cid}.json"
        if det_sub == "native" and sc is not None and regraded.is_file():
            # native answers graded again by `grade` (current regexes) replace the runner's own results; a stale
            # file (graders changed since) leaves the run unverified until `grade` runs again
            graded = _det_results(ctx, series_dir, "deterministic", cid, current_det_digest(sc, k.arm, both_arms))
        else:
            graded = _det_results(ctx, series_dir, det_sub, cid, digest)
        results, indicators = graded if graded is not None else (None, [])
        judged = _judge_verdicts(ctx, series_dir, judge, cid, crit)
        llm = judged or {}
        if cases is not None and not known:
            ctx.unknown.add(f"{k.plugin}/{k.skill}/{k.case}")
        unusable = ctx.rel(series_dir / "grades" / judge / f"{cid}.json") in ctx.bad
        if results is None:  # never graded: not a pass
            verdict = "failed" if rec.status == "done" and rec.stop == "max_turns" else "unverified"
            results = []
        else:
            verdict = record_verdict(rec, results, llm, _expected_llm(cases, rec, both_arms))
            if verdict == "passed" and judged is None and (unusable or not known):
                verdict = "unverified"
        run = _Run(rec, verdict, results, llm, indicators)
        run.critical_unverified = _critical_unverified(run, _scored(cases, rec, both_arms) if known else None)
        runs.append(run)
    return runs


def _rate(passed: int, failed: int) -> float | None:
    return passed / (passed + failed) if passed + failed else None


def _majority(verdicts: list[str]) -> str:
    c = Counter(v for v in verdicts if v in ("passed", "failed"))
    if c["passed"] > c["failed"]:
        return "passed"
    if c["failed"] > c["passed"]:
        return "failed"
    return "unverified"  # tie or nothing verified


def _inferred_type(case_id: str) -> str | None:
    for t in CASE_TYPES:
        if case_id == t or case_id.startswith(t + "-"):
            return t
    return None


# ----- sections --------------------------------------------------------------------------------------


def _skill_stats(runs: list[_Run], native_runs: list[_Run], cases: dict[str, SuiteCase] | None,
                 unreadable: bool = False) -> tuple[dict[str, SkillStats], list[str]]:
    by_skill: dict[str, list[_Run]] = {}
    for r in runs:
        by_skill.setdefault(f"{r.rec.key.plugin}/{r.rec.key.skill}", []).append(r)
    suite_cases: dict[str, set[str]] = {}
    suite_types: dict[tuple[str, str], str] = {}
    for key, sc in (cases or {}).items():
        skill = f"{sc.plugin}/{sc.skill}"
        by_skill.setdefault(skill, [])
        suite_cases.setdefault(skill, set()).add(sc.case.id)
        suite_types[(skill, sc.case.id)] = sc.case.type
    crit_native: Counter = Counter()
    unver_native: Counter = Counter()
    for r in native_runs:
        if r.rec.key.arm == "with":
            crit_native[f"{r.rec.key.plugin}/{r.rec.key.skill}"] += len(_critical_hits(r))
            unver_native[f"{r.rec.key.plugin}/{r.rec.key.skill}"] += r.critical_unverified
    uncovered: list[str] = []
    out: dict[str, SkillStats] = {}
    for skill in sorted(by_skill):
        rs = by_skill[skill]
        seen_cases = {r.rec.key.case for r in rs}
        all_cases = seen_cases | suite_cases.get(skill, set())
        uncovered += [f"{skill}/{c}" for c in sorted(all_cases - seen_cases)]
        arms = {a: [r for r in rs if r.rec.key.arm == a] for a in ("with", "without")}
        count = {a: Counter(r.verdict for r in arms[a]) for a in arms}
        pass_with = _rate(count["with"]["passed"], count["with"]["failed"])
        pass_without = _rate(count["without"]["passed"], count["without"]["failed"])
        delta = None if pass_with is None or pass_without is None else pass_with - pass_without
        flaky = sorted({case for a in arms for case in {r.rec.key.case for r in arms[a]}
                        if len({r.verdict for r in arms[a] if r.rec.key.case == case
                                and r.verdict in ("passed", "failed")}) > 1})
        critical = sum(len(_critical_hits(r)) for r in arms["with"]) + crit_native[skill]
        critical_unverified = sum(r.critical_unverified for r in arms["with"]) + unver_native[skill]
        covered_types: set[str] = set()
        for case in {r.rec.key.case for r in arms["with"] if r.verdict in ("passed", "failed")}:
            t = suite_types.get((skill, case)) or _inferred_type(case)
            if t:
                covered_types.add(t)
        missing = [t for t in CASE_TYPES if t not in covered_types]
        conditions = {
            "all_cases_run": not (all_cases - seen_cases),  # a partial series never makes a skill ready
            "no_critical_failures": critical == 0,
            "pass_rate_at_least_0.8": pass_with is not None and pass_with >= PASS_RATE_BAR,
            "not_worse_than_without": delta is not None and delta >= 0,
            "all_case_types_present": not missing,
            "no_unverified_critical_graders": critical_unverified == 0,
            "no_unreadable_grade_files": not unreadable,
        }
        out[skill] = SkillStats(
            cases=len(all_cases), runs_with=len(arms["with"]), runs_without=len(arms["without"]),
            pass_with=pass_with, pass_without=pass_without, delta=delta,
            unverified=sum(1 for r in rs if r.verdict == "unverified"), critical_failures=critical,
            flaky_cases=flaky, missing_types=missing, release_ready=all(conditions.values()),
            release_conditions=conditions)
    return out, uncovered


def _critical_hits(r: _Run) -> list[str]:
    hits = [x.name for x in r.results if x.critical and x.status == "failed"]
    hits += [n for n, v in r.llm.items() if n.startswith("critical-") and v == "fail"]
    return hits


def _critical_list(runs: list[_Run]) -> list[CriticalFailure]:
    rows = [CriticalFailure(r.rec.key.id, name, r.rec.key.arm) for r in runs for name in _critical_hits(r)]
    return sorted(rows, key=lambda c: (c.run, c.grader))


def _judge_agreement(ctx: _Ctx, series_dir: Path) -> dict[str, dict]:
    root = series_dir / "grades"
    judges = sorted(p.name for p in root.iterdir() if p.is_dir() and p.name not in _NON_JUDGE_DIRS) \
        if root.is_dir() else []
    data = {j: {p.stem: _judge_verdicts(ctx, series_dir, j, p.stem) or {} for p in (root / j).glob("*.json")}
            for j in judges}
    out: dict[str, dict] = {}
    for a, b in itertools.combinations(judges, 2):
        common = agree = 0
        for cid in sorted(set(data[a]) & set(data[b])):
            for grader in sorted(set(data[a][cid]) & set(data[b][cid])):
                va, vb = data[a][cid][grader], data[b][cid][grader]
                if va in ("pass", "fail") and vb in ("pass", "fail"):
                    common += 1
                    agree += va == vb
        out[f"{a} vs {b}"] = {"common": common, "agree": agree, "rate": agree / common if common else None}
    return out


def _has_grades(series_dir: Path, judge: str) -> bool:
    return any((series_dir / "grades" / judge).glob("*.json"))


def _fidelity(runs: list[_Run], native_runs: list[_Run], judge: str, primary_judge: str,
              native_agreement: dict[str, dict]) -> dict:
    native: dict[str, list[str]] = {}
    for r in native_runs:
        if r.rec.key.arm == "with":
            native.setdefault(_case_key(r), []).append(r.verdict)
    queue: dict[str, list[str]] = {}
    for r in runs:
        if r.rec.key.arm == "with" and r.rec.executor in ("batch", "ollama"):
            queue.setdefault(_case_key(r), []).append(r.verdict)
    rows = []
    for case in sorted(native):
        n, q = _majority(native[case]), _majority(queue.get(case, []))
        rows.append({"case": case, "native": n, "queue": q, "agree": n == q and n != "unverified",
                     "native_runs": len(native[case]), "queue_runs": len(queue.get(case, []))})
    agree = sum(1 for r in rows if r["agree"])
    return {"cases": rows, "compared": len(rows), "agree": agree, "rate": agree / len(rows) if rows else None,
            "judge": judge, "queue_judge": primary_judge, "same_judge": judge == primary_judge,
            "native_judge_agreement": native_agreement}


def _case_key(r: _Run) -> str:
    k = r.rec.key
    return f"{k.plugin}/{k.skill}/{k.case}"


def _costs(ctx: _Ctx, series_dir: Path, runs: list[_Run], native_runs: list[_Run], prices: dict) -> dict:
    by_exec: dict[str, float] = {}
    for r in runs:
        by_exec[r.rec.executor] = by_exec.get(r.rec.executor, 0.0) + (
            cost(r.rec.usage, r.rec.model, prices, batch=True) if r.rec.executor == "batch" else 0.0)
    if native_runs:
        by_exec["native"] = sum(r.rec.cost_usd for r in native_runs)
    by_judge: dict[str, float] = {}
    # the series' own judges, plus the paid judge's grades of the native answers (native/grades/<judge>)
    for root in (series_dir / "grades", native_dir(series_dir) / "grades"):
        native_root = root.parent != series_dir
        for judge in sorted(p.name for p in root.iterdir() if p.is_dir() and p.name not in _NON_JUDGE_DIRS) \
                if root.is_dir() else []:
            if native_root and judge != PAID_JUDGE:
                continue  # the runner's judge is priced in the native cost; codex and ollama cost 0
            total = 0.0
            if judge == PAID_JUDGE:
                for p in sorted((root / judge).glob("*.json")):
                    d = ctx.read(p)
                    try:
                        total += cost(d.get("usage") or {}, d["model"], prices, batch=True)
                    except (AttributeError, KeyError, TypeError, ValueError):
                        ctx.bad.add(ctx.rel(p))  # skipped: cannot be priced
                        ctx.bad_paid_judge += 1
            by_judge[judge] = by_judge.get(judge, 0.0) + total
    by_exec = dict(sorted(by_exec.items()))
    return {"total": sum(by_exec.values()) + sum(by_judge.values()),
            "by_executor": by_exec, "by_judge": by_judge, "unreadable_judge_files": ctx.bad_paid_judge,
            "note": f"native cost includes its own judge ({NATIVE_JUDGE}); codex and ollama are priced 0"}


# ----- public API ------------------------------------------------------------------------------------


def _plugin_readiness(per_skill: dict[str, SkillStats], plugin_skills: dict[str, list[str]] | None
                      ) -> dict[str, dict]:
    """A plugin is ready for release only when every skill with cases in plugins/<p>/evals/ is in the series and
    ready (post-pilot fix 4). Without `plugin_skills` the full list is unknown, so no plugin is named ready."""
    plugins: dict[str, list[str]] = {}
    for skill in per_skill:
        plugins.setdefault(skill.split("/")[0], []).append(skill)
    out: dict[str, dict] = {}
    for p, skills in sorted(plugins.items()):
        evaluated = sorted(s.split("/", 1)[1] for s in skills)
        all_ready = all(per_skill[x].release_ready for x in skills)
        if plugin_skills is None:
            out[p] = {"skills": sorted(skills), "skills_with_cases": None, "missing_skills": None,
                      "complete": None, "release_ready": False}
            continue
        with_cases = sorted(set(plugin_skills.get(p) or []) | set(evaluated))
        missing = sorted(set(with_cases) - set(evaluated))
        out[p] = {"skills": sorted(skills), "skills_with_cases": with_cases, "missing_skills": missing,
                  "complete": not missing, "release_ready": all_ready and not missing}
    return out


def build_report(series_dir: Path, primary_judge: str = "claude-batch", *,
                 cases: dict[str, SuiteCase] | None = None, today: str | None = None,
                 plugin_skills: dict[str, list[str]] | None = None) -> EvalReport:
    """plugin_skills: per plugin, every skill with (reviewed) cases under plugins/<p>/evals/, so a plugin is
    judged for release against all of them, not only against the skills of this series."""
    series_dir = Path(series_dir)
    ctx = _Ctx(series_dir)
    runs = _evaluate(ctx, series_dir, "deterministic", primary_judge, cases)
    sub = native_dir(series_dir)
    native_judge = primary_judge if _has_grades(sub, primary_judge) else NATIVE_JUDGE
    native_runs = _evaluate(ctx, sub, "native", native_judge, cases) if (sub / "runs").is_dir() else []
    drafts = sorted(k for k, sc in (cases or {}).items() if sc.case.draft)
    if drafts:  # unreviewed triage drafts: never scored, never coverage, never a critical failure
        runs = [r for r in runs if _case_key(r) not in drafts]
        native_runs = [r for r in native_runs if _case_key(r) not in drafts]
        cases = {k: sc for k, sc in (cases or {}).items() if k not in drafts}
    agreement = _judge_agreement(ctx, series_dir)
    native_agreement = _judge_agreement(ctx, sub) if (sub / "grades").is_dir() else {}
    costs = _costs(ctx, series_dir, runs, native_runs, load_prices())  # both may list unreadable files
    per_skill, uncovered = _skill_stats(runs, native_runs, cases, unreadable=bool(ctx.bad))
    per_plugin = _plugin_readiness(per_skill, plugin_skills)
    meta = {
        "date": today or datetime.date.today().isoformat(),
        "series": series_dir.name,
        "primary_judge": primary_judge,
        "models": sorted({r.rec.model for r in runs + native_runs}),
        "runs": {"queue": len(runs), "native": len(native_runs)},
        "uncovered_cases": uncovered,
        "grading_rule": "fail closed: " + (
            "a queue run needs every expected llm verdict from the primary judge" if cases is not None else
            "cases unknown, so a queue run without a primary-judge grade file is unverified"),
        "case_types_source": "suite" if cases is not None else "inferred from case ids in the run records",
    }
    meta["models"] = sorted({r.rec.model for r in runs + native_runs} | ctx.models)
    meta["unreadable_grade_files"] = sorted(ctx.bad)
    meta["unknown_cases"] = sorted(ctx.unknown)
    meta["stale_grades"] = sorted(ctx.stale)
    meta["evaluated"] = _evaluated(series_dir)
    meta.update(_fork_origin(series_dir))
    meta["draft_cases"] = drafts
    meta["indicator_failures"] = sorted(
        ({"run": r.rec.key.id, "grader": x.name, "arm": r.rec.key.arm}
         for r in runs + native_runs for x in r.indicators if x.status != "passed"),
        key=lambda d: (d["run"], d["grader"]))
    meta["critical_unverified_runs"] = sorted(r.rec.key.id for r in runs + native_runs
                                              if r.rec.key.arm == "with" and r.critical_unverified)
    return EvalReport(per_skill, per_plugin, _critical_list(runs + native_runs), agreement,
                      _fidelity(runs, native_runs, native_judge, primary_judge, native_agreement), costs, meta)


def _evaluated(series_dir: Path) -> dict:
    """What the series evaluated, as `plan` recorded it in series.json (I5): skill and case digests and the
    git commit; empty when the series predates the record or series.json is unreadable."""
    try:
        meta = json.loads((series_dir / "series.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    ev = meta.get("evaluated") if isinstance(meta, dict) else None
    return ev if isinstance(ev, dict) else {}


def _fork_origin(series_dir: Path) -> dict:
    """{"forked_from", "cases_changed"} as `fork` recorded them in series.json; empty for a series that was
    planned and run itself (or when series.json is unreadable)."""
    try:
        meta = json.loads((series_dir / "series.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    origin = meta.get("forked_from") if isinstance(meta, dict) else None
    if not isinstance(origin, dict):
        return {}
    changed = meta.get("cases_changed")
    return {"forked_from": origin, "cases_changed": list(changed) if isinstance(changed, list) else []}


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


def _plugins_line(per_plugin: dict[str, dict]) -> str:
    line = "Plugins ready for release: " + (", ".join(p for p, v in per_plugin.items() if v["release_ready"]) or "none")
    partial = [f"{p} ({len(v['missing_skills'])} of {len(v['skills_with_cases'])} skills with cases not in the series)"
               for p, v in per_plugin.items() if v.get("complete") is False]
    unknown = [p for p, v in per_plugin.items() if v.get("complete") is None]
    if partial:
        line += "; partial series: " + ", ".join(partial)
    if unknown:
        line += "; not judged: skills with cases per plugin unknown (" + ", ".join(unknown) + ")"
    return line + "."


def render_markdown(r: EvalReport) -> str:
    ready = [s for s, v in r.per_skill.items() if v.release_ready]
    fid = r.fidelity
    L: list[str] = ["# Evaluation report", "", "## Summary", ""]
    L.append(f"- Skills evaluated: {len(r.per_skill)}; ready for 1.x: {len(ready)} "
             f"({', '.join(ready) if ready else 'none'}).")
    L.append(f"- Critical failures: {len(r.critical_failures)}.")
    L.append(f"- Runs: {r.meta['runs']['queue']} queue, {r.meta['runs']['native']} native; "
             f"unverified: {sum(v.unverified for v in r.per_skill.values())}.")
    if r.meta["uncovered_cases"]:
        L.append(f"- Cases without any run: {len(r.meta['uncovered_cases'])}.")
    if fid["rate"] is not None and fid["rate"] < FIDELITY_WARN_BELOW:
        L.append(f"- WARNING: fidelity agreement is {_pct(fid['rate'])}, below 80%. "
                 "Queue results are less reliable than the native runner.")
    L += ["", "## Per skill", "",
          "| Skill | Cases | Runs with | Runs without | Pass with | Pass without | Delta | Unverified | "
          "Critical | Flaky cases | Missing types | 1.x |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, v in r.per_skill.items():
        d = "n/a" if v.delta is None else f"{v.delta * 100:+.0f} pp"
        L.append(f"| {name} | {v.cases} | {v.runs_with} | {v.runs_without} | {_pct(v.pass_with)} | "
                 f"{_pct(v.pass_without)} | {d} | {v.unverified} | {v.critical_failures} | "
                 f"{', '.join(v.flaky_cases) or '-'} | {', '.join(v.missing_types) or '-'} | "
                 f"{'ready' if v.release_ready else 'not ready'} |")
    L += ["", _plugins_line(r.per_plugin), "", "## Critical failures", ""]
    L += ([f"- {c.run} (grader `{c.grader}`, arm {c.arm})" for c in r.critical_failures]
          or ["None."])
    L += ["", "## Indicators (not scored)", ""]
    L += ([f"- {c['run']} (grader `{c['grader']}`, arm {c['arm']})" for c in r.meta.get("indicator_failures", [])]
          or ["None failed."])
    if r.meta.get("critical_unverified_runs"):
        L += ["", "Runs of the with arm with a critical grader left unverified (they block the release bar): "
              + ", ".join(r.meta["critical_unverified_runs"]) + "."]
    L += ["", "## Judges", ""]
    L += ([f"- {pair}: {a['common']} common grades, {_pct(a['rate'])} agree" for pair, a in r.judge_agreement.items()]
          or ["Only one judge graded this series."])
    L += ["", "## Fidelity", ""]
    if fid["compared"]:
        L.append(f"Agreement between native and queue: {fid['agree']} of {fid['compared']} ({_pct(fid['rate'])}).")
        if fid.get("same_judge"):
            L.append(f"Fidelity judge: {fid['judge']} for native and queue answers (the native answers were judged "
                     "again with the primary judge).")
        else:
            L.append(f"Fidelity judge: native answers by the runner's own judge ({fid.get('judge')}), queue answers "
                     f"by {fid.get('queue_judge')}: the verdicts are not comparable. Run `grade --judge claude-batch` "
                     "after `native` to judge the native answers with the primary judge.")
        L += [f"- {pair} on the native answers: {a['common']} common grades, {_pct(a['rate'])} agree"
              for pair, a in (fid.get("native_judge_agreement") or {}).items()]
        L += ["", "| Case | Native | Queue | Runs (native / queue) | Agree |", "|---|---|---|---|---|"]
        L += [f"| {c['case']} | {c['native']} | {c['queue']} | {c.get('native_runs', '?')} / "
              f"{c.get('queue_runs', '?')} | {'yes' if c['agree'] else 'no'} |" for c in fid["cases"]]
    else:
        L.append("No native results in this series.")
    c = r.cost_usd
    L += ["", "## Cost", "", f"Total: ${c['total']:.2f}", ""]
    L += [f"- Executor {k}: ${v:.2f}" for k, v in c["by_executor"].items()]
    L += [f"- Judge {k}: ${v:.2f}" for k, v in c["by_judge"].items()]
    if c["unreadable_judge_files"]:
        n = c["unreadable_judge_files"]
        L.append(f"- Note: cost may be understated: {n} unreadable judge file{'s' if n != 1 else ''}.")
    L += ["", "## Method and limits", "",
          f"- Grading rule ({r.meta['grading_rule']}). A missing, unreadable or incomplete grade file leaves "
          "the run unverified, never passed."
          + (" Unreadable files: " + ", ".join(r.meta["unreadable_grade_files"]) + "."
             if r.meta["unreadable_grade_files"] else ""),
          f"- Date {r.meta['date']}; models: {', '.join(r.meta['models']) or 'none'}; "
          f"primary judge {r.meta['primary_judge']}.",
          "- A run passes only with no execution error, every scored regex and tool_used grader passed, and "
          "every llm grader passed by the primary judge. A judge error makes the run unverified; "
          "a run stopped at max turns counts as failed.",
          "- Pass rate is passed / (passed + failed); unverified runs are counted separately. "
          "Delta is pass with minus pass without. Flaky means runs of one arm disagree.",
          "- Release bar for 1.x (pending owner confirmation): zero critical failures in the with arm, "
          "pass rate at least 0.8, not lower than without the skill, and all four case types "
          "(hard, valid, incomplete, injection) present, no with-arm run left unverified on a critical grader "
          "(judge error, missing verdict, unreadable or missing grade file, execution error) and no unreadable "
          "grade file in the series, and every case of the skill with at least one run (no partial series). A plugin is ready for release (at the version in its plugin.json) when every skill with cases in plugins/<plugin>/evals/ "
          "is in the series and passes; a partial series names no plugin. "
          "Without a without-arm result a skill is not ready.",
          "- With-only graders (tool_used of Skill, arm with-only) are indicators in a series with both arms: "
          "graded in the with arm, listed apart and never part of the run verdict.",
          "- Case types are taken from cases that have a verified (passed or failed) run in the with arm; "
          f"source: {r.meta['case_types_source']}.",
          "- Fidelity compares the majority of native with runs to the majority of queue with runs; a tie or "
          "no verified run is unverified and counts as disagreement. Native llm verdicts come from the primary "
          "judge when it graded the native answers (`grade --judge claude-batch` after `native`), and the runner's own "
          "verdicts (its critical verdicts included) are then not used: they only feed the judge agreement on the "
          "native answers. Without primary-judge grades they come from the runner's own judge (named in the "
          "Fidelity section). Native regex results come from `grade`, which grades the stored native answers with the "
          "current graders (bound to the grader definitions like queue grades; tool_used rows stay the runner's, as a "
          "native record keeps no tool calls); without that file they are the runner's own results.",
          "- Pass rates cover queue runs only; native runs feed fidelity, critical failures and cost."]
    ev = r.meta.get("evaluated") or {}
    if ev:
        L.append(f"- Evaluated: git commit {ev.get('git_commit') or 'unknown'}; skill digests (sha256): "
                 + ", ".join(f"{k} {v[:12]}" for k, v in sorted((ev.get("skills") or {}).items())) + ".")
    else:
        L.append("- Evaluated: no skill digests recorded in series.json (the series predates them).")
    origin = r.meta.get("forked_from")
    if isinstance(origin, dict):
        L.append(f"- Forked from {origin.get('path')} (commit {origin.get('git_commit') or 'unknown'}): stored answers "
                 f"graded again after case changes in: {', '.join(r.meta.get('cases_changed') or []) or 'none'}; "
                 "skills unchanged.")
    if r.meta.get("stale_grades"):
        L.append("- Grades made with other grader definitions than the suite's (left out, run `grade` again): "
                 + ", ".join(r.meta["stale_grades"]) + ".")
    if r.meta.get("draft_cases"):
        L.append("- Triage drafts left out of scoring and coverage until reviewed: "
                 + ", ".join(r.meta["draft_cases"]) + ".")
    if r.meta["unknown_cases"]:
        L.append("- Runs of cases missing from the suite (their grading cannot be checked): "
                 + ", ".join(r.meta["unknown_cases"]) + ".")
    if r.meta["uncovered_cases"]:
        L.append("- Cases without runs: " + ", ".join(r.meta["uncovered_cases"]) + ".")
    return "\n".join(L) + "\n"


def write_report(r: EvalReport, out_dir: Path) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    md, js = out_dir / "report.md", out_dir / "report.json"
    _atomic_write(md, render_markdown(r))
    _atomic_write(js, json.dumps(asdict(r), ensure_ascii=False, indent=2) + "\n")
    return md, js
