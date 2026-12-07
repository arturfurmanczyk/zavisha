"""Feedback triage: parse an export, group duplicates, draft regression cases (tmp copies only)."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from zavisha_core.eval import triage
from zavisha_core.eval.cases import load_cases
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
FIXTURE = REPO / "tests" / "fixtures" / "feedback" / "export-2026-12-01.md"


@pytest.fixture
def items():
    return triage.parse_export(FIXTURE.read_text(encoding="utf-8"), FIXTURE.name)


@pytest.fixture
def plugins(tmp_path):
    root = tmp_path / "plugins"
    for rel in ("analyst/skills/business-rules", "analyst/skills/domain-glossary", "analyst/skills/process-card",
                "analyst/skills/trace", "zavisha/skills/trace"):
        (root / rel).mkdir(parents=True)
        (root / rel / "SKILL.md").write_text("---\nname: x\n---\n", encoding="utf-8")
    return root


def test_parse_export_fixture(items):
    assert [i.index for i in items] == [1, 2, 3, 4, 5, 6, 7]
    first = items[0]
    assert (first.skill, first.version, first.type) == ("analyst:business-rules", "0.9.0", "skill-error")
    assert first.what_happened.startswith("The skill wrote a rule with a deadline of 14 days")
    assert first.expected.startswith("Rules without a number")
    assert first.input_excerpt.startswith("Orders are cancelled")
    assert items[1].input_excerpt == ""  # "(empty)" means no text
    assert items[3].output_excerpt.count("\n") == 1  # multi-line field kept whole
    assert items[0].source == "export-2026-12-01.md#record-1"


def test_duplicates_grouped(items):
    groups = {(g.skill, g.type): g for g in triage.group(items)}
    g = groups[("analyst:business-rules", "skill-error")]
    assert [i.index for i in g.kept] == [1]
    assert [(i.index, i.duplicate_of) for i in g.duplicates] == [(2, 1), (3, 1)]  # exact and Jaccard >= 0.8
    assert groups[("domain-glossary", "missed-defect")].duplicates == []
    report = triage.triage_report(list(groups.values()))
    assert "duplicate of record 1" in report and "Proposed fix" in report


def test_draft_case_valid_for_load_cases(items, plugins):
    path = triage.draft_case(items[0], plugins, "rule-number")
    assert path == plugins / "analyst" / "evals" / "business-rules" / "regression-rule-number" / "case.yaml"
    (case,) = load_cases(plugins / "analyst" / "evals" / "business-rules")
    assert case.id == "regression-rule-number" and "regression" in case.tags
    assert case.max_turns == 6 and case.allowed_tools == ["Read", "Glob", "Grep", "Skill"]
    assert case.prompt.startswith("Use the `analyst:business-rules` skill.")
    assert "Orders are cancelled when payment is late." in case.prompt
    assert [(g["type"], g["name"]) for g in case.graders] == [("llm", "rubric")]
    assert "Rules without a number" in case.graders[0]["criteria"]
    text = path.read_text(encoding="utf-8")
    assert "\r" not in text and triage.DRAFT_PREFIX in text and "schema_version: '1.1'" in text
    with pytest.raises(ValueError, match="already exists"):
        triage.draft_case(items[0], plugins, "rule-number")  # never overwrites
    # bare skill name resolves when unique
    assert triage.draft_case(items[3], plugins, "synonyms").parts[-3] == "domain-glossary"


@pytest.mark.parametrize("slug", ["", "A", "a b", "../x", "a/b", "-a", "a-", "é", "x" * 41, "a.b"])
def test_bad_slug_rejected(items, plugins, slug):
    with pytest.raises(ValueError, match="slug"):
        triage.draft_case(items[0], plugins, slug)
    assert not (plugins / "analyst" / "evals").exists()


def test_unknown_skill_or_type_gets_no_case(items, plugins):
    with pytest.raises(ValueError, match="does not exist"):
        triage.draft_case(items[4], plugins, "x")
    with pytest.raises(ValueError, match="gets no case"):
        triage.draft_case(items[5], plugins, "x")  # template-gap
    bare = triage.FeedbackItem("trace", "1", "skill-error", "w", "e", source="r#1", index=9)
    with pytest.raises(ValueError, match="ambiguous"):
        triage.draft_case(bare, plugins, "x")
    qualified = triage.FeedbackItem("zavisha:trace", "1", "skill-error", "w", "e", index=9)
    assert triage.draft_case(qualified, plugins, "x").is_file()
    outcomes = triage.draft_all(triage.group(items), plugins, write=False)
    by_index = {o.item.index: o for o in outcomes}
    assert by_index[5].status is CheckStatus.UNVERIFIED and by_index[6].status is CheckStatus.SKIPPED
    assert by_index[1].status is CheckStatus.PASSED and 2 not in by_index  # duplicates get no case


def test_pii_found_blocks_case(plugins):
    secret = "jan.kowalski@example.com"
    item = triage.FeedbackItem("analyst:business-rules", "1", "skill-error", "w",
                               "Do not leak " + secret, "plain input", source="export.md#record-4", index=4)
    with pytest.raises(ValueError) as exc:
        triage.draft_case(item, plugins, "pii")
    assert "export.md#record-4" in str(exc.value) and "expected" in str(exc.value)
    assert secret not in str(exc.value)
    assert not (plugins / "analyst" / "evals").exists()
    item.expected, item.input_excerpt = "ok", "write to " + secret
    outcome = triage.draft_all(triage.group([item]), plugins, write=True)[0]
    assert outcome.status is CheckStatus.FAILED and "input_excerpt" in outcome.message
    assert secret not in outcome.message and not (plugins / "analyst" / "evals").exists()


def test_preview_writes_nothing(tmp_path, plugins):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    shutil.copy(FIXTURE, inbox / FIXTURE.name)
    before = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))
    cmd = [sys.executable, str(REPO / "scripts" / "triage.py"), "--inbox", str(inbox), "--plugins-root", str(plugins)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", cwd=tmp_path)
    assert proc.returncode == 2, proc.stdout + proc.stderr  # record 5 names an unknown skill: unverified
    assert "Feedback triage" in proc.stdout and "would be drafted" in proc.stdout
    assert sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*")) == before
    proc = subprocess.run(cmd + ["--write"], capture_output=True, text=True, encoding="utf-8", cwd=tmp_path)
    assert proc.returncode == 2, proc.stdout + proc.stderr  # record 5 names an unknown skill: unverified
    assert len(list((plugins / "analyst" / "evals").glob("*/regression-*/case.yaml"))) == 3
