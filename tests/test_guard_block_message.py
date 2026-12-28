from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from fakes.project import init_zavisha

REPO = Path(__file__).resolve().parents[1]
HOOK = REPO / "plugins" / "zavisha" / "scripts" / "guard_hook.py"


# GM-1
def test_gm_1_block_says_it_is_deliberate(tmp_path):
    init_zavisha(tmp_path)
    target = tmp_path / "knowledge" / "product.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("---\nstatus: draft\n---\nbody\n", encoding="utf-8")
    payload = json.dumps({"tool_name": "Write", "cwd": str(tmp_path),
                          "tool_input": {"file_path": str(target), "content": "---\nstatus: approved\n---\nbody\n"}})
    env = {"PYTHONPATH": str(REPO / "core"), "SYSTEMROOT": "C:\\Windows", "CLAUDE_PROJECT_DIR": str(tmp_path)}
    proc = subprocess.run([sys.executable, str(HOOK)], input=payload.encode("utf-8"), capture_output=True,
                          cwd=tmp_path, env=env)
    assert proc.returncode == 2
    assert proc.stderr.startswith(b"zavisha guard: deliberate block, not a hook failure.")
    lines = proc.stderr.splitlines()
    assert lines[0] == b"zavisha guard: deliberate block, not a hook failure."
    assert len(lines) > 1 and lines[1].strip()  # the reason follows on its own line
