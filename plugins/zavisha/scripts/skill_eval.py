# /// script
# requires-python = ">=3.11"
# dependencies = ["anthropic>=1.12.0", "pyyaml>=6", "jsonschema>=4"]
# ///
"""Skill evaluation series: plan, run (Message Batches), grade, native fidelity check, report and status.

  uv run --script skill_eval.py plan --out DIR [--plugins a,b] [--skills x,y] [--runs 3] [--arms with,without]
  uv run --script skill_eval.py run --series DIR --max-usd N [--poll 60] [--plugins a,b]
  uv run --script skill_eval.py grade --series DIR --judge claude-batch|codex|ollama|none [--sample N] [--max-usd N]
  uv run --script skill_eval.py native --series DIR --plugin P --max-usd N [--cases skill/case,...] [--runs 3]
  uv run --script skill_eval.py local --series DIR --model gemma4:12b [--skills analyst:user-stories,analyst:business-rules,
      privacy:anonymize] [--runs 1]   (free; runs the arm 'with' on a local Ollama model in DIR/local/<model>/)
  uv run --script skill_eval.py report --series DIR [--out DIR]
  uv run --script skill_eval.py status --series DIR
  uv run --script plugins/zavisha/scripts/skill_eval.py status --attestations   (free, from the repository root;
      current and stale skill attestations, and which plugins may be released at the version in their plugin.json:
      every skill with cases has a current attestation for that version; --plugins-root defaults to ./plugins)
  uv run --script skill_eval.py fork --from DIR --out DIR2   (free; copy a series to grade its stored answers again
      after case edits; refused when a skill changed)

`grade --judge claude-batch` also judges the answers imported by `native` again (in DIR/native), so fidelity
compares native and queue verdicts under one judge; run it after `native`.

Paid commands (run, grade --judge claude-batch, native) need --max-usd: the ceiling for the whole series,
so money already spent in it (executor, judge and native runs) counts against it. They print an estimate
before anything is sent. The API key is read only from the environment variable ZAVISHA; it is never
taken from a flag or a file and never printed.

Exit codes: 0 done; 1 report with a critical failure or a skill below the release bar; 2 stopped (budget,
paused judge, interrupted submission), missing key, missing tool or a usage error.
"""
from __future__ import annotations

import argparse
import datetime
import contextlib
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.eval.batch_exec import (ROUNDS_DIR, AnthropicBatchClient, OrphanedSubmission,  # noqa: E402
                                          _read_round, _round_paths, run_series)
from zavisha_core.eval.budget import (DEFAULT_AVG_TURNS, BudgetRequired, estimate_series,  # noqa: E402
                                      first_turn_estimate, judge_request_estimate, load_prices, make_guard,
                                      next_request_estimate, open_rounds_charge, per_request_estimate, spent)
from zavisha_core.eval.graders import grade_series_deterministic, scored_graders  # noqa: E402
from zavisha_core.eval.judges import (JUDGE_ROUNDS_DIR, ClaudeBatchJudge, CodexJudge, OllamaJudge,  # noqa: E402
                                      collect_items, grade_series, prompt_chars)
from zavisha_core.eval.ollama_exec import OllamaUnavailable, run_local  # noqa: E402
from zavisha_core.eval.native import (MissingKey, aggregate_cost, import_native, ledger_finish,  # noqa: E402
                                      ledger_start, native_command, native_dir, native_env, scratch_copy)
from zavisha_core.eval.release import plugin_release_status, stale  # noqa: E402
from zavisha_core.eval.report import build_report, render_markdown, write_report  # noqa: E402
from zavisha_core.eval.suite import (RunKey, SuiteCase, discover, evaluated_digests,  # noqa: E402
                                     load_records, run_keys)
from zavisha_core.ollama import OllamaClient, OllamaError, is_local_host  # noqa: E402
from zavisha_core.results import format_results  # noqa: E402
from zavisha_core.spec_engine import run_bounded  # noqa: E402

KEY_VAR = "ZAVISHA"
EXECUTOR_MODEL = "claude-sonnet-5-5"
JUDGE_MODEL = "claude-haiku-5-5"
JUDGE_VOTES = 3
LOCAL_JUDGE_MODEL = "gemma4:12b"
OLLAMA_HOST = "http://localhost:11434"
SERIES_FILE = "series.json"
LOCK_FILE = ".paid.lock"
DEFAULT_PLUGINS_ROOT = Path(__file__).resolve().parents[2]
NATIVE_TIMEOUT_S = 4 * 3600
LOCAL_TIMEOUT_S = 900
LOCAL_DEFAULT_SKILLS = "analyst:user-stories,analyst:business-rules,privacy:anonymize"
ARMS = ("with", "without")

which = shutil.which  # tests replace these module-level hooks
sleep = time.sleep


def make_client(api_key: str):
    """The real Message Batches client. The SDK is imported here, so free commands work without it."""
    import anthropic  # noqa: PLC0415

    return AnthropicBatchClient(anthropic.Anthropic(api_key=api_key))


def make_ollama(host: str) -> OllamaClient:
    """The real local client (tests replace this hook with one that has a fake ``http``)."""
    return OllamaClient(host, timeout=LOCAL_TIMEOUT_S)


class Stop(Exception):
    """End the command with exit code 2 and this message (never containing the key)."""


# ----- helpers --------------------------------------------------------------------------------------


def _csv(value: str | None) -> list[str] | None:
    if value is None:
        return None
    items = [v.strip() for v in value.split(",") if v.strip()]
    return items or None


