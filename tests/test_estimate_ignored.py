from __future__ import annotations

import subprocess
from pathlib import Path

from zavisha_core.profiles import profile_defaults
from zavisha_core.results import CheckStatus
from zavisha_core.scaffold import apply_changes, plan_init
from zavisha_core.upgrade import plan_upgrade

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "zavisha" / "templates"

OLD_BLOCK_LINES = [
    "raw/",
    ".zavisha/changes/*/progress.md",
    ".zavisha/gates/",
    ".zavisha/secrets/",
    ".zavisha/local-llm.log",
    ".zavisha/publish/runs/",
    ".zavisha/state/",
]
# the lines a block from before 1.25.0 lacks: those of estimates, then those of legal briefs
NEW_LINES = [".zavisha/estimate/", "exports/estimates/", ".zavisha/cache/", "exports/legal/"]


def _by_path(changes):
    return {c.path.as_posix(): c for c in changes}


# AC-9
def test_ac9_plan_init_puts_estimate_paths_in_new_gitignore(tmp_path):
    change = _by_path(plan_init(tmp_path, profile_defaults("ai-native"), TEMPLATES))[".gitignore"]
    assert change.action == "create"
    lines = change.content.splitlines()
    for line in NEW_LINES:
        assert line in lines
    end = lines.index("# zavisha:end")
    assert lines[end - len(NEW_LINES):end] == NEW_LINES


# AC-9
def test_ac9_upgrade_of_old_block_adds_only_the_new_paths_and_keeps_user_lines(tmp_path):
    results = apply_changes(tmp_path, plan_init(tmp_path, profile_defaults("ai-native"), TEMPLATES))
    assert all(r.status is CheckStatus.PASSED for r in results), results
    prefix = "# Mine\nnode_modules/\n"
    suffix = "\n# tail by user\ntmp/\n"
    old_text = prefix + "# zavisha:begin\n" + "\n".join(OLD_BLOCK_LINES) + "\n# zavisha:end\n" + suffix
    (tmp_path / ".gitignore").write_bytes(old_text.encode("utf-8"))
    changes, _notes = plan_upgrade(tmp_path, TEMPLATES)
    change = _by_path(changes)[".gitignore"]
    assert change.action == "update"
    expected = (prefix + "# zavisha:begin\n" + "\n".join(OLD_BLOCK_LINES + NEW_LINES)
                + "\n# zavisha:end\n" + suffix)
    assert change.content == expected


# AC-9
def test_ac9_git_check_ignore_accepts_estimate_paths(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    subprocess.run(["git", "-C", str(project), "init", "-q", "-b", "main"], check=True, capture_output=True)
    change = _by_path(plan_init(project, profile_defaults("ai-native"), TEMPLATES))[".gitignore"]
    (project / ".gitignore").write_bytes(change.content.encode("utf-8"))
    for rel in (".zavisha/estimate/rates.yml", "exports/estimates/shop/estimate-r1.xlsx"):
        proc = subprocess.run(["git", "-C", str(project), "check-ignore", "-q", rel], capture_output=True)
        assert proc.returncode == 0, rel
    proc = subprocess.run(["git", "-C", str(project), "check-ignore", "-q", "knowledge/index.md"],
                          capture_output=True)
    assert proc.returncode != 0
