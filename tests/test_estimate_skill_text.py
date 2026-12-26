"""Text of the estimate skills and of the rules for numbers (AC-21)."""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from pathlib import Path

import pytest

from zavisha_core.artifact import Artifact, parse_text
from zavisha_core.skill_lint import lint_next_steps, lint_skill, lint_user_commands
from zavisha_core.results import CheckStatus

PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "estimate"
SKILLS = sorted(p for p in (PLUGIN / "skills").iterdir() if p.is_dir())
RULES = PLUGIN / "references" / "estimate-rules.md"
EFFORT = PLUGIN / "skills" / "effort" / "SKILL.md"
_CALL_RE = re.compile(r'estimate\.py(?:"[ \t]*|[ \t]+)([a-z][^`\n]*)')


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split()).lower()


def _parser() -> argparse.ArgumentParser:
    spec = importlib.util.spec_from_file_location("estimate_cli_for_text", PLUGIN / "scripts" / "estimate.py")
    module = importlib.util.module_from_spec(spec)
    before = list(sys.path)
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = before
    return module._parser()


def _subcommands(parser: argparse.ArgumentParser) -> dict[str, argparse.ArgumentParser]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    return {}


def _problems(text: str, parser: argparse.ArgumentParser) -> list[str]:
    """Every `estimate.py` call in `text` whose command or option the script does not have."""
    found = []
    for call in _CALL_RE.findall(text):
        words = re.sub(r'"[^"]*"', "VALUE", call).split()
        current, used = parser, 0
        while _subcommands(current):
            choices = _subcommands(current)
            if used >= len(words) or words[used] not in choices:
                found.append(f"unknown command: {call}")
                break
            current, used = choices[words[used]], used + 1
        else:
            options = re.findall(r"(?<![\w-])--[a-z][a-z-]*", " ".join(words[used:]))
            found += [f"unknown option {o}: {call}" for o in options if o not in current._option_string_actions]
    return found


def _commands_named(text: str) -> set[str]:
    named = set()
    for call in _CALL_RE.findall(text):
        words = call.split()
        named.add(" ".join(words[:2]) if words[0] in ("rates", "feedback") else words[0])
    return named


# AC-21
@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.name)
def test_ac21_skill_frontmatter_and_lint(skill: Path) -> None:
    results = lint_skill(skill) + lint_user_commands(skill) + lint_next_steps(skill, set())[:1]
    assert [r for r in results if r.status is not CheckStatus.PASSED] == []
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    parsed = parse_text(text, skill / "SKILL.md")
    assert isinstance(parsed, Artifact)
    assert set(parsed.meta) == {"name", "description"}
    description = parsed.meta["description"]
    assert description.startswith("Zavisha workshop (the user may write Zawisza).")
    assert len(description) <= 1024
    assert "Do not use " in description
    assert re.search(r"\([^()]*[ąćęłńóśźż][^()]*\)", description), "Polish key words in brackets"
    assert "\n## Next steps\n" in text
    assert "\n## Hard rules\n" in text
    assert "\u2014" not in text


# AC-21
@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.name)
def test_ac21_skill_commands_exist_with_their_options(skill: Path) -> None:
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    assert _problems(text, _parser()) == []


# AC-21
def test_ac21_command_check_finds_wrong_calls() -> None:
    parser = _parser()
    assert _problems('uv run --script "x/estimate.py" nothing --slug a', parser)
    assert _problems('uv run --script "x/estimate.py" rates drop', parser)
    assert _problems('uv run --script "x/estimate.py" totals --slug a --force', parser)
    assert _problems('uv run --script "x/estimate.py" new --estimated "--not-an-option" --slug a', parser) == []


# AC-21
def test_ac21_effort_names_its_commands() -> None:
    named = _commands_named(EFFORT.read_text(encoding="utf-8"))
    assert {"new", "status", "confirm", "totals", "check", "rates set", "rates status", "use-rates"} <= named
    assert "scenario" in named  # AC-68


