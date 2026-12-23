"""The flag paths through the real scripts, with only the packages each script declares."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from zavisha_core import flags
from zavisha_core.changes import new_change

SCRIPTS = Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "scripts"
IMPORT_NAMES = {"pyyaml": "yaml", "jsonschema": "jsonschema"}
NOW = datetime(2026, 12, 22, 9, 0)
# Runs a script as uv does: a package the script does not declare cannot be imported.
RUNNER = """
import runpy, sys
blocked = set(sys.argv[1].split(","))
class Block:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in blocked:
            raise ModuleNotFoundError(f"No module named {name!r}")
sys.meta_path.insert(0, Block())
sys.argv = sys.argv[2:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def _run(script: str, *args: str) -> subprocess.CompletedProcess:
    path = SCRIPTS / script
    declared = re.search(r"^# dependencies = (.*)$", path.read_text(encoding="utf-8"), re.MULTILINE).group(1)
    blocked = [module for package, module in IMPORT_NAMES.items() if package not in declared]
    return subprocess.run([sys.executable, "-c", RUNNER, ",".join(blocked) or "-", str(path), *args],
                          capture_output=True, timeout=120)


@pytest.mark.parametrize("gate,code,row", [("warn", 2, "| approval.flags | unverified |"),
                                           ("block", 1, "| approval.flags | failed |")])
def test_approve_script_reads_the_register(tmp_path, gate, code, row):
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text(f"flags: {{gate: {gate}}}\n", encoding="utf-8")
    record = new_change(tmp_path, "PESEL form", "full", NOW) / "change.md"
    text = re.sub(r"(?m)^owner:.*$", "owner: Product team", record.read_text(encoding="utf-8"))
    record.write_text(re.sub(r"(?m)^sources:.*$", 'sources: ["S-001"]', text), encoding="utf-8")
    flags.add(tmp_path, "law", "Form collects PESEL", "S-001#page-1", "start: change.md", [record.parent.name],
              NOW.date())
    before = record.read_bytes()
    proc = _run("approve.py", str(record), "--by", "Ann")
    out = proc.stdout.decode("utf-8")
    assert proc.returncode == code and row in out, (out, proc.stderr.decode("utf-8", "replace"))
    assert (record.read_bytes() == before) is (gate == "block")


def test_guard_shows_polish_option_texts_in_utf8(tmp_path):
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text("question_mode: ask\n", encoding="utf-8")
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "zamknij"}}) + "\n",
                          encoding="utf-8")
    command = ('uv run --script "C:/p/zavisha/scripts/flags.py" decide FLAG-001 --status accepted '
               '--by "właściciel" --reason "mała skala"')
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(tmp_path),
               "transcript_path": str(transcript), "tool_input": {"command": command}}
    proc = subprocess.run([sys.executable, str(SCRIPTS / "guard_hook.py")],
                          input=json.dumps(payload).encode("utf-8"), capture_output=True, cwd=tmp_path, timeout=120)
    assert proc.returncode == 2
    reason = proc.stderr.decode("utf-8")
    assert "FLAG-001: Przyjmuję ryzyko" in reason
    assert "Powód: mała skala / Decyduje: właściciel / Dowód: -" in reason


def test_knowledge_lint_runs_with_the_packages_it_declares(tmp_path):
    (tmp_path / "knowledge").mkdir()
    proc = _run("knowledge_lint.py", "--root", str(tmp_path))
    assert b"Error" not in proc.stderr, proc.stderr.decode("utf-8", "replace")
