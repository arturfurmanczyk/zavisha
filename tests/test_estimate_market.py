"""Observations of market rates (MR-AC-1) and the ranges computed from them (MR-AC-2 to 6)."""
from __future__ import annotations

import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from zavisha_core.estimate_market import (MARKET_REL, Market, add_observation, load_market,
                                          remove_observation, set_hours, set_shown)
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
