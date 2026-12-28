"""Resumable multi-turn agent executor on the Anthropic Message Batches API.

Each round sends one batch holding the next turn of every pending run. Tool calls in the answers run
locally through the emulated read-only Workspace, and the results go back in the next round.

Crash safety: ``rounds/<k>.json`` is written with ``submitting: true`` and ``batch_id: null`` before the
batch is created, and gets the ``batch_id`` right after ``create`` returns and before polling, so a
restarted process fetches the existing batch instead of sending a new one. A round file still marked
``submitting`` means the process died during submission: a batch may exist and be billed, so the
executor raises ``OrphanedSubmission`` and never resubmits on its own. Applying is idempotent:
the round file keeps each run's ``[turns, retries]`` at submission, and a result is applied only to a
record that is still pending in exactly that state.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Protocol

from .suite import RunKey, RunRecord, SuiteCase, _atomic_write, load_records, save_record
from .vfs import TOOL_ORDER, Workspace

MAX_TOKENS = 32000  # ruling R5: thinking counts toward max_tokens
EFFORT = "medium"  # ruling R7: Claude Code's default effort for claude-sonnet-5-5; thinking left unset
MAX_RETRIES = 2
CUSTOM_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
ROUNDS_DIR = "rounds"


class OrphanedSubmission(Exception):
    """A round file says a submission started but no batch id was recorded. A human must decide."""

    def __init__(self, path: Path, submitted_at: str | None):
        self.path, self.submitted_at = Path(path), submitted_at
        super().__init__(
            f"{self.path}: a batch submission started at {submitted_at} but its batch id was never "
            "recorded (the process stopped during submission). Nothing was resubmitted. Check the "
            f"Anthropic console for a message batch created at {submitted_at}: if it exists, put its id "
            "in batch_id and remove 'submitting' from this file, then rerun; if none exists, delete this "
            "file and rerun.")


class BatchClient(Protocol):
    def create(self, requests: list[dict]) -> str: ...

    def status(self, batch_id: str) -> str: ...

    def results(self, batch_id: str) -> Iterable[dict]: ...


class AnthropicBatchClient:
    """Thin adapter over ``client.messages.batches`` of the ``anthropic`` SDK (not unit-tested)."""

    def __init__(self, client):
        self._batches = client.messages.batches

    def create(self, requests: list[dict]) -> str:
        return self._batches.create(requests=requests).id

    def status(self, batch_id: str) -> str:
        return self._batches.retrieve(batch_id).processing_status

    def results(self, batch_id: str) -> Iterable[dict]:
        # exclude_unset keeps exactly the fields the API sent, so the assistant content is replayed
        # without fields the SDK model would add as null.
        for item in self._batches.results(batch_id):
            yield item.model_dump(mode="json", exclude_unset=True)


@dataclass
class RoundResult:
    submitted: int
    applied: int
    done: int
    errors: int
    cost_usd: float
    budget_stopped: bool


def _case_key(key: RunKey) -> str:
    return f"{key.plugin}/{key.skill}/{key.case}"


def _case_for(cases: dict[str, SuiteCase], key: RunKey) -> SuiteCase:
    try:
        return cases[_case_key(key)]
    except KeyError:
        raise ValueError(f"no suite case for run {key.id}") from None


def _allowed(case: SuiteCase) -> list[str]:
    return list(case.case.allowed_tools) or list(TOOL_ORDER)


def _ensure_records(series_dir: Path, cases: dict[str, SuiteCase], keys: list[RunKey], model: str,
                    plugins_root: Path, executor: str = "batch") -> dict[str, RunRecord]:
    records = load_records(series_dir)
    for key in keys:
        if key.id in records:
            continue
        case = _case_for(cases, key)
        rec = RunRecord(key=key, executor=executor, model=model, status="pending", turns=0, stop=None,
                        last_message="", tool_calls=[],
                        messages=[Workspace(plugins_root, key.arm, plugin=case.plugin).first_user_message(case)],
                        usage={"input": 0, "output": 0, "cache_write": 0, "cache_read": 0},
                        cost_usd=0.0, error=None)
        save_record(series_dir, rec)
        records[key.id] = rec
    return records


def _pending(records: dict[str, RunRecord], keys: list[RunKey]) -> list[RunRecord]:
    return [records[k.id] for k in keys if records[k.id].status == "pending"]


def _request(rec: RunRecord, case: SuiteCase, model: str, plugins_root: Path) -> dict:
    if not CUSTOM_ID_RE.match(rec.key.custom_id):
        raise ValueError(f"custom_id {rec.key.custom_id!r} does not match {CUSTOM_ID_RE.pattern}")
    ws = Workspace(plugins_root, rec.key.arm, plugin=case.plugin)
    params: dict = {"model": model, "max_tokens": MAX_TOKENS, "system": ws.system_prompt(case)}
    tools = ws.tools(_allowed(case))
    if tools:
        params["tools"] = tools
    params["messages"] = rec.messages
    params["output_config"] = {"effort": EFFORT}
    return {"custom_id": rec.key.custom_id, "params": params}


# ----- round files ----------------------------------------------------------------------------------


def _round_paths(rounds_dir: Path) -> list[tuple[int, Path]]:
    found = []
    for path in Path(rounds_dir).glob("*.json"):
        if path.stem.isdigit():
            found.append((int(path.stem), path))
    return sorted(found)


def _write_round(path: Path, data: dict) -> None:
    _atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _read_round(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _open_round(rounds_dir: Path) -> tuple[Path, dict] | None:
    """The first submitted but unapplied round; raises OrphanedSubmission for an interrupted submission."""
    for _, path in _round_paths(rounds_dir):
        data = _read_round(path)
        if data.get("submitting") and not data.get("batch_id"):
            raise OrphanedSubmission(path, data.get("submitted_at"))
        if data.get("batch_id") and data.get("applied") is not True:
            return path, data
    return None


def _submit_round(rounds_dir: Path, client: BatchClient, requests: list[dict], data: dict) -> tuple[Path, dict]:
    """Write the next ``<k>.json`` marked ``submitting`` before ``create`` and record the batch id right after.

    ``data`` holds the caller's bookkeeping; ``batch_id``, ``submitting``, ``submitted_at`` and ``applied``
    are set here. A crash from the first write on leaves an orphan (OrphanedSubmission), never a resubmit."""
    rounds = _round_paths(rounds_dir)
    path = Path(rounds_dir) / f"{(rounds[-1][0] if rounds else 0) + 1}.json"
    data = {"batch_id": None, "submitting": True, **data,
            "submitted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "applied": False}
    _write_round(path, data)
    data["batch_id"] = client.create(requests)
    del data["submitting"]
    _write_round(path, data)
    return path, data


def _wait_ended(client: BatchClient, batch_id: str, poll_s: float, sleep) -> None:
    while client.status(batch_id) != "ended":
        sleep(poll_s)


# ----- applying results -----------------------------------------------------------------------------


def _error_type(result: dict) -> str:
    err = result.get("error") or {}
    inner = err.get("error") if isinstance(err.get("error"), dict) else err
    return str(inner.get("type") or "unknown_error")


def _texts(content: list[dict]) -> str:
    return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")


# Our usage keys (RunRecord.usage, grade files) and the API usage fields they count.
USAGE_FIELDS = (("input", "input_tokens"), ("output", "output_tokens"),
                ("cache_write", "cache_creation_input_tokens"), ("cache_read", "cache_read_input_tokens"))


def _add_usage(rec: RunRecord, usage: dict) -> None:
    turn = {ours: int(usage.get(theirs) or 0) for ours, theirs in USAGE_FIELDS}
    for ours, n in turn.items():
        rec.usage[ours] = rec.usage.get(ours, 0) + n
    rec.turn_usage.append(turn)


def _apply_succeeded(rec: RunRecord, message: dict, case: SuiteCase, plugins_root: Path) -> None:
    content = message.get("content") or []
    rec.messages.append({"role": "assistant", "content": content})  # verbatim, thinking signatures included
    rec.turns += 1
    _add_usage(rec, message.get("usage") or {})
    uses = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_use"]
    rec.tool_calls += [str(b.get("name")) for b in uses]
    stop_reason = message.get("stop_reason")
    if stop_reason == "tool_use" and uses and rec.turns < case.case.max_turns:
        ws = Workspace(plugins_root, rec.key.arm, plugin=case.plugin)
        blocks: list[dict] = []
        for use in uses:
            text, is_error = ws.call(str(use.get("name")), use.get("input") or {})
            block = {"type": "tool_result", "tool_use_id": use["id"], "content": text}
            if is_error:
                block["is_error"] = True
            blocks.append(block)
        blocks += [{"type": "text", "text": t} for t in ws.pending_context()]
        rec.messages.append({"role": "user", "content": blocks})
        return
    rec.status = "done"
    rec.last_message = _texts(content)
    if stop_reason == "tool_use":
        rec.stop = "max_turns"
        rec.error = f"max_turns reached ({case.case.max_turns})"
    else:
        rec.stop = stop_reason


def _apply_failed(rec: RunRecord, kind: str) -> None:
    if "invalid_request" in kind:
        rec.status, rec.error = "error", f"errored: {kind}"
    elif rec.retries >= MAX_RETRIES:
        rec.status, rec.error = "error", f"{kind} after {MAX_RETRIES} retries"
    else:
        rec.retries += 1


def _wait_and_apply(series_dir: Path, path: Path, data: dict, cases: dict[str, SuiteCase],
                    client: BatchClient, plugins_root: Path, poll_s: float, sleep) -> RoundResult:
    batch_id = data["batch_id"]
    _wait_ended(client, batch_id, poll_s, sleep)
    results = {line["custom_id"]: line.get("result") or {} for line in client.results(batch_id)}
    records = load_records(series_dir)
    state = data.get("state", {})
    applied = done = errors = 0
    for cid, run_id in data["runs"].items():
        rec = records.get(run_id)
        if rec is None or rec.status != "pending" or [rec.turns, rec.retries] != state.get(cid):
            continue  # already applied before a crash
        result = results.get(cid, {"type": "missing"})
        kind = result.get("type")
        if kind == "succeeded":
            _apply_succeeded(rec, result.get("message") or {}, _case_for(cases, rec.key), plugins_root)
        elif kind == "errored":
            _apply_failed(rec, _error_type(result))
        else:
            _apply_failed(rec, str(kind))
        save_record(series_dir, rec)
        applied += 1
        done += rec.status == "done"
        errors += rec.status == "error"
    data["applied"] = True
    _write_round(path, data)
    return RoundResult(0, applied, done, errors, 0.0, False)


# ----- public API -----------------------------------------------------------------------------------


def run_round(series_dir: Path, cases: dict[str, SuiteCase], client: BatchClient, model: str,
              keys: list[RunKey], plugins_root: Path, poll_s: float = 60, sleep=time.sleep) -> RoundResult:
    """One round: finish an unapplied batch if there is one, else submit every pending run as one batch."""
    series_dir, plugins_root = Path(series_dir), Path(plugins_root)
    open_round = _open_round(series_dir / ROUNDS_DIR)
    if open_round is not None:
        return _wait_and_apply(series_dir, *open_round, cases, client, plugins_root, poll_s, sleep)
    records = _ensure_records(series_dir, cases, keys, model, plugins_root)
    pending = _pending(records, keys)
    if not pending:
        return RoundResult(0, 0, 0, 0, 0.0, False)
    requests = [_request(rec, _case_for(cases, rec.key), model, plugins_root) for rec in pending]
    path, data = _submit_round(series_dir / ROUNDS_DIR, client, requests, {
        "runs": {rec.key.custom_id: rec.key.id for rec in pending},
        "state": {rec.key.custom_id: [rec.turns, rec.retries] for rec in pending}})
    result = _wait_and_apply(series_dir, path, data, cases, client, plugins_root, poll_s, sleep)
    result.submitted = len(requests)
    return result


def _add(total: RoundResult, r: RoundResult) -> None:
    for f in fields(RoundResult):
        if f.name != "budget_stopped":
            setattr(total, f.name, getattr(total, f.name) + getattr(r, f.name))


def run_series(series_dir: Path, cases: dict[str, SuiteCase], client: BatchClient, model: str,
               keys: list[RunKey], plugins_root: Path, guard: Callable[[list[RunRecord]], bool], poll_s: float = 60,
               sleep=time.sleep) -> RoundResult:
    """Repeat rounds until no run is pending. ``guard(pending_records)`` is asked before every submission;
    False stops the series with ``budget_stopped=True``. Finishing an unapplied batch needs no guard.
    Raises OrphanedSubmission (the CLI maps it to exit 2) when a submission was interrupted."""
    series_dir = Path(series_dir)
    total = RoundResult(0, 0, 0, 0, 0.0, False)
    while True:
        if _open_round(series_dir / ROUNDS_DIR) is None:
            pending = _pending(_ensure_records(series_dir, cases, keys, model, plugins_root), keys)
            if not pending:
                return total
            if not guard(pending):
                total.budget_stopped = True
                return total
        _add(total, run_round(series_dir, cases, client, model, keys, plugins_root, poll_s, sleep))
