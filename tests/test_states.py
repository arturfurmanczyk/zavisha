from pathlib import Path

import pytest

from zavisha_core.knowledge_checks import check_exclusions
from zavisha_core.results import CheckStatus
from zavisha_core.states import check_states

GLOSSARY = ("<!-- section: glossary -->\n## Glossary\n\n| ID | Term | Definition | Source |\n|----|----|----|----|\n"
            "| TERM-001 | application | A request for a permit | S-001#page-1 |\n\n")
HEADER = "<!-- section: states -->\n## States\n\n| From | Event | To | Object | Rule | Source |\n|----|----|----|----|----|----|\n"
GOOD = [
    "| - | the applicant submits it | submitted | TERM-001 | | S-001#page-1 |",
    "| submitted | the clerk approves it | approved (final) | TERM-001 | RULE-001 | S-001#page-2 |",
    "| submitted | the clerk returns it | returned for correction | TERM-001 | | S-001#page-2 |",
    "| returned for correction | the applicant corrects it | submitted | TERM-001 | | S-001#page-3 |",
]


def _domain(tmp_path, rows, questions=()):
    text = GLOSSARY + HEADER + "\n".join(rows) + "\n\n"
    text += "<!-- section: open-questions -->\n## Open questions\n\n| ID | Question | Owner | Status |\n|----|----|----|----|\n"
    text += "".join(f"| Q-{i:03d} | {q} | TBD | open |\n" for i, q in enumerate(questions, 1))
    path = tmp_path / "domain.md"
    path.write_text(text, encoding="utf-8")
    return path


def _status(results, check_id):
    return [r.status for r in results if r.check_id == check_id]


def test_good_lifecycle_passes(tmp_path):
    results = check_states(_domain(tmp_path, GOOD))
    assert [r.status for r in results] == [CheckStatus.PASSED] * 4, results


def test_no_states_section_is_skipped(tmp_path):
    path = tmp_path / "domain.md"
    path.write_text(GLOSSARY, encoding="utf-8")
    assert {r.status for r in check_states(path)} == {CheckStatus.SKIPPED}


def test_template_example_row_is_not_a_lifecycle(tmp_path):
    rows = ["| - | Example: the customer places the order | placed | TERM-001 | | ASSUMPTION |"]
    assert {r.status for r in check_states(_domain(tmp_path, rows))} == {CheckStatus.SKIPPED}


def test_dead_end_without_question_fails(tmp_path):
    rows = GOOD[:3]  # returned for correction has no exit
    found = [r for r in check_states(_domain(tmp_path, rows)) if r.check_id == "domain.state-exit"]
    assert [r.status for r in found] == [CheckStatus.FAILED] and "returned for correction" in found[0].message


def test_dead_end_with_question_is_unverified(tmp_path):
    path = _domain(tmp_path, GOOD[:3], ["What happens after 'returned for correction'?"])
    assert _status(check_states(path), "domain.state-exit") == [CheckStatus.UNVERIFIED]


def test_final_state_with_exit_fails(tmp_path):
    rows = GOOD + ["| approved | the clerk revokes it | revoked (final) | TERM-001 | | S-001#page-4 |"]
    assert CheckStatus.FAILED in _status(check_states(_domain(tmp_path, rows)), "domain.state-exit")


def test_unreachable_state_fails(tmp_path):
    rows = GOOD + ["| archived | a year passes | deleted (final) | TERM-001 | | S-001#page-5 |"]
    found = [r for r in check_states(_domain(tmp_path, rows)) if r.check_id == "domain.state-reachable"]
    assert [r.status for r in found] == [CheckStatus.FAILED] * 2
    assert "archived" in found[0].message and "deleted" in found[1].message


def test_no_initial_transition_fails(tmp_path):
    rows = [GOOD[1]]
    assert _status(check_states(_domain(tmp_path, rows)), "domain.state-reachable") == [CheckStatus.FAILED]


@pytest.mark.parametrize("obj", ["TERM-999", "application"])
def test_object_must_be_glossary_term(tmp_path, obj):
    rows = [GOOD[0].replace("TERM-001", obj)] + GOOD[1:]
    assert _status(check_states(_domain(tmp_path, rows)), "domain.state-term") == [CheckStatus.FAILED]


