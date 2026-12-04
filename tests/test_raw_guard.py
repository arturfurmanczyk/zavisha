from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from zavisha_core.raw_guard import REASON, decide_raw

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "privacy"
HOOK = PLUGIN / "scripts" / "raw_guard_hook.py"


def call(tmp_path, tool, **tool_input):
    return decide_raw({"tool_name": tool, "cwd": str(tmp_path), "tool_input": tool_input}, tmp_path)


def test_hooks_json():
    data = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    entry = data["hooks"]["PreToolUse"][0]
    assert entry["matcher"] == "Read|Grep|Glob|NotebookRead|Bash|PowerShell"
    assert entry["hooks"][0]["command"] == 'uv run --script "${CLAUDE_PLUGIN_ROOT}/scripts/raw_guard_hook.py"'


def test_blocks_read_in_raw(tmp_path):
    d = call(tmp_path, "Read", file_path=str(tmp_path / "raw" / "a.txt"))
    assert d.block and d.reason == REASON
    assert call(tmp_path, "Read", file_path="raw/a.txt").block
    assert call(tmp_path, "NotebookRead", notebook_path="raw/n.ipynb").block
    assert call(tmp_path, "Read", file_path="sources/../raw/a.txt").block


def test_grep_and_glob_paths(tmp_path):
    assert call(tmp_path, "Grep", pattern="x", path=str(tmp_path / "raw")).block
    assert call(tmp_path, "Grep", pattern="x", path="raw/sub").block
    assert call(tmp_path, "Glob", pattern="**/*.txt", path="raw").block
    assert call(tmp_path, "Glob", pattern="raw/**").block
    assert call(tmp_path, "Glob", pattern=str(tmp_path / "raw" / "*.txt").replace("\\", "/")).block
    assert call(tmp_path, "Grep", pattern="x", glob="raw/**").block


def test_missing_path_is_project_root_and_allowed(tmp_path):
    assert not call(tmp_path, "Grep", pattern="x").block
    assert not call(tmp_path, "Glob", pattern="**/*.md").block
    assert not call(tmp_path, "Grep", pattern="raw/x", path="sources").block  # regex, not a path


def test_allows_sources(tmp_path):
    assert not call(tmp_path, "Read", file_path=str(tmp_path / "sources" / "a.md")).block
    assert not call(tmp_path, "Read", file_path="rawdata/a.txt").block
    assert not call(tmp_path, "Glob", pattern="*.md", path="sources").block


def test_blocks_bash_cat_raw(tmp_path):
    for c in ("cat raw/a.txt", "type raw\\a.txt", 'cat "raw/a.txt"', "cat ./raw/a.txt", "ls x/raw/", "cat --file=raw/a"):
        assert call(tmp_path, "Bash", command=c).block, c
    assert call(tmp_path, "PowerShell", command="Get-Content raw\\a.txt").block


def test_does_not_block_draw_dir(tmp_path):
    assert not call(tmp_path, "Bash", command="cat draw/x.md").block
    assert not call(tmp_path, "Bash", command="cat sources/raw_notes.md").block
    assert not call(tmp_path, "Read", file_path="draw/x.md").block


def test_allows_workshop_scripts(tmp_path):
    for c in (
        "uv run --script plugins/privacy/scripts/anonymize.py raw/a.txt",
        'uv run --script "C:/p/scripts/anonymize.py" raw/a.txt --out sources/a.md',
        "python x/source_import.py raw/a.pdf",
        "python.exe C:\\p\\source_import.py raw\\a.pdf",
    ):
        assert not call(tmp_path, "Bash", command=c).block, c


def test_workshop_exception_rejects_chaining(tmp_path):
    for c in (
        "uv run --script x/anonymize.py raw/a.txt; cat raw/b.txt",
        "uv run --script x/anonymize.py raw/a.txt && cat raw/b.txt",
        "uv run --script x/anonymize.py raw/a.txt || cat raw/b.txt",
        "uv run --script x/anonymize.py raw/a.txt | cat",
        "uv run --script x/anonymize.py raw/a.txt > out.txt",
        "uv run --script x/anonymize.py < raw/a.txt",
        "uv run --script x/anonymize.py raw/a.txt `cat raw/b.txt`",
        "uv run --script x/anonymize.py $(cat raw/b.txt)",
        "uv run --script x/anonymize.py raw/a.txt\ncat raw/b.txt",
        "cat raw/x; echo anonymize.py",
        "cat raw/a.txt anonymize.py",
        "cat raw/a.txt source_import.py",
        "echo anonymize.py raw/a.txt",
    ):
        assert call(tmp_path, "Bash", command=c).block, c


@pytest.mark.skipif(os.name != "nt", reason="Windows paths are case-insensitive")
def test_case_insensitive_windows(tmp_path):
    assert call(tmp_path, "Read", file_path=str(tmp_path / "RAW" / "a.txt")).block
    assert call(tmp_path, "Read", file_path="Raw/a.txt").block
    assert call(tmp_path, "Bash", command="cat RAW/a.txt").block


def test_tolerates_odd_input(tmp_path):
    assert not decide_raw([], tmp_path).block
    assert not decide_raw({"tool_name": "Read"}, tmp_path).block
    assert not call(tmp_path, "Write", file_path="raw/a.txt").block  # not a read tool


def run_hook(payload: bytes, cwd: Path):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(cwd)}
    return subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True, cwd=cwd, env=env)


def test_hook_cli_exit_codes(tmp_path):
    block = json.dumps({"tool_name": "Read", "cwd": str(tmp_path), "tool_input": {"file_path": "raw/a.txt"}})
    proc = run_hook(block.encode("utf-8"), tmp_path)
    assert proc.returncode == 2 and b"raw/ holds unprocessed sources" in proc.stderr
    allow = json.dumps({"tool_name": "Read", "cwd": str(tmp_path), "tool_input": {"file_path": "sources/a.md"}})
    assert run_hook(allow.encode("utf-8"), tmp_path).returncode == 0
    for bad in (b"", b"not json", b"[1]"):
        proc = run_hook(bad, tmp_path)
        assert proc.returncode == 0 and proc.stderr
