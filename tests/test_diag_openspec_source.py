import re
from datetime import date
from pathlib import Path

from zavisha_core.architecture_checks import check_arch_artifact
from zavisha_core.architecture_spec import create_arch_artifact
from zavisha_core.artifact import parse_artifact
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "architect" / "templates" / "architecture"
NOW = date(2026, 3, 1)
CHANGE = "openspec/changes/add-x/proposal.md"


def _source_statuses(tmp_path, source):
    path, _ = create_arch_artifact(tmp_path, "impact-analysis", TEMPLATES, NOW, slug="sample")
    text = path.read_text(encoding="utf-8")
    row = f"| IMP-001 | SYS-001 | slower | change | {source} |"
    new, n = re.subn(r"^\| IMP-NNN .*$", lambda m: row, text, count=1, flags=re.M)
    assert n == 1
    path.write_text(new, encoding="utf-8")
    results = check_arch_artifact(parse_artifact(path), tmp_path, "en")
    return [r.status for r in results if r.check_id == "arch.source"]


def _write(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# x\n", encoding="utf-8")


def test_z8_existing_change_file_is_a_source(tmp_path):
    _write(tmp_path / CHANGE)
    statuses = _source_statuses(tmp_path, CHANGE)
    assert statuses and CheckStatus.FAILED not in statuses


def test_z8_missing_file_is_not(tmp_path):
    assert CheckStatus.FAILED in _source_statuses(tmp_path, CHANGE)


def test_z8_path_that_leaves_the_folder_is_not(tmp_path):
    _write(tmp_path / "secret.md")
    (tmp_path / "openspec" / "changes").mkdir(parents=True)
    assert CheckStatus.FAILED in _source_statuses(tmp_path, "openspec/changes/../../secret.md")
