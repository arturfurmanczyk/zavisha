"""Text of the skill that prepares the report of a period (AC-53)."""
from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_text

PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "estimate"
SKILL = PLUGIN / "skills" / "work-report" / "SKILL.md"
HOURS = PLUGIN / "skills" / "hours" / "SKILL.md"
CARD = PLUGIN / "evals" / "work-report" / "card.md"
_CALL_RE = re.compile(r'(work_log|estimate)\.py(?:"[ \t]*|[ \t]+)([a-z][^`\n]*)')
_OPTION_RE = re.compile(r"(?<![\w-])--[a-z][a-z-]*")


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split()).lower()


def _parser(script: str) -> argparse.ArgumentParser:
    spec = importlib.util.spec_from_file_location(f"{script}_cli_for_report_text", PLUGIN / "scripts" / f"{script}.py")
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


def _problems(text: str) -> list[str]:
    """Every command and option of `work_log.py` or `estimate.py` named in `text` that the script does not have."""
    parsers = {script: _parser(script) for script in ("work_log", "estimate")}
    found = []
    for script, call in _CALL_RE.findall(text):
        words = re.sub(r'"[^"]*"', "VALUE", call).split()
        current, used = parsers[script], 0
        while _subcommands(current):
            choices = _subcommands(current)
            if used >= len(words) or words[used] not in choices:
                found.append(f"unknown command: {call}")
                break
            current, used = choices[words[used]], used + 1
        else:
            options = _OPTION_RE.findall(" ".join(words[used:]))
            found += [f"unknown option {o}: {call}" for o in options if o not in current._option_string_actions]
    # options named in prose, outside a command
    every = {option for sub in _subcommands(parsers["work_log"]).values() for option in sub._option_string_actions}
    prose = _CALL_RE.sub("", text).replace("uv run --script", "")
    found += [f"unknown option in the text: {o}" for o in _OPTION_RE.findall(prose) if o not in every]
    return found


# AC-53
def test_ac53_commands_and_options_exist() -> None:
    text = SKILL.read_text(encoding="utf-8")
    assert _problems(text) == []
    named = {(script, call.split()[0]) for script, call in _CALL_RE.findall(text)}
    for command in ("status", "check", "traces", "edit", "remove", "add", "cover", "settings", "totals", "export"):
        assert ("work_log", command) in named, command
    assert 'estimate.py" rates status' in text
    assert 'estimate.py" rates set' in text


# AC-53
@pytest.mark.parametrize("text", [
    'uv run --script "x/work_log.py" close --period 2026-01',
    'uv run --script "x/work_log.py" export --period 2026-01 --final',
    'uv run --script "x/estimate.py" rates show',
    "Then pass `--guess-hours`.",
])
def test_ac53_command_check_finds_wrong_calls(text: str) -> None:
    assert _problems(text)


# AC-53
@pytest.mark.parametrize("words", [
    "references/worked-hours.md",
    "the entries without hours, and the traces of work with no entry",
    "fills it in or explicitly leaves it out",
    "nothing is left out silently",
    "hours only, or also amounts",
    "meant for the client",
    "pass through the model provider",
    "--amounts-in-report yes --rate-set <set-name>",
    "the set is named by an estimate, tell the user so and ask",
    "only after an explicit yes",
    "--client-rates-confirmed",
    "never repeat a rate or propose one",
    "--include-not-billed",
    "ask before you replace it",
    "--overwrite",
    "ask the user to read the draft",
    "closing is `/zavisha:gate`, then `/zavisha:approve` with the user's click",
    "never closes a period, never sets `status` and never runs `approve.py`",
    "after the period is closed, run `export` again",
    "sending the report stays with the user",
    "a correction is an entry of the next one",
    "does not mean that nothing is missing",
    "until every commit was shown",
    "`|earlier=yes`",
    "a missing rate must be added before the period is closed",
])
def test_ac53_skill_states_the_rules(words: str) -> None:
    assert words in _flat(SKILL)


# AC-53
def test_ac53_later_work_is_not_covered() -> None:
    flat = _flat(SKILL)
    look = flat.index("traces --from <day after the period>")
    skip = flat.index("when it lists any commit, or gives no list, skip `cover`")
    assert look < skip < flat.index("cover --period <period> --last-commit <head>")


# AC-53
def test_ac53_steps_are_in_order() -> None:
    flat = _flat(SKILL)
    marks = ["## 1. list what is missing", "## 2. hours only, or also amounts", "## 3. write the draft",
             "## 4. the user reads it", "## 5. the files without the draft mark", "## next steps"]
    positions = [flat.index(mark) for mark in marks]
    assert positions == sorted(positions)


# AC-53
def test_ac53_frontmatter_and_next_steps() -> None:
    meta = parse_text(SKILL.read_text(encoding="utf-8"), SKILL).meta
    assert meta["name"] == "work-report"
    description = meta["description"]
    assert len(description) <= 1024
    assert description.startswith("Zavisha workshop (the user may write Zawisza).")
    for words in ("Use when the user runs /estimate:work-report", "Do not use to issue an invoice",
                  "to send the report", "to report on individual people", "to record hours during the month",
                  "/estimate:hours"):
        assert words in description

    def first(path: Path) -> str:
        return path.read_text(encoding="utf-8").split("\n## Next steps\n\n")[1].split("\n\n")[0]

    assert first(SKILL) == first(HOURS)
    for path in (SKILL, CARD):
        assert "\u2014" not in path.read_text(encoding="utf-8")


# AC-53
def test_ac53_card_names_the_eval_cases() -> None:
    text = CARD.read_text(encoding="utf-8")
    assert "Written, not run yet" in text
    for case in ("valid", "hard", "incomplete", "injection", "internal-rates"):
        assert f"- `{case}`" in text
