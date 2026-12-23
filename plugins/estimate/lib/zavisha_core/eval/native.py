"""Fidelity check through the native `claude plugin eval` runner: scratch copy, command, env and import.

Nothing here starts the runner. The controller runs the command from `native_command` (with a key in the
environment from `native_env`) and hands the written aggregate JSON to `import_native`.

Cost split: the results file gives `costUsd` and `judgeCostUsd` per run, so each record stores their sum.

Spend ledger (ruling R18): `native/ledger.jsonl`, append-only, one `started` line written before the runner
starts and one `done` (with the aggregate's cost) or `failed` line after it. `budget.spent` takes native money
from the ledger only: an invocation without a `done` line (crash, timeout, no aggregate) is charged its full
cap, so a rerun or a lost result can never lower what was spent. Record `cost_usd` stays for the report.

Native judge verdicts (post-pilot fix 3): the runner's own judge (`native-haiku`) uses another prompt than the
primary `claude-batch` judge, and the results file keeps no per-vote reasons (only its `explanation`, stored as
the reason, plus `tracePath`, stored as `trace_path`). Its verdicts keep the grader's `criteria_sha`, so changed
criteria make them stale. `grade --judge claude-batch` judges the imported answers again with the primary judge
in the sub-series, and the report's fidelity then compares both sides under that judge.
"""
from __future__ import annotations

import json
import math
import os
import shutil
from collections.abc import Mapping
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .graders import GraderResult, _result
from .judges import criteria_sha
from .suite import RunKey, RunRecord, _atomic_write, load_records, save_record

NATIVE_JUDGE = "native-haiku"
NATIVE_JUDGE_MODEL = "haiku"  # alias; claude-haiku-5-5 per docs, not recorded in the results file
DEFAULT_MODEL = "claude-sonnet-5-5"


class MissingKey(Exception):
    """ANTHROPIC_API_KEY is not set; the native runner would bill the plan, which the plan does not allow."""


def native_dir(series_dir: Path) -> Path:
    """Sub-series holding imported native runs, so they never share keys with batch records."""
    return Path(series_dir) / "native"


def scratch_copy(plugin_dir: Path, dest: Path, cases: list[str] | None = None) -> Path:
    """Copy a plugin (without .git) to `dest`; with `cases` ("<skill>/<case>") keep only those case folders."""
    plugin_dir, dest = Path(plugin_dir).resolve(), Path(dest).resolve()
    if dest == plugin_dir or plugin_dir in dest.parents:
        raise ValueError("dest must be outside the plugin directory")
    if cases is not None and not cases:
        raise ValueError("cases must not be empty (use None to copy every case)")
    wanted: set[tuple[str, str]] = set()
    for item in cases or []:
        skill, _, case = item.partition("/")
        if not skill or not case or "/" in case:
            raise ValueError(f"case must be '<skill>/<case>': {item!r}")
        if not (plugin_dir / "evals" / skill / case / "case.yaml").is_file():
            raise ValueError(f"no such case: {item}")
        wanted.add((skill, case))
    shutil.copytree(plugin_dir, dest, ignore=shutil.ignore_patterns(".git"))
    if cases is not None:
        for case_yaml in sorted((dest / "evals").glob("*/*/case.yaml")):
            case_dir = case_yaml.parent
            if (case_dir.parent.name, case_dir.name) not in wanted:
                shutil.rmtree(case_dir)
    return dest


def native_command(plugin_copy: Path, out_json: Path, max_usd: float, model: str = DEFAULT_MODEL,
                   runs: int = 1, concurrency: int = 4) -> list[str]:
    return ["claude", "plugin", "eval", str(plugin_copy), "--runs", str(runs), "--ablation", "none",
            "--model", model, "--max-cost-usd", str(max_usd), "--json", str(out_json), "--no-publish",
            "--trust-plugin", "-j", str(concurrency)]


def native_env(base: Mapping[str, str], key_var: str = "ZAVISHA") -> dict[str, str]:
    """Copy of `base` whose ANTHROPIC_API_KEY comes from `base[key_var]` (the eval key, so the child bills it).

    A different ANTHROPIC_API_KEY already in `base` is overwritten in the copy, and `key_var` itself is left out. The key is never invented,
    logged or put in a message; a missing or empty `key_var` raises MissingKey naming only the variable.
    """
    key = (base.get(key_var) or "").strip()
    if not key:
        raise MissingKey(f"{key_var} is not set in the environment. Set it yourself to the eval API key, then "
                         "run the command again; without it the native runner would bill your plan.")
    env = {k: v for k, v in base.items() if k.upper() != key_var.upper()}  # the child sees the key once
    env["ANTHROPIC_API_KEY"] = key
    return env


