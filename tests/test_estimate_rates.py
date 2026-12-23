"""Rates per role: the file git must ignore, reading it, writing it, and never showing a rate."""
import os
import subprocess
from datetime import date
from decimal import Decimal

import pytest

from zavisha_core import estimate_rates
from zavisha_core.estimate_rates import RATES_REL, RateSet, load_rates, protected_path, set_rates
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.spec_engine import run_bounded

NOW = date(2026, 12, 23)
SECRET = "98173"  # the digits of every rate that must stay hidden
IGNORE = ".zavisha/estimate/\nexports/estimates/\n"
GOOD = f"""\
# a comment
sets:
  base-2026:
    date: 2026-12-01
    currency: PLN
    amounts: net
    rates:
      ROLE-001: "{SECRET}.50"
      ROLE-002: no data
      STK-001: 120.10
  other:
    date: "2026-11-01"
    currency: EUR
    amounts: gross
    rates: {{ROLE-001: 70}}
"""


@pytest.fixture(autouse=True)
def no_outer_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True,
                          encoding="utf-8").stdout


def _repo(tmp_path, ignore=IGNORE):
    root = tmp_path / "p"
    root.mkdir()
    _git(root, "init")
    if ignore is not None:
        (root / ".gitignore").write_bytes(ignore.encode("utf-8"))
    return root


def _rates_file(root, text=GOOD):
    path = root / RATES_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _link(link, target):
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        try:
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        except (ImportError, AttributeError, OSError):
            pytest.skip("links cannot be made here")


def _assert_refused(result):
    assert result.check_id == "estimate.git-ignored" and result.status is CheckStatus.FAILED
    assert "/zavisha:upgrade" in result.message


def _assert_not_written(root, run=run_bounded):
    results = set_rates(root, "base-2026", {"ROLE-001": SECRET}, NOW, currency="PLN", run=run)
    assert len(results) == 1
    _assert_refused(results[0])
    assert SECRET not in repr(results)
    assert not (root / ".zavisha").exists()
    return results[0]


# --- protected_path ----------------------------------------------------------------------------------

# AC-9
def test_ac_9_ignored_path_passes_and_rates_are_written(tmp_path):
    root = _repo(tmp_path)
    assert protected_path(root, RATES_REL).status is CheckStatus.PASSED
    assert protected_path(root, "exports/estimates").status is CheckStatus.PASSED
    results = set_rates(root, "base-2026", {"ROLE-001": SECRET}, NOW, currency="PLN")
    assert [r.status for r in results] == [CheckStatus.PASSED]
    assert (root / RATES_REL).is_file()
    assert _git(root, "status", "--porcelain", "--untracked-files=all").split() == ["??", ".gitignore"]


# AC-9
@pytest.mark.parametrize("ignore", [None, "", "*.txt\n", ".zavisha/estimate/*\n!.zavisha/estimate/rates.yml\n",
                                    ".zavisha/estimate/rates.yml/\n"])
def test_ac_9_not_ignored_is_refused_before_anything_is_written(tmp_path, ignore):
    assert "does not ignore" in _assert_not_written(_repo(tmp_path, ignore)).message


# AC-9
def test_ac_9_ignored_but_already_tracked_is_refused(tmp_path):
    root = _repo(tmp_path)
    path = _rates_file(root)
    before = path.read_bytes()
    _git(root, "add", "-f", RATES_REL)
    for rel in (RATES_REL, ".zavisha/estimate"):
        result = protected_path(root, rel)
        _assert_refused(result)
        assert "tracks" in result.message
    _assert_refused(set_rates(root, "base-2026", {"ROLE-003": "10"}, NOW)[0])
    assert path.read_bytes() == before


def test_file_tracked_in_another_case_is_refused(tmp_path):
    root = _repo(tmp_path)
    path = root / ".zavisha" / "estimate" / "RATES.yml"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"sets: {}\n")
    _git(root, "add", "-f", ".zavisha/estimate/RATES.yml")
    result = protected_path(root, RATES_REL)
    _assert_refused(result)
    assert "tracks" in result.message


