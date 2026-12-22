"""The change record and the phase checklists (Definition of Ready/Done) follow the content language."""
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from zavisha_core.changes import new_change, write_phase_files

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "zavisha" / "scripts" / "change.py"
NOW = datetime(2026, 12, 15, 9, 30, 15)


def _project(tmp_path: Path, lang: str | None) -> Path:
    if lang:
        (tmp_path / ".zavisha").mkdir()
        (tmp_path / ".zavisha" / "config.yml").write_text(f"language: {lang}\n", encoding="utf-8")
    return tmp_path


def test_change_record_polish(tmp_path):
    d = new_change(_project(tmp_path, "pl"), "Spróbuj", "explore", NOW)
    body = (d / "change.md").read_text(encoding="utf-8")
    assert "# Rekord zmiany\n" in body
    assert "<!-- section: way-and-why -->\n## Sposób pracy i uzasadnienie\n" in body
    assert "## Kryterium oceny\n" in body and "## Budżet\n" in body and "## Zmiany sposobu pracy\n" in body
    assert "Podaj wybrany sposób pracy (`team`, `explore` albo `full`)" in body
    assert "way: explore" in body and "Way and why" not in body
    assert "Impact analysis" not in body and "Analiza wpływu" not in body


@pytest.mark.parametrize("way", ["team", "explore", "full"])
def test_change_record_polish_has_flags_section(tmp_path, way):
    d = new_change(_project(tmp_path, "pl"), "Spróbuj", way, NOW)
    body = (d / "change.md").read_text(encoding="utf-8")
    assert "<!-- section: flags -->\n## Sygnały konsekwencji\n" in body
    assert "Consequence flags" not in body
    assert "Way kept: <way> (FLAG-NNN)" in body
    assert "Decyzja o pozostaniu na lżejszej ścieżce" in body


def test_change_record_english_without_config(tmp_path):
    d = new_change(tmp_path, "Try", "full", NOW)
    body = (d / "change.md").read_text(encoding="utf-8")
    assert "## Way and why\n" in body and "## Impact analysis\n" in body
    assert "<!-- section: impact-analysis -->" in body


@pytest.mark.parametrize("way", ["team", "explore", "full"])
def test_new_change_has_problem_and_goal_first(tmp_path, way):
    d = new_change(tmp_path, "Try", way, NOW)
    body = (d / "change.md").read_text(encoding="utf-8")
    first = re.search(r"<!-- section: ([a-z0-9-]+) -->", body)
    assert first and first.group(1) == "problem-and-goal"
    section = body.split("<!-- section: problem-and-goal -->", 1)[1].split("<!-- section:", 1)[0]
    assert "## Problem and goal\n" in section
    for label in ("Problem:", "Goal:", "Stated solution:"):
        assert re.search(rf"^{label} <", section, re.M), label


def test_problem_and_goal_localized_pl(tmp_path):
    d = new_change(_project(tmp_path, "pl"), "Spróbuj", "explore", NOW)
    body = (d / "change.md").read_text(encoding="utf-8")
    section = body.split("<!-- section: problem-and-goal -->", 1)[1].split("<!-- section:", 1)[0]
    assert "## Problem i cel\n" in section and "Problem and goal" not in section
    for label in ("Problem:", "Goal:", "Stated solution:"):
        assert re.search(rf"^{label} <", section, re.M), label
    assert "PROB-" in section and "ASSUMPTION" in section


@pytest.mark.parametrize("lang,ready,done", [
    ("pl", "Faza może się zacząć tylko wtedy", "Faza jest zamknięta tylko wtedy"),
    ("en", "A phase may start only when", "A phase is closed only when"),
])
def test_phase_files(tmp_path, lang, ready, done):
    d = new_change(_project(tmp_path, lang), "Phased", "team", NOW)
    written = write_phase_files(d)
    assert sorted(p.name for p in written) == ["dod.md", "dor.md"]
    assert ready in (d / "dor.md").read_text(encoding="utf-8")
    assert done in (d / "dod.md").read_text(encoding="utf-8")
    assert "- [ ] " in (d / "dod.md").read_text(encoding="utf-8")


def test_phase_files_never_overwrite(tmp_path):
    d = new_change(_project(tmp_path, "pl"), "Phased", "team", NOW)
    (d / "dor.md").write_text("mine\n", encoding="utf-8")
    written = write_phase_files(d)
    assert [p.name for p in written] == ["dod.md"]
    assert (d / "dor.md").read_text(encoding="utf-8") == "mine\n"


def test_phase_files_needs_a_change_dir(tmp_path):
    with pytest.raises(ValueError):
        write_phase_files(tmp_path)


def test_phase_files_cli(tmp_path):
    d = new_change(_project(tmp_path, "pl"), "Phased", "team", NOW)
    proc = subprocess.run([sys.executable, str(SCRIPT), "phase-files", str(d.relative_to(tmp_path)),
                           "--root", str(tmp_path)], capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    assert "dor.md" in proc.stdout and "dod.md" in proc.stdout
    assert "Definition of Ready (warunki rozpoczęcia fazy)" in (d / "dor.md").read_text(encoding="utf-8")
