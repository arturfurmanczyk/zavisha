"""The computed block of an offer and `refresh` (B3). All names, rates and amounts are made up."""
import datetime as dt
import re
import subprocess
from dataclasses import replace

import pytest

from test_offer_price import build, private, rate_set
from zavisha_core.estimate_rates import set_rates
from zavisha_core.offer_computed import block_differs, price_block, refresh
from zavisha_core.offer_private import load_private, new_private, private_path, save_private, seal
from zavisha_core.offer_spec import load_offer, source_estimate
from zavisha_core.results import CheckStatus

COSTS = (("COST-001", "one-off", 5, 6, 7), ("COST-002", "yearly", 71, 83, 97))
TREATMENTS = (("COST-001", "included", "1"), ("COST-002", "passed-on"))


def fixed(root, **kwargs):
    kwargs = {"items": (("WI-001", "build"), ("WI-002", "maintenance")),
              "effort": (("SPEC-developer", "WI-001", "7 / 7 / 7"), ("SPEC-developer", "WI-002", "3 / 3 / 3")),
              "stages": (("1", "once"), ("2", "yearly")), "results": (("1", "WI-001"), ("2", "WI-002")),
              "costs": COSTS, "treatments": TREATMENTS, **kwargs}
    return build(root, **kwargs)


def hourly(root, **kwargs):
    return fixed(root, settlement="time-and-material", treatments=(("COST-001", "internal"),
                                                                  ("COST-002", "passed-on")), **kwargs)


def _block(content: str) -> str:
    return content.split("<!-- computed -->")[1].split("<!-- /computed -->")[0]


# OFF-AC-10
def test_block_of_a_fixed_price(tmp_path):
    offer, est = fixed(tmp_path)
    block = price_block(offer, est, "en")
    assert "| Stage | Price |" in block
    for name in ("{{price.stage.1}}", "{{price.stage.2}}", "{{price.once}}", "{{price.yearly}}",
                 "{{cost.COST-002}}", "Stage name 1", "Cost COST-002"):
        assert name in block
    assert "Cost COST-001" not in block  # included: nothing about this cost
    assert "SPEC-" not in block and "developer" not in block
    assert "Cena" in price_block(offer, est, "pl")


def test_block_of_one_off_work_only_has_no_yearly_table(tmp_path):
    offer, est = build(tmp_path)
    assert "price.yearly" not in price_block(offer, est, "en")


# OFF-AC-4
def test_block_of_hours_worked(tmp_path):
    offer, est = hourly(tmp_path, effort=(("SPEC-developer", "WI-001", "11 / 13 / 17"),
                                          ("SPEC-developer", "WI-002", "2 / 3 / 4")))
    block = price_block(offer, est, "en")
    assert "| developer | {{rate.SPEC-developer}} | 11 | 17 | {{from.SPEC-developer}} | {{to.SPEC-developer}} |" \
        in block
    assert "{{from.yearly.SPEC-developer}} | {{to.yearly.SPEC-developer}}" in block
    assert "Hours really worked are billed." in block
    assert "13" not in block and "price.stage" not in block  # the likely hours stay private


def test_a_mode_is_named_only_when_the_offer_speaks_of_ai(tmp_path):
    effort = (("SPEC-developer+ai", "WI-001", "1 / 1 / 1"), ("SPEC-developer+ai", "WI-002", "1 / 1 / 1"))
    offer, est = hourly(tmp_path, effort=effort, context={"AI": "no"})
    assert "AI" not in price_block(offer, est, "en")
    offer, est = hourly(tmp_path, effort=effort, context={"AI": "yes"})
    assert "with AI's help" in price_block(offer, est, "en")


@pytest.mark.parametrize("make", [fixed, hourly])
def test_the_block_holds_no_digit_of_an_amount(tmp_path, make):
    offer, est = make(tmp_path)
    for lang in ("en", "pl"):
        bare = re.sub(r"\{\{[^}]*\}\}|Stage name \d|COST-\d+|(?:Stage|Etap) \d", "", price_block(offer, est, lang))
        assert set(re.findall(r"\d+", bare)) <= ({"7", "3"} if make is hourly else set())  # hours only


# --- refresh ------------------------------------------------------------------------------------------

def project(tmp_path, monkeypatch, make=fixed, reserve="15", **kwargs):
    """A git project with an offer, a private file with its settings and the client's rates."""
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text(".zavisha/estimate/\n", encoding="utf-8")
    offer, _ = make(tmp_path, **kwargs)
    set_rates(tmp_path, "client", {"SPEC-developer": "131"}, dt.date(2027, 1, 1), "PLN")
    settings = private(reserve=reserve).settings
    saved = save_private(tmp_path, "shop", 1, replace(new_private(), settings=settings))
    assert saved[0].status is CheckStatus.PASSED, saved
    return offer.path


