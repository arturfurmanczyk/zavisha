"""Canonical JSON hashing of tool arguments. Standard library only: the tracker guard hook imports it."""
from __future__ import annotations

import hashlib
import json


def arguments_sha(arguments: dict) -> str:
    """SHA-256 of the canonical JSON of tool arguments (sorted keys, no spaces, UTF-8 kept as is)."""
    text = json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
