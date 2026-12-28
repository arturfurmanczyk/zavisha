"""Terms remembered for the next offer: `.zavisha/estimate/offer-terms.yml`, texts by topic, ignored by git.

A text may hold an amount or a name, so no message repeats a text or a key of the file. A named amount stays a
placeholder `{{amount.x}}`: its value belongs to one offer and is in that offer's private file.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

import yaml

from .estimate_rates import _write, protected_path
from .offer_private import _Malformed, _clean, _compose, _mapping, _text
from .results import CheckResult, CheckStatus
from .spec_engine import run_bounded

TERMS_REL = ".zavisha/estimate/offer-terms.yml"
TERMS_CHECK = "offer.terms-file"

_TOPIC_RE = re.compile(r"[a-z][a-z0-9_-]{0,39}")
_TOPIC_RULE = "a topic has 1 to 40 small letters, digits, '-' and '_', and starts with a letter"
_NO_ANSWER = ("", "no data", "brak danych")
_HEAD = "# Terms remembered for the next offer, by topic. Git ignores this file.\n"


def _parse(data: bytes) -> dict[str, str]:
    top = _mapping(_compose(data), "the file", _TOPIC_RE.fullmatch, _TOPIC_RULE)
    return {topic: _text(node, "a term") for topic, node in top.items()}


def load_terms(root: Path) -> dict[str, str] | CheckResult:
    """Every remembered text by topic; empty without a file; an `offer.terms-file` error for a malformed one."""
    path = Path(root) / TERMS_REL
    try:
        return _parse(path.read_bytes())
    except FileNotFoundError:
        return {}
    except OSError:
        return CheckResult(TERMS_CHECK, CheckStatus.ERROR, "the terms file cannot be read", str(path))
    except _Malformed as exc:
        location = f"{path}:{exc.line}" if exc.line else str(path)
        return CheckResult(TERMS_CHECK, CheckStatus.ERROR, str(exc), location)


def remember_terms(root: Path, terms: dict[str, str], run: Callable = run_bounded) -> list[CheckResult]:
    """Add the answered topics to the file; an earlier text of a topic is replaced. `no data` is no answer."""
    path = Path(root) / TERMS_REL
    guard = protected_path(Path(root), TERMS_REL, run)
    if guard.status is not CheckStatus.PASSED:
        return [guard]
    old = load_terms(root)
    if isinstance(old, CheckResult):
        return [old]
    new = {topic: _clean(text) for topic, text in terms.items() if _clean(text).lower() not in _NO_ANSWER}
    if not new:
        return [CheckResult(TERMS_CHECK, CheckStatus.PASSED, "there is no term to remember", str(path))]
    try:
        text = _HEAD + yaml.safe_dump({**old, **new}, sort_keys=False, allow_unicode=True, default_flow_style=False,
                                      width=1_000_000)
        _parse(text.encode("utf-8"))  # never write a file that could not be read back
        _write(path, text)
    except _Malformed as exc:
        return [CheckResult(TERMS_CHECK, CheckStatus.FAILED, str(exc), str(path))]
    except (OSError, ValueError):  # a ValueError here may quote a text
        return [CheckResult(TERMS_CHECK, CheckStatus.ERROR, "the terms file cannot be written", str(path))]
    return [CheckResult(TERMS_CHECK, CheckStatus.PASSED, f"remembered: {', '.join(new)}", str(path))]