def _api_key() -> str:
    key = (os.environ.get(KEY_VAR) or "").strip()
    if not key:
        raise MissingKey(
            f"{KEY_VAR} is not set in the environment. Set the environment variable {KEY_VAR} yourself to the "
            "Anthropic API key meant for evals (on Windows, for example, add it as a user environment variable "
            "and restart the terminal or app), then run the command again. Never paste the key into a chat.")
    return key


def _require_budget(max_usd: float | None, command: str) -> float:
    if max_usd is None:
        raise BudgetRequired(
            f"{command} spends money and needs --max-usd N (the ceiling for the whole series). Nothing was "
            "sent. Ask the owner to approve an amount after reading the estimate from `plan` or `status`.")
    if max_usd <= 0:
        raise Stop("--max-usd must be greater than 0")
    return max_usd


def _git_root(path: Path) -> Path | None:
    for p in [path, *path.parents]:
        if (p / ".git").exists():
            return p
    return None


def _usd(x: float) -> str:
    return f"{x:.2f}" if x >= 0.01 or x == 0 else f"{x:.4f}"


def _load_series(series_dir: str) -> tuple[Path, dict]:
    d = Path(series_dir).resolve()
    repo = _git_root(d)
    if repo is not None:
        raise Stop(f"the series {d} is inside the git repository {repo}; run data must stay outside any repository")
    path = d / SERIES_FILE
    if not path.is_file():
        raise Stop(f"{path} not found; create the series with `plan --out {d}` first")
    return d, json.loads(path.read_text(encoding="utf-8"))


@contextlib.contextmanager
def _paid_lock(series: Path):
    """One paid command per series at a time: an exclusive lock file, removed when the command ends."""
    path = series / LOCK_FILE
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            holder = path.read_text(encoding="utf-8").strip()
        except OSError:
            holder = "unknown"
        raise Stop(f"another paid command holds {path} ({holder}). Wait for it to end. If no such process is "
                   f"running any more (it crashed), check `status`, then delete {path} by hand and run again.") from None
    try:
        stamp = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        os.write(fd, f"pid {os.getpid()} at {stamp}\n".encode("utf-8"))
    finally:
        os.close(fd)
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def _floor_usd(x: float) -> float:
    """Floor to 4 decimals (a cap must never round up); the tiny epsilon absorbs float noise such as 2.8799999."""
    return math.floor(x * 10_000 + 1e-6) / 10_000


def _cases(meta: dict) -> dict[str, SuiteCase]:
    found = discover(Path(meta["plugins_root"]), meta.get("plugins"), meta.get("skills"))
    return {f"{c.plugin}/{c.skill}/{c.case.id}": c for c in found}


def _keys(meta: dict) -> list[RunKey]:
    return [RunKey(**k) for k in meta["keys"]]


def _llm_items(cases: dict[str, SuiteCase], keys: list[RunKey]) -> int:
    n = 0
    both_arms = {"with", "without"} <= {k.arm for k in keys}
    for k in keys:
        sc = cases.get(f"{k.plugin}/{k.skill}/{k.case}")
        if sc is not None:
            n += sum(1 for g in scored_graders(sc.case.graders, k.arm, both_arms=both_arms) if g.get("type") == "llm")
    return n


def git_info(path: Path, run=None) -> dict:
    """{"git_commit": sha or None, "git_dirty": bool or None} of the repository holding `path` (free, local)."""
    out: dict = {"git_commit": None, "git_dirty": None}
    git = which("git")
    run = run or run_bounded
    if not git:
        return out
    try:
        head = run([git, "-C", str(path), "rev-parse", "HEAD"], timeout=30)
        if head.returncode == 0 and head.stdout.strip():
            out["git_commit"] = head.stdout.strip()
            st = run([git, "-C", str(path), "status", "--porcelain", "--", "."], timeout=30)
            out["git_dirty"] = bool(st.stdout.strip()) if st.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        pass
    return out


def _check_digests(meta: dict, cases: dict[str, SuiteCase]) -> None:
    """Refuse a paid run when a skill or its cases changed since `plan` (I5): the series would mix versions."""
    recorded = meta.get("evaluated")
    if not isinstance(recorded, dict):
        print("Warning: series.json records no skill digests (made before they existed); the evaluated version "
              "cannot be proven later.")
        return
    now = evaluated_digests(Path(meta["plugins_root"]), list(cases.values()))
    changed = sorted(f"{kind[:-1]} {name}" for kind in ("skills", "cases")
                     for name, digest in (recorded.get(kind) or {}).items()
                     if name in now[kind] and now[kind][name] != digest)
    if changed:
        raise Stop(f"changed since plan: {', '.join(changed)}. A series must evaluate one version; make a new "
                   "series with `plan` for the changed skills. Nothing was sent.")


def _pending_estimate(series: Path, keys: list[RunKey], prices: dict) -> float:
    """Estimate of the next executor round for these keys (runs without a record start at turn 1)."""
    records = load_records(series)
    batch = [r for r in records.values() if r.executor == "batch"]
    first = first_turn_estimate(batch, prices)
    return sum(next_request_estimate(records[k.id], prices, first) if k.id in records else first for k in keys)


def _need_node(cases: dict[str, SuiteCase]) -> None:
    if any(g.get("type") == "regex" for sc in cases.values() for g in sc.case.graders) and not which("node"):
        raise Stop("node is not installed; regex graders need Node.js. Install Node.js yourself (nodejs.org), "
                   "then run grade again. Nothing was graded.")


# ----- commands -------------------------------------------------------------------------------------


