"""What of the planned work still fits in the hours left (AC-45)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from zavisha_core.estimate_spec import Range
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.work_log_edit import add_entries, create_log
from zavisha_core.work_log_fit import Planned, fit, from_estimate, parse_planned

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "estimate"

ESTIMATE = """---
artifact: estimate
---
<!-- section: work-items -->
| ID | Work item | Kind | Release | Covers | Source |
|---|---|---|---|---|---|
| WI-001 | Login | build | first | REQ-001 | x |
| WI-002 | Upkeep | maintenance | first | REQ-001 | x |
| WI-003 | Reports | build | later | REQ-001 | x |
| WI-004 | Tests | testing | first | REQ-001 | x |

<!-- section: effort -->
| Role | Work item | Proposed | Reason | Confirmed | Status | Confirmed by |
|---|---|---|---|---|---|---|
| ROLE-001 | WI-001 | 9 / 9 / 9 | x | 1 / 2 / 3 | confirmed | STK-001 |
| ROLE-002 | WI-001 | 9 / 9 / 9 | x | 0.5 / 1 / 1.5 | confirmed | STK-001 |
| ROLE-001 | WI-002 | 1 / 1 / 1 | x |  | proposed |  |
| ROLE-001 | WI-003 | 2 / 3 / 4 | x |  | proposed |  |
| ROLE-001 | WI-004 | 9 / 9 / 9 | x | 1 / 1 / 1 | confirmed | STK-001 |
| ROLE-002 | WI-004 | 2 / 2 / 2 | x |  | proposed |  |
"""


def _range(low: str, likely: str, high: str) -> Range:
    return Range(Decimal(low), Decimal(likely), Decimal(high))


def _work(name: str, likely: str, high: str) -> Planned:
    return Planned(name, _range("0", likely, high), "given")


def _verdicts(left: str, works: list[Planned]) -> list[str]:
    return [verdict for _work_, verdict in fit(Decimal(left), works)]


def _estimate(root: Path, text: str = ESTIMATE, round_: int = 1) -> None:
    folder = root / "knowledge" / "estimates" / "shop"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"estimate-r{round_}.md").write_bytes(text.encode("utf-8"))


# AC-45
def test_ac45_exact_limits():
    works = [_work("a", "2", "4"), _work("b", "3", "6")]
    assert _verdicts("10", works) == ["fits", "fits"]
    assert _verdicts("9.99", works) == ["fits", "uncertain"]
    assert _verdicts("5", works) == ["fits", "uncertain"]
    assert _verdicts("4.99", works) == ["fits", "move"]
    assert _verdicts("4", works) == ["fits", "move"]
    assert _verdicts("3.99", works) == ["uncertain", "move"]


# AC-45
def test_ac45_order_matters_and_moved_work_takes_no_hours():
    big, small = _work("big", "8", "8"), _work("small", "3", "3")
    assert _verdicts("8", [big, small]) == ["fits", "move"]
    assert _verdicts("8", [small, big]) == ["fits", "move"]
    assert _verdicts("5", [big, small]) == ["move", "fits"]


# AC-45
def test_ac45_nothing_left():
    assert _verdicts("0", [_work("a", "0.25", "0.5"), _work("b", "1", "1")]) == ["move", "move"]


# AC-45
def test_ac45_given_work_and_mark():
    assert parse_planned("Search|1|2,5|4") == Planned("Search", _range("1", "2.5", "4"), "given")
    assert parse_planned("Search|1|2|4|proposed").mark == "proposed"
    for text in ("", "a|1|2", "|1|2|3", "a|3|2|1", "a|-1|2|3", "a|1|x|3", "a|1|2|3|confirmed", "a|1|2|3|proposed|x"):
        with pytest.raises(ValueError):
            parse_planned(text)


# AC-45
def test_ac45_from_estimate(tmp_path):
    _estimate(tmp_path, ESTIMATE.replace("Login", "Old name"), 1)
    _estimate(tmp_path, ESTIMATE, 2)
    works = from_estimate(tmp_path, "shop", None)
    assert works == [Planned("WI-001 Login", _range("1.5", "3", "4.5"), "confirmed"),
                     Planned("WI-004 Tests", _range("3", "3", "3"), "proposed")]
    chosen = from_estimate(tmp_path, "shop", ["WI-003", "WI-002"])
    assert [(w.name, w.mark) for w in chosen] == [("WI-003 Reports", "proposed"), ("WI-002 Upkeep", "proposed")]


# AC-45
@pytest.mark.parametrize("slug, items", [
    ("shop", ["WI-009"]), ("shop", ["WI-001", "WI-001"]), ("shop", [""]), ("shop", []), ("other", None),
    ("../shop", None),
])
def test_ac45_from_estimate_fails(tmp_path, slug, items):
    _estimate(tmp_path)
    result = from_estimate(tmp_path, slug, items)
    assert isinstance(result, CheckResult) and result.status is CheckStatus.FAILED


# AC-45
def test_ac45_command_line_writes_nothing(tmp_path):
    plugin = tmp_path / "plugin"
    shutil.copytree(REPO / "core" / "zavisha_core", plugin / "lib" / "zavisha_core",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (plugin / "scripts").mkdir()
    script = shutil.copy(PLUGIN / "scripts" / "work_log.py", plugin / "scripts" / "work_log.py")
    root = tmp_path / "p"
    root.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "PYTHONPATH")}
    templates = PLUGIN / "templates" / "work-log"
    for period, pool in (("2026-11", "10"), ("2026-12", "none")):
        create_log(root, period, templates, date(2026, 12, 24), currency="EUR", owner="ROLE-001", pool=pool)
    added = add_entries(root, "2026-11", [
        {"date": "2026-11-03", "spec": "SPEC-developer", "hours": hours, "work": "Meeting", "evidence": ""}
        for hours in ("4", "")])
    assert all(r.status is CheckStatus.PASSED for r in added), added
    _estimate(root)

    def snapshot() -> dict[Path, bytes]:
        return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}

    def run(code: int, *args: str) -> str:
        done = subprocess.run([sys.executable, str(script), "fit", *args, "--root", str(root)], capture_output=True,
                              text=True, encoding="utf-8", env=env, timeout=120)
        assert done.returncode == code, done.stdout + done.stderr
        return done.stdout

    before = snapshot()
    period = ("--period", "2026-11")
    output = run(0, *period, "--work", "Search|1|2|3", "--work", "Export|3|4|6|proposed")
    for expected in ("fits: Search: 1 / 2 / 3 (given)", "uncertain: Export: 3 / 4 / 6 (proposed)", "left: 6",
                     "entries without hours: WL-002"):
        assert expected in output
    output = run(0, *period, "--estimate", "shop", "--items", "WI-001,WI-004")
    assert "fits: WI-001 Login: 1.5 / 3 / 4.5 (confirmed)" in output
    assert "uncertain: WI-004 Tests: 3 / 3 / 3 (proposed)" in output
    assert "no pool" in run(1, "--period", "2026-12", "--work", "Search|1|2|3")
    run(1, *period, "--work", "Search|3|2|1")
    run(1, *period, "--estimate", "shop", "--items", "WI-009")
    run(2, *period)
    run(2, *period, "--work", "Search|1|2|3", "--items", "WI-001")
    # AC-45: without a period the user is told which argument is missing
    missing = run(2, "--work", "Search|1|2|3")
    assert "the following arguments are required: --period" in missing
    assert snapshot() == before


# AC-45
@pytest.mark.parametrize("text, check_id", [
    (ESTIMATE.replace("artifact: estimate", "artifact: cost-case"), "estimate.type"),
    (ESTIMATE.replace("| Role | Work item |", "| Role | Item |"), "estimate.format"),
])
def test_ac45_unreadable_estimate_is_reported(tmp_path, text, check_id):
    _estimate(tmp_path, text)
    result = from_estimate(tmp_path, "shop", None)
    assert isinstance(result, CheckResult)
    assert result.check_id == check_id and result.status is CheckStatus.ERROR
