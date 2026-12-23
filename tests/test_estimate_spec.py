from __future__ import annotations

import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from zavisha_core.estimate_spec import (
    ESTIMATE_ARTIFACTS, ROUND_SECTIONS, WHOLE_SCOPE_KINDS, Estimate, Range, format_number, is_estimate_path,
    load_estimate, newest_round, parse_number, parse_range, round_files, round_of,
)
from zavisha_core.results import CheckResult, CheckStatus

TEXT = """---
artifact: estimate
layer: product
---
<!-- section: context -->
| Field | Value |
|---|---|
| Currency | PLN |
| Running years | 5 |
| Rate set | base |

<!-- section: work-items -->
| ID | Work item | Kind | Release | Covers | Source |
|---|---|---|---|---|---|
| WI-001 | Login | build | first | REQ-001, NFR-002 | requirements |
| WI-NNN | <name> | build | first | REQ-NNN | <source> |

<!-- section: effort -->
| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |
|---|---|---|---|---|---|---|
| ROLE-001 | WI-001 | 4 / 8 / 16 | unclear | 5 / 9,5 / 12 | confirmed | STK-001 |
| ROLE-001 | WI-001 | 1 / 2 / 3 | small | | proposed | |
| ROLE-001 | WI-001 | soon | small | | proposed | |
| ROLE-NNN | WI-NNN | 1 / 2 / 3 | x | | proposed | |

<!-- section: other-costs -->
| ID | Cost | Kind | Release | Low | Likely | High | Source |
|---|---|---|---|---|---|---|---|
| COST-001 | Licence | yearly | first | 1 000 | 1 200,50 | 2000 | offer |
| COST-002 | Hosting | yearly | first | no data | no data | no data | Q-001 |

<!-- section: coverage -->
| Kind | Items | Reason |
|---|---|---|
| build | WI-001 | |
| training | none | not needed |

<!-- section: not-estimated -->
| Requirement | Reason |
|---|---|
| REQ-003 | out of budget |

<!-- section: feedback -->
| ID | Feedback | Role | Outcome | Reason |
|---|---|---|---|---|
| FB-001 | too high | ROLE-001 | open | |

<!-- section: changes -->
| Change | Item | Difference | Unit | Cause |
|---|---|---|---|---|
| changed | WI-001 | 2 | hours | FB-001 |

<!-- section: totals -->
| Scope | Hours | Low | Likely | High |
|---|---|---|---|---|
| first | one-off | 6 | 11.5 | 15 |
"""


def _write(folder: Path, text: str, name: str = "estimate-r2.md") -> Path:
    path = folder / name
    path.write_bytes(text.encode("utf-8"))
    return path


# AC-2
def test_ac2_artifact_types_and_sections() -> None:
    assert set(ESTIMATE_ARTIFACTS) == {"estimate", "cost-case"}
    for atype in ESTIMATE_ARTIFACTS.values():
        assert atype.layer == "product" and atype.id_prefix is None
    assert ESTIMATE_ARTIFACTS["estimate"].path_pattern.format(slug="x", round=2) == "estimates/x/estimate-r2.md"
    assert ROUND_SECTIONS["cost-case"] == ("round-changes",)
    assert "build" not in WHOLE_SCOPE_KINDS and "testing" in WHOLE_SCOPE_KINDS


# AC-2
@pytest.mark.parametrize("text, expected", [
    ("16", "16"), ("16.50", "16.5"), ("16,5", "16.5"), ("1 200", "1200"), ("1\u00a0200,25", "1200.25"),
    ("-3", "-3"), ("0.0", "0"),
])
def test_ac2_numbers(text: str, expected: str) -> None:
    assert format_number(parse_number(text)) == expected


# AC-2
@pytest.mark.parametrize("text", ["", " ", "+1", "nan", "inf", "1e3", "1.2.3", "1,2.3", "1.", ".5", "--1", "- 1",
                                  "1  000", "ten"])
def test_ac2_wrong_numbers(text: str) -> None:
    with pytest.raises(ValueError):
        parse_number(text)


# AC-2
def test_ac2_ranges() -> None:
    assert format_number(Decimal("1E+2")) == "100"
    total = parse_range("1 / 2,5 / 3") + parse_range("1/1/1")
    assert total.text() == "2 / 3.5 / 4"
    assert total.ordered
    assert not parse_range("3 / 2 / 4").ordered
    assert not parse_range("-1 / 2 / 4").ordered
    for wrong in ("1 / 2", "1 / 2 / 3 / 4", "1 / x / 3", ""):
        with pytest.raises(ValueError):
            parse_range(wrong)


