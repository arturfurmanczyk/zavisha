"""Collection helpers of the gaps artifact (core/zavisha_core/gaps.py)."""
from pathlib import Path

from zavisha_core.gaps import (GapRow, default_assumptions, gap_passes, one_source_themes, open_questions,
                               pass_closed, pass_gaps, user_assumptions)

_FM = """---
layer: product
version: "0.1"
date: {date}
owner: TBD
review_by: 2027-06-01
status: draft
ai_generated: true
sources: []
artifact: {artifact}
---

"""


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _gap_file(path: Path, date: str, gaps: str = "", closed: str = "", oq: str = "") -> Path:
    body = (_FM.format(date=date, artifact="gaps")
            + "<!-- section: gaps -->\n## Gaps\n\n"
              "| ID | Gap | Kind | From | Affects | Who can close | How to close |\n"
              "|----|-----|------|------|---------|---------------|--------------|\n" + gaps + "\n\n"
            + "<!-- section: closed -->\n## Closed\n\n"
              "| Gap | Closed by | Evidence |\n|-----|-----------|----------|\n" + closed + "\n\n"
            + "<!-- section: open-questions -->\n## Open questions\n\n"
              "| ID | Question | Owner | Status |\n|----|----------|-------|--------|\n" + oq + "\n")
    return _write(path, body)


def test_gap_passes_order(tmp_path):
    d = tmp_path / "analysis" / "gaps"
    _gap_file(d / "z-first.md", "2026-12-01")
    _gap_file(d / "b.md", "2026-12-05")
    _gap_file(d / "a.md", "2026-12-05")
    assert [p.name for p in gap_passes(tmp_path)] == ["z-first.md", "a.md", "b.md"]
    assert gap_passes(tmp_path / "missing") == []


_REGISTER = """---
layer: product
version: "0.1"
date: 2026-12-01
owner: TBD
review_by: 2027-06-01
status: draft
ai_generated: true
sources: []
artifact: assumptions
---

<!-- section: questions -->
## Questions

| ID | Question | Default | Asked in | Chain | Status |
|----|----------|---------|----------|-------|--------|
| Q-NNN | <question> | <default answer> | <skill> | CH-001 | open |
{questions}

<!-- section: assumptions -->
## Assumptions

| ID | Assumption | Origin | Impact | Chain | Status |
|----|------------|--------|--------|-------|--------|
| A-NNN | <assumption> | Q-NNN | <what changes if wrong> | CH-001 | unverified |
{assumptions}
"""


def test_default_and_user_assumptions(tmp_path):
    _write(tmp_path / "analysis" / "assumptions.md", _REGISTER.format(
        questions="",
        assumptions="| A-001 | x | default (question_mode: defaults; Q-001) | i | CH-001 | unverified |\n"
                    "| A-002 | y | user (Q-002) | i | CH-001 | unverified |"))
    assert default_assumptions(tmp_path) == ["A-001"]
    assert user_assumptions(tmp_path) == ["A-002"]
    assert default_assumptions(tmp_path / "missing") == []


def _oq(rows: str, artifact: str = "product") -> str:
    return (_FM.format(date="2026-12-01", artifact=artifact)
            + "<!-- section: open-questions -->\n## Open questions\n\n"
              "| ID | Question | Owner | Status |\n|----|----------|-------|--------|\n" + rows + "\n")


def test_open_questions_everywhere_but_gaps(tmp_path):
    _write(tmp_path / "product.md", _oq("| Q-003 | a | TBD | open |\n| Q-005 | b | TBD | answered |"))
    _write(tmp_path / "analysis" / "stakeholders.md", _oq("| Q-004 | c | TBD | open |"))
    _gap_file(tmp_path / "analysis" / "gaps" / "pass-1.md", "2026-12-01", oq="| Q-006 | d | TBD | open |")
    _write(tmp_path / "analysis" / "assumptions.md", _REGISTER.format(
        questions="| Q-001 | q | d | gaps | CH-001 | open |\n| Q-002 | q | d | gaps | CH-001 | answered |",
        assumptions=""))
    assert open_questions(tmp_path) == ["Q-001", "Q-003", "Q-004"]


def test_one_source_themes(tmp_path):
    _write(tmp_path / "analysis" / "research" / "r.md", _FM.format(date="2026-12-01", artifact="research-synthesis")
           + "<!-- section: themes -->\n## Themes\n\n| ID | Theme | Breadth | Evidence | Against |\n"
             "|----|-------|---------|----------|---------|\n"
             "| THM-NNN | <theme> | <n> of <N>: <k> <kind> | <e> | <r> |\n"
             "| THM-001 | a | 1 of 3: 1 document | e | r |\n"
             "| THM-002 | b | 2 of 3: 2 documents | e | r |\n")
    assert one_source_themes(tmp_path) == ["THM-001"]


def test_pass_gaps_and_closed(tmp_path):
    path = _gap_file(
        tmp_path / "p.md", "2026-12-01",
        gaps="| GAP-NNN | <gap> | <belief> | <GOAL-> | <ids> | <STK-> | <interview>: <how> |\n"
             "| GAP-001 | g1 | belief | GOAL-001 | REQ-001 | STK-001, ROLE-002; STK-003 | interview: ask |\n"
             "| GAP-002 | g2 | thin | THM-001 | THM-001 | unknown | source: get the file |",
        closed="| <GAP-NNN> | <what is now known> | <evidence> |\n"
               "| GAP-002 | now known | S-001#page-2 \"quote\" |")
    gaps = pass_gaps(path)
    assert list(gaps) == ["GAP-001", "GAP-002"]
    first = gaps["GAP-001"]
    assert isinstance(first, GapRow)
    assert (first.kind, first.from_ref, first.affects, first.how) == ("belief", "GOAL-001", "REQ-001", "interview: ask")
    assert first.owners == ["STK-001", "ROLE-002", "STK-003"]
    assert gaps["GAP-002"].owners == ["unknown"]
    assert pass_closed(path) == {"GAP-002": 'S-001#page-2 "quote"'}
