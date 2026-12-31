from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "zavisha"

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


def _plugin_with_lib(tmp_path):
    guard = tmp_path / "lib" / "zavisha_core" / "guard.py"
    guard.parent.mkdir(parents=True)
    guard.write_text("", encoding="utf-8")
    return tmp_path


class _Proc:
    def __init__(self, returncode, stderr=""):
        self.returncode, self.stderr, self.stdout = returncode, stderr, ""


def test_guard_self_test_passes_when_hook_blocks(tmp_path):
    calls = []

    def run(cmd, **kw):
        calls.append((cmd, kw))
        return _Proc(2)

    assert session_check.guard_self_test(_plugin_with_lib(tmp_path), run=run, python="py") is None
    cmd, kw = calls[0]
    assert cmd == ["py", str(tmp_path / "scripts" / "guard_hook.py")]
    assert "approve.py" in kw["input"] and kw["timeout"] == session_check.SELF_TEST_TIMEOUT == 20


def test_guard_self_test_warns_when_hook_does_not_block(tmp_path):
    msg = session_check.guard_self_test(_plugin_with_lib(tmp_path), run=lambda c, **k: _Proc(0))
    assert msg and msg.startswith("WARNING: approval guard is NOT active")


def test_guard_self_test_warns_on_run_error(tmp_path):
    def boom(c, **k):
        raise OSError("no network")

    msg = session_check.guard_self_test(_plugin_with_lib(tmp_path), run=boom)
    assert msg and "NOT active" in msg and "no network" in msg


def test_guard_self_test_defaults_to_this_interpreter(tmp_path):
    calls = []
    session_check.guard_self_test(_plugin_with_lib(tmp_path), run=lambda c, **k: calls.append(c) or _Proc(2))
    assert calls[0][0] == sys.executable


def test_guard_self_test_ok_on_repo(zavisha_project):
    # the self-test runs only in an initialised project (main returns first elsewhere), so the guard acts there
    assert session_check.guard_self_test(PLUGIN) is None


# --- install.ps1 / update.ps1 via -DryRun (never calls claude) ---

PS = shutil.which("pwsh") or shutil.which("powershell")
pytestmark_ps = pytest.mark.skipif(PS is None, reason="no PowerShell available")
PLUGINS = ["zavisha", "analyst", "architect", "publish", "privacy", "diagram", "prototype", "estimate"]
ALL_PLUGINS = [*PLUGINS, "legal", "release"]  # the last two are installed on request only; update.ps1 updates them


def _run(script, *args, env=None, check=True):
    result = subprocess.run(
        [PS, "-NoProfile", "-File", str(REPO / "scripts" / script), *args],
        capture_output=True, text=True, encoding="utf-8", timeout=60, env=env,
    )
    if check:
        assert result.returncode == 0, result.stderr
    return result


@pytestmark_ps
def test_install_dry_run_prints_commands():
    out = _run("install.ps1", "-DryRun").stdout
    assert "claude plugin marketplace add" in out
    assert str(REPO) in out
    for p in PLUGINS:
        assert f"claude plugin install {p}@zavisha" in out
    commands = [line for line in out.splitlines() if line.startswith("claude plugin install")]
    assert len(commands) == len(PLUGINS) and not any("legal@" in line for line in commands)
    assert "claude plugin install legal@zavisha" in out  # said, not run


@pytestmark_ps
def test_install_dry_run_config_dir(tmp_path):
    cfg = tmp_path / "x y"
    cfg.mkdir()
    out = _run("install.ps1", "-DryRun", "-ConfigDir", str(cfg)).stdout
    assert "CLAUDE_CONFIG_DIR" in out
    assert str(cfg) in out


@pytestmark_ps
def test_update_dry_run_prints_commands(tmp_path):
    cfg = tmp_path / "x y"
    cfg.mkdir()
    out = _run("update.ps1", "-DryRun", "-ConfigDir", str(cfg)).stdout
    assert "claude plugin marketplace update zavisha" in out
    for p in ALL_PLUGINS:
        assert f"claude plugin update {p}@zavisha" in out
    assert "CLAUDE_CONFIG_DIR" in out


