"""Text of the rules for worked hours and of the skill that records them (AC-52)."""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_text

PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "estimate"
RULES = PLUGIN / "references" / "worked-hours.md"
HOURS = PLUGIN / "skills" / "hours" / "SKILL.md"
PAST_WORK = PLUGIN / "skills" / "past-work" / "SKILL.md"
CARD = PLUGIN / "evals" / "hours" / "card.md"
_CALL_RE = re.compile(r'work_log\.py(?:"[ \t]*|[ \t]+)([a-z][^`\n]*)')
_OPTION_RE = re.compile(r"(?<![\w-])--[a-z][a-z-]*")


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split()).lower()


def _parser() -> argparse.ArgumentParser:
    spec = importlib.util.spec_from_file_location("work_log_cli_for_text", PLUGIN / "scripts" / "work_log.py")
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


def _work_log_problems(skill: Path) -> list[str]:
    """Every `work_log.py` command and option named in the skill that the script does not have."""
    text = skill.read_text(encoding="utf-8")
    commands = _subcommands(_parser())
    found = []
    for call in _CALL_RE.findall(text):
        words = re.sub(r'"[^"]*"', "VALUE", call).split()
        if words[0] not in commands:
            found.append(f"unknown command: {call}")
            continue
        known = commands[words[0]]._option_string_actions
        found += [f"unknown option {o}: {call}" for o in _OPTION_RE.findall(" ".join(words[1:])) if o not in known]
    # options named in prose, outside a command
    every = {option for sub in commands.values() for option in sub._option_string_actions}
    prose = _CALL_RE.sub("", text).replace("uv run --script", "")
    found += [f"unknown option in the text: {o}" for o in _OPTION_RE.findall(prose) if o not in every]
    return found


def _named(skill: Path) -> set[str]:
    return {call.split()[0] for call in _CALL_RE.findall(skill.read_text(encoding="utf-8"))}


# AC-52
def test_ac52_commands_and_options_exist() -> None:
    assert _work_log_problems(HOURS) == []
    assert {"status", "new", "settings", "traces", "add", "cover", "edit", "remove", "check", "fit"} <= _named(HOURS)


# AC-52
@pytest.mark.parametrize("text", [
    'uv run --script "x/work_log.py" close --period 2026-01',
    'uv run --script "x/work_log.py" status --force',
    'uv run --script "x/work_log.py" traces --period 2026-01',
    "Then pass `--guess-hours`.",
])
def test_ac52_command_check_finds_wrong_calls(tmp_path: Path, text: str) -> None:
    skill = tmp_path / "SKILL.md"
    skill.write_bytes(text.encode("utf-8"))
    assert _work_log_problems(skill)


# AC-52
@pytest.mark.parametrize("words", [
    "every worked hour comes from the user",
    "(proposed hours) does not apply to the record",
    "never guessed, never spread",
    "never copied from an estimate",
    "never derived from commits",
    "it is not an amount of time",
    "time an agent worked without the user is not the user's hours",
    "never fill, complete or round up to the pool",
    "one entry, one date, one specialisation",
    '"not billed" entries do not use the pool',
    "a closed period is not edited. a correction is an entry of the next one",
    "plain words the client understands, without amounts of money, ids, commit hashes, file paths or names of people",
])
def test_ac52_rules_for_worked_hours(words: str) -> None:
    assert words in _flat(RULES)


# AC-52
@pytest.mark.parametrize("words", [
    "references/worked-hours.md",
    "the default is the calendar month",
    "the pool in hours, or none",
    "the currency",
    "offer the earlier settings again",
    "a role or specialisation, never a name",
    "suggest the specialisation as `specialisations.md` says",
    "offer the day of the last trace as the date",
    "a lost commit",
    "ask from which day",
    "at most 12 entries at a time",
    "added with empty hours and named",
    "with exactly the user's numbers",
    "has the word `hours` in that place, never a number",
    "once the user has dealt with the whole list",
    "evidence holds commit hashes or files",
    "work without traces",
    "not billed",
    "|corrects=wl-001",
    "|earlier=yes",
    "after every change, and on request",
    "name each threshold passed",
    "nothing is blocked",
    "may propose low / likely / high hours, marked `proposed`",
    "these never enter the record",
    "/estimate:work-report",
    "has no `.zavisha/config.yml`",
    "a setting left out of `new` is taken from the previous period",
    "until every commit was shown",
    "skip `cover`, and say why, when a part of the list was never shown",
    "give all planned works in one command",
])
def test_ac52_skill_states_the_steps(words: str) -> None:
    assert words in _flat(HOURS)


# AC-52
def test_ac52_frontmatter_and_next_steps() -> None:
    meta = parse_text(HOURS.read_text(encoding="utf-8"), HOURS).meta
    assert meta["name"] == "hours"
    description = meta["description"]
    assert len(description) <= 1024
    assert description.startswith("Zavisha workshop (the user may write Zawisza).")
    for words in ("przepracowane godziny", "pula godzin", "rozliczenie miesiąca",
                  "Use when the user runs /estimate:hours", "Do not use"):
        assert words in description

    def first(path: Path) -> str:
        return path.read_text(encoding="utf-8").split("\n## Next steps\n\n")[1].split("\n\n")[0]

    assert first(HOURS) == first(PAST_WORK)
    for path in (HOURS, RULES, CARD):
        assert "\u2014" not in path.read_text(encoding="utf-8")


# AC-52
def test_ac52_card_names_the_eval_cases() -> None:
    text = CARD.read_text(encoding="utf-8")
    assert "Written, not run yet" in text
    for case in ("valid", "hard", "incomplete", "injection", "fill-in-hours", "use-whole-pool"):
        assert f"- `{case}`" in text