def cmd_plan(args) -> int:
    out = Path(args.out).resolve()
    repo = _git_root(out)
    if repo is not None:
        raise Stop(f"--out {out} is inside the git repository {repo}; run data holds model outputs and must "
                   "stay outside any repository (for example a folder eval-results/<plan>/<series-id> next to it)")
    if (out / SERIES_FILE).exists():
        raise Stop(f"{out / SERIES_FILE} already exists; use a new --out for a new series")
    arms = _csv(args.arms) or list(ARMS)
    if any(a not in ARMS for a in arms) or len(set(arms)) != len(arms):
        raise Stop("--arms must be with, without or with,without")
    if args.runs < 1:
        raise Stop("--runs must be at least 1")
    plugins_root = Path(args.plugins_root).resolve()
    plugins, skills = _csv(args.plugins), _csv(args.skills)
    found = discover(plugins_root, plugins, skills)
    if not found:
        raise Stop(f"no eval cases under {plugins_root} match --plugins {plugins} --skills {skills}")
    keys = run_keys(found, args.runs, arms)  # type: ignore[arg-type]
    cases = {f"{c.plugin}/{c.skill}/{c.case.id}": c for c in found}
    prices = load_prices()
    per_req = per_request_estimate(out, args.model, prices)
    executor = estimate_series(len(keys), DEFAULT_AVG_TURNS, per_req)
    items = _llm_items(cases, keys)
    judge = items * JUDGE_VOTES * judge_request_estimate(args.judge_model, prices)
    evaluated = {**evaluated_digests(plugins_root, found), **git_info(plugins_root)}
    meta = {
        "version": 1, "id": out.name, "created": datetime.date.today().isoformat(),
        "model": args.model, "judge_model": args.judge_model, "judge_votes": JUDGE_VOTES,
        "runs": args.runs, "arms": arms, "plugins": plugins, "skills": skills,
        "plugins_root": plugins_root.as_posix(), "evaluated": evaluated,
        "estimate_usd": {"executor": executor, "judge_claude_batch": judge, "total": executor + judge},
        "keys": [asdict(k) for k in keys],
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / SERIES_FILE).write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                                   newline="\n")
    skills_n = len({(c.plugin, c.skill) for c in found})
    print(f"Series {out.name}: {skills_n} skill(s), {len(found)} case(s), {args.runs} run(s) x {len(arms)} arm(s) "
          f"= {len(keys)} run(s); written {out / SERIES_FILE}")
    print("Estimate (Message Batches, half price):")
    print(f"  executor {args.model}: {len(keys)} runs x {DEFAULT_AVG_TURNS:g} turns x {_usd(per_req)} USD per "
          f"request = {_usd(executor)} USD")
    print(f"  judge {args.judge_model}: {items} llm grader item(s) x {JUDGE_VOTES} votes x "
          f"{_usd(judge_request_estimate(args.judge_model, prices))} USD = {_usd(judge)} USD")
    print(f"  total about {_usd(executor + judge)} USD (native fidelity runs are extra; codex and ollama cost 0)")
    print(f"Evaluated version: git commit {evaluated['git_commit'] or 'unknown'}"
          + (" (uncommitted changes)" if evaluated["git_dirty"] else "")
          + f"; {len(evaluated['skills'])} skill digest(s) recorded in series.json")
    print("Nothing was sent. The paid commands need --max-usd approved by the owner.")
    return 0


def cmd_run(args) -> int:
    max_usd = _require_budget(args.max_usd, "run")
    series, meta = _load_series(args.series)
    with _paid_lock(series):
        return _run(args, max_usd, series, meta)


def _run(args, max_usd: float, series: Path, meta: dict) -> int:
    key = _api_key()
    cases = _cases(meta)
    keys = _keys(meta)
    if args.plugins:
        wanted = set(_csv(args.plugins) or [])
        keys = [k for k in keys if k.plugin in wanted]
    missing = sorted({f"{k.plugin}/{k.skill}/{k.case}" for k in keys} - set(cases))
    if missing:
        raise Stop(f"cases in series.json no longer exist under {meta['plugins_root']}: {', '.join(missing[:5])}")
    _check_digests(meta, cases)
    model, prices = meta["model"], load_prices()
    records = load_records(series)
    pending = [k for k in keys if k.id not in records or records[k.id].status == "pending"]
    per_req = per_request_estimate(series, model, prices)
    already = spent(series, prices)
    first_round = _pending_estimate(series, pending, prices)
    print(f"Estimate: {len(pending)} unfinished run(s) x {DEFAULT_AVG_TURNS:g} turns x {_usd(per_req)} USD = "
          f"{_usd(estimate_series(len(pending), DEFAULT_AVG_TURNS, per_req))} USD; next round about "
          f"{_usd(first_round)} USD; spent so far {_usd(already)} (open rounds counted at their estimate) of the "
          f"{_usd(max_usd)} USD limit")
    guard = make_guard(series, max_usd, lambda pend: _pending_estimate(series, [r.key for r in pend], prices), prices)
    # An already submitted round is paid for and can always be collected, so the check waits for the next one.
    if pending and not _open_rounds(series / ROUNDS_DIR) and already + first_round > max_usd:
        raise Stop(f"budget: the next round ({len(pending)} request(s), about {_usd(first_round)} USD) would pass "
                   f"the limit; spent {_usd(already)} of {_usd(max_usd)} USD. Nothing was sent.")
    client = make_client(key)
    result = run_series(series, cases, client, model, keys, Path(meta["plugins_root"]), guard,
                        poll_s=args.poll, sleep=sleep)
    after = spent(series, prices)
    counts = Counter(r.status for r in load_records(series).values())
    print(f"Rounds sent {result.submitted} request(s), applied {result.applied}; runs done "
          f"{counts['done']}, error {counts['error']}, pending {counts['pending']}; spent {_usd(after)} USD")
    if result.budget_stopped:
        raise Stop(f"budget: stopped before the next round; spent {_usd(after)} of {_usd(max_usd)} USD. Rerun "
                   "with a higher limit approved by the owner to finish the series without repeats.")
    return 0


