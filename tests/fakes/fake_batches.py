"""Scripted stand-in for the Message Batches API (never touches the network).

The script maps a ``custom_id`` to the list of results that the next batches return for it, in order.
Each entry is the ``result`` object of a batch result line, built with the helpers below.
"""
from __future__ import annotations

import copy
from typing import Iterable


def succeeded(content: list[dict], stop_reason: str = "end_turn", usage: dict | None = None) -> dict:
    return {"type": "succeeded", "message": {
        "id": "msg_fake", "type": "message", "role": "assistant", "model": "fake-model",
        "content": content, "stop_reason": stop_reason, "stop_sequence": None,
        "usage": usage or {"input_tokens": 10, "output_tokens": 5,
                           "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}}


def errored(error_type: str = "api_error") -> dict:
    return {"type": "errored", "error": {"type": "error", "error": {"type": error_type, "message": "scripted"}}}


def expired() -> dict:
    return {"type": "expired"}


def canceled() -> dict:
    return {"type": "canceled"}


class FakeBatchClient:
    def __init__(self, script: dict[str, list[dict]], polls_before_end: int = 0):
        self.script = {cid: list(results) for cid, results in script.items()}
        self.polls_before_end = polls_before_end
        self.created: list[list[dict]] = []
        self.status_calls = 0
        self._batches: dict[str, dict] = {}

    def create(self, requests: list[dict]) -> str:
        self.created.append(copy.deepcopy(requests))
        batch_id = f"msgbatch_fake_{len(self.created)}"
        lines = []
        for req in requests:
            queue = self.script.get(req["custom_id"])
            if not queue:
                raise AssertionError(f"no scripted result left for {req['custom_id']}")
            lines.append({"custom_id": req["custom_id"], "result": queue.pop(0)})
        self._batches[batch_id] = {"lines": lines, "polls": 0}
        return batch_id

    def status(self, batch_id: str) -> str:
        self.status_calls += 1
        batch = self._batches[batch_id]
        batch["polls"] += 1
        return "ended" if batch["polls"] > self.polls_before_end else "in_progress"

    def results(self, batch_id: str) -> Iterable[dict]:
        # Arbitrary order, as the real API: reversed so tests cannot rely on submission order.
        return [copy.deepcopy(line) for line in reversed(self._batches[batch_id]["lines"])]
