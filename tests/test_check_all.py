import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def test_check_all_green_on_repo():
    env = {**os.environ, "PYTHONPATH": str(REPO / "core")}
    proc = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "check_all.py"), "--no-pytest"],
        capture_output=True, text=True, encoding="utf-8", env=env, cwd=REPO,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "| check | status |" in proc.stdout
