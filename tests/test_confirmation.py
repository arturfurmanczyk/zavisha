import subprocess
import sys
from pathlib import Path

import pytest

from zavisha_core.confirmation import render

REPO = Path(__file__).resolve().parents[1]
I18N = REPO / "core" / "zavisha_core" / "i18n"
SCRIPT = REPO / "plugins" / "analyst" / "scripts" / "confirmation.py"

TRANSCRIPT = """---
artifact: interview-transcript
---

# Interview transcript

<!-- section: findings -->
## Findings

| ID | Kind | Finding | Time | Speaker |
|----|------|---------|------|---------|
| F-001 | relation | Bookings are made one day ahead | 00:02:10 | Person A |
| F-002 | observation | The calendar is kept on paper | 00:04:00 | Person A |
| F-003 | conclusion | Double bookings come from the paper calendar | 00:06:30 | Person A |
| F-004 | proposal | One shared booking list would remove conflicts | 00:08:00 | Person B |
| F-NNN | observation | <finding> | 00:00:00 | <speaker> |

<!-- section: open-questions -->
## Open questions

| ID | Question | Owner | Status |
|----|----------|-------|--------|
| Q-007 | Who may cancel a booking? | TBD | open |
| Q-008 | Old question | TBD | closed |
"""

DOMAIN = """<!-- section: discrepancies -->
## Discrepancies

| ID | What differs | Version A | Version B | Status |
|----|--------------|-----------|-----------|--------|
| DISC-003 | booking lead time | one day (INT-002@00:02:10) | two days (S-001#page-1) | open |
| DISC-004 | room count | 3 (INT-009) | 4 | open |
| DISC-005 | Example: refund window | 14 days | 30 days | open |
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "knowledge" / "analysis" / "interviews").mkdir(parents=True)
    path = tmp_path / "knowledge" / "analysis" / "interviews" / "INT-002-transcript.md"
    path.write_text(TRANSCRIPT, encoding="utf-8")
    (tmp_path / "knowledge" / "domain.md").write_text(DOMAIN, encoding="utf-8")
    return tmp_path, path


def test_sheet_groups_findings_and_open_points(project):
    root, path = project
    text = render(path, root, "en", I18N)
    noted, check, still_open = text.split("## ")[1:]
    assert "F-001 (00:02:10): Bookings are made one day ahead" in noted and "F-002" in noted
    assert "F-003" in check and "F-004" in check and "F-001" not in check
    assert "Q-007: Who may cancel a booking?" in still_open and "Q-008" not in still_open
    assert "DISC-003: booking lead time" in still_open
    assert "DISC-004" not in still_open and "DISC-005" not in still_open
    assert "Person A" not in text and "Person B" not in text and "F-NNN" not in text
    assert text.startswith("# Confirmation sheet: INT-002")


def test_sheet_in_polish_with_empty_list(tmp_path):
    path = tmp_path / "INT-003-transcript.md"
    path.write_text(TRANSCRIPT.split("| F-001")[0] + "\n", encoding="utf-8")
    text = render(path, tmp_path, "pl", I18N)
    assert text.startswith("# Arkusz do potwierdzenia: INT-003")
    assert "## Co zanotowaliśmy\n\n- brak" in text


def test_not_a_transcript_raises(tmp_path):
    path = tmp_path / "notes.md"
    path.write_text("# Notes\n", encoding="utf-8")
    with pytest.raises(ValueError):
        render(path, tmp_path, "en", I18N)


def test_cli(project):
    root, path = project
    ok = subprocess.run([sys.executable, str(SCRIPT), str(path), "--root", str(root)],
                        capture_output=True, text=True, encoding="utf-8")
    assert ok.returncode == 0, ok.stderr
    assert "Please confirm" in ok.stdout
    missing = subprocess.run([sys.executable, str(SCRIPT), str(root / "nope.md")],
                             capture_output=True, text=True, encoding="utf-8")
    assert missing.returncode == 2