# AC-21
@pytest.mark.parametrize("words", [
    "hours only",
    "`proposed` with a reason",
    "only by a person's answer",
    "silence never confirms",
    "a default never confirms",
    "`question_mode: defaults` never confirms",
    "rates, prices, licence fees, volumes and benefits come from a person or a source",
    "per role only",
    "no money computed from rates goes into any file under `knowledge/`",
    "`exports/estimates/<slug>/`",
    "`wi-nnn`",
    "`cost-nnn`",
    "`fb-nnn`",
    "no automatic discount for work with ai",
    "propose its range yourself, in the same answer in which a shortcut",
    "do not ask the user for the numbers first, and do not leave a placeholder instead of a range",
    "does not replace the approved requirements a new estimate starts from",
    "the cost case describes the main scenario only",
])
def test_ac21_rules_for_numbers(words: str) -> None:
    assert words in _flat(RULES)


# AC-21
@pytest.mark.parametrize("words", [
    "references/estimate-rules.md",
    "no requirements file: stop and point to `/analyst:requirements-spec`",
    "list them in `inputs`",
    "currency: always ask",
    "net amounts, 3 years of running costs, 8 hours per day",
    "anything else worth knowing about the team",
    "rough: no requirements yet",
    "all ten kinds of work",
    "`none` is allowed only with a reason",
    "business people",
    "data migration",
    "running costs",
    "names what the range depends on",
    "at most 12 work items",
    "what could make it wrong",
    "outside the limit of 5 questions",
    "approve all the numbers yourself",
    "first group is shown",
    "`no data`",
    "add an open question",
    "type them into the file",
    "with exactly the rows of that answer",
    "how many rows were confirmed as proposed",
    "/analyst:source-import",
    "on which day it was read",
    "only if the user wants money",
    "never per person",
    "pass through the model provider",
    "never repeat a rate or a salary",
    "named person's salary",
    "average per role",
    "how many are still proposed",
    "## review for consequence flags",
    "references/consequence-areas.md",
    '--found-by "effort: <path of the estimate>"',
    "--stage analysis",
    "neither a rate nor an amount goes into a flag",
    "only through a requirement",
    "/zavisha:gate",
    "/zavisha:approve",
    "/estimate:cost-case",
    "never edit `confirmed`, `status`, `confirmed by`, `totals` or `changes` by hand",
    "only a human approves",
])
def test_ac21_effort_states_the_rules(words: str) -> None:
    assert words in _flat(EFFORT)


# AC-68
@pytest.mark.parametrize("words", [
    "it may be empty",
    "the specialisation proposal has the column of modes",
    "codes in rows carry the mode",
    "scenario set --slug <slug> --name main --mode",
    "naming every specialisation",
    "two more scenarios can be compared, without asking",
    "every table and question shows the mode in each row",
    "at most 12 work items",
    "`--by` takes a code without an ending",
    "ask once about ai tools",
    "scenario cost --slug",
    "one rate per specialisation is enough",
    "an own rate under a code with an ending",
    "`rates status` says which codes use the general rate",
    "the main scenario first, then each other scenario side by side",
    '"incomplete" instead of a total',
    "which modes nobody confirmed",
    "no difference between scenarios is called a saving",
    "never apply an automatic discount for work with ai",
    "never derive the hours of one mode from another by a percentage or factor, also when asked.",
    "never use hours of one mode for another.",
    "never call a difference between scenarios a saving thanks to ai.",
    "never remove confirmed rows before the user agreed.",
])
def test_ac68_effort_states_modes_and_scenarios(words: str) -> None:
    assert words in _flat(EFFORT)


# AC-68
@pytest.mark.parametrize("words", [
    "a ratio between modes",
    'a figure "saved thanks to ai"',
    "a scenario that looks complete while rows are missing",
])
def test_ac68_card_forbids_errors_of_modes(words: str) -> None:
    card = " ".join((PLUGIN / "evals" / "effort" / "card.md").read_text(encoding="utf-8").split()).lower()
    assert words in card.split("## forbidden errors")[1].split("## hard cases")[0]


