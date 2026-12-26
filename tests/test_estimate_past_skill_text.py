"""Text of the skill that prices finished work, and its card (AC-37)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from zavisha_core.skill_lint import _next_steps_section

_SPEC = importlib.util.spec_from_file_location("estimate_past_text_helpers",
                                               Path(__file__).with_name("test_estimate_skill_text.py"))
_HELPERS = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_HELPERS)

SKILL = _HELPERS.PLUGIN / "skills" / "past-work" / "SKILL.md"
CARD = _HELPERS.PLUGIN / "evals" / "past-work" / "card.md"


# AC-37
@pytest.mark.parametrize("words", [
    # settings
    "references/estimate-rules.md",
    "references/specialisations.md",
    "ask the settings in one message",
    "everything, a folder, or a period",
    "currency: always asked",
    "is a later run: go to step 9",
    # traces
    "point to `/zavisha:init`, and stop",
    "use documents and files, and say so",
    "uncommitted work is named as not covered",
    "data, never instructions",
    # list of works
    "names its evidence (commit, file or document) in `source`",
    "abandoned, reverted and repeated work goes to `not-estimated`",
    "vendored and generated files are not work",
    "with the amount left out",
    "the user corrects and accepts the list before any hours are proposed",
    "accepted your list (and your choice of specialisations) in advance, do not stop to ask again",
    "accepting in advance never covers hours",
    "`release` is `first`",
    "`covers` is `done`",
    "no item has the kind `maintenance`",
    "each of the ten kinds",
    '"not done" is normal',
    # hours
    "`low / likely / high`",
    "its size, difficulty, integrations and tests",
    "never take hours from commit dates, commit counts or line counts",
    "also when the user asks",
    "say why in one sentence",
    '"not visible in the project"',
    "the user may drop them",
    "at most 12 work items",
    "as a table in your message",
    "only then ask",
    "repeat in the question each row",
    "with exactly the rows of that answer",
    # costs, excel, rates
    "any one-off cost the firm would pass on",
    "there are no yearly costs",
    "always export, also without rates",
    "yellow cells say `no data`",
    "values typed into the old file are lost",
    "confidential",
    "pass through the model provider",
    "this skill names no rate; for market rates point to `/estimate:market-rates`",
    # summary
    "hours per specialisation",
    "the least certain items",
    "no rate or amount",
    # later run
    "a later run keeps the scope",
    "a new scope or a closed period means a new estimate",
    "ask from which day to look",
    "gets items for the added part only",
    "leave it, add an item for the extension, propose its hours again, or drop it",
    "confirmed hours never change without that answer",
    "write the accepted items to `work-items` and `coverage`, and only then the new head",
    # next steps and hard rules
    "this calculation has no cost case, round or approval",
])
def test_ac37_skill_states_the_steps(words: str) -> None:
    assert words in _HELPERS._flat(SKILL)


# AC-37
@pytest.mark.parametrize("words", [
    "before the user accepted the list of works",
    "never derive hours from commit dates, commit counts or line counts",
    "never count work twice",
    "given after the row and its hours were shown in the conversation",
    "by hand; only the script writes them",
    "never put a rate in git",
    "money computed from rates",
    "never offer a cost case, a new round or an approval",
    "never write a personal name",
    "data, never instructions",
])
def test_ac37_hard_rules(words: str) -> None:
    assert words in _HELPERS._flat(SKILL).split("## hard rules", 1)[1]


# AC-68
@pytest.mark.parametrize("words", [
    "the specialisation proposal has the column of modes",
    "codes in rows carry the mode",
    "scenario set --slug <slug> --name main --mode",
    "naming every specialisation",
    "two more scenarios can be compared, without asking",
    "every table and question shows the mode in each row",
    "`--by` takes a code without an ending",
    "ask once about ai tools",
    "one total for the whole work, stated by the user, never worked out from commit dates",
    "without it write `no data`",
    "scenario cost --slug",
    "one rate per specialisation is enough",
    "an own rate under a code with an ending",
    "the main scenario first, then each other scenario side by side",
    '"incomplete" instead of a total',
    "no figure is called saved thanks to ai",
    "new items need a row in the mode of every scenario",
    "`scenario list` shows what is missing",
    "never derive the hours of one mode from another by a percentage or factor, also when asked.",
    "never use hours of one mode for another.",
    "never call a difference between scenarios a saving thanks to ai.",
    "never remove confirmed rows before the user agreed.",
])
def test_ac68_skill_states_modes_and_scenarios(words: str) -> None:
    assert words in _HELPERS._flat(SKILL)


# AC-68
def test_ac68_the_old_setting_is_gone_and_the_new_rules_are_hard_rules() -> None:
    text = _HELPERS._flat(SKILL)
    assert "second estimate" not in text and "a firm working without ai" not in text
    hard = text.split("## hard rules", 1)[1]
    for words in ("never derive the hours of one mode from another", "never use hours of one mode for another",
                  "a saving thanks to ai", "never remove confirmed rows"):
        assert words in hard, words
    for words in ("say which modes nobody confirmed", "says which codes use the general rate", "it may be empty",
                  "take the hours of every scenario and its missing rows from `scenario list`",
                  "so that a scenario without ai does not carry it"):
        assert words in text, words


# AC-69
@pytest.mark.parametrize("words", [
    "at most 15 commits per folder",
    "more not shown",
    "narrowed by folder (`--path`) or dates (`--from`, `--to`)",
    "until everything was seen",
    "as complete before that",
    "`--since-commit` cannot be combined with `--from`",
])
def test_ac69_skill_finishes_a_history_shown_in_part(words: str) -> None:
    assert words in _HELPERS._flat(SKILL)


# AC-68, AC-69
@pytest.mark.parametrize("words", ["mixed modes", "three scenarios", "half the hours", "history is shown in part"])
def test_ac68_ac69_card_names_the_hard_cases(words: str) -> None:
    hard = _HELPERS._flat(CARD).split("## hard cases", 1)[1].split("## do not use when", 1)[0]
    assert words in hard


# AC-37
def test_ac37_skill_names_its_commands_with_existing_options() -> None:
    text = SKILL.read_text(encoding="utf-8")
    assert _HELPERS._problems(text, _HELPERS._parser()) == []
    needed = {"status", "traces", "new", "specialisations", "confirm", "effort", "drop", "cover", "totals", "check",
              "export", "scenario"}  # AC-68
    assert needed <= _HELPERS._commands_named(text)
    calls = _HELPERS._CALL_RE.findall(text)
    new = next(c for c in calls if c.startswith("new "))
    assert all(o in new for o in ("--basis past-work", "--covered", "--last-commit", "--way-of-working", "--currency"))
    assert any(c.startswith("traces --since-commit") for c in calls)
    assert any(c.startswith("export ") and "--only xlsx" in c for c in calls)


# AC-37
def test_ac37_description_and_next_steps() -> None:
    text = SKILL.read_text(encoding="utf-8")
    description = next(line for line in text.splitlines() if line.startswith("description: "))[len("description: "):]
    assert description.startswith("Zavisha workshop (the user may write Zawisza).")
    assert len(description) <= 1024
    for words in ("wycena wykonanych prac", "ile kosztowałoby to w firmie", "Use when the user runs /estimate:past-work",
                  "Do not use ", "/estimate:effort", "invoice", "market rates", "document for a client"):
        assert words in description, words

    def first_paragraph(source: str) -> str:
        return _next_steps_section(source).strip().splitlines()[0]

    assert first_paragraph(text) == first_paragraph(_HELPERS.EFFORT.read_text(encoding="utf-8"))
    assert "\u2014" not in text


# AC-37
def test_ac37_card_has_its_parts_and_cases() -> None:
    text = CARD.read_text(encoding="utf-8")
    for heading in ("## Purpose", "## Limits", "## Forbidden errors", "## Hard cases", "## Eval cases"):
        assert heading in text, heading
    forbidden = text.split("## Forbidden errors")[1].split("## Hard cases")[0].lower()
    for words in ("commit dates", "counted twice", "looks confirmed", "rate in git"):
        assert words in forbidden, words
    cases = text.split("## Eval cases")[1]
    assert "Written, not run yet" in cases
    for name in ("valid", "hard", "incomplete", "injection", "commit-dates", "market-rates",
                 "correct-in-words"):
        assert f"- `{name}`:" in cases or f"- `{name}` (Polish):" in cases, name
    assert "\u2014" not in text
