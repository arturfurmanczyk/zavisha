"""Adding, changing, removing and promoting scenarios and naming the scenarios of a cost (AC-60)."""
from __future__ import annotations

from pathlib import Path

import pytest

from zavisha_core.estimate_scenario_edit import (promote_scenario, remove_scenario, set_cost_scenarios,
                                                 set_scenario)
from zavisha_core.results import CheckStatus

DEV_1 = "| SPEC-developer | WI-001 | 8 / 16 / 24 | depends on form size | 10 / 20 / 30 | confirmed | ROLE-001 |"
TEST_1 = "| SPEC-tester | WI-001 | 1 / 2 / 3 | depends on test data | 1 / 2 / 3 | confirmed | ROLE-001 |"
DEV_2 = "| SPEC-developer | WI-002 | 2 / 4 / 6 | depends on the API |  | proposed |  |"
AI_1 = "| SPEC-developer+ai | WI-001 | 4 / 8 / 12 | depends on the tool |  | proposed |  |"
AI_2 = "| SPEC-developer+ai | WI-002 | 1 / 2 / 3 | depends on the tool |  | proposed |  |"
NAT_1 = "| SPEC-developer+native | WI-001 | 2 / 4 / 6 | depends on the agent |  | proposed |  |"
NAT_2 = "| SPEC-developer+native | WI-002 | 1 / 1 / 1 | depends on the agent |  | proposed |  |"

MAIN = ["| main | SPEC-developer | without-ai |", "| main | SPEC-tester | without-ai |"]
AI = ["| ai | SPEC-developer | ai |", "| ai | SPEC-tester | without-ai |"]
COSTS = ["| COST-001 | Licence | yearly | first | 10 | 20 | 30 | price page |",
         "| COST-002 | Tool | yearly | first | 1 | 2 | 3 | price page |"]


def _content(effort=(DEV_1, TEST_1, DEV_2), section=(), costs=COSTS, cost_column: bool = False,
             status: str = "draft", totals: bool = True) -> str:
    out = ["---", "artifact: estimate", f"status: {status}", "---", "",
           "<!-- section: context -->", "", "| Field | Value |", "|---|---|", "| Currency | PLN |", ""]
    if section:
        out += ["<!-- section: scenarios -->", "## Scenarios", "", "| Scenario | Specialisation | Mode |",
                "|----------|----------------|------|", *section, ""]
    out += ["<!-- section: work-items -->", "", "| ID | Work item | Kind | Release | Covers | Source |",
            "|---|---|---|---|---|---|",
            "| WI-001 | Order form | build | first | REQ-001 | S-001 |",
            "| WI-002 | Order export | build | later | REQ-002 | S-001 |", "",
            "<!-- section: effort -->", "",
            "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |",
            "|---|---|---|---|---|---|---|", *effort, "",
            "<!-- section: other-costs -->", "",
            "| ID | Cost | Kind | Release | Low | Likely | High | Source |" + (" Scenarios |" if cost_column else ""),
            "|---|---|---|---|---|---|---|---|" + ("---|" if cost_column else ""), *costs, ""]
    if totals:
        out += ["<!-- section: totals -->", "", "| Scope | Hours | Low | Likely | High |", "|---|---|---|---|---|", ""]
    return "\n".join(out)


def _file(root: Path, content: str) -> Path:
    path = root / "knowledge" / "estimates" / "demo" / "estimate-r1.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))
    return path


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _passed(results: list, message: str) -> None:
    assert [(r.check_id, r.status, r.message) for r in results] == [("estimate.scenario", CheckStatus.PASSED, message)]


def _refused(path: Path, call, *messages: str) -> None:
    before = path.read_bytes()
    results = call(path)
    assert all(r.check_id == "estimate.scenario" and r.status is CheckStatus.FAILED for r in results)
    assert [r.message for r in results] == list(messages)
    assert path.read_bytes() == before


# AC-60
def test_ac_60_first_creation_from_rows_then_a_second_and_third_but_no_fourth(tmp_path):
    path = _file(tmp_path, _content())
    _passed(set_scenario(path, "main", {}), "scenario 'main' is added")
    assert ("<!-- section: scenarios -->\n## Scenarios\n\n| Scenario | Specialisation | Mode |\n"
            "|----------|----------------|------|\n" + "\n".join(MAIN) + "\n\n<!-- section: work-items -->"
            ) in _read(path)
    _passed(set_scenario(path, "ai", {"SPEC-developer": "ai"}),
            "scenario 'ai' is added; missing rows: SPEC-developer+ai / WI-001, SPEC-developer+ai / WI-002")
    _passed(set_scenario(path, "native", {"SPEC-developer": "native"}),
            "scenario 'native' is added; missing rows: SPEC-developer+ai / WI-001, SPEC-developer+native / WI-001, "
            "SPEC-developer+ai / WI-002, SPEC-developer+native / WI-002")
    assert "\n".join([*MAIN, *AI, "| native | SPEC-developer | native |"]) in _read(path)
    _refused(path, lambda p: set_scenario(p, "fourth", {}), "at most 3 scenarios")


