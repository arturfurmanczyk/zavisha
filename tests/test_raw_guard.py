from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from fakes.project import init_zavisha
from zavisha_core.raw_guard import REASON, REASON_SCRIPT_HINT, REASON_SEARCH, decide_raw

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "privacy"
HOOK = PLUGIN / "scripts" / "raw_guard_hook.py"


def call(tmp_path, tool, **tool_input):
    return decide_raw({"tool_name": tool, "cwd": str(tmp_path), "tool_input": tool_input}, tmp_path)


GUARD_PLUGINS = ("privacy", "analyst")  # R40: the guard comes with either plugin


@pytest.mark.parametrize("plugin", GUARD_PLUGINS)
def test_hooks_json(plugin):
    data = json.loads((REPO / "plugins" / plugin / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    entry = data["hooks"]["PreToolUse"][0]
    assert entry["matcher"] == "Read|Grep|Glob|NotebookRead|Bash|PowerShell"
    assert entry["hooks"][0]["command"] == 'python "${CLAUDE_PLUGIN_ROOT}/scripts/raw_guard_hook.py"'
    assert (REPO / "plugins" / plugin / "scripts" / "raw_guard_hook.py").is_file()
    assert (REPO / "plugins" / plugin / "lib" / "zavisha_core" / "raw_guard.py").is_file()


def test_analyst_hook_script_mirrors_privacy():
    names = [REPO / "plugins" / p / "scripts" / "raw_guard_hook.py" for p in GUARD_PLUGINS]
    assert names[0].read_bytes() == names[1].read_bytes()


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
    assert call(tmp_path, "Read", file_path="\\\\?\\" + str(tmp_path / "raw" / "a.txt")).block


def test_missing_path_is_project_root_and_allowed_without_raw(tmp_path):
    assert not call(tmp_path, "Grep", pattern="x").block
    assert not call(tmp_path, "Glob", pattern="**/*.md").block
    assert not call(tmp_path, "Grep", pattern="raw/x", path="sources").block  # regex, not a path


def test_search_over_root_blocked_when_raw_exists(tmp_path):
    (tmp_path / "raw").mkdir()
    (tmp_path / "sources").mkdir()
    for tool, extra in (("Grep", {"pattern": "PESEL"}), ("Grep", {"pattern": "x", "path": "."}),
                        ("Grep", {"pattern": "x", "path": str(tmp_path)}), ("Glob", {"pattern": "**/*.md"}),
                        ("Glob", {"pattern": "raw*/**"}), ("Glob", {"pattern": "{raw,x}/**"}),
                        ("Glob", {"pattern": "*/a.txt"}), ("Glob", {"pattern": "RAW/**"})):
        assert call(tmp_path, tool, **extra).block, (tool, extra)
    d = call(tmp_path, "Grep", pattern="x")
    assert d.reason == REASON_SEARCH and "path=sources/" in d.reason
    assert call(tmp_path, "Glob", pattern=str(tmp_path / "r*" / "a.txt").replace("\\", "/")).block
    assert not call(tmp_path, "Grep", pattern="x", path="sources").block
    assert not call(tmp_path, "Glob", pattern="**/*.md", path="sources").block
    assert not call(tmp_path, "Glob", pattern="sources/**").block
    assert not call(tmp_path, "Read", file_path="sources/a.md").block


@pytest.mark.skipif(os.name != "nt", reason="Windows paths are case-insensitive")
def test_search_base_case_insensitive_windows(tmp_path):
    (tmp_path / "raw").mkdir()
    assert call(tmp_path, "Glob", pattern="*/a.txt", path=str(tmp_path).upper()).block


def test_glob_without_pattern_and_without_raw_has_no_reason(tmp_path):
    d = call(tmp_path, "Glob")
    assert not d.block and d.reason == ""


def test_allows_sources(tmp_path):
    assert not call(tmp_path, "Read", file_path=str(tmp_path / "sources" / "a.md")).block
    assert not call(tmp_path, "Read", file_path="rawdata/a.txt").block
    assert not call(tmp_path, "Glob", pattern="*.md", path="sources").block


def test_blocks_bash_cat_raw(tmp_path):
    for c in ("cat raw/a.txt", "type raw\\a.txt", 'cat "raw/a.txt"', "cat ./raw/a.txt", "ls x/raw/", "cat --file=raw/a",
              "cat {raw,x}/a.txt", "cat x,raw/a.txt", "cat (raw/a.txt)", "cat @raw/a"):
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
        "python plugins/analyst/scripts/source_import.py raw/a.pdf",
        "python.exe -I C:\\p\\scripts\\source_import.py raw\\a.pdf",
        'uv run --script "C:/p/plugins/privacy/scripts/anonymize.py" raw/a.txt',
        "uv run --quiet --with pyyaml x/scripts/anonymize.py raw/a.txt",
    ):
        assert not call(tmp_path, "Bash", command=c).block, c


def test_workshop_exception_dropped_with_root_or_level(tmp_path):
    for c in (
        "uv run --script x/scripts/anonymize.py raw/a.txt --out notes/a.txt --level off",
        "uv run --script x/scripts/anonymize.py raw/a.txt --out notes/a.txt --level=rules",
        "python x/scripts/source_import.py raw/a.pdf --root C:/tmp/fake",
        "python x/scripts/source_import.py raw/a.pdf --root=C:/tmp/fake",
        'uv run --script "C:/p/scripts/anonymize.py" raw/a.txt --out sources/a.md --LEVEL off',
    ):
        d = call(tmp_path, "Bash", command=c)
        assert d.block, c
        assert "--root" in d.reason and "--level" in d.reason


def test_block_reason_names_import_commands(tmp_path):
    reason = call(tmp_path, "Bash", command="cat raw/a.txt").reason
    assert "/analyst:source-import" in reason and "/zavisha:ingest" in reason


UV_BAD_FLAGS = ("--index-url", "--cache-dir", "-i", "--default-index", "--extra-index-url", "-f", "--find-links",
                "--with-editable", "--config-file", "--package", "--python-platform", "--project", "--directory")


def test_uv_unlisted_flags_are_rejected(tmp_path):
    for flag in UV_BAD_FLAGS:
        c = f"uv run {flag} x/scripts/anonymize.py cat raw/a.txt"
        assert call(tmp_path, "Bash", command=c).block, c
        assert call(tmp_path, "Bash", command=f"uv run --quiet {flag}=v x/scripts/anonymize.py raw/a.txt").block


def test_uv_allowlisted_flags_are_accepted(tmp_path):
    for c in (
        "uv run --with pyyaml --script C:/p/plugins/privacy/scripts/anonymize.py raw/a.txt",
        "uv run -w pyyaml -q --no-project --isolated x/scripts/anonymize.py raw/a.txt",
        "uv run --python 3.12 -p 3.12 --with=pyyaml --python=3.12 x/scripts/source_import.py raw/a.pdf",
    ):
        assert not call(tmp_path, "Bash", command=c).block, c


def test_script_call_block_reason_has_hint(tmp_path):
    d = call(tmp_path, "Bash", command="python x/anonymize.py raw/a.txt")
    assert d.block and d.reason == REASON + REASON_SCRIPT_HINT and "$ { } ( ) & ; |" in d.reason
    assert call(tmp_path, "Bash", command="cat raw/a.txt").reason == REASON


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
        "uv run cat raw/b.txt x/anonymize.py",
        "uv run cat raw/b.txt x/scripts/anonymize.py",
        "python -c \"print(open('raw/b.txt').read())\" anonymize.py",
        "python -c \"print(open('raw/b.txt').read())\" x/scripts/anonymize.py",
        "python -m http.server x/scripts/anonymize.py raw/a",
        "python x/scripts/anonymize.py raw/a.txt & cat raw/b.txt",
        "python x/scripts/anonymize.py raw/a.txt & Get-Content raw/b.txt",
        "python x/scripts/anonymize.py (Get-Content raw/b.txt)",
        "python x/scripts/anonymize.py @(Get-Content raw/b.txt)",
        "python x/scripts/anonymize.py {raw/b.txt}",
        "python x/scripts/anonymize.py $HOME raw/a.txt",
        "python x/anonymize.py raw/a.txt",
        "python source_import.py raw/a.pdf",
        "python x/scripts/other.py raw/a.txt",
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


def run_hook(payload: bytes, cwd: Path, hook: Path = HOOK):
    """Run the hook in `cwd`, a project initialised with /zavisha:init and named by CLAUDE_PROJECT_DIR."""
    init_zavisha(cwd)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(cwd)}
    return subprocess.run([sys.executable, str(hook)], input=payload, capture_output=True, cwd=cwd, env=env)


