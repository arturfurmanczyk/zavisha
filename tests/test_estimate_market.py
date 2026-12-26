"""Observations of market rates (MR-AC-1) and the ranges computed from them (MR-AC-2 to 6)."""
from __future__ import annotations

import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from zavisha_core.estimate_market import (MARKET_REL, Market, Observation, add_observation, group_for, groups,
                                          load_market,
                                          remove_observation, set_hours, set_shown, shown)
from zavisha_core.results import CheckResult, CheckStatus

FAILED, PASSED, ERROR = CheckStatus.FAILED, CheckStatus.PASSED, CheckStatus.ERROR
TODAY = date(2026, 12, 26)
DEV = "SPEC-developer"


@pytest.fixture(autouse=True)
def no_outer_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    project = tmp_path.resolve() / "p"
    project.mkdir()
    (project / ".gitignore").write_bytes(b".zavisha/estimate/\n")
    subprocess.run(["git", "-C", str(project), "init"], check=True, capture_output=True)
    return project


def _values(**changes: str | None) -> dict[str, str]:
    values = {"code": DEV, "kind": "client-price", "typical": "200", "per": "hour", "currency": "PLN",
              "amounts": "net", "country": "PL", "source_type": "report", "publisher": "Publisher A",
              "url": "https://example.com/a", "published": "2026-06", "place": "table of rates"}
    values.update(changes)
    return {key: value for key, value in values.items() if value is not None}


def _add(root: Path, today: date = TODAY, replace: bool = False, **changes: str | None) -> list[CheckResult]:
    return add_observation(root, _values(**changes), today, replace=replace)


def _ok(results: list[CheckResult]) -> None:
    assert results and all(r.status is PASSED for r in results), results


def _market(root: Path) -> Market:
    market = load_market(root)
    assert isinstance(market, Market), market
    return market


def _bytes(root: Path) -> bytes | None:
    path = root / MARKET_REL
    return path.read_bytes() if path.exists() else None


# --- observations ----------------------------------------------------------------------------------------

def test_without_a_file_the_market_is_empty(root):
    market = _market(root)
    assert market.observations == () and market.taken == ()
    assert market.hours_per_day is None and market.hours_per_month is None
    assert market.shown_kind == "client-price" and market.shown_country is None


# MR-AC-1
def test_an_observation_is_kept_with_its_source_and_the_day_it_was_read(root):
    _ok(_add(root, low="150", typical="200,50", high="250"))
    (seen,) = _market(root).observations
    assert seen.id == "MR-001" and seen.code == DEV and seen.kind == "client-price"
    assert (seen.low, seen.typical, seen.high) == (Decimal("150"), Decimal("200.50"), Decimal("250"))
    assert (seen.publisher, seen.url, seen.published, seen.place) == (
        "Publisher A", "https://example.com/a", "2026-06", "table of rates")
    assert seen.read == TODAY
    _ok(_add(root, publisher="Publisher B"))
    assert [o.id for o in _market(root).observations] == ["MR-001", "MR-002"]


# MR-AC-1
@pytest.mark.parametrize("changes", [
    {"publisher": None}, {"publisher": " "}, {"url": None}, {"url": "a report I saw"}, {"url": "ftp://example.com"},
    {"url": "S-001"},  # no such imported source
    {"kind": None}, {"kind": "salary"}, {"per": None}, {"per": "week"}, {"typical": None}, {"typical": "0"},
    {"typical": "-5"}, {"typical": "1e3"}, {"typical": "about 90"}, {"low": "300"}, {"high": "100"},
    {"currency": "zl"}, {"amounts": "both"}, {"country": "Poland"}, {"source_type": "guess"},
    {"published": None}, {"published": "last year"}, {"published": "2026-13"}, {"published": "2027-01-01"},
    {"place": None}, {"place": "x" * 201}, {"publisher": "=HYPERLINK(1)"}, {"publisher": "two\nlines"},
    {"publisher": "Publisher \uffff"},
    {"code": "SPEC-nobody"}, {"code": None},
])
def test_an_incomplete_or_wrong_observation_is_refused_and_the_file_stays(root, changes):
    _ok(_add(root, publisher="Publisher Z"))
    before = _bytes(root)
    results = _add(root, **changes)
    assert [r.status for r in results] == [FAILED] * len(results) and results, results
    assert _bytes(root) == before


# MR-AC-1
def test_a_refused_value_is_not_repeated(root):
    results = _add(root, typical="98173 zl", url="98173", publisher="P")
    assert all("98173" not in r.message for r in results), results


def test_an_imported_source_can_be_the_link(root):
    (root / "sources" / "S-001").mkdir(parents=True)
    (root / "sources" / "S-001" / "S-001.md").write_bytes(b"rates\n")
    _ok(_add(root, url="S-001"))