def test_transition_without_source_fails(tmp_path):
    rows = [GOOD[0].replace("| S-001#page-1 |", "|  |")] + GOOD[1:]
    assert _status(check_states(_domain(tmp_path, rows)), "domain.state-source") == [CheckStatus.FAILED]


def test_polish_final_marker(tmp_path):
    rows = ["| - | wnioskodawca składa wniosek | złożony | TERM-001 | | S-001#page-1 |",
            "| złożony | urzędnik zatwierdza | zatwierdzony (końcowy) | TERM-001 | | S-001#page-2 |"]
    assert [r.status for r in check_states(_domain(tmp_path, rows))] == [CheckStatus.PASSED] * 4


# --- scope exclusions ---------------------------------------------------------------------------------------

def _product(tmp_path, body):
    k = tmp_path / "knowledge"
    k.mkdir(exist_ok=True)
    (k / "product.md").write_text("<!-- section: not-the-product -->\n## Not the product\n\n" + body, encoding="utf-8")
    return k


EXCL_HEADER = "| ID | Excluded | Decided by | Date | Source |\n|----|----|----|----|----|\n"


def test_exclusion_with_owner_and_source_passes(tmp_path):
    k = _product(tmp_path, EXCL_HEADER + "| OUT-001 | recurring bookings | ROLE-001 | 2026-02-01 | S-001#page-1 |\n")
    assert [r.status for r in check_exclusions(k)] == [CheckStatus.PASSED]


@pytest.mark.parametrize("row", ["| OUT-001 | recurring bookings |  | 2026-02-01 | S-001#page-1 |",
                                 "| OUT-001 | recurring bookings | ROLE-001 | 2026-02-01 |  |"])
def test_exclusion_without_owner_or_source_fails(tmp_path, row):
    k = _product(tmp_path, EXCL_HEADER + row + "\n")
    assert [r.status for r in check_exclusions(k)] == [CheckStatus.FAILED]


def test_exclusion_list_is_skipped(tmp_path):
    k = _product(tmp_path, "- no in-house payment processing\n")
    assert [r.status for r in check_exclusions(k)] == [CheckStatus.SKIPPED]


def test_template_exclusion_example_is_skipped(tmp_path):
    k = _product(tmp_path, EXCL_HEADER + "| OUT-001 | Example: payments | ROLE-001 | 2026-01-01 | ASSUMPTION |\n")
    assert [r.status for r in check_exclusions(k)] == [CheckStatus.SKIPPED]


def test_lint_runs_new_checks(tmp_path):
    from datetime import date

    from zavisha_core.knowledge_checks import lint_knowledge
    k = _product(tmp_path, EXCL_HEADER + "| OUT-001 | recurring bookings | ROLE-001 | 2026-02-01 |  |\n")
    (k / "domain.md").write_text(GLOSSARY + HEADER + GOOD[0] + "\n", encoding="utf-8")
    ids = {r.check_id: r.status for r in lint_knowledge(tmp_path, date(2026, 3, 1))}
    assert ids["knowledge.exclusion-source"] is CheckStatus.FAILED
    assert ids["domain.state-exit"] is CheckStatus.FAILED
    assert Path(k / "domain.md").is_file()


def test_question_texts_read_only_the_question_column(tmp_path):
    """Owner and Status cells are no question text: `TBD` and `open` must not name a state."""
    from zavisha_core.states import question_texts
    path = _domain(tmp_path, GOOD, ["What is the fee?"])
    assert question_texts(path) == ["what is the fee?"]


@pytest.mark.parametrize("state", ["open", "tbd"])
def test_dead_end_named_like_owner_or_status_still_fails(tmp_path, state):
    rows = GOOD + [f"| submitted | the clerk parks it | {state} | TERM-001 | | S-001#page-4 |"]
    found = [r for r in check_states(_domain(tmp_path, rows, ["What is the fee?"]))
             if r.check_id == "domain.state-exit"]
    assert [r.status for r in found] == [CheckStatus.FAILED] and state in found[0].message.lower()
