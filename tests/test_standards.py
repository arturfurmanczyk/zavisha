import pytest

from zavisha_core.results import CheckStatus
from zavisha_core.standards import CHARACTERISTICS, check_standards_coverage

HEADER = ("<!-- section: standards -->\n## Standards\n\n| ID | Standard | Quality | Applies to | Source |\n"
          "|----|----|----|----|----|\n")


def _arch(tmp_path, rows, header=HEADER):
    path = tmp_path / "architecture.md"
    path.write_text(header + "\n".join(rows) + "\n", encoding="utf-8")
    return path


def _row(i, quality):
    return f"| RULE-{100 + i} | standard {i} | {quality} | all systems | S-001#page-{i} |"


def test_full_coverage_passes(tmp_path):
    rows = [_row(i, q) for i, q in enumerate(CHARACTERISTICS, 1)]
    assert [r.status for r in check_standards_coverage(_arch(tmp_path, rows))] == [CheckStatus.PASSED]


def test_polish_and_old_names_count(tmp_path):
    rows = [_row(1, "wydajność"), _row(2, "kompatybilność"), _row(3, "usability"), _row(4, "niezawodność"),
            _row(5, "bezpieczeństwo, utrzymywalność"), _row(6, "portability"), _row(7, "bezpieczeństwo użytkowania")]
    assert [r.status for r in check_standards_coverage(_arch(tmp_path, rows))] == [CheckStatus.PASSED]


def test_missing_characteristics_are_listed_unverified(tmp_path):
    results = check_standards_coverage(_arch(tmp_path, [_row(1, "security"), _row(2, "")]))
    assert [r.status for r in results] == [CheckStatus.UNVERIFIED]
    assert "reliability" in results[0].message and "security" not in results[0].message.split("covers:")[1]


def test_unknown_quality_is_unverified(tmp_path):
    rows = [_row(i, q) for i, q in enumerate(CHARACTERISTICS, 1)] + [_row(9, "speed"), _row(10, "other: auditability")]
    results = check_standards_coverage(_arch(tmp_path, rows))
    assert [r.status for r in results] == [CheckStatus.UNVERIFIED] and "speed" in results[0].message


@pytest.mark.parametrize("rows,header", [
    (["| RULE-101 | Example: secrets from env | security | all | ASSUMPTION |"], HEADER),
    (["| RULE-101 | naming convention |  | all | S-001 |"], HEADER),
    (["| RULE-101 | secrets from env | all | S-001 |"],
     "<!-- section: standards -->\n## Standards\n\n| ID | Standard | Applies to | Source |\n|----|----|----|----|\n"),
])
def test_skipped_without_quality_data(tmp_path, rows, header):
    assert [r.status for r in check_standards_coverage(_arch(tmp_path, rows, header))] == [CheckStatus.SKIPPED]


def test_missing_file_is_skipped(tmp_path):
    assert [r.status for r in check_standards_coverage(tmp_path / "architecture.md")] == [CheckStatus.SKIPPED]