# AC-9
def test_ac_9_no_repository_is_refused(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / ".gitignore").write_text(IGNORE, encoding="utf-8")
    assert "not in a git repository" in _assert_not_written(root).message


# AC-9
@pytest.mark.parametrize("error, reason", [(FileNotFoundError("git"), "not installed"),
                                           (subprocess.TimeoutExpired(["git"], 30), "timed out"),
                                           (PermissionError("git"), "could not run")])
@pytest.mark.parametrize("step", ["rev-parse", "ls-files", "check-ignore"])
def test_ac_9_git_missing_or_too_slow_is_refused(tmp_path, error, reason, step):
    def run(cmd, **kwargs):
        if step in cmd:
            raise error
        return run_bounded(cmd, **kwargs)

    assert reason in _assert_not_written(_repo(tmp_path), run).message


# AC-9
@pytest.mark.parametrize("step", ["rev-parse", "ls-files", "check-ignore"])
def test_ac_9_a_git_error_is_refused(tmp_path, step):
    def run(cmd, **kwargs):
        if step in cmd:
            return subprocess.CompletedProcess(cmd, 128, "", "fatal: broken")
        return run_bounded(cmd, **kwargs)

    _assert_not_written(_repo(tmp_path), run)


# AC-9
@pytest.mark.parametrize("target", ["outside", "p/knowledge"])
def test_ac_9_linked_folder_is_refused(tmp_path, target):
    root = _repo(tmp_path, ".zavisha/estimate\n.zavisha/estimate/\n")
    folder = tmp_path / target
    folder.mkdir()
    (root / ".zavisha").mkdir()
    _link(root / ".zavisha" / "estimate", folder)
    result = protected_path(root, RATES_REL)
    _assert_refused(result)
    assert "link" in result.message
    _assert_refused(set_rates(root, "base-2026", {"ROLE-001": SECRET}, NOW, currency="PLN")[0])
    assert list(folder.iterdir()) == []


# AC-9
@pytest.mark.parametrize("rel", ["../rates.yml", ".zavisha/../../rates.yml", "..\\rates.yml", "/rates.yml",
                                 "C:/rates.yml", "", "."])
def test_ac_9_path_outside_the_project_is_refused(tmp_path, rel):
    result = protected_path(_repo(tmp_path, "*\n"), rel)
    _assert_refused(result)
    assert "not inside the project" in result.message


# --- load_rates --------------------------------------------------------------------------------------

def test_load_reads_every_set(tmp_path):
    assert load_rates(tmp_path) == {}
    _rates_file(tmp_path)
    assert load_rates(tmp_path) == {
        "base-2026": RateSet("base-2026", date(2026, 12, 1), "PLN", "net",
                             {"ROLE-001": Decimal(f"{SECRET}.50"), "ROLE-002": None, "STK-001": Decimal("120.10")}),
        "other": RateSet("other", date(2026, 11, 1), "EUR", "gross", {"ROLE-001": Decimal(70)}),
    }


def _one_set(rates, head="date: 2026-12-01, currency: PLN, amounts: net", name="base"):
    return f"sets:\n  {name}: {{{head}, rates: {{{rates}}}}}\n"


@pytest.mark.parametrize("rate", [f"-{SECRET}", f'"-{SECRET}"', "0", '"0.00"', f"{SECRET}.5e+2", f'"{SECRET}e2"',
                                  f"{SECRET} PLN", f"[{SECRET}]", f"{{a: {SECRET}}}", "", ".inf", ".nan", "true",
                                  f"no data {SECRET}"])