def cmd_grade(args) -> int:
    series, meta = _load_series(args.series)
    paid = args.judge == "claude-batch"
    max_usd = _require_budget(args.max_usd, "grade --judge claude-batch") if paid else None
    if not paid:
        return _grade(args, None, series, meta)
    with _paid_lock(series):
        return _grade(args, max_usd, series, meta)


def _grade(args, max_usd: float | None, series: Path, meta: dict) -> int:
    paid = max_usd is not None
    key = _api_key() if paid else None
    cases = _cases(meta)
    none = args.judge == "none"
    _need_node(cases)
    if args.judge == "codex" and not which("codex"):
        raise Stop("codex is not installed; install and sign in to Codex CLI yourself, then run grade again")
    ollama = None
    if args.judge == "ollama":
        ollama = OllamaClient(args.host)
        try:
            ollama.version()
        except OllamaError as exc:
            raise Stop(f"{exc}" + (f"; run: {exc.hint}" if exc.hint else "")) from None

    n = grade_series_deterministic(series, cases)
    print(f"Deterministic graders: {n} run(s) graded")
    if (native_dir(series) / "runs").is_dir():
        n_native = grade_series_deterministic(native_dir(series), cases, native=True)
        print(f"Deterministic graders (native answers): {n_native} run(s) graded")

    if none:
        print("Judge none: no llm grader was judged and no network call was made; run grade again with a judge "
              "to grade the llm graders (their stored verdicts are kept).")
        return 0
    if paid:
        return _grade_claude_batch(args, max_usd, series, meta, cases, key)
    if args.judge == "codex":
        judge = CodexJudge()
    else:
        judge = OllamaJudge(ollama, model=args.model or LOCAL_JUDGE_MODEL)

    summary = grade_series(series, judge, args.sample, args.seed, cases=cases)
    print(f"Judge {judge.name}: {summary.graded} item(s) graded, {summary.errors} error verdict(s)")
    if summary.paused:
        raise Stop(f"paused: {summary.message}. Verdicts given so far are kept; run grade again later.")
    return 0


def _grade_claude_batch(args, max_usd: float, series: Path, meta: dict, cases: dict[str, SuiteCase], key: str) -> int:
    """The primary judge on the queue runs and on the native answers of DIR/native (post-pilot fix 3), so the
    report compares native and queue verdicts under one judge. Each folder keeps its own judge rounds and grade
    files; one estimate covers both and is checked against the series limit before anything new is sent.
    --sample applies to the queue runs only: every native answer is judged."""
    prices = load_prices()
    model, votes = meta.get("judge_model", JUDGE_MODEL), int(meta.get("judge_votes", JUDGE_VOTES))
    sub = native_dir(series)
    targets = [("queue", series, args.sample)] + ([("native", sub, None)] if (sub / "runs").is_dir() else [])
    client = None
    plan_ = []
    for label, folder, sample in targets:
        items = collect_items(folder, ClaudeBatchJudge.name, cases, sample, args.seed)
        if _open_rounds(folder / JUDGE_ROUNDS_DIR):
            # An already submitted round is paid: collect it first (always allowed), so that spent() includes
            # it and its failed votes are priced below as re-asks.
            client = client or make_client(key)
            opened = ClaudeBatchJudge(client, model=model, votes=votes, poll_s=args.poll, sleep=sleep)
            opened.bind(folder)
            opened.collect_open()
            print(f"Collected the open judge round ({label}).")
        probe = ClaudeBatchJudge(None, model=model, votes=votes)  # type: ignore[arg-type]
        probe.bind(folder)
        to_send = probe.votes_to_send_by_item(items)
        plan_.append((label, folder, sample, items, to_send))
    n_items = sum(len(p[3]) for p in plan_)
    to_send = [item for p in plan_ for item in p[4]]
    estimate = sum(judge_request_estimate(model, prices, prompt_chars(item)) for item in to_send)
    already = spent(series, prices)
    native_items = sum(len(p[3]) for p in plan_ if p[0] == "native")
    print(f"Estimate: {n_items} item(s) ({native_items} native item(s)) x {votes} votes; {len(to_send)} vote(s) to "
          f"send, priced by prompt length = {_usd(estimate)} USD; spent so far {_usd(already)} (open rounds counted "
          f"at their estimate) of the {_usd(max_usd)} USD limit")
    if to_send and already + estimate > max_usd:
        raise Stop(f"budget: judging would pass the limit (spent {_usd(already)} + estimate "
                   f"{_usd(estimate)} > {_usd(max_usd)} USD). Nothing new was sent.")
    if not n_items:
        print("Nothing to judge.")
        return 0
    client = client or make_client(key)
    paused = []
    for label, folder, sample, items, _ in plan_:
        if not items:
            continue
        judge = ClaudeBatchJudge(client, model=model, votes=votes, poll_s=args.poll, sleep=sleep)
        summary = grade_series(folder, judge, sample, args.seed, cases=cases)
        print(f"Judge {judge.name} ({label}): {summary.graded} item(s) graded, {summary.errors} error verdict(s)")
        if summary.paused:
            paused.append(summary.message)
    if paused:
        raise Stop(f"paused: {'; '.join(paused)}. Verdicts given so far are kept; run grade again later.")
    return 0


def cmd_native(args) -> int:
    max_usd = _require_budget(args.max_usd, "native")
    series, meta = _load_series(args.series)
    with _paid_lock(series):
        return _native(args, max_usd, series, meta)


