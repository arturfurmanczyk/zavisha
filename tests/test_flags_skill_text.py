from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGINS = REPO / "plugins"
AREAS_FILE = PLUGINS / "zavisha" / "references" / "consequence-areas.md"
CLAIMS = ("no risk", "compliant", "brak ryzyk", "zgodne z prawem")


def _no_claims(path: Path) -> None:
    for line in path.read_text(encoding="utf-8").splitlines():
        low = line.lower()
        assert not any(c in low for c in CLAIMS) or "never" in low, f"{path.name}: {line}"


def test_areas_copies_are_identical():
    for name in ("analyst", "architect"):
        assert (PLUGINS / name / "references" / "consequence-areas.md").read_bytes() == AREAS_FILE.read_bytes()


def test_areas_file_content():
    text = AREAS_FILE.read_text(encoding="utf-8")
    for area in ("law", "security", "money", "integration", "irreversible"):
        assert f"`{area}`" in text
    for label in ("Not applicable", "Requirement added", "To an expert", "Accept the risk", "Unlink from",
                  "Nie dotyczy", "Wymóg dopisany", "Do eksperta", "Przyjmuję ryzyko", "Odepnij od"):
        assert f"FLAG-003: {label}" in text
    assert "Reason: <reason> / By: <by> / Evidence: <evidence or ->" in text
    assert "Powód: <reason> / Decyduje: <by> / Dowód: <evidence or ->" in text
    assert "Leave open" in text and "Zostaw otwarte" in text
    _no_claims(AREAS_FILE)


@pytest.mark.parametrize("name", ["analyst", "architect"])
def test_standing_rules_name_the_flags(name):
    path = PLUGINS / name / "references" / "standing-rules.md"
    text = path.read_text(encoding="utf-8")
    assert "flags.py add" in text and "`FLAG`" in text
    _no_claims(path)


ANALYST = ("interview-transcript", "problem-frame", "process-card", "process-model", "business-rules",
           "user-stories", "requirements-spec")


def _skill(plugin: str, name: str) -> Path:
    return PLUGINS / plugin / "skills" / name / "SKILL.md"


@pytest.mark.parametrize("name", ANALYST)
def test_analyst_skill_reviews_for_flags(name):
    text = _skill("analyst", name).read_text(encoding="utf-8")
    assert "consequence-areas.md" in text and 'flags.py" looked' in text and "--stage analysis" in text
    assert text.index("## Review for consequence flags") < text.index("## Next steps")
    _no_claims(_skill("analyst", name))


ARCHITECT = ("as-is-architecture", "interface-spec", "solution-concept", "impact-analysis")


@pytest.mark.parametrize("name", ARCHITECT)
def test_architect_skill_reviews_for_flags(name):
    text = _skill("architect", name).read_text(encoding="utf-8")
    assert "consequence-areas.md" in text and 'flags.py" looked' in text and "--stage analysis" in text
    assert text.index("## Review for consequence flags") < text.index("## Next steps")
    _no_claims(_skill("architect", name))


def test_start_finds_consequences_while_working():
    path = _skill("zavisha", "start")
    text = path.read_text(encoding="utf-8")
    flat = " ".join(text.split())
    assert "Does the change have significant consequences" not in flat
    assert "What is already known about law, security, money, integrations or steps that cannot be undone?" in flat
    assert "Way kept:" in text and "consequence-areas.md" in text
    for part in ('flags.py" add', 'flags.py" looked', "list --unassigned", "cannot tell"):
        assert part in text, part
    _no_claims(path)


def test_flags_skill():
    path = _skill("zavisha", "flags")
    text = path.read_text(encoding="utf-8")
    assert "list --unresolved" in text and "list --unassigned" in text
    assert "consequence-areas.md" in text and "nothing has been checked" in text
    _no_claims(path)


def test_gate_and_approve_explain_the_flag_rows():
    gate = _skill("zavisha", "gate").read_text(encoding="utf-8")
    for row in ("flags.register", "flags.open", "flags.coverage", "flags.way", "flags.unassigned"):
        assert row in gate
    approve = _skill("zavisha", "approve").read_text(encoding="utf-8")
    assert "approval.flags" in approve and "flags.gate: block" in approve
    _no_claims(_skill("zavisha", "gate"))


def test_impact_analysis_starts_from_the_flags():
    assert 'flags.py" list --change' in _skill("architect", "impact-analysis").read_text(encoding="utf-8")
