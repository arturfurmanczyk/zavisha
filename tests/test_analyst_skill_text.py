"""Every analyst skill of plan 03 reads the standing rules, uses chain.py and analyst_check.py."""
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO / "plugins" / "analyst" / "skills"

_LATER = {
    "stakeholders": "Task 8",
    "domain-glossary": "Task 8",
    "business-rules": "Task 8",
    "process-model": "Task 9",
    "process-card": "Task 9",
    "user-stories": "Task 10",
    "requirements-spec": "Task 11",
    "artifact-review": "Task 11",
}
# source-import predates the chain: it only imports files and neither asks questions nor writes artifacts.
CHAIN_SKILLS = ["interview-plan", "interview-transcript"] + [
    pytest.param(n, marks=pytest.mark.xfail(reason=t, strict=True)) for n, t in _LATER.items()
]
ALL_SKILLS = ["source-import"] + CHAIN_SKILLS


def _text(name: str) -> str:
    return (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")


def _description(text: str) -> str:
    for line in text.splitlines():
        if line.startswith("description:"):
            return line[len("description:"):].strip()
    raise AssertionError("no description")


@pytest.mark.parametrize("name", CHAIN_SKILLS)
def test_skill_reads_rules_and_uses_chain_and_check(name):
    text = _text(name)
    assert "standing-rules.md" in text
    assert "chain.py" in text
    assert "analyst_check.py" in text


def approved_sentences_ok(text: str) -> bool:
    """True when every sentence with `status: approved` also says `never`."""
    for line in text.splitlines():
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if "status: approved" in sentence and "never" not in sentence.lower():
                return False
    return True


def test_approved_check_selftest():
    assert not approved_sentences_ok("Set `status: approved` on the file.")
    assert not approved_sentences_ok("Never mind. Then write status: approved here.")
    assert approved_sentences_ok("An agent never sets `status: approved`.")
    assert approved_sentences_ok("No such text at all.")


@pytest.mark.parametrize("name", CHAIN_SKILLS)
def test_skill_never_writes_approved(name):
    assert approved_sentences_ok(_text(name))


@pytest.mark.parametrize("name", ALL_SKILLS)
def test_description_has_polish_keywords_in_parentheses(name):
    """The first sentence after the prefix ends with a parenthesised list of Polish keywords."""
    desc = _description(_text(name))
    first = desc[len("Zavisha (Zawisza) workshop."):].strip().split(". ")[0]
    match = re.search(r"\(([^)]+,[^)]+)\)$", first)
    assert match, f"first sentence must end with (keyword, keyword): {first!r}"


@pytest.mark.parametrize("name", ALL_SKILLS)
def test_description_prefix_and_negative(name):
    desc = _description(_text(name))
    assert desc.startswith("Zavisha (Zawisza) workshop.")
    assert "Do not use" in desc
