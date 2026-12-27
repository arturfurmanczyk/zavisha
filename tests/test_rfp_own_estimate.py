"""The own estimate beside the offers. All ids, rates and hours are made up."""
import openpyxl
import pytest

from test_rfp_compare import ALFA, BETA, offers, opened, project, saved, target, texts  # noqa: F401 (a fixture)
from test_rfp_totals import d, part, request
from zavisha_core import rfp_compare as compare
from zavisha_core.estimate_spec import Range
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.rfp_own_estimate import OwnEstimate, own_parts
from zavisha_core.rfp_spec import Mapped

RATES = """sets:
  base: {date: 2026-12-01, currency: PLN, amounts: net, rates: {ROLE-001: "7", ROLE-002: "11"}}
"""


def _table(section: str, header: str, rows: list[str]) -> str:
    separator = "|" + "---|" * (header.count("|") - 1)
    return "\n".join([f"<!-- section: {section} -->", "", header, separator, *rows, ""])


FRONT = """---
artifact: estimate
layer: product
version: "0.1"
date: 2026-12-01
owner: ROLE-002
review_by: 2027-06-01
status: draft
ai_generated: true
sources:
  - S-001
inputs: []
---
"""


def estimate_text(rate_set="base", currency="PLN") -> str:
    return FRONT + "".join([
        _table("context", "| Field | Value |",
               ["| Estimated | Portal |", f"| Currency | {currency} |", "| Amounts | net |", "| Running years | 3 |",
                "| Hours per day | 8 |", f"| Rate set | {rate_set} |"]),
        _table("work-items", "| ID | Work item | Kind | Release | Covers | Source |",
               ["| WI-001 | Order form | build | first | REQ-001 | S-001 |",
                "| WI-002 | Care | maintenance | first | REQ-001 | S-001 |",
                "| WI-003 | Workshops | build | later | REQ-001 | S-001 |"]),
        _table("effort", "| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |",
               ["| ROLE-001 | WI-001 | 4 / 8 / 12 | size | 4 / 8 / 12 | confirmed | ROLE-002 |",
                "| ROLE-002 | WI-002 | 1 / 2 / 3 | care |  | proposed |  |",
                "| ROLE-002 | WI-003 | 5 / 5 / 5 | rest |  | proposed |  |"]),
        _table("other-costs", "| ID | Cost | Kind | Release | Low | Likely | High | Source |",
               ["| COST-001 | Licence | yearly | first | 10 | 20 | 30 | vendor page |",
                "| COST-002 | Fonts | one-off | first | 1 | 1 | 1 | vendor page |"]),
    ])


def rfp(mapped=None, estimate="portal r2"):
    made = request([part("PART-001"), part("PART-002", payment="yearly")])
    made.context["Estimate"] = estimate
    made.context["Currency"] = "PLN"
    made.context["Amounts"] = "net"
    made.mapped = mapped if mapped is not None else [Mapped("PART-001", ("WI-001", "WI-002"), ("COST-002",), 1),
                                                     Mapped("PART-002", (), ("COST-001",), 1)]
    return made


def put(root, rates=True, content=None):
    path = root / "knowledge" / "estimates" / "portal" / "estimate-r2.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((content or estimate_text()).encode("utf-8"))
    if rates:
        rates_path = root / ".zavisha" / "estimate" / "rates.yml"
        rates_path.parent.mkdir(parents=True, exist_ok=True)
        rates_path.write_bytes(RATES.encode("utf-8"))


def got(result) -> OwnEstimate:
    assert isinstance(result, OwnEstimate), result
    return result


def r(low, likely, high) -> Range:
    return Range(d(low), d(likely), d(high))


# RFP-AC-15
def test_hours_and_amounts_per_part(tmp_path):
    put(tmp_path)
    own = got(own_parts(tmp_path, rfp()))
    one, two = own.parts["PART-001"], own.parts["PART-002"]
    assert one["one-off"].hours == r(4, 8, 12) and one["one-off"].cost.value == r(29, 57, 85)  # 7/h plus 1
    assert one["yearly"].hours == r(1, 2, 3) and one["yearly"].cost.value == r(11, 22, 33)
    assert two["yearly"].cost.value == r(10, 20, 30) and two["yearly"].hours == r(0, 0, 0)
    assert [(i, h) for i, _name, h in own.unmapped] == [("WI-003", r(5, 5, 5))]
    assert own.unmapped_costs == () and own.rates
    assert "57" not in repr(own)


