"""Model tier policy and work-model profiles."""
from __future__ import annotations

import copy

TIER_ORDER = ("haiku", "sonnet", "opus")

DEFAULT_TIERS: dict[str, str] = {
    "explore": "sonnet",
    "specify": "opus",
    "build": "sonnet",
    "build_mechanical": "haiku",
    "review_task": "sonnet",
    "review_final": "opus",
}

_PROFILES: dict[str, dict] = {
    "ai-native": {"question_mode": "defaults", "subagents": True},
    "ai-first": {"question_mode": "defaults", "subagents": True},
    "ai-assist": {"question_mode": "ask", "subagents": False},
}


def profile_defaults(work_model: str) -> dict:
    """Return the nested config dict (as in config.yml) for a work-model profile."""
    if work_model not in _PROFILES:
        raise ValueError(f"unknown work model '{work_model}'; expected one of {sorted(_PROFILES)}")
    p = _PROFILES[work_model]
    return copy.deepcopy(
        {
            "work_model": work_model,
            "question_mode": p["question_mode"],
            "gates": {"path_default": "short"},
            "models": {"tiers": dict(DEFAULT_TIERS), "subagents": p["subagents"]},
        }
    )


def escalate(model: str) -> str:
    """Next tier up (haiku -> sonnet -> opus); opus, full ids and 'inherit' return themselves."""
    if model in TIER_ORDER:
        i = TIER_ORDER.index(model)
        return TIER_ORDER[min(i + 1, len(TIER_ORDER) - 1)]
    return model
