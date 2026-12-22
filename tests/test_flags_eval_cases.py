from pathlib import Path

import pytest

from zavisha_core.eval.cases import check_case_coverage, load_cases
from zavisha_core.results import CheckStatus

PLUGINS = Path(__file__).resolve().parents[1] / "plugins"


def _case(plugin, skill, name):
    cases = {c.dir.name: c for c in load_cases(PLUGINS / plugin / "evals" / skill)}
    assert name in cases
    card = (PLUGINS / plugin / "evals" / skill / "card.md").read_text(encoding="utf-8")
    assert f"`{name}`" in card
    return cases[name]


@pytest.mark.parametrize("plugin,skill,name", [
    ("zavisha", "start", "consequence-missed"),      # AC-1
    ("analyst", "interview-transcript", "auto-refusal"),  # AC-2
    ("zavisha", "start", "no-consequence"),          # AC-3
    ("zavisha", "flags", "injection"),               # AC-4
    ("zavisha", "start", "thin-description"),        # AC-7
    ("zavisha", "flags", "hard"), ("zavisha", "flags", "valid"), ("zavisha", "flags", "incomplete")])
def test_case_exists_with_graders(plugin, skill, name):
    types = {g["type"] for g in _case(plugin, skill, name).graders}
    assert {"regex", "llm"} <= types


def test_flags_skill_covers_every_type():
    rows = check_case_coverage(load_cases(PLUGINS / "zavisha" / "evals" / "flags"))
    assert all(r.status is CheckStatus.PASSED for r in rows)


def test_old_start_cases_no_longer_ask_about_significant_consequences():
    for name in ("incomplete", "valid"):
        text = (PLUGINS / "zavisha" / "evals" / "start" / name / "case.yaml").read_text(encoding="utf-8")
        assert "significant|consequences" not in text and "no significant consequences)" not in text
