from __future__ import annotations

from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_calc import hour_totals, widest, write_totals
from zavisha_core.estimate_checks import check_estimate_artifact
from zavisha_core.estimate_spec import load_estimate
from zavisha_core.estimate_tables import edit_row, replace_rows, write_text
from zavisha_core.results import CheckStatus

ITEMS = ["| WI-001 | Order form | build | first | REQ-001 | S-001 |",
         "| WI-002 | Workshops | business-time | later | REQ-001 | S-001 |",
         "| WI-003 | Upkeep | maintenance | first | scope | S-001 |"]
EFFORT = ["| ROLE-001 | WI-001 | 4 / 8 / 12 | depends on form size |  | proposed |  |",
          "| ROLE-002 | WI-001 | 1 / 2 / 3 | depends on review depth | 1,5 / 2 / 3 | confirmed | ROLE-003 |",
          "| ROLE-001 | WI-002 | 2 / 4 / 6 | depends on attendance |  | proposed |  |",
          "| ROLE-001 | WI-003 | 1 / 1 / 2 | depends on change rate |  | proposed |  |"]
COSTS = ["| COST-001 | Licence | yearly | first | 10 | 20 | 30 | vendor price page |",
         "| COST-002 | Hosting | yearly | first | no data (Q-001) | no data | no data | not quoted yet |"]


def _text(effort=EFFORT, status: str = "draft", costs=COSTS) -> str:
    def table(section: str, header: str, rows: list[str]) -> str:
        separator = "|" + "---|" * (header.count("|") - 1)
        return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])

    return f"---\nartifact: estimate\nstatus: {status}\ninputs: []\n---\n" + "".join([
        table("work-items", "| ID | Work item | Kind | Release | Covers | Source |", ITEMS),
        table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |", list(effort)),
        table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source |", list(costs)),
        table("totals", "| Scope | Hours | Low | Likely | High |", ["| <scope> | <hours> |  |  |  |"]),
        "\nafter the table\n",
    ])