def _files(tmp_path, path):
    return path.read_bytes(), private_path(tmp_path, "shop", 1).read_bytes()


# OFF-AC-14
def test_refresh_writes_prices_block_and_seal_without_an_amount(tmp_path, monkeypatch):
    path = project(tmp_path, monkeypatch)
    results = refresh(tmp_path, "shop")
    assert [r.status for r in results] == [CheckStatus.PASSED], results
    value = load_private(tmp_path, "shop", 1)
    # 7 h * 131 * 1.15 + 6 = 1060.55; 3 h * 131 * 1.15 = 451.95
    assert value.prices == {"price.stage.1": 1061, "price.stage.2": 452, "price.once": 1061, "price.yearly": 452,
                            "cost.COST-002": 83}
    content = path.read_text(encoding="utf-8")
    assert f'pricing_seal: "{seal(value)}"' in content
    assert "{{price.stage.1}}" in _block(content)
    body = content.replace(seal(value), "")
    for amount in ("131", "1061", "1060", "452", "451", "1 061", "83"):
        assert amount not in body
    assert not any(amount in r.message for r in results for amount in ("131", "1061", "452", "83"))
    offer = load_offer(path)
    assert not block_differs(offer, source_estimate(offer))


def test_second_run_changes_no_byte(tmp_path, monkeypatch):
    path = project(tmp_path, monkeypatch)
    refresh(tmp_path, "shop")
    before = _files(tmp_path, path), path.stat().st_mtime_ns
    assert refresh(tmp_path, "shop")[0].status is CheckStatus.PASSED
    assert (_files(tmp_path, path), path.stat().st_mtime_ns) == before


def test_a_hand_edit_is_found_and_refresh_takes_it_back(tmp_path, monkeypatch):
    path = project(tmp_path, monkeypatch)
    refresh(tmp_path, "shop")
    written = path.read_bytes()
    path.write_bytes(written.replace(b"{{price.stage.1}}", b"{{price.stage.2}}"))
    offer = load_offer(path)
    assert block_differs(offer, source_estimate(offer))
    refresh(tmp_path, "shop")
    assert path.read_bytes() == written


def test_an_offer_without_a_block_differs(tmp_path):
    offer, est = fixed(tmp_path)
    assert block_differs(offer, est)


def test_a_block_in_another_language_does_not_differ(tmp_path, monkeypatch):
    path = project(tmp_path, monkeypatch)
    (tmp_path / ".zavisha" / "config.yml").write_text("language: pl\n", encoding="utf-8")
    refresh(tmp_path, "shop")
    assert "Cena" in path.read_text(encoding="utf-8")
    offer = load_offer(path)
    assert not block_differs(offer, source_estimate(offer))


def test_windows_line_endings_are_kept(tmp_path, monkeypatch):
    path = project(tmp_path, monkeypatch)
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert refresh(tmp_path, "shop")[0].status is CheckStatus.PASSED
    assert b"\n" not in path.read_bytes().replace(b"\r\n", b"")


@pytest.mark.parametrize("change, word", [
    (lambda tmp: private_path(tmp, "shop", 1).unlink(), "private file"),
    (lambda tmp: (tmp / ".zavisha" / "estimate" / "rates.yml").unlink(), "rate set"),
    (lambda tmp: set_rates(tmp, "client", {"SPEC-developer": "no data"}, dt.date(2027, 1, 2)), "SPEC-developer"),
])
def test_with_a_problem_both_files_stay(tmp_path, monkeypatch, change, word):
    path = project(tmp_path, monkeypatch)
    change(tmp_path)
    before = path.read_bytes()
    [result] = refresh(tmp_path, "shop")
    assert result.status is not CheckStatus.PASSED and word in result.message
    assert "131" not in result.message and path.read_bytes() == before


def test_the_newest_version_is_refreshed_and_a_frozen_one_is_not(tmp_path, monkeypatch):
    path = project(tmp_path, monkeypatch)
    path.write_bytes(path.read_bytes().replace(b"status: draft", b"status: approved"))
    before = _files(tmp_path, path)
    [result] = refresh(tmp_path, "shop")
    assert (result.check_id, result.status) == ("offer.frozen", CheckStatus.FAILED)
    assert _files(tmp_path, path) == before
    assert refresh(tmp_path, "none")[0].status is CheckStatus.FAILED
    assert refresh(tmp_path, "../x")[0].status is CheckStatus.FAILED


def test_failed_second_write_puts_the_private_file_back(tmp_path, monkeypatch):
    path = project(tmp_path, monkeypatch)
    before = _files(tmp_path, path)

    def broken(*_):
        raise OSError("131")

    monkeypatch.setattr("zavisha_core.offer_computed.write_text", broken)
    [result] = refresh(tmp_path, "shop")
    assert result.status is CheckStatus.ERROR and "131" not in result.message
    assert _files(tmp_path, path) == before
