"""Ids of an offer in the checks over knowledge/. All names and numbers are made up."""
from pathlib import Path

import pytest

from zavisha_core.knowledge_checks import check_dead_refs, check_unique_ids, collect_ids, table_rows
from zavisha_core.results import CheckStatus

DOMAIN = """<!-- section: roles -->
| ID | Role |
|----|------|
| ROLE-001 | Seller |
| ROLE-002 | Buyer |
"""

ESTIMATE = """<!-- section: work-items -->
| ID | Work item |
|----|-----------|
| WI-001 | Screens |
| WI-002 | Reports |

<!-- section: other-costs -->
| ID | Cost |
|----|------|
| COST-001 | Hosting |
"""

OFFER = """<!-- section: stages -->
| Stage | Name | Kind |
|-------|------|------|
| 1 | First release | once |

<!-- section: scope -->
| Stage | Result | Covers |
|-------|--------|--------|
| 1 | Buyers place orders | WI-001 |

<!-- section: treatments -->
| Item | Treatment | Stage | Reason |
|------|-----------|-------|--------|
| `COST-001` | included | 1 | |
| ROLE-001 | client | | |
| WI-002 | left-out | | later |

<!-- section: open-questions -->
| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-001 | Who owns the hosting? | TBD | open |
"""


class Project:
    def __init__(self, root: Path) -> None:
        self.knowledge = root / "knowledge"
        self.knowledge.mkdir()
        self.write("domain.md", DOMAIN)
        self.write("estimates/portal/estimate-r1.md", ESTIMATE)

    def write(self, relative: str, content: str) -> Path:
        path = self.knowledge / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))
        return path


@pytest.fixture
def project(tmp_path):
    return Project(tmp_path)


def statuses(results):
    return {r.status for r in results}


def messages(results):
    return " | ".join(r.message for r in results if r.status is CheckStatus.FAILED)


# OFF-AC-19
def test_treatment_rows_are_no_second_definition(project):
    project.write("offers/shop/offer-r1.md", OFFER)
    assert statuses(check_unique_ids(project.knowledge)) == {CheckStatus.PASSED}
    assert statuses(check_dead_refs(project.knowledge)) == {CheckStatus.PASSED}
    defined = {name for name, at in collect_ids(project.knowledge).items() if at[0][0].parent.name == "shop"}
    assert defined == {"Q-001"}


# OFF-AC-19
def test_rows_of_an_offer_still_cite_what_must_exist(project):
    project.write("offers/shop/offer-r1.md", OFFER.replace("| ROLE-001 |", "| ROLE-009 |")
                  .replace("| WI-001 |", "| WI-009 |").replace("`COST-001`", "COST-009"))
    found = messages(check_dead_refs(project.knowledge))
    assert all(name in found for name in ("ROLE-009", "WI-009", "COST-009")), found


def test_treatment_rows_read_without_markup(project):
    path = project.write("offers/shop/offer-r1.md", OFFER)
    assert [row.cells[0] for row in table_rows(path, "treatments")] == ["COST-001", "ROLE-001", "WI-002"]


# OFF-AC-19
def test_question_repeats_in_version_2(project):
    project.write("offers/shop/offer-r1.md", OFFER)
    project.write("offers/shop/offer-r2.md", OFFER)
    assert statuses(check_unique_ids(project.knowledge)) == {CheckStatus.PASSED}


# OFF-AC-19
def test_two_offers_with_one_question_id_fail(project):
    project.write("offers/shop/offer-r1.md", OFFER)
    project.write("offers/app/offer-r1.md", OFFER)
    assert "Q-001" in messages(check_unique_ids(project.knowledge))


def test_one_offer_file_may_not_repeat_a_question(project):
    project.write("offers/shop/offer-r1.md", OFFER + "| Q-001 | Again? | TBD | open |\n")
    assert "Q-001" in messages(check_unique_ids(project.knowledge))


# OFF-AC-19
def test_old_version_may_cite_a_removed_role(project):
    project.write("offers/shop/offer-r1.md", OFFER.replace("| ROLE-001 |", "| ROLE-007 |"))
    assert "ROLE-007" in messages(check_dead_refs(project.knowledge))
    project.write("offers/shop/offer-r2.md", OFFER)
    assert statuses(check_dead_refs(project.knowledge)) == {CheckStatus.PASSED}
