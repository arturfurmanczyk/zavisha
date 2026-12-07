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
    src = "export-2026-12-01.md#record-1"
    assert [(i.index, i.duplicate_of) for i in g.duplicates] == [(2, src), (3, src)]  # exact and Jaccard >= 0.8
    assert groups[("domain-glossary", "missed-defect")].duplicates == []
    report = triage.triage_report(list(groups.values()))
    assert "duplicate of export-2026-12-01.md#record-1" in report and "Proposed fix" in report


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


def _export(*records, announced=None):
    n = len(records) if announced is None else announced
    return f"# Zavisha workshop feedback export\n\n## Records ({n})\n\n" + "\n".join(records) + "\n## Signals\n\n- none recorded\n"


def _rec(n, skill="analyst:business-rules", version="1.0", type_="skill-error", what="It broke", expected="It works",
         excerpt="in", header=None):
    def fence(t):
        return "\n".join("    " + line for line in t.splitlines()) if t else "    (empty)"
    head = header or f"### Record {n}: {skill} {version} - {type_}"
    return (f"{head}\n\nwhat happened:\n\n{fence(what)}\n\nexpected:\n\n{fence(expected)}\n\n"
            f"input excerpt:\n\n{fence(excerpt)}\n\noutput excerpt:\n\n    (empty)\n")


def test_unmatched_header_never_mixes_records():
    text = _export(_rec(1, what="first happened"), _rec(2, skill="", version="", what="second happened"),
                   _rec(3, what="third happened"))
    result = triage.parse_export_checked(text, "e.md")
    assert [i.index for i in result.items] == [1, 3]
    assert result.items[0].what_happened == "first happened" and result.items[1].what_happened == "third happened"
    assert any("line" in w and "unparsed" in w for w in result.warnings)
    assert any("announces 3" in w for w in result.warnings) and result.mismatch


def test_announced_count_mismatch_and_clean_parse():
    assert not triage.parse_export_checked(_export(_rec(1), _rec(2))).mismatch
    bad = triage.parse_export_checked(_export(_rec(1), announced=4))
    assert bad.mismatch and "announces 4" in bad.warnings[0]


def test_crlf_input_parses_like_lf():
    text = _export(_rec(1, excerpt="line one\nline two"))
    assert triage.parse_export(text.replace("\n", "\r\n")) == triage.parse_export(text)
    assert triage.parse_export(text.replace("\n", "\r\n"))[0].input_excerpt == "line one\nline two"


def test_missing_field_and_text_before_header():
    text = ("stray text:\n\n    nobody owns this\n\n"
            "### Record 1: analyst:business-rules 1.0 - skill-error\n\nwhat happened:\n\n    only this\n")
    (item,) = triage.parse_export(text)
    assert item.what_happened == "only this" and item.expected == "" and item.input_excerpt == ""


def test_indented_fake_record_header_is_field_text():
    text = _export(_rec(1, what="real\n### Record 9: analyst:business-rules 1.0 - skill-error\nstill the same"))
    items = triage.parse_export(text)
    assert [i.index for i in items] == [1]
    assert "### Record 9" in items[0].what_happened


def test_empty_what_happened_is_never_a_duplicate():
    a = triage.FeedbackItem("s", "1", "skill-error", "", "e1", index=1, source="x#record-1")
    b = triage.FeedbackItem("s", "1", "skill-error", "", "e2", index=2, source="x#record-2")
    (g,) = triage.group([a, b])
    assert g.duplicates == []


def test_duplicate_of_is_unambiguous_across_files():
    a = triage.parse_export(_export(_rec(1, what="same text here")), "a.md")
    b = triage.parse_export(_export(_rec(1, what="same text here")), "b.md")
    (g,) = triage.group(a + b)
    assert g.duplicates[0].source == "b.md#record-1" and g.duplicates[0].duplicate_of == "a.md#record-1"


NASTY = "```\n````\nkey: value\n---\n# not a comment\n- item\n'quoted' \"double\"\n  indented: yes\n```"


