from __future__ import annotations

import re
import time
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_checks import check_estimate_artifact
from zavisha_core.estimate_leaks import check_no_rates
from zavisha_core.results import CheckResult, CheckStatus

FAILED, PASSED, UNVERIFIED = CheckStatus.FAILED, CheckStatus.PASSED, CheckStatus.UNVERIFIED
CASE = "cost-case-r1.md"


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _estimate(root: Path, extra: str = "", *, front: str = "", hours: str = "100 / 150 / 200", currency: str = "PLN",
              costs: str = "10 | 20 | 30", name: str = "estimate-r1.md") -> Path:
    low, likely, high = hours.split(" / ")
    return _write(root / "knowledge" / "estimates" / "demo" / name, f"""---
artifact: estimate
inputs: []
{front}
---
<!-- section: context -->

| Field | Value |
|---|---|
| Round | 1 |
| Currency | {currency} |
| Amounts | net |
| Running years | 3 |
| Hours per day | 8 |
| Rate set | base-2026 |

<!-- section: work-items -->

| ID | Work item | Kind | Release | Covers | Source |
|---|---|---|---|---|---|
| WI-001 | Order form | build | first | REQ-001 | S-001 |

<!-- section: effort -->

| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |
|---|---|---|---|---|---|---|
| ROLE-001 | WI-001 | {hours} | depends on the change rate | {hours} | confirmed | ROLE-002 |

<!-- section: other-costs -->

| ID | Cost | Kind | Release | Low | Likely | High | Source |
|---|---|---|---|---|---|---|---|
| COST-001 | Licence | yearly | first | {costs} | vendor price page |

<!-- section: totals -->

| Scope | Hours | Low | Likely | High |
|---|---|---|---|---|
| first | own | {low} | {likely} | {high} |

<!-- section: open-questions -->

{extra}
""")


def _case(root: Path, text: str, name: str = CASE) -> Path:
    return _write(root / "knowledge" / "estimates" / "demo" / name,
                  f"---\nartifact: cost-case\ninputs: []\n---\n{text}\n")


def _rates(root: Path, rate: str = "150") -> Path:
    return _write(root / ".zavisha" / "estimate" / "rates.yml", f"""sets:
  base-2026:
    date: 2026-12-22
    currency: PLN
    amounts: net
    rates:
      ROLE-001: {rate}
""")


def _check(root: Path, path: Path) -> list[CheckResult]:
    results = check_no_rates(parse_artifact(path), root)
    assert results
    assert {r.check_id for r in results} == {"estimate.no-rates"}
    assert not any(re.search(r"\d", r.message) for r in results), "a message must not repeat a number"
    return results


def _statuses(results: list[CheckResult]) -> list[CheckStatus]:
    return [r.status for r in results]


def _location(path: Path, text: str) -> str:
    lines = path.read_text(encoding="utf-8").splitlines()
    return f"{path}:{next(i for i, line in enumerate(lines, start=1) if text in line)}"


# AC-11
@pytest.mark.parametrize("rates", [False, True])
def test_ac_11_clean_estimate_passes(tmp_path, rates):
    if rates:
        _rates(tmp_path)
    assert _statuses(_check(tmp_path, _estimate(tmp_path))) == [PASSED]


# AC-11
@pytest.mark.parametrize("value", [
    "12 000 PLN", "PLN 12 000", "PLN: 12000", "12.000 EUR", "EUR 12.000,50", "12,000.50 USD", "USD 12000", "GBP12000",
    "12000 GBP", "CHF 12'000", "12000CZK", "12\u00a0000 zł", "zł 12000", "12 tys. zł", "1,5 mln zł", "€12k", "12000 €",
    "$1.2m", "12000$", "£ 1,234.56", "900 £", "7 pln", "12 kEUR", "**12 000** PLN", "12&nbsp;000 PLN", "\\$500",
    "20-500 PLN", "5000 / 20 / 30 PLN",
])
def test_ac_11_money_in_every_currency_form_fails(tmp_path, value):
    path = _estimate(tmp_path, f"It takes {value} in all.")
    results = _check(tmp_path, path)
    assert _statuses(results) == [FAILED]
    assert results[0].location == _location(path, "It takes")


