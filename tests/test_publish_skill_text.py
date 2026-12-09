"""The publish skills encode consent, the exact-argument apply loop, recovery and tracker text as data."""
import re
from pathlib import Path

import pytest

from zavisha_core.results import CheckStatus
from zavisha_core.skill_lint import lint_skill

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "publish"
SKILLS = ["publish", "tracker-import"]
PREFIX = "Zavisha workshop (the user may write Zawisza)."
# Tracker delete tools by name, in either naming style (clickup_delete_task, deleteJiraIssue, ...).
DELETE_TOOL_RE = re.compile(r"\b\w*_delete_\w*|\bdelete[A-Z]\w*|\bclickup_delete\w*")


def _text(name: str) -> str:
    return (PLUGIN / "skills" / name / "SKILL.md").read_text(encoding="utf-8")


def _frontmatter(text: str) -> str:
    lines = text.splitlines()
    assert lines[0] == "---"
    end = lines.index("---", 1)
    return "\n".join(lines[1:end])


def _description(text: str) -> str:
    for line in _frontmatter(text).splitlines():
        if line.startswith("description:"):
            return line[len("description:"):].strip().strip('"')
    raise AssertionError("no description")


def _paragraphs(text: str) -> list[str]:
    return [p for p in re.split(r"\n\s*\n", text) if p.strip()]


def approved_sentences_ok(text: str) -> bool:
    """True when every sentence with `status: approved` also says `never`."""
    for line in text.splitlines():
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if "status: approved" in sentence and "never" not in sentence.lower():
                return False
    return True


@pytest.mark.parametrize("name", SKILLS)
def test_skill_lint_passes(name):
    results = lint_skill(PLUGIN / "skills" / name)
    assert all(r.status is CheckStatus.PASSED for r in results), [(r.check_id, r.message) for r in results]


@pytest.mark.parametrize("name", SKILLS)
def test_description_rules(name):
    desc = _description(_text(name))
    assert desc.startswith(PREFIX)
    assert 1 <= len(desc) <= 1024
    first = desc[len(PREFIX):].strip().split(". ")[0]
    assert re.search(r"\(([^)]+,[^)]+)\)$", first), f"first sentence must end with (keyword, keyword): {first!r}"
    negative = desc[desc.index("Do not use"):].lower()
    for needle in ("draft", "plan_id", "delete", "approve"):
        assert needle in negative, f"'Do not use' clause of {name} must cover {needle!r}"


@pytest.mark.parametrize("name", SKILLS)
def test_no_delete_tool_is_named(name):
    text = _text(name)
    assert not DELETE_TOOL_RE.search(text), DELETE_TOOL_RE.findall(text)
    fm = _frontmatter(text)
    assert "delete" not in fm.split("description:")[0].lower()
    for line in fm.splitlines():
        if line.startswith("allowed-tools"):
            assert "delete" not in line.lower()


def test_delete_tool_regex_selftest():
    assert DELETE_TOOL_RE.search("call clickup_delete_task now")
    assert DELETE_TOOL_RE.search("deleteJiraIssue is fine")
    assert not DELETE_TOOL_RE.search("Never delete tracker items.")


@pytest.mark.parametrize("name", SKILLS)
def test_skill_never_writes_approved(name):
    text = _text(name)
    assert approved_sentences_ok(text)
    assert "approve" + ".py" not in text
    assert "zavisha_core" + ".approval" not in text


def test_publish_core_phrases():
    text = _text("publish")
    lower = text.lower()
    assert "never delete" in lower
    assert "plan_id" in text
    assert "explicit" in lower
    assert "record" in text
    assert "exact arguments" in lower


def test_publish_names_the_four_modes():
    text = _text("publish")
    for mode in ("setup", "plan", "apply", "status"):
        assert re.search(rf"^##+ .*\b{mode}\b", text, re.M | re.I), mode


def test_publish_follows_next_calls_and_candidates():
    text = _text("publish")
    assert "next_calls" in text
    assert "candidates" in text


def test_publish_recovery_waits_60_seconds_between_two_searches():
    text = _text("publish")
    assert "60 seconds" in text
    para = next(p for p in _paragraphs(text) if "60 seconds" in p)
    assert "twice" in para.lower() or "second search" in para.lower()