# MR-AC-5
def test_a_publisher_counts_once_in_a_group(root):
    _ok(_add(root))
    before = _bytes(root)
    (result,) = _add(root, publisher=" publisher  a ", typical="300")
    assert result.status is FAILED and "MR-001" in result.message and _bytes(root) == before
    _ok(_add(root, publisher="Publisher A", typical="300", replace=True))
    (seen,) = _market(root).observations
    assert seen.typical == Decimal("300") and seen.id == "MR-002"
    _ok(_add(root, publisher="Publisher A", kind="b2b"))  # another group
    assert len(_market(root).observations) == 2


def test_an_observation_is_removed_and_its_id_is_checked(root):
    _ok(_add(root))
    _ok(_add(root, publisher="Publisher B"))
    before = _bytes(root)
    assert [r.status for r in remove_observation(root, "MR-009")] == [FAILED]
    assert _bytes(root) == before
    _ok(remove_observation(root, "MR-001"))
    assert [o.id for o in _market(root).observations] == ["MR-002"]


def test_hours_and_the_shown_kind_and_country_are_kept(root):
    _ok(set_hours(root, "8", "168"))
    _ok(set_shown(root, "b2b", "DE"))
    _ok(_add(root))
    market = _market(root)
    assert (market.hours_per_day, market.hours_per_month) == (Decimal("8"), Decimal("168"))
    assert (market.shown_kind, market.shown_country) == ("b2b", "DE")
    before = _bytes(root)
    for results in (set_hours(root, "25", None), set_hours(root, None, "0"), set_shown(root, "salary", "PL"),
                    set_shown(root, "b2b", "Poland")):
        assert [r.status for r in results] == [FAILED]
    assert _bytes(root) == before


def test_nothing_is_written_when_git_does_not_ignore_the_file(root):
    (root / ".gitignore").write_bytes(b"")
    results = _add(root)
    assert [r.check_id for r in results] == ["estimate.git-ignored"] and results[0].status is FAILED
    assert _bytes(root) is None


@pytest.mark.parametrize("content", [
    "", "observations: 5\n", "surprise: 1\n", "observations:\n- id: MR-001\n", "{", "hours_per_day: '98173'\n",
])
def test_a_malformed_file_is_refused_and_not_overwritten(root, content):
    path = root / MARKET_REL
    path.parent.mkdir(parents=True)
    path.write_bytes(content.encode("utf-8"))
    found = load_market(root)
    assert isinstance(found, CheckResult) and found.status is ERROR and "98173" not in found.message
    assert [r.status for r in _add(root)] == [ERROR]
    assert path.read_bytes() == content.encode("utf-8")


# --- groups ----------------------------------------------------------------------------------------------

def _seen(number: int, **changes: object) -> Observation:
    values = {"id": f"MR-{number:03d}", "code": DEV, "kind": "client-price", "low": None, "typical": Decimal("100"),
              "high": None, "per": "hour", "currency": "PLN", "amounts": "net", "country": "PL",
              "source_type": "report", "publisher": f"Publisher {number}", "url": f"https://example.com/{number}",
              "published": "2026-06", "read": TODAY, "place": "table"}
    for name in ("low", "typical", "high"):
        if isinstance(changes.get(name), str):
            changes[name] = Decimal(changes[name])
    values.update(changes)
    return Observation(**values)


def _points(*typicals: str, **changes: object) -> list[Observation]:
    return [_seen(number, typical=typical, **changes) for number, typical in enumerate(typicals, start=1)]


def _groups(*observations: Observation, day: str | None = None, month: str | None = None) -> list:
    market = Market(observations=tuple(observations), hours_per_day=Decimal(day) if day else None,
                    hours_per_month=Decimal(month) if month else None)
    return groups(market, TODAY)


def _one(*observations: Observation, **hours: str):
    (found,) = _groups(*observations, **hours)
    return found


def _numbers(group) -> tuple:
    return group.lowest, group.typical, group.highest, group.mean


def _d(*texts: str) -> tuple[Decimal, ...]:
    return tuple(Decimal(text) for text in texts)


# MR-AC-4
@pytest.mark.parametrize(("typicals", "expected"), [
    (("300", "100", "150"), ("100", "150", "300", "183.33")),
    (("400", "100", "200", "150"), ("100", "175", "400", "212.50")),
    (("100", "100.01", "200", "300"), ("100", "150.01", "300", "175.00")),  # half up, not to even
    (("10.01", "10.02", "10.02", "10.03", "10.04", "10.06"), ("10.01", "10.03", "10.06", "10.03")),
])
def test_lowest_median_mean_and_highest(typicals, expected):
    assert _numbers(_one(*_points(*typicals))) == _d(*expected)


