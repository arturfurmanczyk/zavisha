"""Text of the init, gate and doctor skills about the Codex gate judge."""
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "skills"


def _text(name):
    return (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")


def test_init_skill_offers_codex_when_detected():
    text = _text("init")
    assert "do not offer it" not in text and "planned in plan 06" not in text
    assert "`codex: true`" in text
    assert "`codex` (when present), then `ollama` (when running), then `claude`" in text
    assert "not proposed when `sensitive_tasks` is `local`" in text
    assert "gates.judge_model` claude|codex|ollama" in text


def test_gate_skill_explains_codex_unavailable():
    text = _text("gate")
    assert "planned in plan 06" not in text
    assert "`codex login`" in text and "usage limit" in text


def test_doctor_skill_mentions_codex_login_status():
    assert "codex login status" in _text("doctor")
