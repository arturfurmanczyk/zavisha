"""Taking market rates into a rate set (MR-AC-7, MR-AC-10, MR-AC-13)."""
from __future__ import annotations

import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

import zavisha_core.estimate_market_accept as accepting
from zavisha_core.estimate_market import (MARKET_CHECK, MARKET_REL, Market, Observation, Taken, load_market,
                                          save_market)
from zavisha_core.estimate_market_accept import accept_rates, taken_into
from zavisha_core.estimate_rates import RATES_REL, load_rates, set_rates
from zavisha_core.results import CheckResult, CheckStatus

REPO = Path(__file__).resolve().parents[1]
FAILED, PASSED, ERROR = CheckStatus.FAILED, CheckStatus.PASSED, CheckStatus.ERROR
SKIPPED = CheckStatus.SKIPPED
TODAY = date(2026, 12, 26)
DEV, ANALYST, TESTER = "SPEC-developer", "SPEC-analyst", "SPEC-tester"
SECRET = "98173"  # stands for every number and for every wrong value; no message may hold it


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


def _group(code: str = DEV, typicals: tuple[str, ...] = ("98173.1", "98173.2", "98173.4"), **changes: str) -> list:
    """The observations of one group: lowest 98173.1, typical 98173.2, highest 98173.4."""
    values = {"code": code, "kind": "client-price", "low": None, "high": None, "per": "hour", "currency": "PLN",
              "amounts": "net", "country": "PL", "source_type": "report", "published": "2026-06", "read": TODAY,
              "place": "table", **changes}
    return [Observation(id="", typical=Decimal(typical), publisher=f"Publisher {number}",
                        url=f"https://example.com/{number}", **values)
            for number, typical in enumerate(typicals, start=1)]


def _market(root: Path, *groups: list, **fields: object) -> None:
    seen = [observation for group in groups or (_group(),) for observation in group]
    numbered = tuple(Observation(**{**vars(o), "id": f"MR-{n:03d}"}) for n, o in enumerate(seen, start=1))
    results = save_market(root, Market(observations=numbered, **fields), "saved")
    assert results[0].status is PASSED, results


def _rates(root: Path, rates: str, name: str = "base", currency: str = "PLN", amounts: str = "net") -> None:
    path = root / RATES_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((f"sets:\n  {name}: {{date: 2026-12-01, currency: {currency}, amounts: {amounts}, "
                      f"rates: {{{rates}}}}}\n").encode("utf-8"))


def _none(_root: Path, _name: str, _values: dict[str, str]) -> list[CheckResult]:
    return []


def _accept(root: Path, *codes: str, name: str = "base", level: str = "typical", **options) -> list[CheckResult]:
    options = {"used_sets": frozenset(), "filled_in_later": _none, **options}
    results = accept_rates(root, name, level, list(codes) or [DEV], TODAY, **options)
    assert results and all(SECRET not in r.message for r in results), results
    return results


def _files(root: Path) -> tuple[bytes | None, bytes | None]:
    return tuple((root / rel).read_bytes() if (root / rel).exists() else None for rel in (MARKET_REL, RATES_REL))


def _refused(root: Path, *codes: str, says: str = "", status: CheckStatus = FAILED, **options) -> list[CheckResult]:
    before = _files(root)
    results = _accept(root, *codes, **options)
    assert {r.status for r in results} == {status}, results
    assert any(says in r.message for r in results), results
    assert _files(root) == before
    return results


def _set(root: Path, name: str = "base"):
    return load_rates(root)[name]


def _taken(root: Path) -> tuple[Taken, ...]:
    return load_market(root).taken


# --- what is taken ---------------------------------------------------------------------------------------

@pytest.mark.parametrize(("level", "rate"), [("lowest", "98173.1"), ("typical", "98173.2"), ("highest", "98173.4")])
def test_a_new_set_gets_the_rates_with_the_currency_and_amounts_of_the_group(root, level, rate):
    _market(root, _group(currency="EUR", amounts="gross"))
    (result,) = _accept(root, level=level)
    assert result.status is PASSED and DEV in result.message and "base" in result.message
    made = _set(root)
    assert (made.currency, made.amounts, made.date) == ("EUR", "gross", TODAY)
    assert made.rates == {DEV: Decimal(rate)}
    assert _taken(root) == (Taken("base", DEV, "client-price", level, TODAY),)


