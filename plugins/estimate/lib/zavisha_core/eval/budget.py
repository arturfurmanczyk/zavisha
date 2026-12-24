"""Prices, cost estimate and spending guard for the paid parts of the eval (batch executor, claude-batch judge, native runs).

``spent`` reads only from disk, so it survives a restart. Floats are kept as they are; nothing is rounded here.

``spent`` also charges every submitted but not yet applied round (executor or judge, an interrupted submission
included) at its estimate (C2): such a round is billed once it is sent, so a paid command of the other kind
must never see a lower spend while it is open. Once applied, the round's real usage replaces the estimate.

Estimates are conservative (I3): each turn resends the whole history, so a run's next request is priced from
that run's own last turn times GROWTH, a first turn at the highest first-turn cost seen in the series, and a
judge vote from its prompt length. The guard can still be passed by one round when a turn grows faster than
GROWTH (for example a large Read result); leave a margin under the owner's cap.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Callable

import yaml

from .native import ledger_spent, money, native_dir
from .suite import RunRecord, load_records

JUDGE_ROUNDS_DIR = "judge_rounds"  # same as judges.JUDGE_ROUNDS_DIR (judges imports nothing from here)
EXECUTOR_ROUNDS_DIR = "rounds"  # same as batch_exec.ROUNDS_DIR
PRICES_PATH = Path(__file__).resolve().parent.parent / "data" / "eval_prices.yml"
PAID_JUDGE = "claude-batch"
DEFAULT_AVG_TURNS = 3.0
DEFAULT_REQUEST_USD = 0.02
GROWTH = 1.5  # next turn of a run vs its last turn (history resent plus new tool output)
# Judge request estimate: a judge prompt is the instructions, one criterion and the run's last message. The
# input is taken as its length / 3 characters per token, at least 6,000 tokens; the output is priced at the
# judge's max_tokens cap (judges.JUDGE_MAX_TOKENS = 2,000), so the estimate is an upper bound for a normal answer.
JUDGE_EST_INPUT_TOKENS = 6000
JUDGE_EST_OUTPUT_TOKENS = 2000
JUDGE_CHARS_PER_TOKEN = 3
# (price key, key stored in run records and grade files, key of the API usage object)
_KINDS = (("input", "input", "input_tokens"), ("output", "output", "output_tokens"),
          ("cache_write", "cache_write", "cache_creation_input_tokens"),
          ("cache_read", "cache_read", "cache_read_input_tokens"))


class BudgetRequired(Exception):
    """A paid command was started without --max-usd."""


def load_prices(path: Path = PRICES_PATH) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def cost(usage: dict[str, int], model: str, prices: dict, batch: bool) -> float:
    row = (prices.get("models") or {}).get(model)
    if row is None:
        raise ValueError(f"no price for model {model!r} in the price table; refusing to price it as 0")
    factor = float(prices["batch_factor"]) if batch else 1.0
    total = sum(int(usage.get(ours) or usage.get(api) or 0) * float(row[kind]) for kind, ours, api in _KINDS)
    return total / 1_000_000 * factor


def _round_files(rounds_dir: Path) -> list[tuple[Path, dict]]:
    out = []
    for path in sorted(Path(rounds_dir).glob("*.json"), key=lambda p: (len(p.stem), p.stem)):
        if path.stem.isdigit():
            out.append((path, json.loads(path.read_text(encoding="utf-8"))))
    return out


def _is_open(data: dict) -> bool:
    """Submitted (or being submitted) and not applied: billed or possibly billed, not yet in the usage."""
    return data.get("applied") is not True and bool(data.get("batch_id") or data.get("submitting"))


def _paid_judge_costs(series_dir: Path, prices: dict) -> float:
    """Every succeeded vote of every applied claude-batch judge round (`judge_rounds/<k>.json`, results[*].usage).

    Read from the round files, not from grade files: a result is paid once it is applied, even if the process
    stops before grade files are written, and a vote reused on a later grading is never counted twice."""
    total = 0.0
    for _, data in _round_files(Path(series_dir) / JUDGE_ROUNDS_DIR):
        if data.get("applied") is not True:
            continue
        for result in (data.get("results") or {}).values():
            total += cost(result.get("usage") or {}, data["model"], prices, batch=True)
    return total


# ----- estimates -------------------------------------------------------------------------------------


def _batch_records(series_dir: Path) -> list[RunRecord]:
    return [r for r in load_records(series_dir).values() if r.executor == "batch"]


def first_turn_estimate(records: list[RunRecord], prices: dict, default_usd: float = DEFAULT_REQUEST_USD) -> float:
    """The highest first-turn cost seen (older records without per-turn usage: their mean per turn), floored
    at ``default_usd``."""
    seen = [default_usd]
    for r in records:
        if r.turn_usage:
            seen.append(cost(r.turn_usage[0], r.model, prices, batch=True))
        elif r.turns > 0:
            seen.append(cost(r.usage, r.model, prices, batch=True) / r.turns)
    return max(seen)


def next_request_estimate(rec: RunRecord, prices: dict, first_turn_usd: float,
                          default_usd: float = DEFAULT_REQUEST_USD) -> float:
    """Batch cost of the run's next request: its last turn x GROWTH (a record without per-turn usage: its
    whole cost so far, which is at least its last turn); a run not started yet costs ``first_turn_usd``."""
    if rec.turns == 0:
        return max(first_turn_usd, default_usd)
    if rec.turn_usage:
        return max(default_usd, GROWTH * cost(rec.turn_usage[-1], rec.model, prices, batch=True))
    return max(default_usd, cost(rec.usage, rec.model, prices, batch=True))


def round_estimate(series_dir: Path, pending: list[RunRecord], prices: dict,
                   default_usd: float = DEFAULT_REQUEST_USD) -> float:
    """Batch cost of one executor round holding the next request of every run in ``pending``."""
    first = first_turn_estimate(_batch_records(series_dir), prices, default_usd)
    return sum(next_request_estimate(r, prices, first, default_usd) for r in pending)


def per_request_estimate(series_dir: Path, model: str, prices: dict, default_usd: float = DEFAULT_REQUEST_USD
                         ) -> float:
    """Conservative cost of one request for a printed estimate: the most expensive request seen in the
    series (older records without per-turn usage: their mean per turn); ``default_usd`` before the first."""
    seen = [0.0]
    for r in _batch_records(series_dir):
        if r.turn_usage:
            seen += [cost(u, model, prices, batch=True) for u in r.turn_usage]
        elif r.turns > 0:
            seen.append(cost(r.usage, model, prices, batch=True) / r.turns)
    return max(seen) if len(seen) > 1 else default_usd


def judge_request_estimate(model: str, prices: dict, prompt_chars: int | None = None) -> float:
    """Batch cost of one claude-batch judge vote: input from the prompt length (``prompt_chars`` / 3 tokens,
    at least 6,000), output at the max_tokens cap."""
    tokens = JUDGE_EST_INPUT_TOKENS
    if prompt_chars:
        tokens = max(tokens, math.ceil(prompt_chars / JUDGE_CHARS_PER_TOKEN))
    return cost({"input": tokens, "output": JUDGE_EST_OUTPUT_TOKENS}, model, prices, batch=True)


def estimate_series(n_runs: int, avg_turns: float, per_request: float) -> float:
    return n_runs * avg_turns * per_request


# ----- open rounds -----------------------------------------------------------------------------------


def _open_executor_charge(series_dir: Path, prices: dict) -> float:
    rounds = [d for _, d in _round_files(Path(series_dir) / EXECUTOR_ROUNDS_DIR) if _is_open(d)]
    if not rounds:
        return 0.0
    records = load_records(series_dir)
    first = first_turn_estimate([r for r in records.values() if r.executor == "batch"], prices)
    total = 0.0
    for data in rounds:
        if "estimate_usd" in data:
            total += money(data["estimate_usd"], "executor round estimate_usd")
            continue
        state = data.get("state") or {}
        for cid, run_id in (data.get("runs") or {}).items():
            rec = records.get(run_id)
            if rec is None:
                total += first
            elif rec.status == "pending" and [rec.turns, rec.retries] == state.get(cid):
                total += next_request_estimate(rec, prices, first)  # not applied yet: still owed
    return total


def _open_judge_charge(series_dir: Path, prices: dict) -> float:
    total = 0.0
    for _, data in _round_files(Path(series_dir) / JUDGE_ROUNDS_DIR):
        if not _is_open(data):
            continue
        model = data.get("model") or "claude-haiku-5-5"
        chars = data.get("prompt_chars")
        if isinstance(chars, list) and chars:
            total += sum(judge_request_estimate(model, prices, int(c)) for c in chars)
        else:
            total += len(data.get("votes") or {}) * judge_request_estimate(model, prices)
    return total


def open_rounds_charge(series_dir: Path, prices: dict | None = None) -> float:
    """Estimated cost of the series' submitted but unapplied rounds (executor and judge, the native
    sub-series' own included); part of ``spent``."""
    prices = prices if prices is not None else load_prices()
    total = _open_executor_charge(series_dir, prices) + _open_judge_charge(series_dir, prices)
    sub = native_dir(series_dir)
    if sub.is_dir():
        total += _open_executor_charge(sub, prices) + _open_judge_charge(sub, prices)
    return total


# ----- spend and guard -------------------------------------------------------------------------------


def _own_spent(series_dir: Path, prices: dict) -> float:
    total = _paid_judge_costs(series_dir, prices)
    for rec in _batch_records(series_dir):
        total += cost(rec.usage, rec.model, prices, batch=True)
    return total


def spent(series_dir: Path, prices: dict | None = None) -> float:
    """Own batch records and paid judge rounds, the same for the native sub-series (one level), the native
    spend ledger (R18) and the estimate of every open round (C2). Native record costs are not added: the
    ledger already holds that money."""
    prices = prices if prices is not None else load_prices()
    total = _own_spent(series_dir, prices)
    sub = native_dir(series_dir)
    if sub.is_dir():
        total += _own_spent(sub, prices)
    return total + ledger_spent(series_dir) + open_rounds_charge(series_dir, prices)


def make_guard(series_dir: Path, max_usd: float, estimate: Callable[[list[RunRecord]], float],
               prices: dict | None = None) -> Callable[[list[RunRecord]], bool]:
    """guard(pending records) -> True when spent + estimate(pending) stays within ``max_usd``."""
    def guard(pending: list[RunRecord]) -> bool:
        return spent(series_dir, prices) + estimate(pending) <= max_usd
    return guard
