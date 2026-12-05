"""Architect skills read the standing and architect rules, ask through chain.py and run architect_check.py."""
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "architect"
SKILLS_DIR = PLUGIN / "skills"
SKILLS = ["adr", "solution-concept"]


def _text(name: str) -> str:
    return (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")


def _description(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("description:"):
            return line[len("description:"):].strip()
    raise AssertionError("no description")


def approved_sentences_ok(text: str) -> bool:
    """True when every sentence with `status: approved` also says `never`."""
    for line in text.splitlines():
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if "status: approved" in sentence and "never" not in sentence.lower():
                return False
    return True


def test_approved_check_selftest():
    assert not approved_sentences_ok("Set `status: approved` on the file.")
    assert approved_sentences_ok("An agent never sets `status: approved`.")


@pytest.mark.parametrize("name", SKILLS)
def test_skill_reads_rules_and_uses_chain_and_check(name):
    text = _text(name)
    assert "standing-rules.md" in text
    assert "architect-rules.md" in text
    assert "chain.py ask" in text
    assert "architect_check.py" in text
    assert "architecture_new.py" in text


@pytest.mark.parametrize("name", SKILLS)
def test_skill_never_writes_approved(name):
    assert approved_sentences_ok(_text(name))


@pytest.mark.parametrize("name", SKILLS)
def test_skill_handles_missing_analyst_plugin(name):
    text = _text(name)
    assert "../analyst/scripts/chain.py" in text
    assert "no data" in text
    assert "open-questions" in text


@pytest.mark.parametrize("name", SKILLS)
def test_description_rule(name):
    desc = _description(_text(name))
    assert desc.startswith("Zavisha (Zawisza) workshop.")
    assert "Do not use" in desc
    first = desc[len("Zavisha (Zawisza) workshop."):].strip().split(". ")[0]
    assert re.search(r"\(([^)]+,[^)]+)\)$", first), first


@pytest.mark.parametrize("name", SKILLS)
def test_card_has_required_sections(name):
    card = (PLUGIN / "evals" / name / "card.md").read_text(encoding="utf-8")
    for heading in ("## Purpose", "## Limits", "## Inputs", "## Output", "## Forbidden errors",
                    "## Hard cases", "## Do not use when"):
        assert heading in card
    hard = card.split("## Hard cases")[1].split("##")[0]
    assert len(re.findall(r"^\d+\.", hard, re.M)) == 3


def test_adr_proposed_and_no_self_accept():
    text = _text("adr")
    assert "decision_status: proposed" in text
    assert re.search(r"[Nn]ever write `decision_status: accepted`", text)
    assert "who" in text and "date" in text


def test_solution_concept_c4_and_numbers_from_source():
    text = _text("solution-concept")
    assert "C4Context" in text and "C4Container" in text and "flowchart" in text
    assert "only when the user asks" in text.lower()
    assert "no data" in text