# MR-AC-7
def test_only_missing_and_unknown_rates_are_filled_in(root):
    _market(root, _group(), _group(ANALYST), _group(TESTER))
    _rates(root, f"{DEV}: 98173.77, {ANALYST}: no data")
    results = _accept(root, DEV, ANALYST, TESTER)
    assert [r.status for r in results] == [SKIPPED, PASSED]
    assert DEV in results[0].message and DEV not in results[1].message
    assert _set(root).rates == {DEV: Decimal("98173.77"), ANALYST: Decimal("98173.2"), TESTER: Decimal("98173.2")}
    assert [t.code for t in _taken(root)] == [ANALYST, TESTER]


# MR-AC-7
@pytest.mark.parametrize("own", ["", f", {DEV}+ai: no data"])
def test_a_code_with_a_mode_priced_by_the_own_rate_of_its_base_is_skipped(root, own):
    _market(root, _group(), _group(DEV + "+ai"))
    _rates(root, f"{DEV}: 98173.77{own}")
    before = _files(root)
    (result,) = _accept(root, DEV + "+ai")
    assert result.status is SKIPPED and DEV + "+ai" in result.message
    assert _files(root) == before


def test_a_code_with_a_mode_takes_the_group_of_its_base_and_says_so(root):
    _market(root)
    results = _accept(root, DEV + "+ai")
    assert _set(root).rates == {DEV + "+ai": Decimal("98173.2")}
    assert any(f"{DEV}+ai (from {DEV})" in r.message for r in results), results


@pytest.mark.parametrize("codes", [(DEV, DEV + "+ai"), (DEV + "+ai", DEV)])
def test_a_base_taken_together_with_its_mode_gives_one_rate(root, codes):
    _market(root)
    results = _accept(root, *codes)  # a copy would stay behind when the user corrects the rate of the base
    assert {r.status: DEV + "+ai" in r.message for r in results} == {SKIPPED: True, PASSED: False}
    assert _set(root).rates == {DEV: Decimal("98173.2")} and [t.code for t in _taken(root)] == [DEV]
    _market(root, _group(), _group(DEV + "+ai", ("98173.5", "98173.6", "98173.7")))
    _accept(root, *codes, name="own-group")
    assert _set(root, "own-group").rates == {DEV: Decimal("98173.2"), DEV + "+ai": Decimal("98173.6")}


# MR-AC-7
def test_a_group_without_data_is_not_taken_and_neither_are_the_others(root):
    _market(root, _group(), _group(ANALYST, ("98173.1", "98173.2")))
    (result,) = _refused(root, DEV, ANALYST, says="no data")
    assert ANALYST in result.message and DEV not in result.message
    _refused(root, TESTER, says=TESTER)  # no group at all


# --- currency, amounts, kind, country --------------------------------------------------------------------

# MR-AC-13
@pytest.mark.parametrize("fields", [{"currency": "EUR"}, {"amounts": "gross"}])
def test_an_existing_set_takes_only_its_own_currency_and_amounts(root, fields):
    _market(root, _group(**fields))
    _rates(root, f"{ANALYST}: 98173.77")
    _refused(root, says="net or gross")
    _market(root, _group(**fields), _group(typicals=("98173.5", "98173.6", "98173.7")))
    assert _accept(root)[0].status is PASSED
    made = _set(root)
    assert (made.currency, made.amounts, made.rates[DEV]) == ("PLN", "net", Decimal("98173.6"))


# MR-AC-13
@pytest.mark.parametrize("fields", [{"currency": "EUR"}, {"amounts": "gross"}])
def test_a_new_set_is_not_made_of_two_currencies_or_of_net_and_gross(root, fields):
    _market(root, _group(), _group(ANALYST, **fields))
    _refused(root, DEV, ANALYST, says="net or gross")
    _market(root, _group(), _group(**fields))
    _refused(root, DEV, says="net or gross")  # one code with two groups: the program does not choose
    _market(root, _group(), _group(typicals=("98173.1",), **fields))
    assert _accept(root)[0].status is PASSED  # a group without data cannot be meant


