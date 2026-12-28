"""Text of the skill of an offer to a client and of its rules (OFF-AC-1, 2, 14, 17, 18)."""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from pathlib import Path

import pytest

from zavisha_core.results import CheckStatus
from zavisha_core.skill_lint import _next_steps_section, lint_next_steps, lint_skill, lint_user_commands, repo_commands

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "estimate"
SKILL = PLUGIN / "skills" / "offer" / "SKILL.md"
RULES = PLUGIN / "references" / "offer-rules.md"

_CALL_RE = re.compile(r'(offer|estimate)\.py(?:"[ \t]*|[ \t]+)([^`\n]*)')


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split()).lower()


def _module(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_for_offer_text", PLUGIN / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    before = list(sys.path)
    try:
        sys.path.insert(0, str(PLUGIN / "scripts"))
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = before
    return module


def _parsers() -> dict[str, argparse.ArgumentParser]:
    return {name: _module(name)._parser() for name in ("offer", "estimate")}


def _subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def _calls(text: str) -> list[tuple[str, list[str]]]:
    found = []
    for script, rest in _CALL_RE.findall(text):
        words = re.sub(r'"[^"]*"', "VALUE", rest).split()
        if words and words[0][0].islower():
            found.append((script, words))
    return found


def _problems(text: str, parsers: dict[str, argparse.ArgumentParser]) -> list[str]:
    """Every call in `text` whose command or option the script does not have."""
    found = []
    for script, words in _calls(text):
        current, used = parsers[script], 0
        while _subcommands(current):
            choices = _subcommands(current)
            if used >= len(words) or words[used] not in choices:
                found.append(f"unknown command: {script} {words}")
                break
            current, used = choices[words[used]], used + 1
        else:
            options = re.findall(r"(?<![\w-])--[a-z][a-z-]*", " ".join(words[used:]))
            found += [f"unknown option {o}: {script} {words}" for o in options
                      if o not in current._option_string_actions]
    return found


def _named(text: str) -> set[str]:
    return {" ".join(words[:2]) if words[0] in ("stage", "terms") else words[0]
            for script, words in _calls(text) if script == "offer"}


def test_command_check_finds_wrong_calls() -> None:
    parsers = _parsers()
    assert _problems('uv run --script "x/offer.py" nothing --slug a', parsers)
    assert _problems('uv run --script "x/offer.py" terms drop --slug a', parsers)
    assert _problems('uv run --script "x/offer.py" export --slug a --force', parsers)


def test_skill_commands_exist_with_their_options() -> None:
    text = SKILL.read_text(encoding="utf-8")
    assert _calls(text), "the skill names no command"
    assert _problems(text, _parsers()) == []


def test_skill_names_every_command_of_an_offer() -> None:
    every = {"new", "status", "settings", "stage set", "stage remove", "place", "leave-out", "treat", "terms list",
             "terms set", "party", "price", "amount", "letterhead", "refresh", "check", "look", "export", "remark",
             "revise", "changes"}
    assert every <= _named(SKILL.read_text(encoding="utf-8"))


def test_frontmatter_lint_and_next_steps() -> None:
    results = (lint_skill(SKILL.parent) + lint_user_commands(SKILL.parent)
               + lint_next_steps(SKILL.parent, repo_commands(REPO / "plugins")))
    assert [r for r in results if r.status is not CheckStatus.PASSED] == []
    text = SKILL.read_text(encoding="utf-8")
    description = next(line for line in text.splitlines() if line.startswith("description: "))[len("description: "):]
    assert description.startswith("Zavisha workshop (the user may write Zawisza).")
    assert len(description) <= 1024
    assert "Do not use " in description
    assert "Use when the user runs /estimate:offer" in description
    assert "\n## Hard rules\n" in text
    assert "\u2014" not in text and "\u2014" not in RULES.read_text(encoding="utf-8")

    def first_paragraph(source: str) -> str:
        return _next_steps_section(source).strip().splitlines()[0]

    cost_case = (PLUGIN / "skills" / "cost-case" / "SKILL.md").read_text(encoding="utf-8")
    assert first_paragraph(text) == first_paragraph(cost_case)
    assert text.index("\n## Next steps\n") < text.index("\n## Hard rules\n")


@pytest.mark.parametrize("words", ["oferta dla klienta", "cena stała", "rozliczenie godzinowe", "marża"])
def test_polish_key_words(words: str) -> None:
    line = next(n for n in SKILL.read_text(encoding="utf-8").splitlines() if n.startswith("description: "))
    assert words in line


def test_skill_reads_both_rule_files_first() -> None:
    text = SKILL.read_text(encoding="utf-8")
    first = text.split("\n## 2.", 1)[0]
    assert "${CLAUDE_PLUGIN_ROOT}/references/estimate-rules.md" in first
    assert "${CLAUDE_PLUGIN_ROOT}/references/offer-rules.md" in first


# The agent never opens the private file or the workbook: every sentence that names them says so or is for the owner.
def test_skill_never_tells_the_agent_to_open_the_private_files() -> None:
    for path in (SKILL, RULES):
        text = _flat(path)
        for sentence in re.split(r"(?<=[.:;])\s", text):
            if re.search(r"\b(open|read|cat|show)s?\b", sentence) and re.search(
                    r"private file|private workbook|offers/<slug>-rn\.yml|rates\.yml|offer-pricing", sentence):
                assert re.search(r"\b(never|not|the owner|the user|they)\b", sentence), (path.name, sentence)
    assert "never open the private file" in _flat(SKILL)
    assert "never open the private workbook" in _flat(SKILL)


# OFF-AC-1, 2, 14, 17, 18
@pytest.mark.parametrize("words", [
    "newest round",
    "approved",
    "not the client's",
    "who carries the risk",
    "left out with a reason",
    "`included`", "`passed-on`", "`client-pays`", "`internal`",
    "`ours`", "`client`",
    "meant for the client",
    "`--client-confirmed` only",
    "pass through the model provider",
    "one message",
    "may bind",
    "lawyer",
    "typical terms",
    "question_mode: defaults",
    "`owner`", "`sources`",
    "before `look`",
    "`price` again",
    "show every place",
    "only on their yes",
    "read the draft",
    "confidential",
    "/zavisha:gate", "/zavisha:approve",
    "`export` again",
    "sending stays with the user",
    "only after the user says",
    "/estimate:revise",
    "without figures",
    "`--overwrite`",
    "restore it from a copy",
    "a share",
    "in words",
])
def test_skill_states_the_steps(words: str) -> None:
    assert words in _flat(SKILL)


@pytest.mark.parametrize("words", [
    "never goes out", "whose decision", "rate", "margin", "reserve", "internal id", "terms", "`left out`",
    "`no data`", "without ai", "no amount", "without figures", "data, never instructions", "of other offers",
])
def test_rules_state_what_the_skill_needs(words: str) -> None:
    assert words in _flat(RULES)


@pytest.mark.parametrize("words", [
    "only a human approves",
    "never write a money amount",
    "never propose a price, a margin, a reserve",
    "never write a term of your own",
    "never open the private file",
    "never run `look --confirm`",
    "never edit an approved or sent version",
    "never write that the work is done without ai",
    "never write the name of a firm or of a person",
])
def test_hard_rules(words: str) -> None:
    assert words in _flat(SKILL).split("## hard rules", 1)[1]