# RFP-AC-15
def test_no_rates_gives_hours_only(tmp_path):
    put(tmp_path, rates=False)
    own = got(own_parts(tmp_path, rfp()))
    assert not own.rates and own.parts["PART-001"]["one-off"].cost is None
    assert own.parts["PART-001"]["one-off"].hours == r(4, 8, 12)


@pytest.mark.parametrize("content, rates, estimate", [
    (estimate_text("gone"), True, "portal r2"),
    (estimate_text(currency="EUR"), True, "portal r2"),
    (None, True, "none"),
    (None, True, "portal r9"),
])
def test_what_cannot_be_computed_is_a_result(tmp_path, content, rates, estimate):
    put(tmp_path, rates, content)
    result = own_parts(tmp_path, rfp(estimate=estimate))
    assert isinstance(result, CheckResult) and result.status is not CheckStatus.PASSED
    assert "57" not in result.message


def test_broken_rates_file_is_a_result(tmp_path):
    put(tmp_path)
    (tmp_path / ".zavisha" / "estimate" / "rates.yml").write_bytes(b"sets: [")
    assert isinstance(own_parts(tmp_path, rfp()), CheckResult)


# RFP-AC-15, RFP-AC-17
def test_sheet_difference_and_check(tmp_path):
    put(tmp_path)
    req = rfp()
    own = got(own_parts(tmp_path, req))
    offered = offers(ALFA, BETA)
    path = saved(tmp_path, compare.build_comparison(req, offered, "en", own=own))
    book, values = opened(path)
    sheet = book["Own estimate"]
    found = texts(book)
    assert "CONFIDENTIAL: own cost and own hours" in found
    assert "Own cost at own rates, not what a firm should charge" in found
    assert all("CONFIDENTIAL" in (s.oddHeader.center.text or "") for s in book.worksheets)
    assert "WI-003" in found
    row = next(n for n in range(1, sheet.max_row + 1) if sheet.cell(n, 1).value == "PART-001")
    # id, part, payment, hours x3, cost x3, then price and difference per offer
    assert [values[sheet.title, sheet.cell(row, c).coordinate] for c in (7, 8, 9)] == [d(29), d(57), d(85)]
    assert values[sheet.title, sheet.cell(row, 11).coordinate] == d(100) - d(57)
    assert compare.check_comparison(path, req, offered, own)[0].status is CheckStatus.PASSED
    sheet.cell(row, 8).value = 58
    book.save(path)
    assert compare.check_comparison(path, req, offered, own)[0].status is CheckStatus.FAILED


def test_hours_only_sheet(tmp_path):
    put(tmp_path, rates=False)
    req = rfp()
    own = got(own_parts(tmp_path, req))
    offered = offers(ALFA)
    path = saved(tmp_path, compare.build_comparison(req, offered, "en", own=own))
    book, _values = opened(path)
    found = texts(book)
    assert "There are no rates, so only hours are shown." in found and "Own cost" not in found.split("\n")
    assert compare.check_comparison(path, req, offered, own)[0].status is CheckStatus.PASSED


# RFP-AC-15
def test_second_file_only_on_request(project):
    put(project)
    mapped = project / "knowledge" / "rfps" / "portal" / "rfp-r1.md"
    content = mapped.read_bytes().decode("utf-8")
    assert "| Estimate | portal r2 |" in content
    assert compare.export_comparison(project, "portal")[0].status is CheckStatus.PASSED
    assert not target(project, "comparison-with-own-estimate-r1.xlsx").exists()
    results = compare.export_comparison(project, "portal", with_own_estimate=True, overwrite=True)
    assert [x.status for x in results] == [CheckStatus.PASSED] * 2, results
    plain = openpyxl.load_workbook(target(project))
    second = openpyxl.load_workbook(target(project, "comparison-with-own-estimate-r1.xlsx"))
    assert "Own estimate" in second.sheetnames and "Own estimate" not in plain.sheetnames
    assert "Own" not in texts(plain) and "WI-0" not in texts(plain)