def test_bad_rate_names_the_set_and_the_role_only(tmp_path, rate):
    path = _rates_file(tmp_path, _one_set(f"ROLE-007: {rate}"))
    result = load_rates(tmp_path)
    assert isinstance(result, CheckResult)
    assert result.check_id == "estimate.rates" and result.status is CheckStatus.ERROR
    assert "'base'" in result.message and "ROLE-007" in result.message
    assert result.location == f"{path}:2"
    assert SECRET not in repr(result)


@pytest.mark.parametrize("text, expected", [
    (_one_set(f"ROLE-001: {SECRET}, ROLE-001: 5"), "'base', rates has the key 'ROLE-001' more than once"),
    (_one_set(f"{SECRET}: ROLE-001"), "ROLE- or STK- id"),
    (_one_set(f"SRC-001: {SECRET}"), "ROLE- or STK- id"),
    (_one_set(f"ROLE-001: {SECRET}", name="Bad_Name"), "set name"),
    (_one_set(f"ROLE-001: {SECRET}", name="a" * 41), "set name"),
    (_one_set(f"ROLE-001: {SECRET}", head="date: 2026-13-01, currency: PLN, amounts: net"), "date"),
    (_one_set(f"ROLE-001: {SECRET}", head="date: 20261201, currency: PLN, amounts: net"), "date"),
    (_one_set(f"ROLE-001: {SECRET}", head="date: 2026-12-01, currency: pln, amounts: net"), "currency"),
    (_one_set(f"ROLE-001: {SECRET}", head=f"date: 2026-12-01, currency: PLN, amounts: {SECRET}"), "amounts"),
    (_one_set(f"ROLE-001: {SECRET}", head="date: 2026-12-01, amounts: net"), "no 'currency'"),
    (_one_set(f"ROLE-001: {SECRET}", head=f"date: 2026-12-01, currency: PLN, amounts: net, x{SECRET}: 1"), "keys are"),
    (f"sets:\n  base: {{}}\n  base: {{x: {SECRET}}}\n", "'base' more than once"),
    (f"sets: {SECRET}\n", "mapping"),
    (f"- {SECRET}\n", "mapping"),
    (f"rates: {SECRET}\n", "'sets'"),
    (f'sets: {{base: "{SECRET}\n', "YAML"),
    (f'sets: "\\UFFFFFFFF{SECRET}"\n', "YAML"),
])
def test_malformed_file_is_an_error_without_values(tmp_path, text, expected):
    _rates_file(tmp_path, text)
    result = load_rates(tmp_path)
    assert isinstance(result, CheckResult)
    assert result.check_id == "estimate.rates" and result.status is CheckStatus.ERROR
    assert expected in result.message
    assert SECRET not in repr(result)


def test_file_that_is_not_utf8_is_an_error(tmp_path):
    _rates_file(tmp_path).write_bytes(b"sets: \xff" + SECRET.encode("ascii"))
    result = load_rates(tmp_path)
    assert isinstance(result, CheckResult) and "UTF-8" in result.message
    assert SECRET not in repr(result)


# --- set_rates ---------------------------------------------------------------------------------------

def test_new_set_needs_a_currency_and_defaults_to_net(tmp_path):
    root = _repo(tmp_path)
    refused = set_rates(root, "base", {"ROLE-001": SECRET}, NOW)
    assert refused[0].status is CheckStatus.FAILED and "currency" in refused[0].message
    assert not (root / RATES_REL).exists()
    set_rates(root, "base", {"ROLE-001": f"{SECRET},50", "ROLE-002": "no data"}, NOW, currency="PLN")
    assert load_rates(root) == {
        "base": RateSet("base", NOW, "PLN", "net", {"ROLE-001": Decimal(f"{SECRET}.5"), "ROLE-002": None})}
    assert b"\r" not in (root / RATES_REL).read_bytes()