# AC-11
def test_ac_11_context_currency_counts(tmp_path):
    assert _statuses(_check(tmp_path, _estimate(tmp_path, "It takes 500 SEK.", currency="SEK"))) == [FAILED]
    assert _statuses(_check(tmp_path, _estimate(tmp_path, "It takes 500 SEK."))) == [PASSED]


# AC-11
def test_ac_11_money_over_a_line_break_fails(tmp_path):
    path = _estimate(tmp_path, "The whole costs 12 000\nPLN in total.")
    assert [r.location for r in _check(tmp_path, path)] == [_location(path, "The whole costs")]


# AC-11
@pytest.mark.parametrize("extra", ["<!-- it was 12 000 PLN -->", "<!--\nit was 12 000 PLN\n-->",
                                   "```\nit was 12 000 PLN\n```"])
def test_ac_11_leak_in_comment_or_code_block_fails(tmp_path, extra):
    path = _estimate(tmp_path, extra)
    results = _check(tmp_path, path)
    assert [(r.status, r.location) for r in results] == [(FAILED, _location(path, "it was"))]


# AC-11
@pytest.mark.parametrize("front", ["note: 12 000 PLN", "hourly_rate: 150"])
def test_ac_11_leak_in_frontmatter_fails(tmp_path, front):
    path = _estimate(tmp_path, front=front)
    results = _check(tmp_path, path)
    assert [(r.status, r.location) for r in results] == [(FAILED, _location(path, front))]


# AC-11
@pytest.mark.parametrize("value", ["20 PLN", "PLN 20.00", "20,00 zł", "0.02k PLN", "10 / 20 / 30 PLN"])
def test_ac_11_cost_price_passes(tmp_path, value):
    assert _statuses(_check(tmp_path, _estimate(tmp_path, f"The licence is {value}."))) == [PASSED]
    assert _statuses(_check(tmp_path, _case(tmp_path, f"The licence is {value}."))) == [PASSED]


# AC-11
def test_ac_11_cost_price_of_another_round_fails(tmp_path):
    _estimate(tmp_path)
    _estimate(tmp_path, name="estimate-r2.md", costs="11 | 21 | 31")
    assert _statuses(_check(tmp_path, _case(tmp_path, "Licence: 20 PLN", "cost-case-r2.md"))) == [FAILED]
    assert _statuses(_check(tmp_path, _case(tmp_path, "Licence: 21 PLN", "cost-case-r2.md"))) == [PASSED]


# AC-11
def test_ac_11_problem_frame_quote_passes(tmp_path):
    _estimate(tmp_path)
    path = _case(tmp_path, "Doing nothing costs 45 000 PLN a year, so 45k PLN.")
    assert _statuses(_check(tmp_path, path)) == [FAILED]
    _write(tmp_path / "knowledge" / "analysis" / "problems" / "orders.md", "PROB-077: it costs 45,000 PLN a year.\n")
    assert _statuses(_check(tmp_path, path)) == [PASSED]
    assert _statuses(_check(tmp_path, _case(tmp_path, "It costs 77 PLN."))) == [FAILED]


# AC-11: 20 is the price of a cost row, but a price per time fails all the same
@pytest.mark.parametrize("value", [
    "20 PLN/h", "20/h", "20 PLN per hour", "€20 per hour", "20 hourly", "hourly cost: 20", "20 / godz", "20 / godz.",
    "20 zł za godzinę", "20 per day", "20 PLN / MD", "20 zł za dzień", "stawka 20", "Stawka: 20 zł", "rate 20",
    "rate of 20", "Rate for ROLE-001: 20", "cost per hour: 20", "PLN/h: 20", "rate per hour: 20", "rate per day: 20",
    "Rate (per hour): 20", "rate/h: 20", "rate_per_hour: 20", "rate per MD = 20", "daily rate: 20",
    "stawka godzinowa: 20", "stawka_godzinowa: 20", "Stawka dzienna 20 zł", "stawka za godzinę: 20",
    "stawka za dzień: 20", "stawka za MD: 20", "koszt godzinowy: 20",
])
def test_ac_11_price_per_time_always_fails(tmp_path, value):
    path = _estimate(tmp_path, f"Note: {value}")
    assert [(r.status, r.location) for r in _check(tmp_path, path)] == [(FAILED, _location(path, "Note:"))]


