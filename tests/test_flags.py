from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest

from zavisha_core import flags
from zavisha_core.knowledge_checks import check_unique_ids
from zavisha_core.results import CheckStatus

NOW = date(2026, 12, 22)
FOUND_BY = "interview-transcript: knowledge/analysis/interviews/INT-002-transcript.md"


def _add(root, area="law", fact="Form collects PESEL", source="INT-002@00:14:20"):
    return flags.add(root, area, fact, source, FOUND_BY, [], NOW)


def test_load_without_file_is_none(tmp_path): assert flags.load(tmp_path) is None

def test_add_creates_register_and_lists_it_in_index(tmp_path):
    fid, res = _add(tmp_path)
    assert fid == "FLAG-001" and res.status is CheckStatus.PASSED
    assert flags.load(tmp_path).flags[0].status == "open"
    assert "analysis/flags.md" in (tmp_path / "knowledge/index.md").read_text(encoding="utf-8")

def test_same_area_and_source_returns_existing(tmp_path):
    assert _add(tmp_path)[0] == _add(tmp_path, fact="PESEL again")[0] == "FLAG-001"

def test_add_rejects_unknown_area_and_empty_source(tmp_path):
    assert _add(tmp_path, area="ethics")[1].status is CheckStatus.FAILED
    assert _add(tmp_path, source=" ")[1].status is CheckStatus.FAILED

# RF-2
def test_pipe_newline_and_polish_survive(tmp_path):
    _add(tmp_path, fact="Zgoda | odmowa\ndecide później")
    assert flags.load(tmp_path).flags[0].fact == "Zgoda | odmowa decide później"

# RF-1
def test_parallel_adds_keep_both_rows(tmp_path):
    _add(tmp_path)
    with ThreadPoolExecutor(8) as ex:
        ids = list(ex.map(lambda i: _add(tmp_path, source=f"S-001#page-{i}")[0], range(1, 9)))
    assert len(set(ids)) == 8 and len(flags.load(tmp_path).flags) == 9

def test_malformed_row_raises(tmp_path):
    _add(tmp_path); p = flags.register_path(tmp_path)
    p.write_text(p.read_text(encoding="utf-8").replace("| law |", "| ", 1), encoding="utf-8")
    with pytest.raises(flags.RegisterError): flags.load(tmp_path)

def test_decide_keeps_history_and_reopen_adds_to_it(tmp_path):
    fid, _ = _add(tmp_path)
    assert flags.decide(tmp_path, fid, "accepted", "product owner", "low volume", "", NOW).status is CheckStatus.PASSED
    assert flags.reopen(tmp_path, fid, "S-004#page-3", "volume grew", NOW).status is CheckStatus.PASSED
    reg = flags.load(tmp_path)
    assert reg.flags[0].status == "open"
    assert [d.status for d in reg.decisions] == ["accepted", "open"]

@pytest.mark.parametrize("status,by,reason,evidence", [
    ("accepted", "", "r", ""), ("accepted", "owner", " ", ""), ("addressed", "owner", "r", ""),
    ("addressed", "owner", "r", "REQ-999"), ("handed-over", "owner", "r", ""), ("open", "owner", "r", "")])
def test_decide_refuses_incomplete(tmp_path, status, by, reason, evidence):
    fid, _ = _add(tmp_path)
    assert flags.decide(tmp_path, fid, status, by, reason, evidence, NOW).status is CheckStatus.FAILED
    assert flags.load(tmp_path).decisions == []

def _look(root, stage, material, result):
    return flags.looked(root, "20261222-x", stage, material, {"law": result}, NOW)

def test_coverage_rules(tmp_path):
    cov = lambda: flags.coverage(flags.load(tmp_path), "20261222-x")["law"]
    _look(tmp_path, "explore", ["change.md"], "cannot tell"); assert cov() == "cannot tell"
    _look(tmp_path, "specify", ["change.md"], "nothing seen"); assert cov() == "cannot tell"   # same material
    _look(tmp_path, "review", ["code diff"], "nothing seen"); assert cov() == "cannot tell"    # code review alone
    _look(tmp_path, "specify", ["change.md", "S-004"], "nothing seen"); assert cov() == "looked"
    assert flags.coverage(flags.load(tmp_path), "20261222-x")["money"] == "missing"

def test_flag_result_clears_cannot_tell_and_must_match_area(tmp_path):
    fid, _ = _add(tmp_path)
    _look(tmp_path, "explore", ["change.md"], "cannot tell")
    assert _look(tmp_path, "specify", ["change.md"], fid).status is CheckStatus.PASSED
    assert flags.coverage(flags.load(tmp_path), "20261222-x")["law"] == "looked"
    assert flags.looked(tmp_path, "20261222-x", "specify", ["m"], {"money": fid}, NOW).status is CheckStatus.FAILED

def test_ids_in_decisions_and_coverage_are_references(tmp_path):
    fid, _ = _add(tmp_path)
    flags.decide(tmp_path, fid, "accepted", "owner", "r", "", NOW)
    assert [r.status for r in check_unique_ids(tmp_path / "knowledge")] == [CheckStatus.PASSED]


def test_unlink_removes_change_and_records_decision(tmp_path):
    fid, _ = flags.add(tmp_path, "law", "Form collects PESEL", "INT-002@00:14:20", FOUND_BY, ["CH-1", "CH-2"], NOW)
    res = flags.unlink(tmp_path, fid, "CH-1", "analyst", "change dropped", NOW)
    assert res.status is CheckStatus.PASSED
    reg = flags.load(tmp_path)
    assert reg.flags[0].changes == ("CH-2",) and reg.flags[0].status == "open"
    assert [(d.status, d.evidence) for d in reg.decisions] == [("unlinked", "CH-1")]
    assert flags.unlink(tmp_path, fid, "CH-1", "analyst", "again", NOW).status is CheckStatus.FAILED


def test_add_new_flag_message_names_id_and_area(tmp_path):
    fid, res = _add(tmp_path, area="money")
    assert fid in res.message and "money" in res.message


def test_link_twice_adds_nothing(tmp_path):
    fid, _ = _add(tmp_path)
    assert flags.link(tmp_path, fid, "CH-1", NOW).status is CheckStatus.PASSED
    assert flags.link(tmp_path, fid, "CH-1", NOW).status is CheckStatus.PASSED
    assert flags.load(tmp_path).flags[0].changes == ("CH-1",)


def test_another_fact_from_the_same_source_is_not_dropped_silently(tmp_path):
    now = date(2026, 12, 22)
    first, _ = flags.add(tmp_path, "law", "Form collects PESEL", "S-001#page-1", "x: y", [], now)
    again, same = flags.add(tmp_path, "law", "Form collects PESEL", "S-001#page-1", "x: y", [], now)
    other, res = flags.add(tmp_path, "law", "A machine rejects people", "S-001#page-1", "x: y", [], now)
    assert first == again == other and "not recorded" not in same.message
    assert "not recorded" in res.message and "Form collects PESEL" in res.message


def test_a_dash_is_not_a_reason_or_a_role(tmp_path):
    now = date(2026, 12, 22)
    fid, _ = flags.add(tmp_path, "law", "Form collects PESEL", "S-001#page-1", "x: y", [], now)
    for by, reason in (("-", "low volume"), ("product owner", " - ")):
        assert flags.decide(tmp_path, fid, "accepted", by, reason, "", now).status is CheckStatus.FAILED
