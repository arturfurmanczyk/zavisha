from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact, parse_text
from zavisha_core.estimate_calc import write_totals
from zavisha_core.estimate_checks import check_estimate_artifact
from zavisha_core.estimate_confirm import confirm
from zavisha_core.estimate_digest import content_digest, is_frozen, mark_sent, set_meta
from zavisha_core.results import CheckStatus

NOW = datetime(2026, 12, 23, 12, 0)
TEXT = "---\nartifact: estimate\nstatus: draft\nversion: '0.1'\ninputs: []\n---\nbody line\nsecond line\n"


def _file(root: Path, text: str, name: str = "estimate-r1.md") -> Path:
    path = root / "knowledge" / "estimates" / "demo" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _digest(text: str) -> str:
    return content_digest(parse_text(text, Path("estimate-r1.md")))


def _frozen(root: Path, path: Path) -> list:
    results = check_estimate_artifact(parse_artifact(path), root, "en")
    return [r for r in results if r.check_id == "estimate.frozen"]


# AC-12
def test_ac_12_digest_ignores_line_endings_and_approval_keys():
    assert _digest(TEXT) == _digest(TEXT.replace("\n", "\r\n"))
    changed = TEXT.replace("status: draft", "status: approved").replace("'0.1'", "'0.2'")
    for key in ("verified_by", "digest", "sent"):
        changed = set_meta(changed, key, "x")
    assert _digest(changed) == _digest(TEXT)
    assert _digest(TEXT.replace("second line", "third line")) != _digest(TEXT)
    assert _digest(TEXT.replace("inputs: []", "inputs: [a.md]")) != _digest(TEXT)


# AC-12
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_ac_12_set_meta_sets_or_adds_one_line(newline):
    text = TEXT.replace("\n", newline)
    assert set_meta(text, "status", "approved") == text.replace("status: draft", "status: approved")
    assert set_meta(text, "sent", "2026-12-23") == text.replace(
        f"inputs: []{newline}", f"inputs: []{newline}sent: 2026-12-23{newline}")


# AC-12
def test_ac_12_set_meta_without_frontmatter_raises():
    with pytest.raises(ValueError):
        set_meta("body only\n", "sent", "2026-12-23")


# AC-12
@pytest.mark.parametrize("name, artifact", [("estimate-r1.md", "estimate"), ("cost-case-r1.md", "cost-case")])
def test_ac_12_marked_round_passes_until_it_changes(tmp_path, name, artifact):
    path = _file(tmp_path, TEXT.replace("artifact: estimate", f"artifact: {artifact}").replace("\n", "\r\n"), name)
    assert [r.status for r in mark_sent(path, NOW)] == [CheckStatus.PASSED]
    marked = path.read_bytes()
    art = parse_artifact(path)
    assert str(art.meta["sent"]) == "2026-12-23" and art.meta["digest"] == content_digest(art)
    assert is_frozen(art) and b"\n" not in marked.replace(b"\r\n", b"")
    assert [r.status for r in mark_sent(path, datetime(2027, 1, 1))] == [CheckStatus.SKIPPED]
    assert path.read_bytes() == marked
    expected = [CheckStatus.PASSED] if artifact == "estimate" else []
    assert [r.status for r in _frozen(tmp_path, path)] == expected
    path.write_bytes(marked.replace(b"second line", b"third line"))
    results = _frozen(tmp_path, path)
    assert [r.status for r in results] == [CheckStatus.FAILED] and "/estimate:revise" in results[0].message


# AC-12
def test_ac_12_approved_round_without_digest_fails_and_is_not_marked(tmp_path):
    path = _file(tmp_path, TEXT.replace("status: draft", "status: approved"))
    before = path.read_bytes()
    assert [r.status for r in mark_sent(path, NOW)] == [CheckStatus.SKIPPED]
    assert path.read_bytes() == before
    assert [r.status for r in _frozen(tmp_path, path)] == [CheckStatus.FAILED]


# AC-12
def test_ac_12_draft_without_digest_is_skipped(tmp_path):
    path = _file(tmp_path, set_meta(TEXT, "digest", '""'))
    assert not is_frozen(parse_artifact(path))
    assert [r.status for r in _frozen(tmp_path, path)] == [CheckStatus.SKIPPED]


# AC-12
def test_ac_12_other_artifacts_are_not_marked(tmp_path):
    path = _file(tmp_path, TEXT.replace("artifact: estimate", "artifact: gaps"))
    before = path.read_bytes()
    assert [r.status for r in mark_sent(path, NOW)] == [CheckStatus.FAILED]
    assert path.read_bytes() == before


# AC-12
def test_ac_12_sent_draft_refuses_totals_and_confirmation(tmp_path):
    path = _file(tmp_path, TEXT)
    mark_sent(path, NOW)
    before = path.read_bytes()
    assert [(r.check_id, r.status) for r in write_totals(path)] == [("estimate.frozen", CheckStatus.FAILED)]
    results = confirm(path, [("ROLE-001", "WI-001")], "STK-001")
    assert "estimate.frozen" in {r.check_id for r in results}
    assert path.read_bytes() == before


# AC-12
def test_ac_12_unreadable_file_is_an_error(tmp_path):
    path = _file(tmp_path, TEXT)
    path.write_bytes(b"\xff\xfe\x00")
    assert [r.status for r in mark_sent(path, NOW)] == [CheckStatus.ERROR]
    assert [r.status for r in mark_sent(tmp_path / "none.md", NOW)] == [CheckStatus.ERROR]


# AC-12: the digest key is on a second line too, so the edit would not give the expected frontmatter
def test_ac_12_frontmatter_that_cannot_be_edited_is_left_alone(tmp_path):
    path = _file(tmp_path, TEXT.replace("inputs: []", "digest:\n  ''\ninputs: []"))
    before = path.read_bytes()
    results = mark_sent(path, NOW)
    assert results and all(r.status is not CheckStatus.PASSED for r in results)
    assert path.read_bytes() == before