# MR-AC-13
def test_a_set_takes_rates_of_one_kind(root):
    _market(root, _group(), _group(ANALYST, kind="b2b"))
    _accept(root)
    _refused(root, ANALYST, kind="b2b", says="one kind")
    assert _accept(root, ANALYST, kind="b2b", name="other")[0].status is PASSED
    assert [(t.set_name, t.kind) for t in _taken(root)] == [("base", "client-price"), ("other", "b2b")]


def test_the_shown_country_counts_and_another_kind_must_be_named(root):
    german = _group(typicals=("98173.5", "98173.6", "98173.7"), country="DE")
    _market(root, _group(), german)
    _refused(root, says="country")  # two countries and none chosen
    _accept(root, country="DE", name="german")
    assert _set(root, "german").rates == {DEV: Decimal("98173.6")}
    _market(root, _group(kind="b2b"), _group(kind="b2b", country="DE"), shown_kind="b2b", shown_country="PL")
    _refused(root, says="--kind")
    assert _accept(root, kind="b2b")[0].status is PASSED


# --- sets that are protected -----------------------------------------------------------------------------

# MR-AC-7
def test_the_protection_cannot_be_forgotten(root):
    _market(root)
    for given in ({}, {"used_sets": frozenset()}, {"filled_in_later": _none}):
        with pytest.raises(TypeError):
            accept_rates(root, "base", "typical", [DEV], TODAY, **given)


# MR-AC-7
def test_a_used_set_keeps_its_date_and_is_not_made_again(root):
    _market(root, _group(), _group(ANALYST))
    _refused(root, used_sets={"base"}, says="restore")
    _rates(root, f"{DEV}: 98173.77, {ANALYST}: no data")
    _accept(root, ANALYST, used_sets={"base"})
    assert _set(root).date == date(2026, 12, 1) and _set(root).rates[DEV] == Decimal("98173.77")


# MR-AC-7
def test_the_refusals_of_a_closed_period_are_asked_for_with_the_new_rates_and_obeyed(root):
    _market(root, _group(), _group(ANALYST))
    _rates(root, f"{DEV}: 98173.77")
    asked = []

    def closed(where, name, values):
        asked.append((where, name, values))
        return [CheckResult("estimate.rates", FAILED, "a closed period already uses this set")]

    _refused(root, DEV, ANALYST, filled_in_later=closed, says="closed period")
    assert asked == [(root, "base", {ANALYST: "98173.2"})]


def _log(root: Path, rate_set: str, closed: bool) -> Path:
    from zavisha_core.artifact import parse_text
    from zavisha_core.estimate_digest import content_digest, set_meta
    from zavisha_core.work_log_edit import create_log
    from zavisha_core.work_log_spec import log_path

    (root / ".zavisha").mkdir(exist_ok=True)
    (root / ".zavisha" / "config.yml").write_bytes(b"language: en\n")
    create_log(root, "2026-11", REPO / "plugins" / "estimate" / "templates" / "work-log", TODAY, currency="PLN",
               owner="ROLE-001", pool="10")
    path = log_path(root, "2026-11")
    text = path.read_bytes().decode("utf-8").replace("| Rate set |  |", f"| Rate set | {rate_set} |")
    assert f"| {rate_set} |" in text
    if closed:
        text = set_meta(text, "status", "approved")
        text = set_meta(text, "digest", f'"{content_digest(parse_text(text, path))}"')
    path.write_bytes(text.encode("utf-8"))
    return path


# MR-AC-13
@pytest.mark.parametrize("closed", [True, False])
def test_a_set_of_a_work_log_takes_no_market_rate(root, closed):
    _market(root)
    _rates(root, f"{ANALYST}: 98173.77")
    path = _log(root, "base", closed)
    _refused(root, says="work log")
    assert _accept(root, name="other")[0].status is PASSED
    path.write_bytes(b"no frontmatter\n")
    _refused(root, name="third", status=ERROR)  # nobody can tell which set it names