# AC-21
def test_ac21_hours_are_shown_before_they_are_confirmed() -> None:
    for name in ("effort", "revise"):
        flat = _flat(PLUGIN / "skills" / name / "SKILL.md")
        assert "as a table in your message" in flat, name
        assert "only then ask" in flat, name
        assert "given after the row and its hours were shown in the conversation" in flat, name
    assert "in the content language with all its letters" in _flat(PLUGIN / "skills" / "revise" / "SKILL.md")


# AC-21
def test_ac21_no_amount_or_rate_in_a_message_about_the_cost_case() -> None:
    flat = _flat(PLUGIN / "skills" / "cost-case" / "SKILL.md")
    assert "the same holds for your messages, also when you refuse" in flat
    assert "neither in a file nor in a message" in flat


# AC-21
def test_ac21_money_is_asked_about_before_the_check_and_the_approval() -> None:
    assert "ask now, before the check and any approval, whether the user also wants amounts in money" in _flat(EFFORT)


# Corrections 1 to 3 of the second trial
@pytest.mark.parametrize("words", [
    "ask for the role in the dialog of the first group, as its first question",
    "use it for all later groups",
    "when the answer lacks it, ask only for it",
    "ask again only when the user says that someone else answers",
    '"i want to correct" needs no format',
    '"too little for tests in wi-007" is enough',
    "say what changed and why, write the new ranges with `effort set`",
    "they stay `proposed` until accepted",
    "confirm at once the items that the same answer accepts",
    "an item with a row under correction is never given to `--items`",
    "its other rows wait and are asked again together with the new range",
    "a number the user gives is used as given",
    "| item | hours |",
    "one line per item and specialisation, with every mode named in the cell",
    "one short line per item: what the hours depend on and what could make it wrong",
    "no html tags",
    "the table of two columns is for new hours in `effort` and `past-work`",
    "the other rules of this section hold for every skill",
])
def test_rules_for_confirming_hours(words: str) -> None:
    assert words in _flat(RULES)


@pytest.mark.parametrize("name", ["effort", "past-work"])
def test_skills_confirm_hours_as_the_rules_say(name: str) -> None:
    flat = _flat(PLUGIN / "skills" / name / "SKILL.md")
    for words in ("two columns, `item` and `hours`", "one line per item and specialisation",
                  "one short line per item", "corrects in their own words", "ask for it once",
                  "never `--items` for an item with a row under correction"):
        assert words in flat, words
    for gone in ("<br>", "one line per item: item id and name", "corrects single rows", "corrected rows first"):
        assert gone not in flat, gone
    assert "<br>" not in _flat(RULES) and "corrected rows first" not in _flat(RULES)


# Market rates (design, "Rules that change")
@pytest.mark.parametrize("words", [
    "published observations of `/estimate:market-rates` may be shown in the conversation",
    "published ranges of pay under employment contracts",
    "never one person's",
    "counts as a source without an import, with its link, the day it was read and the place on the page",
    "for own rates and for a named person's salary the rules above stay",
    "a rate taken from the market into a rate set is from then on an own rate",
    "rates still come from a person or a source",
])
def test_rules_except_published_market_observations(words: str) -> None:
    assert words in _flat(RULES)


@pytest.mark.parametrize("path", [EFFORT, PLUGIN / "skills" / "past-work" / "SKILL.md",
                                  PLUGIN / "references" / "specialisations.md"], ids=lambda p: p.parent.name)
def test_market_rates_are_left_to_their_command(path: Path) -> None:
    flat = _flat(path)
    assert "this skill names no rate; for market rates point to `/estimate:market-rates`" in flat
    assert "rates come from a person or a source" in flat
    assert "never proposes a market rate" not in flat and "looks up a rate" not in flat
