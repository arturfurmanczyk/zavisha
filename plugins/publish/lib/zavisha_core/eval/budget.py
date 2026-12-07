"""Prices, cost estimate and spending guard for the paid parts of the eval (batch executor, claude-batch judge, native runs).

``spent`` reads only from disk, so it survives a restart. Floats are kept as they are; nothing is rounded here.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

import yaml

from .native import ledger_spent, native_dir

JUDGE_ROUNDS_DIR = "judge_rounds"  # same as judges.JUDGE_ROUNDS_DIR (judges imports nothing from here)
from .suite import load_records

PRICES_PATH = Path(__file__).resolve().parent.parent / "data" / "eval_prices.yml"
PAID_JUDGE = "claude-batch"
DEFAULT_AVG_TURNS = 3.0
# Judge request estimate (assumption, not measured): a judge prompt is the instructions, one criterion and the
# run's last message, taken as at most 6,000 input tokens; the output is priced at the judge's max_tokens cap
# (judges.JUDGE_MAX_TOKENS = 2,000), so the estimate is an upper bound for a normal answer.
JUDGE_EST_INPUT_TOKENS = 6000
JUDGE_EST_OUTPUT_TOKENS = 2000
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


def _paid_judge_costs(series_dir: Path, prices: dict) -> float:
    """Every succeeded vote of every applied claude-batch judge round (`judge_rounds/<k>.json`, results[*].usage).

    Read from the round files, not from grade files: a result is paid once it is applied, even if the process
    stops before grade files are written, and a vote reused on a later grading is never counted twice. A round
    that is submitted but not applied is not counted here; the CLI collects it before it prices new votes."""
    total = 0.0
    for path in sorted((Path(series_dir) / JUDGE_ROUNDS_DIR).glob("*.json")):
        if not path.stem.isdigit():
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("applied") is not True:
            continue
        for result in (data.get("results") or {}).values():
            total += cost(result.get("usage") or {}, data["model"], prices, batch=True)
    return total


def _own_spent(series_dir: Path, prices: dict) -> float:
    total = _paid_judge_costs(series_dir, prices)
    for rec in load_records(series_dir).values():
        if rec.executor == "batch":
            total += cost(rec.usage, rec.model, prices, batch=True)
    return total


def spent(series_dir: Path, prices: dict | None = None) -> float:
    """Own batch records and paid judge grades, the same for the native sub-series (one level), plus the
    native spend ledger (R18). Native record costs are not added: the ledger already holds that money."""
    prices = prices or load_prices()
    total = _own_spent(series_dir, prices)
    sub = native_dir(series_dir)
    if sub.is_dir():
        total += _own_spent(sub, prices)
    return total + ledger_spent(series_dir)


def per_request_estimate(series_dir: Path, model: str, prices: dict, default_usd: float = 0.02) -> float:
    """Mean cost of one request over the executed turns of the series; ``default_usd`` before the first turn."""
    turns, total = 0, 0.0
    for rec in load_records(series_dir).values():
        if rec.executor == "batch" and rec.turns > 0:
            turns += rec.turns
            total += cost(rec.usage, model, prices, batch=True)
    return total / turns if turns else default_usd


def judge_request_estimate(model: str, prices: dict) -> float:
    """Batch cost of one claude-batch judge vote under the assumption above."""
    return cost({"input": JUDGE_EST_INPUT_TOKENS, "output": JUDGE_EST_OUTPUT_TOKENS}, model, prices, batch=True)


def estimate_series(n_runs: int, avg_turns: float, per_request: float) -> float:
    return n_runs * avg_turns * per_request


def make_guard(series_dir: Path, max_usd: float, per_request: Callable[[], float]) -> Callable[[int], bool]:
    def guard(n_requests: int) -> bool:
        return spent(series_dir) + n_requests * per_request() <= max_usd
    return guard
