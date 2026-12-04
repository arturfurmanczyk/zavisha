from __future__ import annotations

import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from atelier_core.approval import approve
from atelier_core.artifact import parse_artifact
from atelier_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 4, 10, 30)

DRAFT = """---
# keep this comment
layer: product
version: "0.3"
date: 2026-01-01
owner: Ann
review_by: 2026-07-01
status: draft
ai_generated: true
sources:
  - docs/interview.md
---

# Product

<!-- section: purpose -->
Body text.
"""


def make(tmp_path: Path, text: str = DRAFT, newline: str = "\n") -> tuple[Path, Path]:
    art = tmp_path / "knowledge" / "product.md"
    art.parent.mkdir(parents=True, exist_ok=True)
    with art.open("w", encoding="utf-8", newline="") as fh:
        fh.write(text.replace("\n", newline))
    return art, tmp_path / "knowledge" / "log.md"


def test_approve_sets_status_verified_and_logs(tmp_path):
    art, log = make(tmp_path)
    results = approve(art, "Ann", "looks right", NOW, log)
    assert any(r.check_id == "approval.approve" and r.status is CheckStatus.PASSED for r in results)
    parsed = parse_artifact(art)
    assert parsed.meta["status"] == "approved"
    assert parsed.meta["verified_by"] == "Ann/2026-12-04"
    text = art.read_text(encoding="utf-8")
    assert "# keep this comment" in text
    assert "Body text." in text
    log_text = log.read_text(encoding="utf-8")
    assert log_text.startswith("# Knowledge log")
    assert "| Date | Action | File | By | Note |" in log_text
    assert "| 2026-12-04 | approve | knowledge/product.md | Ann | looks right |" in log_text


def test_approve_appends_to_existing_log(tmp_path):
    art, log = make(tmp_path)
    log.write_text("# Knowledge log\n\n| Date | Action | File | By | Note |\n|---|---|---|---|---|\n| old | x | y | z | w |\n", encoding="utf-8")
    approve(art, "Ann", "", NOW, log)
    rows = log.read_text(encoding="utf-8").splitlines()
    assert rows[-2] == "| old | x | y | z | w |"
    assert rows[-1].startswith("| 2026-12-04 | approve |")


def test_approve_refuses_when_sources_empty(tmp_path):
    art, log = make(tmp_path, DRAFT.replace("sources:\n  - docs/interview.md\n", "sources: []\n"))
    before = art.read_bytes()
    results = approve(art, "Ann", "", NOW, log)
    assert any(r.status is CheckStatus.FAILED for r in results)
    assert art.read_bytes() == before
    assert not log.exists()


def test_approve_refuses_unparseable_file(tmp_path):
    art, log = make(tmp_path, "no frontmatter here\n")
    results = approve(art, "Ann", "", NOW, log)
    assert any(r.status is CheckStatus.ERROR for r in results)
    assert art.read_text(encoding="utf-8") == "no frontmatter here\n"


@pytest.mark.parametrize("old,new", [("0.3", "0.4"), ("1.9", "1.10"), ("0.1", "0.2")])
def test_version_bumped_minor(tmp_path, old, new):
    art, log = make(tmp_path, DRAFT.replace('"0.3"', f'"{old}"'))
    approve(art, "Ann", "", NOW, log)
    assert f'version: "{new}"' in art.read_text(encoding="utf-8")
    assert parse_artifact(art).meta["version"] == new


def test_version_accepts_float_input(tmp_path):
    art, log = make(tmp_path, DRAFT.replace('"0.3"', "0.3"))
    approve(art, "Ann", "", NOW, log)
    assert 'version: "0.4"' in art.read_text(encoding="utf-8")


def test_existing_verified_by_replaced_not_duplicated(tmp_path):
    art, log = make(tmp_path, DRAFT.replace("status: draft\n", "status: draft\nverified_by: old/2020-01-01\n"))
    approve(art, "Bob", "", NOW, log)
    text = art.read_text(encoding="utf-8")
    assert text.count("verified_by:") == 1
    assert parse_artifact(art).meta["verified_by"] == "Bob/2026-12-04"


def test_crlf_preserved(tmp_path):
    art, log = make(tmp_path, newline="\r\n")
    approve(art, "Ann", "", NOW, log)
    data = art.read_bytes()
    assert b"\r\n" in data
    assert data.count(b"\n") == data.count(b"\r\n")
    assert parse_artifact(art).meta["status"] == "approved"


def test_pipe_in_note_is_escaped(tmp_path):
    art, log = make(tmp_path)
    approve(art, "Ann", "a|b", NOW, log)
    assert "a\\|b" in log.read_text(encoding="utf-8")


def test_cli_approves_and_exit_code(tmp_path):
    art, _ = make(tmp_path)
    script = REPO / "plugins" / "atelier" / "scripts" / "approve.py"
    env = {"PYTHONPATH": str(REPO / "core"), "PATH": "", "SYSTEMROOT": "C:\\Windows"}
    proc = subprocess.run(
        [sys.executable, str(script), "knowledge/product.md", "--by", "Ann", "--note", "ok"],
        cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    assert "approval.approve" in proc.stdout
    assert parse_artifact(art).meta["status"] == "approved"
    assert "| approve | knowledge/product.md | Ann | ok |" in (tmp_path / "knowledge" / "log.md").read_text(encoding="utf-8")


def test_already_approved_refused_nothing_written(tmp_path):
    art, log = make(tmp_path, DRAFT.replace("status: draft", "status: approved\nverified_by: X/2026-01-01"))
    before = art.read_bytes()
    results = approve(art, "Ann", "", NOW, log)
    assert [r.check_id for r in results] == ["approval.status"]
    assert results[0].status is CheckStatus.FAILED
    assert art.read_bytes() == before and not log.exists()


def test_multiline_value_edit_rejected_untouched(tmp_path):
    art, log = make(tmp_path, DRAFT.replace('version: "0.3"', "version: >-\n  0.3"))
    before = art.read_bytes()
    results = approve(art, "Ann", "", NOW, log)
    assert any(r.check_id == "approval.edit" and r.status is CheckStatus.ERROR for r in results)
    assert art.read_bytes() == before and not log.exists()


def test_artifact_write_failure_reports_log_row(tmp_path, monkeypatch):
    art, log = make(tmp_path)
    real = Path.write_bytes

    def boom(self, data):
        if self == art:
            raise OSError("disk full")
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", boom)
    results = approve(art, "Ann", "", NOW, log)
    assert results[0].check_id == "approval.write" and results[0].status is CheckStatus.ERROR
    assert "log row" in results[0].message