def test_change_keeps_the_other_sets(tmp_path):
    root = _repo(tmp_path)
    _rates_file(root)
    before = load_rates(root)
    results = set_rates(root, "base-2026", {"ROLE-001": "80", "ROLE-003": "90"}, NOW, amounts="gross")
    assert [r.status for r in results] == [CheckStatus.PASSED]
    assert "ROLE-001" in results[0].message and "ROLE-003" in results[0].message
    after = load_rates(root)
    assert after["other"] == before["other"]
    assert after["base-2026"] == RateSet("base-2026", NOW, "PLN", "gross", {
        "ROLE-001": Decimal(80), "ROLE-002": None, "STK-001": Decimal("120.1"), "ROLE-003": Decimal(90)})
    assert [p.name for p in (root / RATES_REL).parent.iterdir()] == ["rates.yml"]


def test_written_file_keeps_the_order_of_sets_keys_and_roles(tmp_path):
    root = _repo(tmp_path)
    path = _rates_file(root)
    set_rates(root, "base-2026", {"ROLE-003": "90"}, NOW)
    results = set_rates(root, "a-new", {"STK-001": "20", "ROLE-001": "10"}, NOW, currency="PLN")
    assert [r.status for r in results] == [CheckStatus.PASSED]
    saved = load_rates(root)
    assert list(saved) == ["base-2026", "other", "a-new"]  # a new set goes last
    assert list(saved["base-2026"].rates) == ["ROLE-001", "ROLE-002", "STK-001", "ROLE-003"]
    assert list(saved["a-new"].rates) == ["STK-001", "ROLE-001"]
    lines = path.read_text(encoding="utf-8").splitlines()
    keys = [line.strip().split(":")[0] for line in lines if line.startswith("    ") and line[4] != " "]
    assert keys == ["date", "currency", "amounts", "rates"] * 3


@pytest.mark.parametrize("values, options, named", [
    ({"ROLE-001": "80"}, {}, "ROLE-001"),
    ({"ROLE-001": "no data"}, {}, "ROLE-001"),
    ({"ROLE-003": "80"}, {"currency": "EUR"}, "currency"),
    ({}, {"amounts": "gross"}, "amounts"),
])
def test_used_set_cannot_change(tmp_path, values, options, named):
    root = _repo(tmp_path)
    path = _rates_file(root)
    results = set_rates(root, "base-2026", values, NOW, used_sets=frozenset({"base-2026"}), **options)
    assert [r.status for r in results] == [CheckStatus.FAILED]
    assert "make a new set" in results[0].message and named in results[0].message
    assert SECRET not in repr(results)
    assert path.read_bytes() == GOOD.encode("utf-8")


def test_used_set_accepts_missing_and_unknown_rates(tmp_path):
    root = _repo(tmp_path)
    _rates_file(root)
    values = {"ROLE-001": f"{SECRET}.5", "ROLE-002": "80", "ROLE-003": "90"}  # the first one is the same number
    results = set_rates(root, "base-2026", values, NOW, currency="PLN", used_sets=frozenset({"base-2026"}))
    assert [r.status for r in results] == [CheckStatus.PASSED]
    saved = load_rates(root)["base-2026"]
    assert saved.rates["ROLE-002"] == Decimal(80) and saved.rates["ROLE-003"] == Decimal(90)
    assert saved.date == date(2026, 12, 1)


def test_nothing_to_change_leaves_the_file_alone(tmp_path):
    root = _repo(tmp_path)
    path = _rates_file(root)
    assert set_rates(root, "base-2026", {"ROLE-002": "no data"}, NOW)[0].status is CheckStatus.PASSED
    assert path.read_bytes() == GOOD.encode("utf-8")


# --- a rate is never shown ---------------------------------------------------------------------------

