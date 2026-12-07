"""Fidelity check through the native `claude plugin eval` runner: scratch copy, command, env and import.

Nothing here starts the runner. The controller runs the command from `native_command` (with a key in the
environment from `native_env`) and hands the written aggregate JSON to `import_native`.

Cost split: the results file gives `costUsd` and `judgeCostUsd` per run, so each record stores their sum.
"""
from __future__ import annotations

import json
import shutil
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path

from .graders import GraderResult, _result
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

    A different ANTHROPIC_API_KEY already in `base` is overwritten in the copy. The key is never invented,
    logged or put in a message; a missing or empty `key_var` raises MissingKey naming only the variable.
    """
    key = (base.get(key_var) or "").strip()
    if not key:
        raise MissingKey(f"{key_var} is not set in the environment. Set it yourself to the eval API key, then "
                         "run the command again; without it the native runner would bill your plan.")
    env = dict(base)
    env["ANTHROPIC_API_KEY"] = key
    return env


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
                else:
                    results.append(_result(g["name"], "passed" if g.get("passed") else "failed",
                                           str(g.get("explanation", ""))))
            if graders:
                _write_json(series_dir / "grades" / "native" / f"{key.custom_id}.json",
                            {"run": key.id, "results": [asdict(r) for r in results]})
            if verdicts:
                _write_json(series_dir / "grades" / NATIVE_JUDGE / f"{key.custom_id}.json",
                            {"run": key.id, "judge": NATIVE_JUDGE, "model": NATIVE_JUDGE_MODEL,
                             "verdicts": verdicts, "usage": {}})
    return records
