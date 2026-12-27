"""Ids of a request in the checks over knowledge/. All names and numbers are made up."""
from pathlib import Path

import pytest

from zavisha_core.knowledge_checks import ID_RE, check_dead_refs, check_unique_ids, collect_ids
from zavisha_core.results import CheckStatus

SPEC = """<!-- section: functional -->
| ID | Requirement | Priority |
|----|-------------|----------|
| REQ-001 | A buyer places an order | must |
| REQ-002 | A buyer cancels an order | should |

<!-- section: non-functional -->
| ID | Category | Requirement |
|----|----------|-------------|
| NFR-001 | performance | Pages load fast |
"""

REQUEST = """<!-- section: parts -->
| ID | Part | What it includes | Payment | Release | Covers |
|----|------|------------------|---------|---------|--------|
| PART-001 | Ordering | Orders | one-off | first | REQ-001, NFR-001 |

<!-- section: requirements -->
| ID | Requirement | Priority | Measure |
|----|-------------|----------|---------|
| `REQ-001` | A buyer places an order | must | |
| NFR-001 | Pages load fast | should | under 2 seconds |

<!-- section: our-side -->
| Subject | Where | Reason |
|---------|-------|--------|
| REQ-001 | PART-001 | |

<!-- section: terms -->
| ID | Question | Our condition |
|----|----------|---------------|
| TQ-001 | What warranty do you give? | 12 months |

<!-- section: criteria -->
| ID | Criterion | Weight | Shown to firms |
|----|-----------|--------|----------------|
| CRIT-001 | Price | 100 | yes |

<!-- section: work-mapping -->
| Part | Work items | Costs |
|------|------------|-------|
| PART-001 | WI-001 | none |

<!-- section: open-questions -->
| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-001 | Who owns the hosting? | TBD | open |
"""


class Project:
    def __init__(self, root: Path) -> None:
        self.knowledge = root / "knowledge"
        self.knowledge.mkdir()
        self.write("analysis/requirements/requirements-spec.md", SPEC)
        self.write("estimates/portal/estimate-r1.md", "<!-- section: work-items -->\n| ID | Work item |\n|--|--|\n"
                                                      "| WI-001 | Screens |\n")

    def write(self, relative: str, content: str) -> None:
        path = self.knowledge / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))


@pytest.fixture
def project(tmp_path):
    return Project(tmp_path)


def statuses(results):
    return {r.status for r in results}


def messages(results):
    return " | ".join(r.message for r in results if r.status is CheckStatus.FAILED)


# RFP-AC-19
def test_new_prefixes_are_ids():
    assert [m.group(0) for m in ID_RE.finditer("PART-001 CRIT-002 TQ-003")] == ["PART-001", "CRIT-002", "TQ-003"]


# RFP-AC-19
def test_requirement_rows_of_a_request_are_no_second_definition(project):
    project.write("rfps/portal/rfp-r1.md", REQUEST)
    assert statuses(check_unique_ids(project.knowledge)) == {CheckStatus.PASSED}
    assert statuses(check_dead_refs(project.knowledge)) == {CheckStatus.PASSED}
    ids = collect_ids(project.knowledge)
    assert {name for name, at in ids.items() if at[0][0].parent.name == "portal" and name != "WI-001"} == {
        "PART-001", "TQ-001", "CRIT-001", "Q-001"}


# RFP-AC-19
def test_rows_of_a_request_still_cite_what_must_exist(project):
    project.write("rfps/portal/rfp-r1.md", REQUEST.replace("| `REQ-001` |", "| `REQ-009` |"))
    assert "REQ-009" in messages(check_dead_refs(project.knowledge))


# RFP-AC-19
def test_rounds_of_one_request_keep_their_ids(project):
    project.write("rfps/portal/rfp-r1.md", REQUEST)
    project.write("rfps/portal/rfp-r2.md", REQUEST)
    assert statuses(check_unique_ids(project.knowledge)) == {CheckStatus.PASSED}


# RFP-AC-19
def test_two_requests_or_one_file_may_not_repeat_an_id(project):
    project.write("rfps/portal/rfp-r1.md", REQUEST)
    project.write("rfps/shop/rfp-r1.md", REQUEST)
    assert "PART-001" in messages(check_unique_ids(project.knowledge))
    (project.knowledge / "rfps" / "shop" / "rfp-r1.md").unlink()
    project.write("rfps/portal/rfp-r1.md", REQUEST + "\n<!-- section: parts -->\n| ID | Part |\n|--|--|\n"
                                                     "| PART-001 | Again |\n")
    assert "PART-001" in messages(check_unique_ids(project.knowledge))


# RFP-AC-19
def test_old_round_may_cite_a_removed_requirement(project):
    project.write("rfps/portal/rfp-r1.md", REQUEST.replace("REQ-001, NFR-001", "REQ-007"))
    assert "REQ-007" in messages(check_dead_refs(project.knowledge))
    project.write("rfps/portal/rfp-r2.md", REQUEST)
    assert statuses(check_dead_refs(project.knowledge)) == {CheckStatus.PASSED}


# RFP-AC-19
def test_part_12_in_another_file_is_no_reference(project):
    project.write("notes.md", "We keep PART-12, CRIT-3 and TQ-9 in the warehouse.\n")
    assert statuses(check_dead_refs(project.knowledge)) == {CheckStatus.PASSED}
    project.write("rfps/portal/rfp-r1.md", REQUEST.replace("| REQ-001 | PART-001 |", "| REQ-001 | PART-012 |"))
    assert "PART-012" in messages(check_dead_refs(project.knowledge))