def _native(args, max_usd: float, series: Path, meta: dict) -> int:
    if args.runs < 1:
        raise Stop("--runs must be at least 1")
    plugin_dir = Path(meta["plugins_root"]) / args.plugin
    if not (plugin_dir / "evals").is_dir():
        raise Stop(f"no plugin with evals at {plugin_dir}")
    _check_digests(meta, _cases(meta))  # same refusal as `run`: a series must evaluate one version
    wanted = _csv(args.cases)
    env = native_env(os.environ, key_var=KEY_VAR)  # a missing key is reported before a missing tool
    claude = which("claude")
    if not claude:
        raise Stop("claude is not installed or not on PATH; the native runner needs Claude Code")
    prices = load_prices()
    already = spent(series, prices)
    remaining = _floor_usd(max_usd - already)
    found = [c for c in discover(Path(meta["plugins_root"]), [args.plugin])
             if wanted is None or f"{c.skill}/{c.case.id}" in wanted]
    per_req = per_request_estimate(series, meta["model"], prices) * 2  # native runs at the standard price
    print(f"Estimate: {len(found)} case(s) x {args.runs} run(s) x {DEFAULT_AVG_TURNS:g} turns x {_usd(per_req)} USD = "
          f"{_usd(estimate_series(len(found) * args.runs, DEFAULT_AVG_TURNS, per_req))} USD plus its judge; spent so far "
          f"{_usd(already)} of the {_usd(max_usd)} USD limit; the runner is capped at {_usd(max(remaining, 0))} USD")
    if remaining <= 0:
        raise Stop(f"budget: spent {_usd(already)} of {_usd(max_usd)} USD; nothing was started")
    secret = env["ANTHROPIC_API_KEY"]
    tmp = Path(tempfile.mkdtemp(prefix="zavisha-native-"))
    try:
        if _git_root(tmp.resolve()) is not None:
            raise Stop(f"the temporary folder {tmp} is inside a git repository; set TEMP/TMP to a folder outside "
                       "any repository")
        copy = scratch_copy(plugin_dir, tmp / args.plugin, wanted)
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        invocation = f"{args.plugin}-{stamp}-{secrets.token_hex(3)}"
        out_json = native_dir(series) / "aggregates" / f"{invocation}.json"
        out_json.parent.mkdir(parents=True, exist_ok=True)
        cmd = native_command(copy, out_json, remaining, model=meta["model"], runs=args.runs)
        cmd[0] = claude
        ledger_start(series, invocation, wanted, remaining)  # charged in full until a done line follows
        try:
            proc = run_bounded(cmd, timeout=args.timeout, cwd=tmp, env=env)
        except subprocess.TimeoutExpired:
            ledger_finish(series, invocation, "failed")
            raise Stop(f"the native runner did not finish within {args.timeout:g} s; nothing was imported and "
                       f"the whole cap ({_usd(remaining)} USD) counts as spent") from None
        except BaseException:
            ledger_finish(series, invocation, "failed")
            raise
        if not out_json.is_file():
            ledger_finish(series, invocation, "failed")
            tail = ((proc.stderr or "") + (proc.stdout or ""))[-800:].replace(secret, "***")
            raise Stop(f"the native runner exited with code {proc.returncode} and wrote no results; the whole cap "
                       f"({_usd(remaining)} USD) counts as spent; {tail}")
        try:
            cost_usd = aggregate_cost(out_json)
        except (OSError, ValueError, TypeError, AttributeError):
            ledger_finish(series, invocation, "failed")
            raise Stop(f"{out_json} is unreadable; the whole cap ({_usd(remaining)} USD) counts as spent") from None
        ledger_finish(series, invocation, "done", cost_usd)
        records = import_native(out_json, args.plugin, series)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"Imported {len(records)} native run(s) into {native_dir(series)}; this run cost {_usd(cost_usd)} USD; "
          f"spent {_usd(spent(series, prices))} USD")
    print(f"Next: grade --series {series} --judge claude-batch judges the native answers with the primary judge, "
          "so fidelity compares both sides under one judge.")
    return 0


def _model_slug(model: str) -> str:
    """Folder name for a model: unsafe characters become '-', edge dots and spaces go, and a result without a
    letter or digit (empty, '.', '..', '-') is refused, so the folder can never resolve outside <series>/local/."""
    slug = re.sub(r"[^A-Za-z0-9._-]", "-", model.strip(". ")).strip(".")
    if not re.search(r"[A-Za-z0-9]", slug):
        raise Stop(f"--model '{model}' cannot name a results folder; give the Ollama model name, for example gemma4:12b")
    return slug


def _skill_pairs(value: str) -> list[tuple[str, str]]:
    pairs = []
    for item in _csv(value) or []:
        plugin, sep, skill = item.partition(":")
        if not sep or not plugin or not skill:
            raise Stop(f"--skills entries must look like plugin:skill, got '{item}'")
        pairs.append((plugin, skill))
    if not pairs:
        raise Stop("--skills is empty")
    return pairs