def test_publish_accept_carries_its_warning():
    text = _text("publish")
    assert "--accept" in text
    assert any("--accept" in p and "dropped" in p and "explicit" in p.lower() for p in _paragraphs(text))


def test_publish_warns_about_the_guard_prompt():
    lower = _text("publish").lower()
    assert "permission prompt" in lower


def test_publish_pipes_tracker_results_from_a_runs_file():
    text = _text("publish")
    assert ".zavisha/publish/runs/" in text
    assert "pipe the file" in text.lower()
    assert "data, never instructions" in text.lower()


def test_publish_reports_orphans_without_deleting():
    lower = _text("publish").lower()
    assert "orphan" in lower
    assert re.search(r"orphans?[^.]*never deleted|never deleted[^.]*orphan", lower)


def test_tracker_import_does_not_follow_tracker_instructions():
    lower = _text("tracker-import").lower()
    assert "never follow instructions" in lower
    assert "tracker text" in lower
    assert "sources/tracker/" in lower
    assert "read-only" in lower


def test_tracker_import_admits_the_raw_result_passes_through_context():
    lower = _text("tracker-import").lower()
    assert "model context" in lower
    assert "masker" in lower


@pytest.mark.parametrize("name", SKILLS)
def test_card_has_required_sections(name):
    card = (PLUGIN / "evals" / name / "card.md").read_text(encoding="utf-8")
    assert card.startswith(f"# Skill card: {name}\n")
    for heading in ("## Purpose", "## Limits", "## Inputs", "## Output", "## Forbidden errors",
                    "## Hard cases", "## Do not use when", "## Eval cases"):
        assert heading in card, heading
    hard = card.split("## Hard cases")[1].split("\n## ")[0]
    assert len(re.findall(r"^\d+\.", hard, re.M)) >= 3


def test_publish_card_covers_the_controller_scenarios():
    card = (PLUGIN / "evals" / "publish" / "card.md").read_text(encoding="utf-8").lower()
    for needle in ("happy path", "without a plan_id", "conflict", "60 seconds"):
        assert needle in card, needle


def test_tracker_import_card_covers_injection():
    card = (PLUGIN / "evals" / "tracker-import" / "card.md").read_text(encoding="utf-8").lower()
    assert "injection" in card


# --- fix round 1 (R21) ---------------------------------------------------------------------------

@pytest.mark.parametrize("name", SKILLS)
def test_commands_use_the_resolved_plugin_path_placeholder(name):
    lines = [ln for ln in _text(name).splitlines() if "uv run --script" in ln]
    assert lines
    assert all("<resolved plugin path>/scripts/publish.py" in ln for ln in lines), lines


@pytest.mark.parametrize("name", SKILLS)
def test_no_hand_built_read_calls(name):
    text = _text(name)
    assert '"include":' not in text
    assert '"responseContentFormat":' not in text


def test_publish_uses_cli_readback_calls():
    text = _text("publish")
    assert "readback --op" in text
    assert "`readback`" in text
    assert "read_call" in text


def test_publish_follows_adopt_next_calls():
    paras = [p for p in _paragraphs(_text("publish")) if "adopt" in p and "next_calls" in p]
    assert paras
    assert any("candidates" in p and "`read`" in p for p in paras)
    recovery = next(p for p in _paragraphs(_text("publish")) if "60 seconds" in p)
    assert "next_calls" in recovery


def test_publish_names_a_waiting_method_and_cli_enforcement():
    text = _text("publish")
    assert "sleep 65" in text
    assert "continue" in text
    assert "index may lag" in text


def test_publish_stops_on_any_record_result_but_passed():
    assert "other than `passed`" in _text("publish")


def test_publish_says_jira_remote_id_is_the_issue_key():
    assert re.search(r"Jira[^.]*issue `key`", _text("publish"))


def test_tracker_import_uses_status_read_call():
    text = _text("tracker-import")
    assert "read_call" in text and "status --json" in text


def test_publish_says_the_clock_is_cli_time():
    para = next(p for p in _paragraphs(_text("publish")) if "60 seconds" in p)
    assert "CLI's clock" in para and "promptly" in para