def _file(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "knowledge" / "estimates" / "demo" / "estimate-r1.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _check(tmp_path: Path, path: Path):
    results = check_estimate_artifact(parse_artifact(path), tmp_path, "en")
    return [r for r in results if r.check_id == "estimate.totals"]


# AC-7
def test_hour_totals_has_nine_rows_in_order(tmp_path):
    rows = hour_totals(load_estimate(_file(tmp_path, _text())))
    assert [(s, h, v.text()) for s, h, v in rows] == [
        ("first", "own", "5.5 / 10 / 15"), ("first", "business", "0 / 0 / 0"), ("first", "yearly", "1 / 1 / 2"),
        ("later", "own", "0 / 0 / 0"), ("later", "business", "2 / 4 / 6"), ("later", "yearly", "0 / 0 / 0"),
        ("all", "own", "5.5 / 10 / 15"), ("all", "business", "2 / 4 / 6"), ("all", "yearly", "1 / 1 / 2")]


# AC-7
def test_unreadable_hours_raise_and_skip_the_check(tmp_path):
    bad = EFFORT[0].replace("4 / 8 / 12", "about 8")
    path = _file(tmp_path, _text([bad, *EFFORT[1:]]))
    with pytest.raises(ValueError, match="ROLE-001 / WI-001"):
        hour_totals(load_estimate(path))
    assert [r.status for r in _check(tmp_path, path)] == [CheckStatus.SKIPPED]
    before = path.read_bytes()
    assert [r.status for r in write_totals(path)] == [CheckStatus.FAILED]
    assert path.read_bytes() == before


# AC-7
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_write_totals_then_check_passes(tmp_path, newline):
    text = _text().replace("\n", newline)
    path = _file(tmp_path, text)
    assert [r.status for r in write_totals(path)] == [CheckStatus.PASSED]
    written = path.read_bytes().decode("utf-8")
    head, tail = text.split("| <scope> | <hours> |  |  |  |")
    assert written.startswith(head) and written.endswith(tail)
    assert f"| first | own | 5.5 | 10 | 15 |{newline}" in written
    assert [r.status for r in _check(tmp_path, path)] == [CheckStatus.PASSED]


# AC-7
def test_changed_total_fails_and_names_the_row(tmp_path):
    path = _file(tmp_path, _text())
    write_totals(path)
    text = path.read_bytes().decode("utf-8")
    path.write_bytes(text.replace("| later | business | 2 | 4 | 6 |", "| later | business | 2 | 5 | 6 |")
                     .encode("utf-8"))
    results = _check(tmp_path, path)
    assert [r.status for r in results] == [CheckStatus.FAILED]
    assert "later / business" in results[0].message and "estimate.py totals" in results[0].message


# AC-7
def test_approved_file_is_not_changed(tmp_path):
    path = _file(tmp_path, _text(status="approved"))
    before = path.read_bytes()
    results = write_totals(path)
    assert [(r.check_id, r.status) for r in results] == [("estimate.frozen", CheckStatus.FAILED)]
    assert path.read_bytes() == before


# AC-7
def test_widest_lists_no_data_first_then_by_share(tmp_path):
    est = load_estimate(_file(tmp_path, _text()))
    found = widest(est)
    assert found == [("COST-002", "not quoted yet"), ("COST-001", "vendor price page"),
                     ("WI-001", "depends on form size"), ("WI-002", "depends on attendance"),
                     ("WI-003", "depends on change rate")]
    assert widest(est, 2) == found[:2]


# AC-7
def test_widest_takes_the_reason_of_the_row_with_the_largest_spread(tmp_path):
    # The second row has the larger hours (low + high) but the smaller spread.
    large = "| ROLE-002 | WI-001 | 20 / 21 / 22 | depends on review depth |  | proposed |  |"
    est = load_estimate(_file(tmp_path, _text([EFFORT[0], large, *EFFORT[2:]])))
    assert dict(widest(est))["WI-001"] == "depends on form size"


# AC-7
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_replace_rows_removes_every_old_body_row(newline):
    head = "<!-- section: totals -->\n\n| Scope | Low |\n|---|---|\n".replace("\n", newline)
    old = "| old-1 | 1 |\n| old-2 | 2 |\n".replace("\n", newline)
    tail = "\nafter the table\n".replace("\n", newline)
    changed = replace_rows(head + old + tail, "totals", [{"Scope": "new", "Low": "3"}])
    assert changed == head + f"| new | 3 |{newline}" + tail


# AC-7
def test_edit_row_changes_only_the_named_cell(tmp_path):
    text = _text().replace("\n", "\r\n")
    line = text.splitlines().index(COSTS[0]) + 1
    changed = edit_row(text, "other-costs", line, {"Source": "a|b\nc"})
    assert changed == text.replace("vendor price page", "a\\|b c")
    path = _file(tmp_path, text)
    write_text(path, changed)
    assert path.read_bytes() == changed.encode("utf-8")


# AC-7
@pytest.mark.parametrize("call", [
    lambda t: replace_rows(t, "missing", []),
    lambda t: replace_rows("<!-- section: totals -->\ntext\n", "totals", []),
    lambda t: replace_rows(t, "totals", [{"Nope": "1"}]),
    lambda t: edit_row(t, "totals", 1, {"Low": "1"}),
])
def test_wrong_section_table_column_or_line_raises(call):
    with pytest.raises(ValueError):
        call(_text())


# AC-7: hours and prices have separate sums, equal shares go by id, a share of 0 is left out
def test_widest_shares_are_per_unit_with_ties_by_id(tmp_path):
    effort = ["| ROLE-001 | WI-003 | 5 / 10 / 15 | third |  | proposed |  |",
              "| ROLE-001 | WI-001 | 5 / 10 / 15 | first |  | proposed |  |",
              "| ROLE-001 | WI-002 | 20 / 20 / 20 | no spread |  | proposed |  |"]
    costs = ["| COST-001 | Licence | yearly | first | 900 | 1000 | 1100 | price page |"]
    est = load_estimate(_file(tmp_path, _text(effort, costs=costs)))
    # shares: WI 10/40 = 0.25 each, COST 200/1000 = 0.2; with one common sum the cost would come first
    assert widest(est) == [("WI-001", "first"), ("WI-003", "third"), ("COST-001", "price page")]


# AC-7
def test_widest_of_zero_hours_is_empty(tmp_path):
    effort = ["| ROLE-001 | WI-001 | 0 / 0 / 0 | nothing to do |  | proposed |  |"]
    assert widest(load_estimate(_file(tmp_path, _text(effort, costs=[])))) == []


# AC-7
@pytest.mark.parametrize("old, new, word", [
    ("| later | own | 0 | 0 | 0 |\n", "", "has no row"),
    ("| later | own | 0 | 0 | 0 |\n", "| later | own | 0 | 0 | 0 |\n" * 2, "more than one row"),
    ("| later | own | 0 | 0 | 0 |\n", "| later | own | 0 | 0 | 0 |\n| never | own | 0 | 0 | 0 |\n", "not a row"),
    ("| first | own | 5.5 | 10 | 15 |\n| first | business | 0 | 0 | 0 |\n",
     "| first | business | 0 | 0 | 0 |\n| first | own | 5.5 | 10 | 15 |\n", "out of order"),
])
def test_wrong_rows_of_the_totals_table_fail(tmp_path, old, new, word):
    path = _file(tmp_path, _text())
    write_totals(path)
    text = path.read_bytes().decode("utf-8")
    assert text.count(old) == 1
    path.write_bytes(text.replace(old, new).encode("utf-8"))
    results = _check(tmp_path, path)
    assert [r.status for r in results] == [CheckStatus.FAILED] and word in results[0].message