@pytestmark_ps
def test_dry_run_quotes_repo_path_with_spaces(tmp_path):
    root = tmp_path / "a b"
    (root / "scripts").mkdir(parents=True)
    shutil.copy(REPO / "scripts" / "install.ps1", root / "scripts" / "install.ps1")
    result = subprocess.run(
        [PS, "-NoProfile", "-File", str(root / "scripts" / "install.ps1"), "-DryRun"],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert f'marketplace add "{root}"' in result.stdout


@pytestmark_ps
@pytest.mark.parametrize("script", ["install.ps1", "update.ps1"])
def test_missing_config_dir_fails(tmp_path, script):
    result = _run(script, "-DryRun", "-ConfigDir", str(tmp_path / "nope"), check=False)
    assert result.returncode != 0
    assert "does not exist" in (result.stdout + result.stderr)


@pytestmark_ps
@pytest.mark.parametrize("script", ["install.ps1", "update.ps1"])
def test_dry_run_never_invokes_claude(tmp_path, script):
    marker = tmp_path / "hit.txt"
    stub = tmp_path / "bin"
    stub.mkdir()
    body = f'@echo hit>"{marker}"\r\n@exit /b 99\r\n'
    (stub / "claude.cmd").write_bytes(body.encode("utf-8"))
    env = dict(os.environ, PATH=str(stub) + os.pathsep + os.environ["PATH"])
    _run(script, "-DryRun", env=env)
    assert not marker.exists()


def test_guard_self_test_reports_timeout(tmp_path):
    def run(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])

    msg = session_check.guard_self_test(_plugin_with_lib(tmp_path), run=run)
    assert msg and "timed out after 20 s" in msg


def test_session_start_hook_timeout_exceeds_self_test_timeout():
    data = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))
    start = data["hooks"]["SessionStart"][0]["hooks"][0]
    assert start["timeout"] >= session_check.SELF_TEST_TIMEOUT + 15


# --- uninitialised projects: Zavisha stays silent ---

def test_main_is_silent_in_an_uninitialised_project(tmp_path, monkeypatch, capsys):
    (tmp_path / ".git").mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    called = []
    monkeypatch.setattr(session_check, "environment_warnings", lambda which: called.append("env") or ["WARNING x"])
    monkeypatch.setattr(session_check, "guard_self_test", lambda root: called.append("guard") or "WARNING y")
    assert session_check.main() == 0
    assert capsys.readouterr().out == "" and called == []
    assert not (tmp_path / ".zavisha").exists()


def test_main_warns_in_an_initialised_project(tmp_path, monkeypatch, capsys):
    (tmp_path / ".git").mkdir()
    _config_yml(tmp_path, "work_model: ai-native\n")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(session_check, "environment_warnings", lambda which: ["WARNING x"])
    monkeypatch.setattr(session_check, "guard_self_test", lambda root: None)
    assert session_check.main() == 0
    assert capsys.readouterr().out == "WARNING x\n" + session_check.OUTPUT_HINT + "\n" + session_check.COMMAND_HINT + "\n"


def _config_yml(root, text):
    (root / ".zavisha").mkdir(exist_ok=True)
    (root / ".zavisha" / "config.yml").write_text(text, encoding="utf-8")


@pytest.mark.parametrize("line", ["conversation_language: pl", "conversation_language: 'pl'  # chat",
                                  'conversation_language: "pl"'])
def test_conversation_hint_for_explicit_language(tmp_path, line):
    _config_yml(tmp_path, f"language: en\n{line}\n")
    hint = session_check.conversation_hint(tmp_path)
    assert hint and "'pl'" in hint


@pytest.mark.parametrize("text", ["language: pl\n", "conversation_language: auto\n",
                                  "nested:\n  conversation_language: pl\n"])
def test_no_conversation_hint_without_explicit_language(tmp_path, text):
    _config_yml(tmp_path, text)
    assert session_check.conversation_hint(tmp_path) is None


def test_no_conversation_hint_without_config(tmp_path):
    assert session_check.conversation_hint(tmp_path) is None


def test_main_appends_conversation_hint(tmp_path, monkeypatch, capsys):
    (tmp_path / ".git").mkdir()
    _config_yml(tmp_path, "conversation_language: de\n")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(session_check, "environment_warnings", lambda which: [])
    monkeypatch.setattr(session_check, "guard_self_test", lambda root: None)
    assert session_check.main() == 0
    assert "'de'" in capsys.readouterr().out


# --- install.ps1 -Scope (stub claude that logs its arguments and working directory) ---