# --- the two files ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("own", [True, False])
@pytest.mark.parametrize("how", ["result", "exception"])
def test_when_the_rates_cannot_be_written_the_record_goes_back(root, monkeypatch, how, own):
    _market(root)
    if own:
        _rates(root, f"{ANALYST}: 98173.77")
    recorded = []

    def broken(*_args, **_options):
        recorded.append(taken_into(load_market(root), "base"))
        if how == "exception":
            raise KeyboardInterrupt
        return [CheckResult("estimate.rates", ERROR, "the rates file cannot be written")]

    monkeypatch.setattr(accepting, "set_rates", broken)
    before = _files(root)
    if how == "exception":
        with pytest.raises(KeyboardInterrupt):
            _accept(root)
    else:
        assert [r.status for r in _accept(root)] == [ERROR]
    assert recorded == [True], "the record is written before the rates"
    assert _files(root) == before


# MR-AC-13
def test_the_record_stays_when_the_rates_may_have_been_written(root, monkeypatch):
    _market(root)
    real = accepting.set_rates

    def interrupted(*args, **options):
        real(*args, **options)
        raise KeyboardInterrupt

    monkeypatch.setattr(accepting, "set_rates", interrupted)
    with pytest.raises(KeyboardInterrupt):
        _accept(root)
    assert DEV in _set(root).rates and taken_into(load_market(root), "base")


def test_when_the_record_cannot_be_written_no_rate_is(root, monkeypatch):
    _market(root)
    monkeypatch.setattr(accepting, "save_market", lambda *_a, **_o: [CheckResult(MARKET_CHECK, ERROR, "no")])
    _refused(root, status=ERROR)


def test_a_repeated_take_after_a_crash_leaves_one_record(root):
    _market(root, taken=(Taken("base", DEV, "client-price", "lowest", TODAY),))
    _accept(root)
    assert _taken(root) == (Taken("base", DEV, "client-price", "typical", TODAY),)


# MR-AC-10
@pytest.mark.parametrize("ignored", ["market-rates.yml", "rates.yml"])
def test_both_files_must_be_ignored_by_git(root, ignored):
    _market(root)
    (root / ".gitignore").write_bytes(f".zavisha/estimate/{ignored}\n".encode())
    _refused(root, says="git does not ignore")


@pytest.mark.parametrize("rel", [MARKET_REL, RATES_REL])
def test_a_malformed_file_stops_everything(root, rel):
    _market(root)
    (root / rel).write_bytes(b"sets: [98173\n")
    _refused(root, status=ERROR)


@pytest.mark.parametrize("options", [
    {"name": "98173 zl"}, {"name": ""}, {"level": "98173"}, {"kind": "98173"}, {"country": "98173"},
])
def test_a_wrong_value_is_refused_and_not_repeated(root, options):
    _market(root)
    _refused(root, **options)


@pytest.mark.parametrize("code", ["98173", "SPEC-nobody98173", ""])
def test_a_wrong_code_is_named_by_its_place(root, code):
    _market(root)
    _refused(root, DEV, code, says="code 2")


# --- the mark on the set ---------------------------------------------------------------------------------

# MR-AC-13
def test_the_set_itself_is_marked_and_keeps_the_mark(root):
    _market(root, _group(), _group(ANALYST))
    _rates(root, f"{TESTER}: 98173.77")
    assert not _set(root).market
    _accept(root)
    assert _set(root).market
    results = set_rates(root, "base", {ANALYST: "98173.5"}, TODAY)
    assert [r.status for r in results] == [PASSED] and _set(root).market


# MR-AC-13
def test_a_marked_set_without_its_record_takes_no_market_rate(root):
    """Renamed, or the market file was made anew: nobody knows the kind of the rates it holds."""
    _market(root, _group(), _group(ANALYST))
    _accept(root)
    path = root / RATES_REL
    path.write_bytes(path.read_bytes().replace(b"base:", b"client:"))
    _refused(root, ANALYST, name="client", says="kind")


# MR-AC-13
def test_a_wrong_mark_is_a_malformed_file(root):
    _rates(root, f"{DEV}: 98173.77")
    path = root / RATES_REL
    path.write_bytes(path.read_bytes().replace(b"amounts: net", b"amounts: net, market: 98173"))
    result = load_rates(root)
    assert isinstance(result, CheckResult) and SECRET not in result.message
