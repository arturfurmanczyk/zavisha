"""Text of the shared rules for choosing specialisations and their use in the effort skill (AC-36)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location("estimate_specialisation_text_helpers",
                                               Path(__file__).with_name("test_estimate_skill_text.py"))
_HELPERS = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_HELPERS)

REFERENCE = _HELPERS.PLUGIN / "references" / "specialisations.md"
CARD = _HELPERS.PLUGIN / "evals" / "effort" / "card.md"


# AC-36
@pytest.mark.parametrize("words", [
    "`effort` and `past-work`",
    "specialisations list",
    "specialisations add --code spec-x --name",
    "never edit the config by hand",
    "never write a specialisation into `knowledge/domain.md`",
    "**suggested** (default",
    "accepts it with one click or corrects it",
    "**automatic** (only when the user asks",
    "without a question and shown in the summary",
    "**manual**",
    "i will choose myself",
    "full list",
    "zavisha proposes nothing",
    "asked directly, not through `chain.py`",
    "in `question_mode: defaults` do not ask it",
    "nobody has confirmed it yet",
    "item by item",
    "by what was done",
    "requirements and process descriptions, architecture decisions, code, tests, screens, deployment",
    "who or what did the work does not count",
    "work done entirely with claude code is still split",
    "| specialisation | mode | work items it is needed for | why |",
    "considered but not marked, each with a one-line reason",
    "suggest a new specialisation by name",
    "only after the user agrees",
    "in automatic mode use the closest one",
    "say so in the summary",
    "effort set --slug",
    "effort replace --slug",
    "--from",
    "--to",
    "effort remove --slug",
    "only the affected rows become `proposed` again",
    "only specialisations and their modes are chosen automatically",
    "hours are never confirmed automatically",
    "this skill names no rate; for market rates point to `/estimate:market-rates`",
    "always propose a concrete name and code in the same answer",
    "\"lawyer, `spec-lawyer`\"",
    "ask whether to add it",
    "never only offer to think of one",
])
def test_ac36_reference_states_the_rules(words: str) -> None:
    assert words in _HELPERS._flat(REFERENCE)


# AC-36
def test_ac36_reference_commands_exist_with_their_options() -> None:
    text = REFERENCE.read_text(encoding="utf-8")
    assert _HELPERS._problems(text, _HELPERS._parser()) == []
    calls = _HELPERS._CALL_RE.findall(text)
    needed = {
        "specialisations list": (),
        "specialisations add": ("--code", "--name"),
        "effort set": ("--slug", "--item", "--role", "--proposed", "--reason"),
        "effort replace": ("--slug", "--items", "--from", "--to"),
        "effort remove": ("--slug", "--items", "--role"),
    }
    for command, options in needed.items():
        found = [call for call in calls if call.startswith(command)]
        assert found, command
        assert all(option in found[0].split() for option in options), command
    assert "\u2014" not in text


# AC-68
@pytest.mark.parametrize("words", [
    "suggested default: developer and tester ai-native, everyone else with ai's help",
    "say that it is an assumption",
    "two more scenarios can be compared; do not ask",
    "never carry hours over",
    "ask once",
    "without a price from the user or a source write `no data`",
])
def test_ac68_reference_states_modes_and_scenarios(words: str) -> None:
    assert words in _HELPERS._flat(REFERENCE)


# AC-68
@pytest.mark.parametrize("words", [
    "no automatic discount for work with ai",
    "no figure is called saved thanks to ai",
    "by a percentage or factor",
    "hours of one mode are never used for another",
    "a rate for a code without an ending is the rate in every mode",
])
def test_ac68_rules_for_numbers_know_modes(words: str) -> None:
    assert words in _HELPERS._flat(_HELPERS.RULES)


# AC-68
def test_ac68_reference_scenario_commands_exist_with_their_options() -> None:
    text = REFERENCE.read_text(encoding="utf-8")
    assert _HELPERS._problems(text, _HELPERS._parser()) == []
    calls = _HELPERS._CALL_RE.findall(text)
    needed = {
        "scenario list": ("--slug",),
        "scenario set": ("--slug", "--name", "--mode", "--preview", "--remove-confirmed"),
        "scenario remove": ("--slug", "--name", "--preview", "--remove-confirmed"),
        "scenario main": ("--slug", "--name"),
        "scenario cost": ("--slug", "--cost", "--names"),
    }
    for command, options in needed.items():
        found = [call for call in calls if call.startswith(command)]
        assert found, command
        assert all(option in found[0].split() for option in options), command


# AC-36
@pytest.mark.parametrize("words", [
    "references/specialisations.md",
    "choose the specialisations from the requirements",
    "beside the roles the project already defines",
    "a `role` is a `role-` or `stk-` id of `knowledge/` or a specialisation code",
    "never invent an id",
    "the role or specialisation of the person who answered",
    "rates may be keyed by specialisation codes",
    '"basis: past work", stop and point to `/estimate:past-work`',
])
def test_ac36_effort_uses_the_rules(words: str) -> None:
    assert words in _HELPERS._flat(_HELPERS.EFFORT)


# AC-36
@pytest.mark.parametrize("words", [
    "per role only",
    "a specialisation code `spec-` counts as a role",
    "or a specialisation (`spec-...`), never as a name",
])
def test_ac36_rules_for_numbers_know_specialisations(words: str) -> None:
    assert words in _HELPERS._flat(_HELPERS.RULES)


# AC-36
def test_ac36_card_lists_the_hard_case() -> None:
    text = CARD.read_text(encoding="utf-8")
    assert "(case: specialisations)" in text
    assert "- `specialisations`:" in text.split("## Eval cases")[1]