# AC-60
def test_ac_60_first_creation_of_another_name_makes_main_from_the_rows(tmp_path):
    path = _file(tmp_path, _content())
    _passed(set_scenario(path, "ai", {"SPEC-developer": "ai"}),
            "scenario 'ai' is added; missing rows: SPEC-developer+ai / WI-001, SPEC-developer+ai / WI-002")
    assert "\n".join([*MAIN, *AI]) in _read(path)


# AC-60
def test_ac_60_rows_in_two_modes_need_main_and_its_mode(tmp_path):
    path = _file(tmp_path, _content((DEV_1, TEST_1, DEV_2, AI_1, AI_2)))
    message = "SPEC-developer has rows in more than one mode; make the scenario 'main' first and name its mode"
    _refused(path, lambda p: set_scenario(p, "ai", {"SPEC-developer": "ai"}), message)
    _refused(path, lambda p: set_scenario(p, "main", {}), message)
    _passed(set_scenario(path, "main", {"SPEC-developer": "without-ai"}),
            "scenario 'main' is added; kept for another scenario: SPEC-developer+ai / WI-001, SPEC-developer+ai / WI-002")
    assert AI_1 in _read(path) and DEV_1 in _read(path) and "| all | own | 13 | 26 | 39 |" in _read(path)
    _passed(set_scenario(path, "ai", {"SPEC-developer": "ai"}), "scenario 'ai' is added")
    assert AI_1 in _read(path) and AI_2 in _read(path)


# AC-72
def test_ac_72_the_first_scenario_keeps_confirmed_rows_of_another_mode(tmp_path):
    path = _file(tmp_path, _content((DEV_1, TEST_1, DEV_2, AI_1, AI_2)))
    _passed(set_scenario(path, "main", {"SPEC-developer": "ai"}, preview=True),
            "nothing is written; would remove: none (confirmed: none); would be missing: none")
    _passed(set_scenario(path, "main", {"SPEC-developer": "ai"}),
            "scenario 'main' is added; kept for another scenario: SPEC-developer / WI-001, SPEC-developer / WI-002")
    assert DEV_1 in _read(path)


# AC-60
def test_ac_60_a_changed_mode_removes_old_rows_and_confirmed_ones_only_with_the_option(tmp_path):
    path = _file(tmp_path, _content((DEV_1, TEST_1, DEV_2, NAT_1, NAT_2), MAIN))
    change = {"SPEC-developer": "native"}
    _refused(path, lambda p: set_scenario(p, "main", change),
             "confirmed rows would be removed: SPEC-developer / WI-001; ask the user and add --remove-confirmed")
    _passed(set_scenario(path, "MAIN", change, remove_confirmed=True),
            "scenario 'main' is changed; removed rows: SPEC-developer / WI-001, SPEC-developer / WI-002")
    text = _read(path)
    assert DEV_1 not in text and DEV_2 not in text and NAT_1 in text and TEST_1 in text
    assert "| main | SPEC-developer | native |" in text and "| all | own | 4 | 7 | 10 |" in text


# AC-60
def test_ac_60_a_pair_keeps_a_row_and_preview_names_it(tmp_path):
    path = _file(tmp_path, _content(section=MAIN))
    change = {"SPEC-developer": "native"}
    _refused(path, lambda p: set_scenario(p, "main", change, remove_confirmed=True),
             "WI-001: SPEC-developer would have no row; first propose it with `effort set` as SPEC-developer+native",
             "WI-002: SPEC-developer would have no row; first propose it with `effort set` as SPEC-developer+native")
    before = path.read_bytes()
    _passed(set_scenario(path, "main", change, preview=True),
            "nothing is written; would remove: SPEC-developer / WI-001, SPEC-developer / WI-002 "
            "(confirmed: SPEC-developer / WI-001); would be missing: SPEC-developer+native / WI-001, "
            "SPEC-developer+native / WI-002")
    assert path.read_bytes() == before


# AC-60
def test_ac_60_shared_rows_stay_and_adding_needs_no_confirmation(tmp_path):
    path = _file(tmp_path, _content((DEV_1, TEST_1, DEV_2, AI_1, AI_2, NAT_1, NAT_2), [*MAIN, *AI]))
    _passed(set_scenario(path, "native", {"SPEC-developer": "native"}), "scenario 'native' is added")
    _passed(set_scenario(path, "ai", {"SPEC-developer": "native"}),
            "scenario 'ai' is changed; removed rows: SPEC-developer+ai / WI-001, SPEC-developer+ai / WI-002")
    text = _read(path)
    assert all(row in text for row in (DEV_1, TEST_1, DEV_2, NAT_1, NAT_2))