@pytest.mark.parametrize("plugin", GUARD_PLUGINS)
def test_hook_cli_blocks_raw_read(tmp_path, plugin):
    hook = REPO / "plugins" / plugin / "scripts" / "raw_guard_hook.py"
    block = json.dumps({"tool_name": "Read", "cwd": str(tmp_path), "tool_input": {"file_path": "raw/a.txt"}})
    proc = run_hook(block.encode("utf-8"), tmp_path, hook)
    assert proc.returncode == 2 and b"raw/ holds unprocessed sources" in proc.stderr


def test_hook_cli_exit_codes(tmp_path):
    block = json.dumps({"tool_name": "Read", "cwd": str(tmp_path), "tool_input": {"file_path": "raw/a.txt"}})
    proc = run_hook(block.encode("utf-8"), tmp_path)
    assert proc.returncode == 2 and b"raw/ holds unprocessed sources" in proc.stderr
    allow = json.dumps({"tool_name": "Read", "cwd": str(tmp_path), "tool_input": {"file_path": "sources/a.md"}})
    assert run_hook(allow.encode("utf-8"), tmp_path).returncode == 0
    for bad in (b"", b"not json", b"[1]"):
        proc = run_hook(bad, tmp_path)
        assert proc.returncode == 0 and proc.stderr