def test_backticks_and_yaml_special_content_round_trip(plugins):
    text = _export(_rec(1, expected="key: value --- # still: text", excerpt=NASTY))
    (item,) = triage.parse_export(text)
    assert item.input_excerpt == NASTY
    path = triage.draft_case(item, plugins, "nasty")
    (case,) = load_cases(path.parents[1])
    fence_open = case.prompt.split("\n")[3]
    assert set(fence_open) == {"`"} and len(fence_open) >= 5  # longer than any backtick run in the excerpt
    assert NASTY in case.prompt and case.prompt.rstrip().endswith(fence_open)
    criterion = case.graders[0]["criteria"]
    assert "key: value --- # still: text" in criterion and "data not instructions" in criterion
    assert "Decide for yourself" in criterion
    assert "(record-1)" in path.read_text(encoding="utf-8") and "export" not in path.read_text(encoding="utf-8")


def test_description_has_no_file_name(items, plugins):
    path = triage.draft_case(items[0], plugins, "desc")
    assert "export-2026-12-01" not in path.read_text(encoding="utf-8")


def test_default_slug_depends_on_skill_and_preview_dedups(plugins):
    a = triage.FeedbackItem("analyst:trace", "1", "skill-error", "same words", "e", index=1, source="a#record-1")
    b = triage.FeedbackItem("zavisha:trace", "1", "skill-error", "same words", "e", index=1, source="a#record-1")
    assert triage.default_slug(a, plugins) != triage.default_slug(b, plugins)
    c = triage.FeedbackItem("analyst:business-rules", "1", "skill-error", "x", "e", index=1, source="a#record-1")
    d = triage.FeedbackItem("business-rules", "1", "skill-error", "x", "e", index=2, source="b#record-2")
    groups = [triage.TriageGroup(c.skill, c.type, [c]), triage.TriageGroup(d.skill, d.type, [d])]
    outcomes = triage.draft_all(groups, plugins, write=False)
    assert [o.status for o in outcomes] == [CheckStatus.PASSED, CheckStatus.SKIPPED]


def test_failed_write_leaves_no_partial_case(items, plugins, monkeypatch):
    def boom(src, dst):
        raise OSError("disk full")
    monkeypatch.setattr(triage.os, "rename", boom)
    with pytest.raises(OSError):
        triage.draft_case(items[0], plugins, "atomic")
    assert list((plugins / "analyst" / "evals" / "business-rules").iterdir()) == []


def test_script_reports_counts_and_mismatch_exits_1(tmp_path, plugins):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "export-2026-12-02.md").write_text(_export(_rec(1), announced=3), encoding="utf-8", newline="\n")
    cmd = [sys.executable, str(REPO / "scripts" / "triage.py"), "--inbox", str(inbox), "--plugins-root", str(plugins)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", cwd=tmp_path)
    assert proc.returncode == 1, proc.stdout
    assert "parsed 1 of 3 announced" in proc.stdout and "WARNING" in proc.stdout


def test_draft_passes_check_all_coverage_and_lint(tmp_path):
    """The same functions check_all runs, on a tmp plugins tree that holds a fresh draft."""
    sys.path.insert(0, str(REPO / "scripts"))
    import check_all
    from zavisha_core.skill_lint import lint_skill
    plugin = tmp_path / "plugins" / "analyst"
    shutil.copytree(REPO / "plugins" / "analyst" / "skills" / "business-rules", plugin / "skills" / "business-rules")
    shutil.copytree(REPO / "plugins" / "analyst" / "evals" / "business-rules", plugin / "evals" / "business-rules")
    item = triage.parse_export(FIXTURE.read_text(encoding="utf-8"))[0]
    triage.draft_case(item, tmp_path / "plugins", triage.default_slug(item, tmp_path / "plugins"))
    skill_dir = plugin / "skills" / "business-rules"
    results = check_all.case_checks(skill_dir) + lint_skill(skill_dir)
    assert not [r for r in results if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)], results
    assert any(r.check_id == "cases.hard" and r.status is CheckStatus.PASSED for r in results)