# AC-11
def test_ac_11_rate_in_a_key_value_row_fails(tmp_path):
    path = _estimate(tmp_path, "| Field | Value |\n|---|---|\n| Rate of ROLE-001 | 20 |")
    assert [r.location for r in _check(tmp_path, path)] == [_location(path, "Rate of ROLE-001")]


# AC-11
@pytest.mark.parametrize("label", ["Rate", "Rate per hour", "Rate (per day)", "Stawka godzinowa"])
def test_ac_11_rate_beside_a_later_cell_fails(tmp_path, label):
    path = _estimate(tmp_path, f"| No | Field | Value |\n|---|---|---|\n| one | {label} | 20 |")
    assert [r.location for r in _check(tmp_path, path)] == [_location(path, f"| one | {label}")]


# AC-11
@pytest.mark.parametrize("text", [
    "{{money.first.total}}", "{{money.first.total}} PLN", "Total in PLN: {{ money.all.one-off }}",
    "Rate set: base-2026", "The team works 8 hours per day.", "The error rate 5% stays.", "Amounts are in PLN.",
    "Decided on 2026-12-22 for REQ-001.", "| Rate set | 2026 |", "The rate per hour stays secret.",
    "Stawka godzinowa jest poufna.",
])
def test_ac_11_placeholders_and_plain_text_pass(tmp_path, text):
    assert _statuses(_check(tmp_path, _estimate(tmp_path, text))) == [PASSED]


# AC-11
@pytest.mark.parametrize("name", ["Rate", "Stawka", "Salary", "Wynagrodzenie", "Hourly cost", "**rate**",
                                  "Rate (PLN)", "Rate per hour", "Daily rate", "Stawka godzinowa",
                                  "Stawka godzinowa (PLN)"])
@pytest.mark.parametrize("table", ["| Role | {} |\n|---|---|\n| ROLE-001 | x |", "Role | {}\n---|---\nROLE-001 | x",
                                   "```\n| Role | {} |\n|---|---|\n```"])
def test_ac_11_rate_column_fails(tmp_path, name, table):
    path = _estimate(tmp_path, table.format(name))
    results = _check(tmp_path, path)
    assert [(r.status, r.location) for r in results] == [(FAILED, _location(path, f"Role | {name}"))]


# AC-11: 100 / 150 / 200 hours at 150 give 15000 / 22500 / 30000 one-off, and 22560 likely with three years of 20
@pytest.mark.parametrize("value", ["22500", "22 500", "22,500", "22.500", "22\u00a0500", "22 560", "23000", "15 030"])
def test_ac_11_known_amount_without_currency_fails(tmp_path, value):
    path = _estimate(tmp_path, f"It takes {value} in all.")
    assert _statuses(_check(tmp_path, path)) == [PASSED]  # nobody can know it without the rates
    _rates(tmp_path)
    results = _check(tmp_path, path)
    assert [(r.status, r.location) for r in results] == [(FAILED, _location(path, "It takes"))]


# AC-11
def test_ac_11_known_amount_in_a_cost_case_fails(tmp_path):
    _estimate(tmp_path)
    _rates(tmp_path)
    assert _statuses(_check(tmp_path, _case(tmp_path, "In all 22 500."))) == [FAILED]
    assert _statuses(_check(tmp_path, _case(tmp_path, "In all 22 501."))) == [PASSED]


# AC-11
def test_ac_11_rate_with_decimals_without_currency_fails(tmp_path):
    _rates(tmp_path, "150.50")
    assert _statuses(_check(tmp_path, _estimate(tmp_path, "It is 150,50 now."))) == [FAILED]


# AC-11
def test_ac_11_hours_that_equal_a_rate_pass(tmp_path):
    _rates(tmp_path)
    assert _statuses(_check(tmp_path, _estimate(tmp_path, "About 150 hours."))) == [PASSED]
    _rates(tmp_path, "1200")
    hours = "1100 / 1200 / 1300"
    assert _statuses(_check(tmp_path, _estimate(tmp_path, "About 1200 hours.", hours=hours))) == [PASSED]
    assert _statuses(_check(tmp_path, _estimate(tmp_path, "About 1200 PLN.", hours=hours))) == [FAILED]
    assert _statuses(_check(tmp_path, _estimate(tmp_path, "About 1200 of them."))) == [FAILED]