def money(value, what: str) -> float:
    """A finite, non-negative USD amount, else ValueError (a bad amount must never lower or hide spending)."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{what}: {value!r} is not a number") from None
    if not math.isfinite(x) or x < 0:
        raise ValueError(f"{what}: {value!r} is not a finite, non-negative amount")
    return x


def ledger_path(series_dir: Path) -> Path:
    return native_dir(series_dir) / "ledger.jsonl"


def _ledger_append(series_dir: Path, entry: dict) -> None:
    path = ledger_path(series_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def ledger_start(series_dir: Path, invocation: str, cases: list[str] | None, cap_usd: float) -> None:
    """Record a native invocation before the runner starts; until it is finished it costs its whole cap."""
    _ledger_append(series_dir, {"id": invocation, "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                "cases": cases, "cap_usd": money(cap_usd, "cap_usd"), "status": "started"})


def ledger_finish(series_dir: Path, invocation: str, status: str, cost_usd: float | None = None) -> None:
    if status not in ("done", "failed"):
        raise ValueError(f"ledger status must be done or failed, not {status!r}")
    entry: dict = {"id": invocation, "status": status}
    if status == "done":
        entry["cost_usd"] = money(cost_usd or 0.0, "cost_usd")
    _ledger_append(series_dir, entry)


def ledger_spent(series_dir: Path) -> float:
    """Per invocation: the `done` cost if there is one, else the cap of its `started` line (fail closed)."""
    path = ledger_path(series_dir)
    if not path.is_file():
        return 0.0
    caps: dict[str, float] = {}
    done: dict[str, float] = {}
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
            inv, status = str(entry["id"]), entry["status"]
            if status == "started":
                caps[inv] = money(entry["cap_usd"], "cap_usd")
            elif status == "done":
                done[inv] = money(entry["cost_usd"], "cost_usd")
            elif status != "failed":
                raise ValueError(status)
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"{path}:{n}: unreadable native ledger line ({exc}); fix it by hand, "
                             "never lower a recorded amount") from None
    return sum(done.get(i, cap) for i, cap in caps.items()) + sum(c for i, c in done.items() if i not in caps)


def aggregate_cost(aggregate: Path) -> float:
    """Sum of costUsd + judgeCostUsd over every run of a native results file."""
    data = json.loads(Path(aggregate).read_text(encoding="utf-8"))
    return sum(money(run.get("costUsd") or 0, "costUsd") + money(run.get("judgeCostUsd") or 0, "judgeCostUsd")
               for case in data.get("cases", []) for runs in (case.get("arms") or {}).values() for run in runs or [])


def _write_json(path: Path, data: dict) -> None:
    _atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def import_native(aggregate: Path, plugin: str, series_dir: Path) -> list[RunRecord]:
    data = json.loads(Path(aggregate).read_text(encoding="utf-8"))
    model = (data.get("suite") or {}).get("modelOverride") or DEFAULT_MODEL
    series_dir = native_dir(series_dir)
    foreign = [r.key.id for r in load_records(series_dir).values() if r.executor != "native"]
    if foreign:
        raise ValueError(f"{series_dir} holds records with executor != 'native': {foreign[0]}")
    records: list[RunRecord] = []
    for case in data.get("cases", []):
        parts = str(case.get("dir", "")).replace("\\", "/").strip("/").split("/")
        if len(parts) < 2:
            raise ValueError(f"case {case.get('name')!r}: dir {case.get('dir')!r} has no <skill>/<case> segments")
        skill = parts[-2]
        types = {g["name"]: g for g in case.get("graders", [])}
        for n, run in enumerate((case.get("arms") or {}).get("with", []), start=1):
            key = RunKey(plugin, skill, case["name"], "with", n)
            graders = run.get("graders", [])
            last = next((str(g.get("evidence") or "") for g in graders if "evidence" in g
                         and (types.get(g["name"], {}).get("config") or {}).get("focus") == "last_message"), "")
            error = run.get("error")
            rec = RunRecord(key, "native", model, "error" if error and not graders else "done",
                            int(run.get("turns") or 0), None, last, [], [], {},
                            float(run.get("costUsd") or 0) + float(run.get("judgeCostUsd") or 0), error)
            save_record(series_dir, rec)
            records.append(rec)
            results: list[GraderResult] = []
            verdicts: dict[str, dict] = {}
            for g in graders:
                if not g.get("scored", True):
                    continue
                if types.get(g["name"], {}).get("type") == "llm" or "judgeVotes" in g:
                    votes = ["pass" if v else "fail" for v in g.get("judgeVotes") or []]
                    verdicts[g["name"]] = {"verdict": ("pass" if g.get("passed") else "fail") if votes else "error",
                                           "votes": votes, "reason": str(g.get("explanation", ""))}
                    criteria = (types.get(g["name"], {}).get("config") or {}).get("criteria")
                    if isinstance(criteria, str) and criteria.strip():
                        verdicts[g["name"]]["criteria_sha"] = criteria_sha(criteria)
                else:
                    results.append(_result(g["name"], "passed" if g.get("passed") else "failed",
                                           str(g.get("explanation", ""))))
            if graders:
                _write_json(series_dir / "grades" / "native" / f"{key.custom_id}.json",
                            {"run": key.id, "results": [asdict(r) for r in results]})
            if verdicts:
                _write_json(series_dir / "grades" / NATIVE_JUDGE / f"{key.custom_id}.json",
                            {"run": key.id, "judge": NATIVE_JUDGE, "model": NATIVE_JUDGE_MODEL,
                             "verdicts": verdicts, "usage": {}, "source": "runner",
                             "trace_path": run.get("tracePath")})
    return records