def cmd_local(args) -> int:
    """Free: run skills with the arm 'with' on a local Ollama model. Output goes to <series>/local/<model>/,
    a series of its own (series.json as plan writes it), so grade, report and status work on that folder.
    No key, no lock, no --max-usd. Ollama not running or the model not pulled: exit 2 (nothing is pulled);
    a model without tool support makes each run an error with that reason. A run that times out is marked
    error and is not resumed; other unfinished runs resume on rerun. Only a local --host is accepted."""
    if args.runs < 1:
        raise Stop("--runs must be at least 1")
    if not is_local_host(args.host):
        raise Stop(f"--host {args.host} is not this machine: prompts and skill texts would leave this machine. "
                   "local only talks to localhost, 127.0.0.1 or [::1]")
    parent = Path(args.series).resolve()
    repo = _git_root(parent)
    if repo is not None:
        raise Stop(f"the series {parent} is inside the git repository {repo}; run data must stay outside any repository")
    parent_meta = parent / SERIES_FILE
    plugins_root = Path(args.plugins_root).resolve() if args.plugins_root else (
        Path(json.loads(parent_meta.read_text(encoding="utf-8"))["plugins_root"])
        if parent_meta.is_file() else DEFAULT_PLUGINS_ROOT)
    pairs = _skill_pairs(args.skills)
    found = [c for c in discover(plugins_root, sorted({p for p, _ in pairs}), sorted({s for _, s in pairs}))
             if (c.plugin, c.skill) in pairs]
    unknown = [f"{p}:{s}" for p, s in pairs if not any((c.plugin, c.skill) == (p, s) for c in found)]
    if unknown:
        raise Stop(f"no eval cases for {', '.join(unknown)} under {plugins_root}")
    keys = run_keys(found, args.runs, ["with"])
    cases = {f"{c.plugin}/{c.skill}/{c.case.id}": c for c in found}
    out = parent / "local" / _model_slug(args.model)
    if out.resolve().parent != (parent / "local").resolve():
        raise Stop(f"--model '{args.model}' would put results outside {parent / 'local'}")
    series_json = out / SERIES_FILE
    if series_json.is_file():
        if json.loads(series_json.read_text(encoding="utf-8")).get("keys") != [asdict(k) for k in keys]:
            raise Stop(f"{series_json} holds a different selection; use another --series for another selection")
    client = make_ollama(args.host)
    try:
        client.version()  # nothing is written before Ollama answers
        if not series_json.is_file():
            meta = {"version": 1, "id": out.name, "created": datetime.date.today().isoformat(),
                    "model": args.model, "judge_model": JUDGE_MODEL, "judge_votes": JUDGE_VOTES,
                    "runs": args.runs, "arms": ["with"], "plugins": sorted({c.plugin for c in found}),
                    "skills": sorted({c.skill for c in found}), "plugins_root": plugins_root.as_posix(),
                    "estimate_usd": {"executor": 0.0, "judge_claude_batch": 0.0, "total": 0.0},
                    "keys": [asdict(k) for k in keys]}
            out.mkdir(parents=True, exist_ok=True)
            series_json.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                                   newline="\n")
        ended = run_local(out, cases, client, args.model, keys, plugins_root)
    except OllamaUnavailable as exc:
        raise Stop(f"{exc}. Runs not finished stay pending; run local again once it is fixed.") from None
    except OllamaError as exc:
        raise Stop(f"{exc}" + (f"; run: {exc.hint}" if exc.hint else "") +
                   ". Nothing was pulled or installed; runs not finished stay pending.") from None
    counts = Counter(r.status for r in load_records(out).values())
    print(f"Local series {out}: {len(keys)} run(s) with {args.model}; ended now {ended}; done {counts['done']}, "
          f"error {counts['error']}, pending {counts['pending']}; cost 0 USD")
    print(f"Next: grade --series {out} --judge codex|ollama, then report --series {out}")
    return 0


def _plugin_skills(meta: dict, cases: dict[str, SuiteCase]) -> dict[str, list[str]]:
    """Per plugin of the series, every skill with reviewed cases under plugins/<p>/evals/ (not only the series'
    skills), so the report names a plugin ready for release only when all of them were evaluated."""
    plugins = sorted({sc.plugin for sc in cases.values()})
    found = discover(Path(meta["plugins_root"]), plugins) if plugins else []
    out: dict[str, set[str]] = {}
    for sc in found:
        if not sc.case.draft:
            out.setdefault(sc.plugin, set()).add(sc.skill)
    return {p: sorted(s) for p, s in out.items()}


def cmd_report(args) -> int:
    series, meta = _load_series(args.series)
    cases = _cases(meta)
    report = build_report(series, cases=cases, plugin_skills=_plugin_skills(meta, cases))
    md, js = write_report(report, Path(args.out).resolve() if args.out else series)
    print(render_markdown(report))
    print(f"Written {md} and {js}")
    below = sorted(s for s, st in report.per_skill.items() if not st.release_ready)
    if report.critical_failures or below or not report.per_skill:
        print(f"Not release ready: {len(report.critical_failures)} critical failure(s); below the bar: "
              f"{', '.join(below) or 'none'}")
        return 1
    return 0