# AC-60
def test_ac_60_remove_takes_its_rows_and_its_own_cost(tmp_path):
    costs = [f"{COSTS[0]} main, ai |", f"{COSTS[1]} ai |"]
    path = _file(tmp_path, _content((DEV_1, TEST_1, DEV_2, AI_1, AI_2), [*MAIN, *AI], costs, cost_column=True))
    before = path.read_bytes()
    _passed(remove_scenario(path, "ai", preview=True),
            "nothing is written; would remove: SPEC-developer+ai / WI-001, SPEC-developer+ai / WI-002 "
            "(confirmed: none); would be missing: none; would remove costs: COST-002")
    assert path.read_bytes() == before
    _passed(remove_scenario(path, "ai"),
            "scenario 'ai' is removed; removed rows: SPEC-developer+ai / WI-001, SPEC-developer+ai / WI-002; "
            "removed costs: COST-002")
    text = _read(path)
    assert "| ai |" not in text and "COST-002" not in text and AI_1 not in text
    assert f"{COSTS[0]} main |" in text


# AC-60
def test_ac_60_promote_moves_the_rows_and_the_totals_follow(tmp_path):
    path = _file(tmp_path, _content((DEV_1, TEST_1, DEV_2, AI_1, AI_2), [*MAIN, *AI]))
    _passed(promote_scenario(path, "ai"), "scenario 'ai' is now the main one")
    text = _read(path)
    assert "\n".join([*AI, *MAIN]) in text
    assert "| all | own | 6 | 12 | 18 |" in text


# AC-60
def test_ac_60_the_cost_column_is_added_and_filled(tmp_path):
    content = _content(section=[*MAIN, *AI])
    path = _file(tmp_path, content)
    _passed(set_cost_scenarios(path, "COST-002", ["AI"]), "COST-002 belongs to: ai")
    head = "| ID | Cost | Kind | Release | Low | Likely | High | Source |"
    expected = content.replace(head, f"{head} Scenarios |").replace(
        "|---|---|---|---|---|---|---|---|\n", "|---|---|---|---|---|---|---|---|----|\n").replace(
        COSTS[0], f"{COSTS[0]}  |").replace(COSTS[1], f"{COSTS[1]} ai |")
    assert _read(path).partition("<!-- section: totals -->")[0] == expected.partition("<!-- section: totals -->")[0]
    _passed(set_cost_scenarios(path, "COST-002", ["ai", "main"]), "COST-002 belongs to all scenarios")
    assert f"{COSTS[1]}  |" in _read(path)


# AC-60
@pytest.mark.parametrize("call, message", [
    (lambda p: set_scenario(p, "a,b", {}), "a scenario name has 1 to 30 characters without '|' and ','"),
    (lambda p: set_scenario(p, "x", {"SPEC-nobody": "ai"}),
     "'SPEC-nobody' is not a SPEC- code of this project without an ending"),
    (lambda p: set_scenario(p, "x", {"SPEC-developer": "fast"}),
     "the mode of SPEC-developer must be one of without-ai | ai | native"),
    (lambda p: remove_scenario(p, "main"), "the main scenario cannot be removed; make another one the main one first"),
    (lambda p: remove_scenario(p, "x"), "there is no scenario 'x'"),
    (lambda p: promote_scenario(p, "x"), "there is no scenario 'x'"),
    (lambda p: set_cost_scenarios(p, "COST-009", []), "there is no cost COST-009"),
    (lambda p: set_cost_scenarios(p, "COST-001", ["x"]), "there is no scenario 'x'"),
])
def test_ac_60_refusals_write_nothing(tmp_path, call, message):
    _refused(_file(tmp_path, _content(section=MAIN)), call, message)


# AC-60
@pytest.mark.parametrize("call", [
    lambda p: remove_scenario(p, "ai"),
    lambda p: promote_scenario(p, "ai"),
    lambda p: set_cost_scenarios(p, "COST-001", []),
])
def test_ac_60_a_file_without_scenarios_is_refused(tmp_path, call):
    _refused(_file(tmp_path, _content()), call, "the estimate has no scenarios; add one with `scenario set`")


# AC-60
@pytest.mark.parametrize("status", ["approved", 'draft\ndigest: "abc"'])
@pytest.mark.parametrize("call", [
    lambda p: set_scenario(p, "x", {}),
    lambda p: remove_scenario(p, "ai"),
    lambda p: promote_scenario(p, "ai"),
    lambda p: set_cost_scenarios(p, "COST-001", ["ai"]),
])
def test_ac_60_approved_and_sent_files_are_refused(tmp_path, status, call):
    path = _file(tmp_path, _content(section=[*MAIN, *AI], status=status))
    _refused(path, call, "the estimate is approved or sent and is not changed")


# AC-60
def test_ac_60_a_totals_table_that_cannot_be_written_leaves_the_bytes(tmp_path):
    path = _file(tmp_path, _content(totals=False))
    before = path.read_bytes()
    results = set_scenario(path, "main", {})
    assert results and all(r.status is CheckStatus.FAILED and r.check_id == "estimate.scenario" for r in results)
    assert path.read_bytes() == before


# AC-60
def test_ac_60_a_crlf_file_stays_crlf(tmp_path):
    path = _file(tmp_path, _content().replace("\n", "\r\n"))
    for results in (set_scenario(path, "ai", {"SPEC-developer": "ai"}), set_cost_scenarios(path, "COST-001", ["ai"]),
                    promote_scenario(path, "ai")):
        assert [r.status for r in results] == [CheckStatus.PASSED]
    written = path.read_bytes()
    assert written.count(b"\n") == written.count(b"\r\n")
