import pytest
import yaml

from zavisha_core.config import load_config
from zavisha_core.profiles import DEFAULT_TIERS, TIER_ORDER, escalate, profile_defaults

PROFILES = ("ai-native", "ai-first", "ai-assist")


def test_profile_ai_assist():
    d = profile_defaults("ai-assist")
    assert d["question_mode"] == "ask"
    assert d["models"]["subagents"] is False


@pytest.mark.parametrize("p", ["ai-native", "ai-first"])
def test_profile_ai_native_and_first(p):
    d = profile_defaults(p)
    assert d["question_mode"] == "defaults"
    assert d["models"]["subagents"] is True


@pytest.mark.parametrize("p", PROFILES)
def test_profile_defaults_validate(tmp_path, p):
    d = profile_defaults(p)
    assert d["work_model"] == p and d["gates"]["path_default"] == "short"
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text(yaml.safe_dump(d), encoding="utf-8")
    cfg = load_config(tmp_path)
    assert cfg.work_model == p and cfg.model_tiers == DEFAULT_TIERS


def test_escalate():
    assert TIER_ORDER == ("haiku", "sonnet", "opus")
    assert escalate("haiku") == "sonnet"
    assert escalate("sonnet") == "opus"
    assert escalate("opus") == "opus"
    assert escalate("claude-opus-5-5") == "claude-opus-5-5"
    assert escalate("inherit") == "inherit"


def test_unknown_profile():
    with pytest.raises(ValueError):
        profile_defaults("waterfall")


def test_profile_defaults_are_independent_copies():
    profile_defaults("ai-native")["models"]["tiers"]["build"] = "opus"
    assert profile_defaults("ai-native")["models"]["tiers"]["build"] == "sonnet"