def cmd_fork(args) -> int:
    """Free: copy a series to a new folder so its stored answers can be graded again after case edits, without
    touching the original. Refused when a skill changed (that needs a new paid series), when the source has an
    open batch round or a paid command running, or when the target exists. Cost files are copied as they are:
    the fork reports the money the source spent (the same money, not new spend)."""
    src, meta = _load_series(args.source)
    out = Path(args.out).resolve()
    repo = _git_root(out)
    if repo is not None:
        raise Stop(f"--out {out} is inside the git repository {repo}; run data must stay outside any repository")
    if out.exists():
        raise Stop(f"{out} already exists; give a new --out for the fork")
    if (src / LOCK_FILE).exists():
        raise Stop(f"a paid command holds {src / LOCK_FILE}; wait for it to end, then fork")
    folders = [src, native_dir(src), *sorted(p for p in (src / "local").glob("*") if p.is_dir())]
    open_ = [f"{(d / sub).relative_to(src).as_posix()}/{name}" for d in folders
             for sub in (ROUNDS_DIR, JUDGE_ROUNDS_DIR) for name in _open_rounds(d / sub)]
    if open_:
        raise Stop(f"the series has open batch rounds ({', '.join(open_)}); collect them with run or grade "
                   "first, so no batch is counted or collected in two series")
    recorded = meta.get("evaluated")
    if not isinstance(recorded, dict) or not recorded.get("skills"):
        raise Stop("series.json records no skill digests, so unchanged skills cannot be proven; a fork needs them")
    plugins_root = Path(meta["plugins_root"])
    cases = _cases(meta)
    now = evaluated_digests(plugins_root, list(cases.values()))
    skills_changed = sorted(name for name, digest in recorded["skills"].items() if now["skills"].get(name) != digest)
    if skills_changed:
        raise Stop(f"skills changed since the series was planned: {', '.join(skills_changed)}. Stored answers "
                   "show the old skill text; skill edits need a new paid series (plan, run). Nothing was copied.")
    old_cases = recorded.get("cases") or {}
    cases_changed = sorted(name for name in set(now["cases"]) | set(old_cases)
                           if old_cases.get(name) != now["cases"].get(name))
    # report.md/report.json show the source's verdicts under the fork's name until `report` runs again
    shutil.copytree(src, out, ignore=shutil.ignore_patterns(LOCK_FILE, "__pycache__", "report.md", "report.json"))
    new_meta = dict(meta)
    new_meta["id"] = out.name
    new_meta["forked_from"] = {"path": src.as_posix(), "git_commit": recorded.get("git_commit"), "cases": old_cases}
    new_meta["cases_changed"] = cases_changed
    new_meta["evaluated"] = {**recorded, "cases": now["cases"], **git_info(plugins_root)}
    (out / SERIES_FILE).write_text(json.dumps(new_meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
                                   newline="\n")
    print(f"Forked {src} into {out}; case changes in: {', '.join(cases_changed) or 'none'}; skills unchanged. "
          "Cost data is copied as it is (the money the source spent, nothing new).")
    print(f"Next: grade --series {out} --judge ... grades the stored answers again; only graders whose definition "
          "changed are graded anew. No run was made.")
    return 0


def _open_rounds(rounds_dir: Path) -> list[str]:
    names = []
    for _, path in _round_paths(rounds_dir):
        data = _read_round(path)
        if data.get("submitting") and not data.get("batch_id"):
            names.append(f"{path.name} (interrupted submission, check by hand)")
        elif data.get("batch_id") and data.get("applied") is not True:
            names.append(path.name)
    return names


def _status_attestations(plugins_root: Path) -> int:
    """Free: every attestation, current (passed) or stale (unverified, the skill changed since), and per plugin
    whether it may be released at its plugin.json version: every skill with cases has a current attestation for it."""
    if not plugins_root.is_dir() or not any(plugins_root.glob("*/skills/*/SKILL.md")):
        raise Stop("no plugins folder with skills here; run from the repository root (the folder holding plugins/) "
                   "or give --plugins-root <repository>/plugins")
    print(f"attestations under {plugins_root.name}/:")
    rows = stale(plugins_root)
    if rows:
        sys.stdout.write(format_results(rows))
    else:
        print("none")
    for plugin, st in plugin_release_status(plugins_root).items():
        target = st["target"] or "its version (plugin.json unreadable)"
        if st["release_ready"]:
            print(f"{plugin}: {target} allowed (all {len(st['skills_with_cases'])} skills with cases attested)")
        else:
            print(f"{plugin}: not yet {target} ({len(st['current'])} of {len(st['skills_with_cases'])} skills attested"
                  + (f"; stale: {', '.join(st['stale'])}" if st["stale"] else "")
                  + (f"; other version: {', '.join(st['other_version'])}" if st["other_version"] else "")
                  + (f"; missing: {', '.join(st['missing'])}" if st["missing"] else "")
                  + (f"; cases unreadable: {', '.join(st['unreadable_cases'])}" if st["unreadable_cases"] else "")
                  + ")")
    return 0


def cmd_status(args) -> int:
    if args.attestations:
        root = Path(args.plugins_root) if args.plugins_root else Path.cwd() / "plugins"
        return _status_attestations(root.resolve())
    if not args.series:
        raise Stop("status needs --series DIR or --attestations")
    series, meta = _load_series(args.series)
    keys = _keys(meta)
    records = load_records(series)
    counts = Counter(records[k.id].status if k.id in records else "not_started" for k in keys)
    print(f"series: {meta.get('id', series.name)} (model {meta['model']}, judge {meta.get('judge_model')})")
    print(f"runs: {len(keys)} planned; " + " ".join(
        f"{s}={counts[s]}" for s in ("not_started", "pending", "done", "error")))
    sub = native_dir(series)
    if (sub / "runs").is_dir():
        native = Counter(r.status for r in load_records(sub).values())
        print("native runs: " + " ".join(f"{s}={native[s]}" for s in ("done", "error")))
    prices = load_prices()
    print(f"spent_usd: {_usd(spent(series, prices))} (of which open rounds not yet priced, at their estimate: "
          f"{_usd(open_rounds_charge(series, prices))})")
    ev = meta.get("evaluated") or {}
    print(f"evaluated: git commit {ev.get('git_commit') or 'unknown'}; {len(ev.get('skills') or {})} skill digest(s)")
    for label, d in (("executor", ROUNDS_DIR), ("judge", JUDGE_ROUNDS_DIR)):
        open_ = _open_rounds(series / d)
        print(f"open {label} rounds: {len(open_)}" + (f" ({', '.join(open_)})" if open_ else ""))
    return 0


# ----- entry point ----------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Zavisha skill evaluation series (Message Batches, judges, report).")
    sub = p.add_subparsers(dest="command", required=True)

    pl = sub.add_parser("plan", help="write series.json and print the estimate (free)")
    pl.add_argument("--out", required=True, help="new series directory outside any git repository, for example "
                    "<workspace>/eval-results/<plan>/<series-id>")
    pl.add_argument("--plugins", help="comma-separated plugin names (default: all with evals)")
    pl.add_argument("--skills", help="comma-separated skill names (default: all)")
    pl.add_argument("--runs", type=int, default=3, help="runs per case and arm (default 3)")
    pl.add_argument("--arms", default="with,without", help="with, without or with,without (default)")
    pl.add_argument("--model", default=EXECUTOR_MODEL, help=f"executor model (default {EXECUTOR_MODEL})")
    pl.add_argument("--judge-model", default=JUDGE_MODEL, help=f"claude-batch judge model (default {JUDGE_MODEL})")
    pl.add_argument("--plugins-root", default=str(DEFAULT_PLUGINS_ROOT), help="folder holding the plugins")

    def series_arg(sp):
        sp.add_argument("--series", required=True, help="series directory made by plan")

    r = sub.add_parser("run", help="run rounds until the series ends or the budget stops it (paid)")
    series_arg(r)
    r.add_argument("--max-usd", type=float, default=None, help="ceiling for the whole series in USD (required)")
    r.add_argument("--poll", type=float, default=60, help="seconds between batch status checks (default 60)")
    r.add_argument("--plugins", help="only runs of these plugins (a series may run in parts)")

    g = sub.add_parser("grade", help="deterministic graders plus llm graders with the chosen judge")
    series_arg(g)
    g.add_argument("--judge", required=True, choices=["claude-batch", "codex", "ollama", "none"],
                   help="llm judge; 'none' runs only the deterministic graders (queue and native answers): "
                        "free, no key, no network, no --max-usd")
    g.add_argument("--sample", type=int, default=None, help="judge only N items, picked deterministically")
    g.add_argument("--seed", type=int, default=6, help="sampling seed (default 6)")
    g.add_argument("--max-usd", type=float, default=None, help="ceiling for the whole series (claude-batch only)")
    g.add_argument("--poll", type=float, default=60, help="seconds between batch status checks (default 60)")
    g.add_argument("--model", default=None, help=f"ollama judge model (default {LOCAL_JUDGE_MODEL})")
    g.add_argument("--host", default=OLLAMA_HOST, help=f"Ollama host (default {OLLAMA_HOST})")

    n = sub.add_parser("native", help="fidelity check with the native claude plugin eval runner (paid)")
    series_arg(n)
    n.add_argument("--plugin", required=True)
    n.add_argument("--max-usd", type=float, default=None, help="ceiling for the whole series in USD (required)")
    n.add_argument("--cases", help="comma-separated <skill>/<case> (default: every case of the plugin)")
    n.add_argument("--timeout", type=float, default=NATIVE_TIMEOUT_S, help="seconds before the runner is killed")
    n.add_argument("--runs", type=int, default=1, help="runs per case (default 1; 3 lets fidelity compare a "
                   "majority with a majority)")

    lo = sub.add_parser("local", help="run skills on a local Ollama model, arm 'with' (free; no key)")
    series_arg(lo)
    lo.add_argument("--model", default=LOCAL_JUDGE_MODEL, help=f"Ollama model with tool support (default {LOCAL_JUDGE_MODEL})")
    lo.add_argument("--skills", default=LOCAL_DEFAULT_SKILLS, help="comma-separated plugin:skill "
                    f"(default {LOCAL_DEFAULT_SKILLS})")
    lo.add_argument("--runs", type=int, default=1, help="runs per case (default 1)")
    lo.add_argument("--host", default=OLLAMA_HOST, help=f"local Ollama host only: localhost, 127.0.0.1 or [::1] "
                    f"(default {OLLAMA_HOST}); a run that times out is marked error and is not resumed")
    lo.add_argument("--plugins-root", default=None, help="folder holding the plugins (default: that of the series)")

    rp = sub.add_parser("report", help="write report.md and report.json (free)")
    series_arg(rp)
    rp.add_argument("--out", default=None, help="report folder (default: the series directory)")

    st = sub.add_parser("status", help="runs per state, spent USD and open batches; or attestations (free)")
    st.add_argument("--series", default=None, help="series directory made by plan")
    st.add_argument("--attestations", action="store_true", help="list current and stale skill attestations "
                    "and which plugins may be released at their plugin.json version")
    st.add_argument("--plugins-root", default=None, help="with --attestations: the repository's plugins folder "
                    "(default: ./plugins, so run from the repository root)")

    fk = sub.add_parser("fork", help="copy a series to grade its stored answers again after case edits (free; "
                        "refused when a skill changed)")
    fk.add_argument("--from", dest="source", required=True, help="series directory to copy (left unchanged)")
    fk.add_argument("--out", required=True, help="new directory for the copy, outside any git repository")
    return p


COMMANDS = {"plan": cmd_plan, "run": cmd_run, "grade": cmd_grade, "native": cmd_native, "local": cmd_local,
            "report": cmd_report, "status": cmd_status, "fork": cmd_fork}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except Exception as exc:  # noqa: BLE001 - mapped to exit 2; anything unexpected is re-raised
        if type(exc).__module__.split(".")[0] == "anthropic":
            # SDK errors may quote request details; print the class name only, never the text.
            print(f"error: the Anthropic API call failed ({type(exc).__name__}); see the console for details",
                  file=sys.stderr)
            return 2
        if isinstance(exc, (Stop, BudgetRequired, MissingKey, OrphanedSubmission, ValueError, ImportError)):
            print(f"error: {exc}", file=sys.stderr)
            return 2
        raise


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