def _stub_claude(tmp_path, installed_user_scope=False, installed=PLUGINS):
    log = tmp_path / "calls.log"
    stub = tmp_path / "bin"
    stub.mkdir()
    lines = ["@echo off", f'echo %CD%^|%*>>"{log}"']
    if installed_user_scope:
        listing = json.dumps([{"id": f"{p}@zavisha", "scope": "user"} for p in installed])
        (stub / "list.json").write_text(listing, encoding="utf-8")
        lines.append('echo %* | findstr /c:"plugin list" >nul && (type "%~dp0list.json" & exit /b 0)')
    lines += ['echo %* | findstr /c:"--json" >nul && echo []', "exit /b 0"]
    (stub / "claude.cmd").write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
    env = dict(os.environ, PATH=str(stub) + os.pathsep + os.environ["PATH"])
    return log, env


def _install_calls(log):
    return [line for line in log.read_text(encoding="utf-8").splitlines() if "plugin install" in line]


@pytestmark_ps
def test_install_scope_project_passes_flag(tmp_path):
    log, env = _stub_claude(tmp_path)
    proj = tmp_path / "proj"
    proj.mkdir()
    _run("install.ps1", "-Scope", "project", "-ProjectDir", str(proj), env=env)
    calls = _install_calls(log)
    assert len(calls) == len(PLUGINS)
    for p, line in zip(PLUGINS, calls):
        assert f"plugin install {p}@zavisha --scope project" in line
        assert Path(line.split("|")[0]).resolve() == proj.resolve()
    marketplace = [l for l in log.read_text(encoding="utf-8").splitlines() if "marketplace add" in l]
    assert marketplace and not marketplace[0].lower().startswith(str(proj).lower())


@pytestmark_ps
def test_install_default_scope_user(tmp_path):
    log, env = _stub_claude(tmp_path)
    _run("install.ps1", env=env)
    calls = _install_calls(log)
    assert len(calls) == len(PLUGINS)
    assert all("--scope" not in line for line in calls)


@pytestmark_ps
@pytest.mark.parametrize("scope", ["project", "local"])
def test_install_scope_requires_project_dir(tmp_path, scope):
    result = _run("install.ps1", "-DryRun", "-Scope", scope, check=False)
    assert result.returncode != 0
    assert "ProjectDir" in (result.stdout + result.stderr)
    result = _run("install.ps1", "-DryRun", "-Scope", scope, "-ProjectDir", str(tmp_path / "nope"), check=False)
    assert result.returncode != 0
    assert "ProjectDir" in (result.stdout + result.stderr)


@pytestmark_ps
def test_install_dry_run_scope_local_prints_flag(tmp_path):
    out = _run("install.ps1", "-DryRun", "-Scope", "local", "-ProjectDir", str(tmp_path)).stdout
    assert out.count("--scope local") == len(PLUGINS)


@pytestmark_ps
def test_install_project_scope_not_skipped_by_user_scope_install(tmp_path):
    log, env = _stub_claude(tmp_path, installed_user_scope=True)
    proj = tmp_path / "proj"
    proj.mkdir()
    _run("install.ps1", "-Scope", "project", "-ProjectDir", str(proj), env=env)
    calls = _install_calls(log)
    assert len(calls) == len(PLUGINS)
    assert all("--scope project" in line for line in calls)


@pytestmark_ps
def test_install_user_scope_skips_when_listed_at_user_scope(tmp_path):
    log, env = _stub_claude(tmp_path, installed_user_scope=True)
    _run("install.ps1", env=env)
    assert _install_calls(log) == []


# --- Windows Smart App Control vs uv's unsigned managed Python ---

@pytest.fixture(autouse=True)
def _no_real_smart_app_control(monkeypatch):
    """main() must not depend on the test machine's Smart App Control state or uv install."""
    monkeypatch.setattr(session_check, "smart_app_control_on", lambda: False)


class _Out:
    def __init__(self, stdout, returncode=0):
        self.stdout, self.returncode, self.stderr = stdout, returncode, ""


def _uv(found, root, code=0):
    def run(cmd, **kw):
        assert kw["timeout"] <= 5
        return _Out(found if cmd[:3] == ["uv", "python", "find"] else root, code)
    return run


def test_uv_managed_python_detects_a_managed_interpreter(tmp_path):
    root = tmp_path / "uv" / "python"
    exe = root / "cpython-3.14-windows-x86_64-none" / "python.exe"
    assert session_check.uv_managed_python(_uv(f"{exe}\n", f"{root}\n"), _which({"uv"})) == str(exe)


def test_uv_managed_python_ignores_a_system_interpreter(tmp_path):
    run = _uv(str(tmp_path / "Python312" / "python.exe"), str(tmp_path / "uv" / "python"))
    assert session_check.uv_managed_python(run, _which({"uv"})) is None


