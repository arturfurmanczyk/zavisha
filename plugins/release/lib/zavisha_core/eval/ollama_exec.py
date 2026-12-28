"""Local executor: the batch executor's turn loop on a local Ollama model, one synchronous call per turn.

Messages are kept in the Anthropic format in the run record (so graders and the report treat every
executor the same) and converted to Ollama's chat format only for each request. An Ollama answer is turned
into an Anthropic-style message and applied by the batch executor's ``_apply_succeeded``, so tool calls,
the max_turns cap (stop "max_turns", error set), pending skill context and usage work exactly as there.

Failure policy:
  * a refused connection or a model that is not pulled stops the whole
    command (``OllamaUnavailable``, the CLI exits 2); finished turns are saved, runs stay ``pending`` and
    the next call resumes them. Nothing is ever pulled or installed.
  * an error about one run becomes status ``error`` with the reason and is not retried: HTTP 400 "does not
    support tools" (the model cannot call tools), any other HTTP error, a timeout, an unusable answer.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..ollama import OllamaClient, OllamaError
from .batch_exec import _allowed, _apply_succeeded, _case_for, _ensure_records, _pending
from .suite import RunKey, RunRecord, SuiteCase, load_records, save_record
from .vfs import Workspace

NUM_CTX = 16384  # Ollama's default context (4096) silently cuts skill texts; keep it explicit and modest


class OllamaUnavailable(Exception):
    """Ollama cannot be used at all (not running, model not pulled). Carries a ready command for a human."""

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message + (f"; run: {hint}" if hint else ""))
        self.hint = hint


def _blocks(content) -> list[dict]:
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _system_text(blocks: list[dict]) -> str:
    return "\n\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")


def to_ollama_messages(system: list[dict], messages: list[dict]) -> list[dict]:
    """Anthropic-format history -> Ollama chat messages (system, user, assistant with tool_calls, tool)."""
    out: list[dict] = [{"role": "system", "content": _system_text(system)}]
    names: dict[str, str] = {}
    for message in messages:
        blocks = _blocks(message.get("content"))
        if message.get("role") == "assistant":
            calls = []
            for b in blocks:
                if b.get("type") == "tool_use":
                    names[str(b.get("id"))] = str(b.get("name"))
                    calls.append({"function": {"name": b.get("name"), "arguments": b.get("input") or {}}})
            entry: dict = {"role": "assistant", "content": _system_text(blocks)}
            if calls:
                entry["tool_calls"] = calls
            out.append(entry)
            continue
        text = []
        for b in blocks:
            if b.get("type") == "tool_result":
                out.append({"role": "tool", "tool_name": names.get(str(b.get("tool_use_id")), ""),
                            "content": str(b.get("content", ""))})
            elif b.get("type") == "text":
                text.append(b.get("text", ""))
        if text:
            out.append({"role": "user", "content": "\n\n".join(text)})
    return out


def to_ollama_tools(tools: list[dict]) -> list[dict]:
    return [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                              "parameters": t.get("input_schema", {"type": "object"})}}
            for t in tools]


def from_ollama_answer(answer: dict, turn: int) -> dict:
    """An Ollama chat answer as an Anthropic-style message (ids are made up: Ollama gives none)."""
    message = answer.get("message")
    if not isinstance(message, dict):
        raise ValueError("the answer has no message")
    content: list[dict] = []
    if isinstance(message.get("content"), str) and message["content"]:
        content.append({"type": "text", "text": message["content"]})
    for i, call in enumerate(message.get("tool_calls") or [], 1):
        fn = call.get("function") if isinstance(call, dict) else None
        if not isinstance(fn, dict) or not fn.get("name"):
            raise ValueError("a tool call has no function name")
        args = fn.get("arguments")
        if isinstance(args, str):
            args = json.loads(args)
        content.append({"type": "tool_use", "id": f"ollama_{turn}_{i}", "name": fn["name"],
                        "input": args if isinstance(args, dict) else {}})
    if any(b["type"] == "tool_use" for b in content):
        stop = "tool_use"
    else:
        stop = "max_tokens" if answer.get("done_reason") == "length" else "end_turn"
    usage = {"input_tokens": int(answer.get("prompt_eval_count") or 0),
             "output_tokens": int(answer.get("eval_count") or 0)}
    return {"content": content, "stop_reason": stop, "usage": usage}


def _fail(rec: RunRecord, series_dir: Path, reason: str) -> None:
    rec.status, rec.error = "error", reason
    save_record(series_dir, rec)


def _one_turn(rec: RunRecord, case: SuiteCase, client: OllamaClient, model: str, plugins_root: Path,
              series_dir: Path) -> None:
    ws = Workspace(plugins_root, rec.key.arm, plugin=case.plugin)
    try:
        answer = client.chat_turn(model, to_ollama_messages(ws.system_prompt(case), rec.messages),
                                  to_ollama_tools(ws.tools(_allowed(case))), {"num_ctx": NUM_CTX})
    except OllamaError as exc:
        if exc.unreachable or exc.status == 404:
            raise OllamaUnavailable(str(exc), exc.hint) from exc
        if exc.status == 400 and "does not support tools" in exc.body:
            _fail(rec, series_dir, f"model {model} does not support tools (Ollama: HTTP 400)")
        else:
            _fail(rec, series_dir, f"Ollama error: {exc}")
        return
    if isinstance(answer.get("error"), str):
        _fail(rec, series_dir, f"Ollama error: {answer['error']}")
        return
    try:
        message = from_ollama_answer(answer, rec.turns + 1)
    except (ValueError, TypeError, AttributeError) as exc:
        _fail(rec, series_dir, f"unusable Ollama answer: {exc}")
        return
    _apply_succeeded(rec, message, case, plugins_root)
    save_record(series_dir, rec)


def run_local(series_dir, cases: dict[str, SuiteCase], client: OllamaClient, model: str,
              keys: list[RunKey] | None = None, plugins_root=None) -> int:
    """Run every pending run to its end, one run after another. Returns how many runs ended (done or
    error) in this call. ``keys`` and ``plugins_root`` default to the series.json in ``series_dir``.
    Raises OllamaUnavailable when Ollama cannot be used; what is saved stays resumable."""
    series_dir = Path(series_dir)
    if keys is None or plugins_root is None:
        meta = json.loads((series_dir / "series.json").read_text(encoding="utf-8"))
        keys = keys if keys is not None else [RunKey(**k) for k in meta["keys"]]
        plugins_root = plugins_root if plugins_root is not None else meta["plugins_root"]
    plugins_root = Path(plugins_root)
    records = _ensure_records(series_dir, cases, keys, model, plugins_root, executor="ollama")
    ended = 0
    for rec in _pending(records, keys):
        case = _case_for(cases, rec.key)
        while rec.status == "pending":
            _one_turn(rec, case, client, model, plugins_root, series_dir)
        ended += 1
    return ended