# AC-11: 10 / 20 / 30 more hours at 150 are 1500 / 3000 / 4500, an amount of the change only
def test_ac_11_amount_of_a_round_change_fails(tmp_path):
    _rates(tmp_path)
    path = _estimate(tmp_path, "The change is 4 500.", hours="110 / 170 / 230", name="estimate-r2.md")
    assert _statuses(_check(tmp_path, path)) == [PASSED]
    _estimate(tmp_path)
    assert _statuses(_check(tmp_path, path)) == [FAILED]


# AC-11
@pytest.mark.parametrize("text", ["ROLE-001 costs 150 PLN.", "ROLE-001 costs 150/h.", "In all 22 500 PLN."])
def test_ac_11_rate_in_assumptions_is_reported_there(tmp_path, text):
    path = _estimate(tmp_path)
    other = _write(tmp_path / "knowledge" / "assumptions.md", f"# Assumptions\n\n{text}\n")
    assert _statuses(_check(tmp_path, path)) == [PASSED]
    _rates(tmp_path)
    assert [(r.status, r.location) for r in _check(tmp_path, path)] == [(FAILED, f"{other}:3")]


# AC-11
def test_ac_11_other_values_in_other_files_pass(tmp_path):
    _rates(tmp_path)
    _write(tmp_path / "knowledge" / "assumptions.md", "150 days, 22500 users, licence 20 PLN, fine 777 PLN\n")
    assert _statuses(_check(tmp_path, _estimate(tmp_path))) == [PASSED]


# AC-11
def test_ac_11_unreadable_rates_are_unverified_and_the_other_checks_run(tmp_path):
    _rates(tmp_path, "about 150")
    assert _statuses(_check(tmp_path, _estimate(tmp_path))) == [UNVERIFIED]
    extra = "It is 500 PLN.\n\nIt is 20/h.\n\n| Role | Rate |\n|---|---|"
    assert sorted(_statuses(_check(tmp_path, _estimate(tmp_path, extra)))) == [FAILED] * 3 + [UNVERIFIED]


# AC-11
def test_ac_11_both_types_run_the_check(tmp_path):
    def run(path: Path) -> list[CheckStatus]:
        results = check_estimate_artifact(parse_artifact(path), tmp_path, "en")
        return [r.status for r in results if r.check_id == "estimate.no-rates"]

    assert run(_estimate(tmp_path)) == [PASSED]
    assert run(_case(tmp_path, "It is 500 PLN.")) == [FAILED]
    assert run(_estimate(tmp_path, "It is 500 PLN.")) == [FAILED]
    broken = _estimate(tmp_path, "It is 500 PLN.")
    _write(broken, broken.read_text(encoding="utf-8").replace("| Proposed |", "| Guess |"))
    assert run(broken) == [FAILED]


@pytest.mark.parametrize("value", ["salary per hour: 20", "wynagrodzenie godzinowe: 20", "pensja za godzinę 20"])
def test_ac_11_salary_per_time_fails(tmp_path, value):
    results = check_no_rates(parse_artifact(_estimate(tmp_path, value)), tmp_path)
    assert [r.status for r in results] == [FAILED]


def test_ac_11_a_long_run_of_numbers_is_judged_quickly_and_its_end_is_seen(tmp_path):
    started = time.perf_counter()
    results = check_no_rates(parse_artifact(_estimate(tmp_path, "7/" * 10000 + "7 PLN")), tmp_path)
    assert [r.status for r in results] == [FAILED]
    assert time.perf_counter() - started < 10  # 30 seconds without a limit on the chain


# --- a marker of a rate whose code has a mode -----------------------------------------------------------

@pytest.mark.parametrize("mark,status", [
    ("{{rate.SPEC-developer+ai}}", PASSED), ("{{rate.SPEC-developer+native}}", PASSED),
    ("{{rate.SPEC-developer}}", PASSED), ("{{rate.SPEC-developer+180 PLN}}", FAILED),
    ("{{rate.SPEC-developer+ai 180 PLN}}", FAILED)])
def test_a_marker_with_a_mode_is_not_a_rate(tmp_path, mark, status):
    path = _estimate(tmp_path, f"\nHourly rate: {mark}\n")
    results = check_no_rates(parse_artifact(path), tmp_path)
    assert (FAILED if any(r.status is FAILED for r in results) else PASSED) is status
