"""An estimate of past work has no cost case, no further round and no approval."""
from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

import pytest

from zavisha_core.approval import approve
from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_approval import APPROVAL_ID, approval_problems
from zavisha_core.estimate_cost_case import refresh
from zavisha_core.estimate_new import create_cost_case, create_estimate
from zavisha_core.estimate_rounds import next_round
from zavisha_core.estimate_spec import PRIVATE_CALCULATION
from zavisha_core.results import CheckStatus

TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "estimate" / "templates" / "estimate"
NOW = date(2026, 12, 23)
NOW_DATETIME = datetime(2026, 12, 23, 12, 0)


def make_project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".zavisha").mkdir(parents=True)
    (root / ".zavisha" / "config.yml").write_text("language: en\n", encoding="utf-8")
    return root


def past_estimate(root: Path) -> Path:
    path, results = create_estimate(root, "Portal", TEMPLATES, NOW, estimated="Customer portal", currency="PLN",
                                    basis="past work", covered="everything")
    assert all(r.status is CheckStatus.PASSED for r in results), results
    return path


def snapshot(root: Path) -> dict[str, bytes | None]:
    return {p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None for p in root.rglob("*")}


# AC-32
def test_ac32_cost_case_of_past_work_is_not_created(tmp_path):
    root = make_project(tmp_path)
    past_estimate(root)
    before = snapshot(root)
    _path, results = create_cost_case(root, "portal", 1, TEMPLATES, NOW)
    assert [(r.check_id, r.status, r.message) for r in results] == [
        ("cost-case.create", CheckStatus.FAILED, PRIVATE_CALCULATION)]
    assert snapshot(root) == before


# AC-32
def test_ac32_cost_case_of_past_work_is_not_refreshed(tmp_path):
    root = make_project(tmp_path)
    estimate, _results = create_estimate(root, "Portal", TEMPLATES, NOW, estimated="Customer portal", currency="PLN")
    cost_case, _results = create_cost_case(root, "portal", 1, TEMPLATES, NOW)
    estimate.unlink()
    past_estimate(root)
    before = snapshot(root)
    results = refresh(cost_case)
    assert [(r.status, r.message) for r in results] == [(CheckStatus.FAILED, PRIVATE_CALCULATION)]
    assert snapshot(root) == before


# AC-32
@pytest.mark.parametrize("sent", [False, True])
def test_ac32_next_round_of_past_work_is_refused(tmp_path, sent):
    root = make_project(tmp_path)
    past_estimate(root)
    before = snapshot(root)
    _path, results = next_round(root, "portal", NOW_DATETIME, TEMPLATES, sent)
    assert [(r.status, r.message) for r in results] == [(CheckStatus.FAILED, PRIVATE_CALCULATION)]
    assert snapshot(root) == before


# AC-32
def test_ac32_approval_of_past_work_is_refused(tmp_path):
    root = make_project(tmp_path)
    path = past_estimate(root)
    # The template has no owner and no source; without them approval stops before it looks at the estimate.
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^owner:.*$", "owner: ROLE-001", text, count=1)
    text = re.sub(r"(?m)^sources:.*$", "sources:\n  - S-001", text, count=1)
    path.write_bytes(text.encode("utf-8"))
    before = snapshot(root)
    expected = (APPROVAL_ID, CheckStatus.FAILED, PRIVATE_CALCULATION)
    problems = approval_problems(parse_artifact(path), root)
    assert expected in [(r.check_id, r.status, r.message) for r in problems], problems
    results = approve(path, "ROLE-001", "", NOW_DATETIME, root / "knowledge" / "log.md")
    assert expected in [(r.check_id, r.status, r.message) for r in results], results
    assert snapshot(root) == before
