from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "atelier"

_spec = importlib.util.spec_from_file_location("session_check", PLUGIN / "scripts" / "session_check.py")
session_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(session_check)


def _which(present):
    return lambda name: f"/bin/{name}" if name in present else None


def test_warns_when_uv_missing():
    lines = session_check.environment_warnings(_which({"codex", "ollama"}))
    assert len(lines) == 1
    assert lines[0].startswith("WARNING")
    assert "winget install astral-sh.uv" in lines[0]
    assert "https://docs.astral.sh/uv/" in lines[0]


def test_silent_when_all_present():
    assert session_check.environment_warnings(_which({"uv", "codex", "ollama"})) == []


def test_codex_missing_is_info_only():
    lines = session_check.environment_warnings(_which({"uv"}))
    assert len(lines) == 2
    assert all(line.startswith("info:") for line in lines)
    assert any("codex" in line for line in lines)
    assert any("ollama" in line for line in lines)


def test_guard_self_test_missing_lib(tmp_path):
    msg = session_check.guard_self_test(tmp_path)
    assert msg and "approval guard cannot run" in msg


def test_guard_self_test_ok_on_repo():
    assert session_check.guard_self_test(PLUGIN) is None


# --- install.ps1 / update.ps1 via -DryRun (never calls claude) ---

PS = shutil.which("pwsh") or shutil.which("powershell")
pytestmark_ps = pytest.mark.skipif(PS is None, reason="no PowerShell available")
PLUGINS = ["atelier", "analyst", "architect", "publish", "privacy"]


def _run(script, *args):
    result = subprocess.run(
        [PS, "-NoProfile", "-File", str(REPO / "scripts" / script), "-DryRun", *args],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytestmark_ps
def test_install_dry_run_prints_commands():
    out = _run("install.ps1")
    assert "claude plugin marketplace add" in out
    assert "atelier-sdd" in out
    for p in PLUGINS:
        assert f"claude plugin install {p}@atelier" in out
    assert out.count("claude plugin install") == 5


@pytestmark_ps
def test_install_dry_run_config_dir():
    out = _run("install.ps1", "-ConfigDir", r"C:\tmp\x y")
    assert "CLAUDE_CONFIG_DIR" in out
    assert r"C:\tmp\x y" in out


@pytestmark_ps
def test_update_dry_run_prints_commands():
    out = _run("update.ps1", "-ConfigDir", r"C:\tmp\x y")
    assert "claude plugin marketplace update atelier" in out
    for p in PLUGINS:
        assert f"claude plugin update {p}@atelier" in out
    assert "CLAUDE_CONFIG_DIR" in out