# AC-2
def test_ac2_load_estimate(tmp_path: Path) -> None:
    est = load_estimate(_write(tmp_path, TEXT))
    assert isinstance(est, Estimate)
    assert (est.round, est.running_years, est.currency, est.rate_set) == (2, 5, "PLN", "base")
    assert [i.id for i in est.items] == ["WI-001"]
    assert est.items[0].covers == ("REQ-001", "NFR-002")
    assert TEXT.splitlines()[est.items[0].line - 1].startswith("| WI-001")
    assert [e.hours() for e in est.effort] == [
        Range(Decimal("5"), Decimal("9.5"), Decimal("12")), Range(Decimal(1), Decimal(2), Decimal(3)), None]
    assert est.costs[0].likely == "1 200,50"
    assert est.costs[0].amount() == Range(Decimal(1000), Decimal("1200.50"), Decimal(2000))
    assert est.costs[1].amount() is None
    assert [c.items for c in est.coverage] == [("WI-001",), ()]
    assert est.not_estimated[0].requirement == "REQ-003"
    assert est.feedback[0].outcome == "open"
    assert est.changes[0].cause == "FB-001"
    assert est.totals[0].likely == "11.5"


# AC-2
@pytest.mark.parametrize("value", ["0", "-2", "2.5", "many", ""])
def test_ac2_defaults(tmp_path: Path, value: str) -> None:
    text = f"---\nartifact: estimate\n---\n<!-- section: context -->\n| Field | Value |\n|--|--|\n" \
           f"| Running years | {value} |\n"
    est = load_estimate(_write(tmp_path, text))
    assert isinstance(est, Estimate)
    assert (est.running_years, est.currency, est.rate_set, est.items) == (3, "", "", [])


# AC-2
def test_ac2_columns_are_found_by_name(tmp_path: Path) -> None:
    text = "---\nartifact: estimate\n---\n<!-- section: not-estimated -->\n| REASON | requirement |\n|--|--|\n" \
           "| later | REQ-009 |\n"
    est = load_estimate(_write(tmp_path, text))
    assert isinstance(est, Estimate)
    assert (est.not_estimated[0].requirement, est.not_estimated[0].reason) == ("REQ-009", "later")


# AC-2
@pytest.mark.parametrize("text, check_id", [
    ("no frontmatter", "artifact.parse"),
    ("---\nartifact: [\n---\n", "artifact.parse"),
    ("---\nartifact: cost-case\n---\n", "estimate.type"),
    ("---\nlayer: product\n---\n", "estimate.type"),
    ("---\nartifact: estimate\n---\n<!-- section: coverage -->\n| Kind | Items |\n|--|--|\n| build | none |\n",
     "estimate.format"),
])
def test_ac2_bad_files(tmp_path: Path, text: str, check_id: str) -> None:
    result = load_estimate(_write(tmp_path, text))
    assert isinstance(result, CheckResult)
    assert result.check_id == check_id
    assert result.status is CheckStatus.ERROR
    if check_id == "estimate.format":
        assert "coverage" in result.message and "Reason" in result.message


# AC-2
def test_ac2_header_only_table_lacking_a_column(tmp_path: Path) -> None:
    text = "---\nartifact: estimate\n---\n<!-- section: coverage -->\n| Kind | Items |\n|--|--|\n"
    result = load_estimate(_write(tmp_path, text))
    assert isinstance(result, CheckResult)
    assert result.check_id == "estimate.format"
    assert "coverage" in result.message and "Reason" in result.message
    assert result.location is not None and result.location.endswith(":5")
    complete = load_estimate(_write(tmp_path, text.replace("| Items |", "| Items | Reason |")))
    assert isinstance(complete, Estimate) and complete.coverage == []


# AC-2
def test_ac2_rounds(tmp_path: Path) -> None:
    assert round_of(Path("estimate-r2.md")) == 2
    assert round_of(Path("cost-case-r2.md")) == 2
    for name in ("estimate-r0.md", "estimate-r02.md", "estimate.md", "notes-r2.md", "estimate-r2.txt"):
        assert round_of(Path(name)) is None
    assert is_estimate_path(tmp_path / "knowledge" / "estimates" / "x" / "estimate-r1.md")
    assert not is_estimate_path(tmp_path / "estimates" / "x" / "estimate-r1.md")
    assert not is_estimate_path(tmp_path / "knowledge" / "estimates" / "estimate-r1.md")
    assert newest_round(tmp_path / "missing") == 0
    for name in ("estimate-r9.md", "estimate-r10.md", "cost-case-r11.md", "estimate-r012.md"):
        _write(tmp_path, "x", name)
    assert sorted(round_files(tmp_path)) == [9, 10]
    assert newest_round(tmp_path) == 10


# AC-2
def test_round_of_ignores_an_absurd_round_number():
    assert round_of(Path("estimate-r" + "9" * 5000 + ".md")) is None


# AC-2: scripts such as knowledge_lint.py have only pyyaml, so the knowledge checks may not pull in more
def test_knowledge_checks_load_without_the_config_libraries():
    core = Path(__file__).resolve().parents[1] / "core"
    code = ("import sys; sys.modules['jsonschema'] = None; "
            "from pathlib import Path; from zavisha_core import knowledge_checks as k; "
            "k.check_unique_ids(Path('none')); k.check_dead_refs(Path('none'))")
    done = subprocess.run([sys.executable, "-c", code], cwd=core, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