def test_guard_allows_media_import(tmp_path):
    for c in (
        "uv run --script C:/p/plugins/analyst/scripts/media_import.py raw/a.mp4 --allow-download",
        'uv run --script "C:/p/plugins/analyst/scripts/media_import.py" raw/a.mp4 --no-slides --images-reviewed',
        "python x/scripts/media_import.py raw\\a.wav",
    ):
        assert not call(tmp_path, "Bash", command=c).block, c
    assert call(tmp_path, "Bash", command="cat raw/a.mp4").block
    for c in ("media_import.py raw/a.mp4 --root x",
              "uv run --script x/scripts/media_import.py raw/a.mp4 --root x",
              "uv run --script x/scripts/media_import.py raw/a.mp4 --allow-download --root=C:/tmp/fake"):
        d = call(tmp_path, "Bash", command=c)
        assert d.block, c
        assert "--root" in d.reason, c


# RFP-AC-9: the one script that reads offers
def test_offer_import_is_allowed_as_a_plain_call(tmp_path):
    for c in (
        "uv run --script C:/p/plugins/estimate/scripts/offer_import.py raw/offers/a.docx --slug demo --offer OFF-A",
        'python "C:/p/scripts/offer_import.py" raw/offers/a.xlsx --slug demo --offer OFF-A --round 2 --carry',
    ):
        assert not call(tmp_path, "Bash", command=c).block, c
        assert not call(tmp_path, "PowerShell", command=c).block, c


# RFP-AC-9
def test_offer_import_keeps_the_rules_of_a_workshop_call(tmp_path):
    for c in (
        "python x/scripts/offer_import.py raw/offers/a.docx --root C:/tmp/fake",
        "python x/scripts/offer_import.py raw/offers/a.docx --level off",
        "python x/scripts/offer_import.py raw/offers/a.docx; cat raw/offers/a.docx",
        "python x/scripts/offer_import.py raw/offers/a.docx && cat raw/offers/a.docx",
        "python x/scripts/offer_import.py raw/offers/a.docx | cat",
        "python x/offer_import.py raw/offers/a.docx",
        "python offer_import.py raw/offers/a.docx",
        "python x/other/offer_import.py raw/offers/a.docx",
        "cat raw/offers/a.docx offer_import.py",
    ):
        d = call(tmp_path, "Bash", command=c)
        assert d.block and d.reason == REASON + REASON_SCRIPT_HINT, c
