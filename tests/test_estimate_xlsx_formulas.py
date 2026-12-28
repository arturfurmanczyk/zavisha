from __future__ import annotations

from decimal import Decimal

import openpyxl
import pytest

from zavisha_core.estimate_xlsx_check import evaluate


def book(**cells):
    wb = openpyxl.Workbook()
    wb.active.title = "S"
    for address, value in cells.items():
        wb.active[address] = value
    return wb


def value_of(formula: str, **cells):
    return evaluate(book(B1=formula, **cells))["S", "B1"]


# OFF-AC-9
@pytest.mark.parametrize("formula, expected", [
    ("=ROUND(A1/A2, 0)*A2", "1400"),  # 1350, step 100
    ("=ROUND(A3, 0)", "-3"),
    ("=ROUND(A1/A4, 1)", "450.0"),
    ("=A1/A2*A4", "40.5"),
])
def test_new_forms(formula: str, expected: str) -> None:
    assert value_of(formula, A1=1350, A2=100, A3=-2.5, A4=3) == Decimal(expected)


# OFF-AC-9: half goes away from zero, as in Excel, not to the even neighbour.
@pytest.mark.parametrize("number, digits, expected", [
    (2.5, 0, "3"), (-2.5, 0, "-3"), (0.125, 2, "0.13"), (-0.125, 2, "-0.13"), (2.44, 1, "2.4"), (7, 2, "7"),
    (1.5, 400, "1.5"),
])
def test_round_half_away_from_zero(number: float, digits: int, expected: str) -> None:
    assert value_of(f"=ROUND(A1, {digits})", A1=number) == Decimal(expected)


# OFF-AC-9
@pytest.mark.parametrize("formula, expected", [
    ("=A1+A2/A3", "14"),
    ("=A1-A2/A3*A3", "2"),
    ("=A1/A3/A3", "2.5"),
    ("=ROUND(A1/A3+A2, 0)", "13"),
    ('=IF(ISNUMBER(A4), A1/A4, "none")', "none"),
    ("=MAX(A1/A3, A2)", "8"),
])
def test_rank_and_nesting(formula: str, expected: str) -> None:
    value = value_of(formula, A1=10, A2=8, A3=2, A4="x")

    assert value == (expected if expected == "none" else Decimal(expected))


# OFF-AC-9
@pytest.mark.parametrize("formula", ["=A1/A2", "=A2/A2", "=A1/A3", "=ROUND(A1/A2, 0)", "=A1+A1/A2"])
def test_division_by_zero_names_the_cell(formula: str) -> None:
    with pytest.raises(ValueError, match="division by zero at S!B1"):
        value_of(formula, A1=5, A2=0, C3=1)  # A3 is empty and counts as 0


# OFF-AC-9
@pytest.mark.parametrize("formula", [
    "=ROUND(A1)", "=ROUND(A1, )", "=ROUND(A1, -1)", "=ROUND(A1, 0.5)", "=ROUND(A1, A1)", "=ROUND(A1, 0",
    "=ROUND(A2, 0)", "=A1/A2", "=A2/A1", "=A1/2", "=A1//A1", "=A1/", "=(A1)", "=(A1+A1)/A1", '=A1/"2"',
    "=ROUNDUP(A1, 0)",
])
def test_other_forms_stay_refused(formula: str) -> None:
    with pytest.raises(ValueError, match="S!B1"):
        value_of(formula, A1=1, A2="x")
