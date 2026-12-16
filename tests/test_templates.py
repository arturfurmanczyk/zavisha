from pathlib import Path

import pytest

from zavisha_core.artifact import Artifact, parse_artifact, required_sections, validate_metadata
from zavisha_core.results import CheckStatus
from zavisha_core.templates_spec import OPTIONAL_SECTIONS, TEMPLATE_SECTIONS

TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "templates" / "knowledge"
LAYERED = ["product", "domain", "architecture"]


def test_spec_covers_all_templates():
    assert set(TEMPLATE_SECTIONS) == {"index", "log", *LAYERED}
    assert TEMPLATE_SECTIONS["index"] == [] and TEMPLATE_SECTIONS["log"] == []


@pytest.mark.parametrize("name", LAYERED)
def test_each_template_has_required_sections(name):
    art = parse_artifact(TEMPLATES / f"{name}.md")
    assert isinstance(art, Artifact)
    results = required_sections(art, TEMPLATE_SECTIONS[name])
    assert all(r.status == CheckStatus.PASSED for r in results), results
    # no unlisted sections
    assert set(art.sections) == set(TEMPLATE_SECTIONS[name]) | set(OPTIONAL_SECTIONS.get(name, []))


@pytest.mark.parametrize("name", LAYERED)
def test_templates_metadata_valid_as_draft(name):
    art = parse_artifact(TEMPLATES / f"{name}.md")
    assert isinstance(art, Artifact)
    assert art.meta["status"] == "draft" and art.meta["layer"] == name
    assert art.meta["version"] == "0.1"
    results = validate_metadata(art)
    assert all(r.status == CheckStatus.PASSED for r in results), results


@pytest.mark.parametrize("name", LAYERED)
def test_every_section_has_heading_after_marker(name):
    art = parse_artifact(TEMPLATES / f"{name}.md")
    for sid, content in art.sections.items():
        assert content.lstrip().startswith("## "), sid


def test_log_template_header_and_index_title():
    log = (TEMPLATES / "log.md").read_text(encoding="utf-8")
    assert "| Date | Action | File | By | Commit | Note |" in log
    assert (TEMPLATES / "index.md").read_text(encoding="utf-8").lstrip().startswith("# ")


def test_data_source_table_has_missing_data_column():
    text = (TEMPLATES / "architecture.md").read_text(encoding="utf-8")
    assert "When data is missing" in text


def test_templates_use_lf_and_id_conventions():
    all_text = ""
    for p in TEMPLATES.glob("*.md"):
        raw = p.read_bytes()
        assert b"\r" not in raw, p
        all_text += raw.decode("utf-8")
    import re
    for prefix in ("TERM", "RULE", "PROC", "ROLE", "ADR", "PRI", "SYS", "SRC", "DISC", "Q", "A"):
        assert re.search(rf"^\| {prefix}-\d+ \|", all_text, re.MULTILINE), prefix
    cells = lambda pre: re.findall(rf"^\| ({pre}-\d+) \| (.*)$", all_text, re.MULTILINE)
    assert [c for c, _ in cells("A")] == ["A-1"]  # the one genuine assumption
    assert "| ID | Assumption |" in all_text
    questions = cells("Q")
    assert questions and all("?" in rest for _, rest in questions)


def test_product_goals_have_problem_column():
    text = (TEMPLATES / "product.md").read_text(encoding="utf-8")
    lines = text.split("<!-- section: goals -->", 1)[1].splitlines()
    header = next(line for line in lines if line.startswith("| ID"))
    assert header == "| ID | Problem | Change | Current | Target | By when | Measure | Source |"
    assert any(line.startswith("| GOAL-001 | PROB-NNN | Example: fewer abandoned orders |") for line in lines)


def test_review_prompt_problem_rule():
    prompt = (TEMPLATES.parent / "judge" / "review-prompt.md").read_text(encoding="utf-8")
    assert "a missing solution" in prompt


def test_review_prompt_theme_rule():
    prompt = (TEMPLATES.parent / "judge" / "review-prompt.md").read_text(encoding="utf-8")
    assert "a theme stated as a problem or a solution" in prompt


def test_review_prompt_gaps_rule():
    prompt = (TEMPLATES.parent / "judge" / "review-prompt.md").read_text(encoding="utf-8")
    line = (
        "- Gaps: report as `major` a `belief` gap stated as known, a gap whose `How to close` cannot close it, "
        "a session whose participants cannot answer its gaps, a workshop proposed without a contradiction "
        "between roles, a hand-over between roles or a decision of several people, and a contradiction "
        "between roles left as separate interviews."
    )
    assert line in prompt.splitlines()


def test_review_prompt_draft_context_rule():
    prompt = (TEMPLATES.parent / "judge" / "review-prompt.md").read_text(encoding="utf-8")
    assert "A context file marked draft is not approved knowledge; never report `critical` against it." in prompt


FV_HEADER = "| ID | Capability | Release | Decided by | Date | Source |"


def _section(text: str, sid: str) -> str:
    return text.split(f"<!-- section: {sid} -->", 1)[1].split("<!-- section:", 1)[0]


def test_product_template_has_first_version():
    root = Path(__file__).resolve().parents[1] / "plugins"
    texts = [(root / p / "templates" / "knowledge" / "product.md").read_text(encoding="utf-8")
             for p in ("zavisha", "analyst")]
    sections = [_section(t, "first-version") for t in texts]
    assert sections[0] == sections[1]
    lines = sections[0].splitlines()
    assert FV_HEADER in lines
    rows = [line for line in lines if line.startswith("| MVP-")]
    assert len(rows) == 1 and "| Example:" in rows[0] and "| first |" in rows[0]
    assert "first-version" in OPTIONAL_SECTIONS["product"]


def test_problem_frame_template_has_proposed_first_version():
    path = TEMPLATES.parents[1].parent / "analyst" / "templates" / "analysis" / "problem-frame.md"
    section = _section(path.read_text(encoding="utf-8"), "proposed-first-version")
    assert FV_HEADER in section.splitlines()


def test_first_version_localized_pl():
    from zavisha_core.i18n import localize_template
    text = localize_template((TEMPLATES / "product.md").read_text(encoding="utf-8"), "pl")
    section = _section(text, "first-version")
    assert "## Pierwsza wersja\n" in section and FV_HEADER in section.splitlines()
    assert "business decision" not in section


def test_first_version_polish_hint_is_valid_text():
    from zavisha_core.i18n import localize_template
    text = localize_template((TEMPLATES / "product.md").read_text(encoding="utf-8"), "pl")
    section = _section(text, "first-version")
    assert "�" not in section
    assert "decyzja biznesowa: co użytkownik może zrobić" in section
