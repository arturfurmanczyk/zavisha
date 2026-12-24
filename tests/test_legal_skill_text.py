"""The three skills of the legal plugin, their rules and the two shared rule sentences."""
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGINS = REPO / "plugins"
LEGAL = PLUGINS / "legal"
SKILLS = ("review", "brief", "answer")
PREFIX = "Zavisha workshop (the user may write Zawisza)."
CLAIMS = ("zgodne z prawem", "brak ryzyk", "legalne", "compliant", "no risk")  # "nielegalne" holds "legalne"


def _text(name: str) -> str:
    return (LEGAL / "skills" / name / "SKILL.md").read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _section(text: str, start: str, end: str) -> str:
    return _flat(text[text.index(start):text.index(end)])


@pytest.mark.parametrize("name", SKILLS)
def test_description_and_rules_read_first(name):
    text = _text(name)
    description = next(line for line in text.splitlines() if line.startswith("description:"))
    assert description[len("description:"):].strip().strip('"').startswith(PREFIX)
    assert "Do not use" in description
    first = _section(text, "## 0. Read the rules first", "## 1.")
    for rules in ("standing-rules.md", "consequence-areas.md", "legal-rules.md"):
        assert rules in first, rules
    assert ("legal-areas.md" in first) == (name == "review")


@pytest.mark.parametrize("name", SKILLS)
def test_every_command_exists(name):
    commands = re.findall(r'uv run --script "\$\{CLAUDE_PLUGIN_ROOT\}/scripts/(\w+\.py)" ([a-z-]+)(.*)', _text(name))
    assert any(script == "legal.py" for script, _, _ in commands)
    for script, command, rest in commands:
        source = (LEGAL / "scripts" / script)
        if script == "flags.py":
            source = PLUGINS / "zavisha" / "scripts" / script
        elif script == "chain.py":
            source = PLUGINS / "analyst" / "scripts" / script
        code = source.read_text(encoding="utf-8")
        assert f'"{command}"' in code, f"{script} {command}"
        for option in re.findall(r"(?<!\S)--[a-z-]+", rest):
            assert f'"{option}"' in code, f"{script} {command} {option}"


@pytest.mark.parametrize("name", SKILLS)
def test_next_steps_block_is_that_of_reference_review(name):
    reference = (PLUGINS / "analyst" / "skills" / "reference-review" / "SKILL.md").read_text(encoding="utf-8")
    block = next(line for line in reference.splitlines() if line.startswith('End with "What next"'))
    assert block in _text(name)


def test_claims_stand_only_in_the_rule_that_forbids_them():
    for path in [LEGAL / "skills" / n / "SKILL.md" for n in SKILLS] + list(LEGAL.glob("evals/*/card.md")):
        low = path.read_text(encoding="utf-8").lower()
        assert not [c for c in CLAIMS if c in low], path
    rules = (LEGAL / "references" / "legal-rules.md").read_text(encoding="utf-8")
    lines = [line for line in rules.splitlines() if any(c in line.lower() for c in CLAIMS)]
    assert len(lines) == 1 and lines[0].startswith("1. Never write")
    assert re.findall(r"^(\d)\. ", rules, re.MULTILINE) == list("12345678")


def test_review_takes_provisions_only_from_the_source():
    flat = _flat(_text("review"))
    assert "Never quote or name a provision from memory" in flat
    assert "No network, or the download is refused" in flat and "provision-missing" in flat
    assert flat.index("privacy.mode") < flat.index('law.py" find')
    assert '--found-by "review: knowledge/analysis/legal/<slug>.md"' in flat
    assert 'looked --for <change|path> --stage analysis --material "<material>" --result law="<result>"' in flat
    assert 'flags.py" reopen' in flat


def test_brief_is_sent_by_a_person():
    text = _text("brief")
    flat = _flat(text)
    assert "A person sends it" in flat
    assert "Record \"sent\" only after the user says it was sent" in flat
    assert flat.index("/zavisha:approve") < flat.index('legal.py" export') < flat.index('legal.py" sent')
    assert flat.index('legal.py" sent') < flat.index('"Do eksperta"')


def test_answer_does_not_interpret_an_unclear_answer():
    flat = _flat(_text("answer"))
    assert "Do not interpret an unclear answer" in flat and "needs-more" in flat
    assert flat.index("**before the import** ask") < flat.index("/analyst:source-import")
    assert "decision_prefix" in flat and "the window shows both" in flat and 'flags.py" reopen' in flat


def test_ac_10_conditional_answer_records_the_requirement_before_the_decision():
    text = _text("answer")
    requirement = _section(text, "## 4. Record the requirement", "## 5. Then ask for the decision")
    assert "`conditional`" in requirement and "record it first as a rule with `/analyst:business-rules`" in requirement
    assert "flags.py decide" not in text[:text.index("## 5. Then ask for the decision")]
    decision = _section(text, "## 5. Then ask for the decision", "## Next steps")
    assert "Only after step 4" in decision and "flags.py decide" in decision


def test_an_oral_answer_gives_no_rule_over_a_written_one():
    requirement = _section(_text("answer"), "## 4. Record the requirement", "## 5. Then ask for the decision")
    assert "an oral answer never replaces a written one" in requirement
    assert "Record no rule from the oral one" in requirement and "`DISC-` row" in requirement
    assert "in writing" in requirement


def test_nothing_seen_needs_material_that_describes_the_area():
    areas = (LEGAL / "references" / "legal-areas.md").read_text(encoding="utf-8")
    for text in (areas, _text("review")):
        assert "silence is not `nothing-seen`" in _flat(text)


@pytest.mark.parametrize("name", SKILLS)
def test_commands_that_wait_for_the_user_are_not_printed(name):
    flat = _flat(_text(name))
    assert "never write out a command that waits for the user's click or answer" in flat


def test_brief_asks_about_names_next_to_the_draft_and_exports_nothing_before():
    flat = _flat(_text("brief"))
    assert "do not wait for the answer to write" in flat
    assert "do not export the brief, do not offer its approval" in flat
    assert "Never leave it out and never answer it from a default" in flat


def test_brief_writes_no_fact_nobody_gave():
    flat = _flat(_text("brief"))
    assert "Write only facts that come from the case and the user" in flat
    assert "Never report the output of a command that did not run" in flat


def test_review_names_no_act_before_it_is_fetched():
    flat = _flat(_text("review"))
    assert "only inside a `law.py` command or once `law.py` has fetched it" in flat
    assert "Do not say which act or article a question turns on" in flat
    assert "Reply in the user's language" in flat


def test_shared_rule_sentences():
    areas = (PLUGINS / "zavisha" / "references" / "consequence-areas.md").read_text(encoding="utf-8")
    assert "(`/legal:answer`) asks for the decisions in every mode" in areas
    assert "you may propose `/legal:review`, when the `legal` plugin is installed" in areas
    rules = _flat((PLUGINS / "analyst" / "references" / "standing-rules.md").read_text(encoding="utf-8"))
    assert "`FLAG`, `LQ`, `LA`" in rules and "`LA-003 (oral) \"…\"`" in rules
    assert "is not by itself a source of a requirement or a rule" in rules


def test_no_skill_of_another_plugin_changed():
    def git(*args):
        return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, encoding="utf-8")

    if git("rev-parse", "--verify", "--quiet", "origin/main").returncode != 0:
        pytest.skip("there is no origin/main")
    done = git("diff", "--name-only", "origin/main", "--", "plugins")
    assert done.returncode == 0, done.stderr
    changed = [p for p in done.stdout.splitlines()
               if re.match(r"plugins/(?!legal/)[^/]+/skills/", p)]
    assert changed == []