def test_uv_managed_python_without_uv_or_on_error(tmp_path):
    assert session_check.uv_managed_python(_uv("x", "y"), _which(set())) is None
    assert session_check.uv_managed_python(_uv("x", "y", code=2), _which({"uv"})) is None

    def boom(cmd, **kw):
        raise OSError("blocked")
    assert session_check.uv_managed_python(boom, _which({"uv"})) is None


def test_smart_app_control_warning_names_the_fix():
    msg = session_check.smart_app_control_warning(lambda: True, lambda: "C:/uv/python/cpython-3.14/python.exe")
    assert msg.startswith("WARNING: Windows Smart App Control is on")
    assert "C:/uv/python/cpython-3.14/python.exe" in msg
    assert "UV_PYTHON_PREFERENCE=only-system" in msg and "uv python uninstall" in msg


def test_smart_app_control_warning_silent_when_off_or_system_python():
    assert session_check.smart_app_control_warning(lambda: False, lambda: "C:/uv/python.exe") is None
    assert session_check.smart_app_control_warning(lambda: True, lambda: None) is None


def test_main_reports_smart_app_control(tmp_path, monkeypatch, capsys):
    (tmp_path / ".git").mkdir()
    _config_yml(tmp_path, "work_model: ai-native\n")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(session_check, "environment_warnings", lambda which: [])
    monkeypatch.setattr(session_check, "guard_self_test", lambda root: None)
    monkeypatch.setattr(session_check, "smart_app_control_on", lambda: True)
    monkeypatch.setattr(session_check, "uv_managed_python", lambda: "C:/uv/python/x/python.exe")
    assert session_check.main() == 0
    assert "Smart App Control" in capsys.readouterr().out


def test_main_survives_a_failing_smart_app_control_probe(tmp_path, monkeypatch, capsys):
    (tmp_path / ".git").mkdir()
    _config_yml(tmp_path, "work_model: ai-native\n")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(session_check, "environment_warnings", lambda which: [])
    monkeypatch.setattr(session_check, "guard_self_test", lambda root: None)

    def boom():
        raise RuntimeError("registry exploded")
    monkeypatch.setattr(session_check, "smart_app_control_on", boom)
    assert session_check.main() == 0
    assert capsys.readouterr().out == session_check.OUTPUT_HINT + "\n" + session_check.COMMAND_HINT + "\n"


# OH-1
def test_oh_1_hint_comes_last(tmp_path, monkeypatch, capsys):
    (tmp_path / ".git").mkdir()
    _config_yml(tmp_path, "conversation_language: de\n")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(session_check, "environment_warnings", lambda which: ["WARNING x"])
    monkeypatch.setattr(session_check, "guard_self_test", lambda root: None)
    assert session_check.main() == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 4
    assert lines[0] == "WARNING x"
    assert "'de'" in lines[1]
    assert lines[2] == session_check.OUTPUT_HINT
    assert lines[3] == session_check.COMMAND_HINT


# OH-2
def test_oh_2_no_hint_in_an_uninitialised_project(tmp_path, monkeypatch, capsys):
    (tmp_path / ".git").mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert session_check.main() == 0
    assert capsys.readouterr().out == ""


# CH-1
def test_ch_1_command_hint_is_printed_last(tmp_path, monkeypatch, capsys):
    (tmp_path / ".git").mkdir()
    _config_yml(tmp_path, "work_model: ai-native\n")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(session_check, "environment_warnings", lambda which: [])
    monkeypatch.setattr(session_check, "guard_self_test", lambda root: None)
    assert session_check.main() == 0
    assert capsys.readouterr().out.splitlines()[-1] == session_check.COMMAND_HINT


# CH-2
def test_ch_2_no_command_hint_in_an_uninitialised_project(tmp_path, monkeypatch, capsys):
    (tmp_path / ".git").mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert session_check.main() == 0
    assert capsys.readouterr().out == ""


@pytestmark_ps
@pytest.mark.parametrize("installed", [ALL_PLUGINS, PLUGINS])
def test_update_updates_legal_only_for_who_has_it(tmp_path, installed):
    log, env = _stub_claude(tmp_path, installed_user_scope=True, installed=installed)
    out = _run("update.ps1", env=env).stdout
    calls = log.read_text(encoding="utf-8")
    assert ("plugin update legal@zavisha" in calls) == ("legal" in installed)
    assert "plugin install" not in calls
    if "legal" not in installed:
        assert "claude plugin install legal@zavisha" in out  # install.ps1 does not add it