# MR-AC-4
def test_bounds_widen_the_range_and_the_middle_stands_for_a_missing_typical_rate():
    found = _one(_seen(1, low="80", typical="100", high="500"), _seen(2, typical=None, low="100", high="200"),
                 _seen(3, typical="200"), _seen(4, typical=None, low="50"))
    assert _numbers(found) == _d("50", "150", "500", "150.00")
    assert found.publishers == 3 and len(found.used) == 4
    assert any("MR-002" in remark and "middle" in remark for remark in found.remarks), found.remarks


# MR-AC-5
def test_fewer_than_three_publishers_with_a_point_give_no_data():
    found = _one(*_points("100", "200"), _seen(3, typical=None, high="900"))
    assert _numbers(found) == (None, None, None, None)
    assert found.publishers == 2 and len(found.used) == 3


# MR-AC-2
@pytest.mark.parametrize("change", [
    {"code": "SPEC-analyst"}, {"code": "SPEC-developer+ai"}, {"kind": "b2b"}, {"currency": "EUR"},
    {"amounts": "gross"}, {"country": "DE"},
])
def test_nothing_is_combined_across_groups(change):
    found = _groups(*_points("100", "200"), _seen(3, typical="900", **change))
    assert len(found) == 2 and all(_numbers(g) == (None, None, None, None) for g in found)


# MR-AC-3
def test_days_and_months_count_only_with_the_given_hours():
    seen = [_seen(1, typical="100"), _seen(2, typical="1000", per="day"), _seen(3, typical="20000", per="month")]
    found = _one(*seen)
    assert _numbers(found) == (None, None, None, None) and found.publishers == 1
    assert [(o.id, "not comparable" in why) for o, why in found.unused] == [("MR-002", True), ("MR-003", True)]
    found = _one(*seen, day="7", month="168")
    assert _numbers(found) == _d("100", "119.05", "142.86", "120.64") and not found.unused


# MR-AC-6
@pytest.mark.parametrize(("published", "counted", "remark"), [
    ("2026-06-01", True, False), ("2025-12-26", True, False), ("2025-12-25", True, True),
    ("2023-12-26", True, True), ("2023-12-25", False, False), ("2023-11", False, False), ("2022", False, False),
    ("unknown", True, True),
])
def test_old_and_undated_observations(published, counted, remark):
    found = _one(*_points("100", "200"), _seen(3, typical="300", published=published))
    assert (found.typical is not None) is counted
    assert any(text.startswith("MR-003") for text in found.remarks) is remark, found.remarks
    assert [o.id for o, why in found.unused if "36 months" in why] == ([] if counted else ["MR-003"])


# MR-AC-6
def test_the_oldest_date_is_the_one_of_the_counted_observations():
    found = _one(_seen(1, published="2026-02"), _seen(2, published="2025-03-04"), _seen(3, published="unknown"),
                 _seen(4, published="2020"))
    assert found.oldest == "2025-03-04"


def test_a_code_with_a_mode_and_no_group_uses_the_group_of_its_base():
    found = _groups(*_points("100", "200", "300"), _seen(4, code="SPEC-analyst+ai"))
    where = {"kind": "client-price", "currency": "PLN", "amounts": "net", "country": "PL"}
    assert group_for(found, DEV + "+ai", **where).code == DEV
    assert group_for(found, DEV, **where).typical == Decimal("200")
    assert group_for(found, "SPEC-analyst+ai", **where).typical is None  # its own group, without data
    assert group_for(found, "SPEC-analyst", **where) is None
    assert group_for(found, DEV, **{**where, "amounts": "gross"}) is None


def test_the_country_of_the_amounts_is_the_chosen_one_or_the_only_one():
    assert shown(Market()) == ("client-price", None)
    assert shown(Market(observations=(_seen(1),))) == ("client-price", "PL")
    two = (_seen(1), _seen(2, country="DE"))
    assert shown(Market(observations=two)) == ("client-price", None)
    assert shown(Market(observations=two, shown_kind="b2b", shown_country="DE")) == ("b2b", "DE")


# MR-AC-1
@pytest.mark.parametrize("changes", [{"typical": "1" + "0" * 30}, {"typical": "1000000000.01"},
                                     {"typical": "9" * 29, "per": "day"}])
def test_a_number_too_large_to_be_a_rate_is_refused(root, changes):
    results = _add(root, **changes)
    assert [r.status for r in results] == [CheckStatus.FAILED] and "typical" in results[0].message
    assert _bytes(root) is None


# MR-AC-5
@pytest.mark.parametrize("twin", ["Hays\u200b", "Ha\u00adys", "\u2060Hays"])
def test_an_invisible_character_makes_no_second_publisher(root, twin):
    _ok(_add(root, publisher="Hays"))
    before = _bytes(root)
    results = _add(root, publisher=twin)
    assert [r.status for r in results] == [CheckStatus.FAILED] and "MR-001" in results[0].message
    assert _bytes(root) == before