# AC-9
@pytest.mark.parametrize("name, values, options", [
    ("base", {"ROLE-001": f"-{SECRET}", "ROLE-002": f"{SECRET}e2"}, {"currency": "PLN"}),
    ("base", {SECRET: "ROLE-001"}, {"currency": "PLN"}),
    ("base", {"ROLE-001": int(SECRET)}, {"currency": "PLN"}),
    ("base", {"ROLE-001": "1"}, {"currency": SECRET}),
    ("base", {"ROLE-001": "1"}, {"currency": "PLN", "amounts": SECRET}),
    (f"{SECRET}.50", {"ROLE-001": "1"}, {"currency": "PLN"}),
    ("base", {}, {"currency": "PLN"}),
])
def test_ac_9_refused_input_is_not_repeated(tmp_path, name, values, options):
    root = _repo(tmp_path)
    results = set_rates(root, name, values, NOW, **options)
    assert results and all(r.status is CheckStatus.FAILED for r in results)
    assert SECRET not in repr(results)
    assert not (root / ".zavisha").exists()


# AC-9
def test_ac_9_repr_messages_and_output_hide_the_rates(tmp_path, capfd, caplog):
    root = _repo(tmp_path)
    results = set_rates(root, "base", {"ROLE-001": SECRET}, NOW, currency="PLN")
    results += set_rates(root, "base", {"ROLE-001": f"{SECRET}.5"}, NOW)
    results += set_rates(root, "base", {"ROLE-001": f"{SECRET}.5"}, NOW)
    loaded = load_rates(root)
    assert loaded["base"].rates["ROLE-001"] == Decimal(f"{SECRET}.5")
    shown = [repr(results), repr(loaded), str(loaded["base"]), f"{loaded['base']}"]
    out, err = capfd.readouterr()
    assert all(SECRET not in text for text in (*shown, out, err, caplog.text))
    with pytest.raises(TypeError) as caught:
        hash(loaded["base"])
    assert SECRET not in str(caught.value)


# AC-9
def test_ac_9_failed_write_shows_no_rate_and_offers_no_draft_to_git(tmp_path, monkeypatch):
    root = _repo(tmp_path, f"{RATES_REL}\n")  # only the file itself is ignored
    seen = []

    def replace(source, target):
        assert SECRET in source.read_text(encoding="utf-8")
        seen.append(_git(root, "status", "--porcelain", "--untracked-files=all").split())
        raise PermissionError(f"in use: {SECRET}")

    monkeypatch.setattr(estimate_rates.os, "replace", replace)
    results = set_rates(root, "base", {"ROLE-001": SECRET}, NOW, currency="PLN")
    assert [r.status for r in results] == [CheckStatus.ERROR]
    assert SECRET not in repr(results)
    assert seen == [["??", ".gitignore"]]
    assert list((root / RATES_REL).parent.iterdir()) == []


def test_malformed_file_is_not_overwritten(tmp_path):
    root = _repo(tmp_path)
    path = _rates_file(root, _one_set(f"ROLE-001: -{SECRET}"))
    before = path.read_bytes()
    results = set_rates(root, "base", {"ROLE-001": "5"}, NOW, currency="PLN")
    assert [r.status for r in results] == [CheckStatus.ERROR]
    assert SECRET not in repr(results)
    assert path.read_bytes() == before


def test_used_set_that_is_gone_is_not_made_again(tmp_path):
    root = _repo(tmp_path)
    results = set_rates(root, "base-2026", {"ROLE-001": SECRET}, NOW, currency="PLN",
                        used_sets=frozenset({"base-2026"}))
    assert [r.status for r in results] == [CheckStatus.FAILED]
    assert "make a new set" in results[0].message and SECRET not in repr(results)
    assert not (root / RATES_REL).exists()


@pytest.mark.parametrize("text", ["", "# only a comment\n"])
def test_an_emptied_file_is_an_error_and_is_not_overwritten(tmp_path, text):
    root = _repo(tmp_path)
    path = _rates_file(root, text)
    assert load_rates(root).status is CheckStatus.ERROR
    results = set_rates(root, "base-2026", {"ROLE-001": SECRET}, NOW, currency="PLN")
    assert [r.status for r in results] == [CheckStatus.ERROR]
    assert path.read_bytes() == text.encode("utf-8")
