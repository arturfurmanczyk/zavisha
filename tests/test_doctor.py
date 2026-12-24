"""doctor: read-only health check. Every external effect is a fake: no real tool, Ollama, NER worker or claude."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest
import yaml

from zavisha_core import doctor
from zavisha_core.adapters import openspec, speckit
from zavisha_core.hardware import Hardware
from zavisha_core.ner import NerUnavailable
from zavisha_core.ollama import OllamaError
from zavisha_core.results import CheckStatus, exit_code

SPEC = importlib.util.spec_from_file_location(
    "doctor_cli", Path(__file__).resolve().parents[1] / "plugins/zavisha/scripts/doctor.py")
doctor_cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(doctor_cli)

ALL = {"git", "uv", "node", "npx", "claude", "gh", "jq", "yq", "bash", "specify", "openspec", "ollama", "python"}
WITH_CODEX = ALL | {"codex"}
HW = Hardware(32, None, None)
GIB = 1024 ** 3


def which_of(present):
    return lambda name: f"/bin/{name}" if name in present else None


class FakeRun:
    """Answers `claude plugin list`, the engine version commands and nvidia-smi; records every command."""

    def __init__(self, openspec_version="2.3.0", specify_version="1.4.8", plugins="cc-review 1.0 enabled",
                 codex_login=(0, "Logged in using ChatGPT\n", ""), codex_timeout=False):
        self.calls: list[list[str]] = []
        self.codex_login, self.codex_timeout = codex_login, codex_timeout
        self.versions = {"openspec": openspec_version, "specify": specify_version}
        self.plugins = plugins

    def __call__(self, cmd, **kwargs):
        self.calls.append(list(cmd))
        name = Path(cmd[0]).stem
        if name == "claude":
            return subprocess.CompletedProcess(cmd, 0, self.plugins, "")
        if name == "python":
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if name == "codex":
            if self.codex_timeout:
                raise subprocess.TimeoutExpired(cmd, 1)
            return subprocess.CompletedProcess(cmd, *self.codex_login)
        if name in self.versions:
            return subprocess.CompletedProcess(cmd, 0, f"{self.versions[name]}\n", "")
        raise AssertionError(f"unexpected command {cmd}")


class FakeOllama:
    host = "http://localhost:11434"

    def __init__(self, models=("qwen3:8b",)):
        self._models = [{"name": m, "size": 5 * GIB} for m in models]

    def version(self):
        return "0.6.1"

    def models(self):
        return self._models


class DownOllama:
    host = "http://localhost:11434"

    def version(self):
        raise OllamaError("cannot reach Ollama", "ollama serve")

    def models(self):
        raise AssertionError("not reached")


class NerOk:
    def __init__(self, *args, **kwargs):
        assert not kwargs.get("allow_download")

    def __call__(self, text):
        return []


class NerMissing:
    def __init__(self, *args, **kwargs):
        assert not kwargs.get("allow_download")

    def __call__(self, text):
        raise NerUnavailable("GLiNER2 model 'x' is not downloaded", "rerun with --allow-ner-download", 1228)


@pytest.fixture(autouse=True)
def no_real_effects(monkeypatch):
    monkeypatch.setattr(doctor, "whisper_engine_status", lambda: "ok")
    monkeypatch.setattr(doctor, "SubprocessNer", NerOk)
    monkeypatch.setattr(doctor, "find_renderer", lambda pictures, **kw: None)  # never probe the real machine
    monkeypatch.setattr(doctor, "find_browsers", lambda **kw: [])


def write_config(root: Path, data: dict) -> None:
    (root / ".zavisha").mkdir(exist_ok=True)
    (root / ".zavisha" / "config.yml").write_text(yaml.safe_dump(data), encoding="utf-8")


def by_id(results, check_id):
    rows = [r for r in results if r.check_id == check_id]
    assert len(rows) == 1, f"{check_id}: {[r.check_id for r in results]}"
    return rows[0]


def go(tmp_path, present=ALL, run=None, ollama=None, hw=HW):
    return doctor.run_doctor(tmp_path, which=which_of(present), run=run or FakeRun(),
                             ollama=ollama or FakeOllama(), hw=hw)


def test_missing_required_tool_failed_with_hint(tmp_path):
    results = go(tmp_path, present=ALL - {"uv"})
    row = by_id(results, "doctor.tool.uv")
    assert row.status is CheckStatus.FAILED and "docs.astral.sh/uv" in row.message and "run:" in row.message
    assert by_id(results, "doctor.tool.git").status is CheckStatus.PASSED
    assert exit_code(results) == 1


def test_required_depends_on_engine(tmp_path):
    results = go(tmp_path, present=ALL - {"npx", "specify"})
    assert by_id(results, "doctor.tool.npx").status is CheckStatus.FAILED
    assert by_id(results, "doctor.tool.specify").status is CheckStatus.SKIPPED
    write_config(tmp_path, {"spec_engine": "speckit"})
    results = go(tmp_path, present=ALL - {"npx", "specify"})
    assert by_id(results, "doctor.tool.specify").status is CheckStatus.FAILED
    assert "spec-kit.git@v1.4.8" in by_id(results, "doctor.tool.specify").message
    assert by_id(results, "doctor.tool.npx").status is CheckStatus.SKIPPED


def test_optional_tool_skipped(tmp_path):
    results = go(tmp_path, present=ALL - {"gh", "ollama", "openspec"})
    for name in ("gh", "ollama", "openspec"):
        row = by_id(results, f"doctor.tool.{name}")
        assert row.status is CheckStatus.SKIPPED and "optional" in row.message


def test_cc_review_is_detected_through_the_plugin_list(tmp_path):
    run = FakeRun(plugins="other-plugin 2.0")
    results = go(tmp_path, run=run)
    row = by_id(results, "doctor.code-review")
    assert row.status is CheckStatus.SKIPPED and "claude plugin install" in row.message
    tool = by_id(results, "doctor.tool.cc-review")   # presence only: the detail is shown once, above
    assert tool.status is CheckStatus.SKIPPED and "claude plugin install" not in tool.message
    assert "doctor.code-review" in tool.message
    assert sum(1 for c in run.calls if c[1:] == ["plugin", "list"]) == 1
    ok = go(tmp_path)
    assert by_id(ok, "doctor.code-review").status is CheckStatus.PASSED
    assert by_id(ok, "doctor.tool.cc-review").status is CheckStatus.PASSED
    no_jq = go(tmp_path, present=ALL - {"jq"})
    assert by_id(no_jq, "doctor.code-review").status is CheckStatus.SKIPPED
    assert "jq" in by_id(no_jq, "doctor.code-review").message


def test_engine_version_mismatch(tmp_path):
    results = go(tmp_path, run=FakeRun(openspec_version="2.0.0"))
    row = by_id(results, "doctor.engine.version")
    assert row.status is CheckStatus.FAILED
    assert f"npm install -g @fission-ai/openspec@{openspec.PINNED_VERSION}" in row.message
    assert by_id(go(tmp_path), "doctor.engine.version").status is CheckStatus.PASSED
    write_config(tmp_path, {"spec_engine": "speckit"})
    row = by_id(go(tmp_path, run=FakeRun(specify_version="1.0.0")), "doctor.engine.version")
    assert row.status is CheckStatus.FAILED and f"@{speckit.PINNED_VERSION}" in row.message
    assert by_id(go(tmp_path), "doctor.engine.version").status is CheckStatus.PASSED


def test_engine_version_not_installed_is_skipped(tmp_path):
    row = by_id(go(tmp_path, present=ALL - {"openspec"}), "doctor.engine.version")
    assert row.status is CheckStatus.SKIPPED and "npx" in row.message


def test_engine_conflict_error(tmp_path):
    (tmp_path / "openspec").mkdir()
    (tmp_path / ".specify").mkdir()
    (tmp_path / "openspec" / "keep.md").write_text("x", encoding="utf-8")
    results = go(tmp_path)
    row = by_id(results, "doctor.engine.conflict")
    assert row.status is CheckStatus.ERROR
    assert "openspec" in row.message and ".specify" in row.message
    assert (tmp_path / "openspec" / "keep.md").exists() and (tmp_path / ".specify").is_dir()
    assert exit_code(results) == 2
    assert by_id(go(tmp_path / "nowhere"), "doctor.engine.conflict").status is CheckStatus.PASSED


def test_ollama_down_reported_no_exception(tmp_path):
    results = go(tmp_path, ollama=DownOllama())
    row = by_id(results, "doctor.ollama")
    assert row.status is CheckStatus.SKIPPED and "ollama serve" in row.message
    write_config(tmp_path, {"gates": {"judge_model": "ollama"}, "models": {"local": "ollama:qwen3:8b"}})
    results = go(tmp_path, ollama=DownOllama())
    assert by_id(results, "doctor.ollama").status is CheckStatus.FAILED
    judge = by_id(results, "doctor.judge")
    assert judge.status is CheckStatus.FAILED and "ollama serve" in judge.message


def test_ollama_reachable_lists_models_and_suggestion(tmp_path):
    write_config(tmp_path, {"gates": {"judge_model": "ollama"}, "models": {"local": "ollama:qwen3:8b"}})
    results = go(tmp_path)
    row = by_id(results, "doctor.ollama")
    assert row.status is CheckStatus.PASSED
    assert "0.6.1" in row.message and "qwen3:8b" in row.message and "suggested model" in row.message
    assert by_id(results, "doctor.judge").status is CheckStatus.PASSED
    write_config(tmp_path, {"gates": {"judge_model": "ollama"}, "models": {"local": "ollama:llama3.2:3b"}})
    judge = by_id(go(tmp_path), "doctor.judge")
    assert judge.status is CheckStatus.FAILED and "ollama pull llama3.2:3b" in judge.message


def test_remote_http_sensitive_error(tmp_path):
    write_config(tmp_path, {"models": {"ollama_host": "http://10.0.0.5:11434", "sensitive_tasks": "local"}})
    results = go(tmp_path)
    row = by_id(results, "doctor.ollama")
    assert row.status is CheckStatus.ERROR and "http://10.0.0.5:11434" in row.message
    assert by_id(results, "doctor.judge").status is CheckStatus.FAILED  # claude judge with local-only data
    assert exit_code(results) == 1


def test_remote_http_warns_unverified(tmp_path):
    write_config(tmp_path, {"models": {"ollama_host": "http://10.0.0.5:11434"}})
    row = by_id(go(tmp_path), "doctor.ollama")
    assert row.status is CheckStatus.UNVERIFIED and "unencrypted" in row.message
    write_config(tmp_path, {"models": {"ollama_host": "https://ollama.example.com"}})
    assert by_id(go(tmp_path), "doctor.ollama").status is CheckStatus.PASSED


def test_judge_unavailable_reason_failed(tmp_path):
    write_config(tmp_path, {"models": {"sensitive_tasks": "local"}})
    row = by_id(go(tmp_path), "doctor.judge")
    assert row.status is CheckStatus.FAILED and "gates.judge_model: ollama" in row.message


def test_doctor_judge_codex_missing_failed(tmp_path):
    write_config(tmp_path, {"gates": {"judge_model": "codex"}})
    results = go(tmp_path)
    row = by_id(results, "doctor.judge")
    assert row.status is CheckStatus.FAILED
    assert "npm i -g @openai/codex" in row.message and "codex login" in row.message
    assert by_id(results, "doctor.tool.codex").status is CheckStatus.FAILED  # required for this judge


def test_doctor_judge_codex_not_logged_in_failed(tmp_path):
    write_config(tmp_path, {"gates": {"judge_model": "codex"}})
    run = FakeRun(codex_login=(1, "", "Not logged in"))
    row = by_id(go(tmp_path, present=WITH_CODEX, run=run), "doctor.judge")
    assert row.status is CheckStatus.FAILED and "run: codex login" in row.message


def test_doctor_judge_codex_login_check_timeout_unverified(tmp_path):
    write_config(tmp_path, {"gates": {"judge_model": "codex"}})
    row = by_id(go(tmp_path, present=WITH_CODEX, run=FakeRun(codex_timeout=True)), "doctor.judge")
    assert row.status is CheckStatus.UNVERIFIED


def test_doctor_judge_codex_ok_passed(tmp_path):
    write_config(tmp_path, {"gates": {"judge_model": "codex"}})
    out = "Logged in using ChatGPT as someone@example.com (acct_123)\n"
    results = go(tmp_path, present=WITH_CODEX, run=FakeRun(codex_login=(0, out, "")))
    row = by_id(results, "doctor.judge")
    assert row.status is CheckStatus.PASSED and "ChatGPT" in row.message
    assert "someone@example.com" not in row.message and "acct_123" not in row.message
    assert by_id(results, "doctor.tool.codex").status is CheckStatus.PASSED


def test_doctor_judge_codex_api_key_mode_without_secret(tmp_path):
    write_config(tmp_path, {"gates": {"judge_model": "codex"}})
    out = "Logged in using an API key - sk-proj-abcdef1234\n"
    row = by_id(go(tmp_path, present=WITH_CODEX, run=FakeRun(codex_login=(0, out, ""))), "doctor.judge")
    assert row.status is CheckStatus.PASSED and "API key" in row.message and "sk-proj" not in row.message


def test_doctor_codex_tool_optional_when_not_the_judge(tmp_path):
    assert by_id(go(tmp_path), "doctor.tool.codex").status is CheckStatus.SKIPPED
    assert by_id(go(tmp_path, present=WITH_CODEX), "doctor.tool.codex").status is CheckStatus.PASSED


def test_doctor_never_prompts_codex(tmp_path):
    write_config(tmp_path, {"gates": {"judge_model": "codex"}})
    run = FakeRun()
    go(tmp_path, present=WITH_CODEX, run=run)
    codex_calls = [c for c in run.calls if Path(c[0]).stem == "codex"]
    assert codex_calls == [[codex_calls[0][0], "login", "status"]]
    assert not any("exec" in c for c in run.calls)


def test_doctor_codex_sensitive_local_failed(tmp_path):
    write_config(tmp_path, {"gates": {"judge_model": "codex"}, "models": {"sensitive_tasks": "local"}})
    row = by_id(go(tmp_path, present=WITH_CODEX), "doctor.judge")
    assert row.status is CheckStatus.FAILED and "codex sends material to OpenAI" in row.message


def test_full_level_offline_check(tmp_path, monkeypatch):
    write_config(tmp_path, {"privacy": {"level": "full"}})
    monkeypatch.setattr(doctor, "SubprocessNer", NerMissing)
    row = by_id(go(tmp_path), "doctor.privacy.full")
    assert row.status is CheckStatus.FAILED
    assert "--allow-ner-download" in row.message and "1228 MB" in row.message
    monkeypatch.setattr(doctor, "SubprocessNer", NerOk)
    assert by_id(go(tmp_path), "doctor.privacy.full").status is CheckStatus.PASSED


def test_privacy_below_full_skips_the_worker(tmp_path, monkeypatch):
    class Boom:
        def __init__(self, *a, **k):
            raise AssertionError("the worker must not start below level full")

    monkeypatch.setattr(doctor, "SubprocessNer", Boom)
    assert by_id(go(tmp_path), "doctor.privacy.full").status is CheckStatus.SKIPPED


def test_whisper_states(tmp_path, monkeypatch):
    for state, status in (("ok", CheckStatus.PASSED), ("not-installed", CheckStatus.SKIPPED),
                          ("unloadable", CheckStatus.FAILED)):
        monkeypatch.setattr(doctor, "whisper_engine_status", lambda s=state: s)
        assert by_id(go(tmp_path), "doctor.media.whisper").status is status


def test_doctor_pictures_states(tmp_path, monkeypatch):
    from zavisha_core.diagram_pictures import Renderer

    seen = []

    def found(pictures, **kw):
        seen.append((pictures, kw["which"]("drawio")))
        return None if pictures == "off" else Renderer("drawio", Path("/x/draw.io"))

    def with_plugin(**kw):
        return FakeRun(plugins="cc-review@cc 1.0 enabled\n  diagram@zavisha\n    Version: 0.1.0", **kw)

    def row_of(present=ALL, run=None):
        return by_id(go(tmp_path, present=present, run=run or with_plugin()), "doctor.diagram.pictures")

    monkeypatch.setattr(doctor, "find_renderer", found)
    # the diagram plugin absent: the row is optional, whatever the config says
    write_config(tmp_path, {"language": "en"})
    row = by_id(go(tmp_path), "doctor.diagram.pictures")
    assert row.status is CheckStatus.SKIPPED and "not installed" in row.message
    assert by_id(go(tmp_path, present=ALL - {"claude"}), "doctor.diagram.pictures").status is CheckStatus.SKIPPED
    # a `diagram` plugin from another marketplace is not ours
    other = FakeRun(plugins="cc-review@cc 1.0 enabled\n  diagram@other-market\n    Version: 2.0.0")
    row = by_id(go(tmp_path, run=other), "doctor.diagram.pictures")
    assert row.status is CheckStatus.SKIPPED and "not installed" in row.message
    # plugin present, key missing: behaves as auto, but setup was never run
    row = row_of()
    assert row.status is CheckStatus.UNVERIFIED and "run /diagram:setup" in row.message
    # plugin present, off
    write_config(tmp_path, {"diagrams": {"pictures": "off"}})
    assert row_of().status is CheckStatus.SKIPPED
    # plugin present, renderer found
    write_config(tmp_path, {"diagrams": {"pictures": "auto"}})
    run = with_plugin()
    row = row_of(present=ALL | {"drawio"}, run=run)
    assert row.status is CheckStatus.PASSED and "draw.io Desktop" in row.message
    assert seen[-1] == ("auto", "/bin/drawio")  # doctor's injected which is used
    assert sum(1 for c in run.calls if c[1:] == ["plugin", "list"]) == 1  # asked once, shared with cc-review
    # plugin present, no renderer
    monkeypatch.setattr(doctor, "find_renderer", lambda pictures, **kw: None)
    row = row_of()
    assert row.status is CheckStatus.UNVERIFIED and "run /diagram:setup" in row.message
    ids = [i for i, _ in doctor.CHECKS]
    assert ids.index("doctor.diagram.pictures") == ids.index("doctor.media.whisper") + 1


def test_doctor_prototype_rows_are_information_only(tmp_path, monkeypatch):
    ids = ("doctor.prototype.browser", "doctor.prototype.analyst", "doctor.prototype.publishing",
           "doctor.prototype.published")
    monkeypatch.setattr(doctor, "find_browsers", lambda **kw: [])
    for run in (FakeRun(), FakeRun(plugins="  prototype@zavisha\n    Version: 0.2.0")):
        results = go(tmp_path, run=run, present=ALL - {"npx"})
        assert [by_id(results, i).status for i in ids] == [CheckStatus.SKIPPED] * 4
    monkeypatch.setattr(doctor, "find_browsers", lambda **kw: [Path("/x/chrome")])
    both = FakeRun(plugins="  prototype@zavisha\n    Version: 0.2.0\n  analyst@zavisha\n    Version: 1.0.0")
    record = tmp_path / "prototype" / "deployments.yml"
    record.parent.mkdir()
    record.write_text(yaml.safe_dump({"projects": [
        {"project": "a", "state": "live", "url": "https://a.pages.dev"}, {"project": "b", "state": "taken-down"}]}),
        encoding="utf-8")
    results = go(tmp_path, run=both)
    assert [by_id(results, i).status for i in ids] == [CheckStatus.PASSED] * 4
    message = by_id(results, ids[3]).message
    assert "https://a.pages.dev" in message and "b (" not in message
    record.write_text("projects: [", encoding="utf-8")
    assert by_id(go(tmp_path, run=both), ids[3]).status is CheckStatus.SKIPPED


def test_doctor_reports_sections(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor, "find_renderer", lambda pictures, **kw: None)
    plugin = FakeRun(plugins="cc-review@cc 1.0 enabled\n  diagram@zavisha\n    Version: 0.4.0")
    write_config(tmp_path, {"language": "en"})
    row = by_id(go(tmp_path), "doctor.diagram.sections")  # plugin absent: optional
    assert row.status is CheckStatus.SKIPPED and "not installed" in row.message
    row = by_id(go(tmp_path, run=plugin), "doctor.diagram.sections")  # no key behaves as suggested
    assert row.status is CheckStatus.PASSED and "suggested" in row.message and "not set" in row.message
    for value in ("required", "suggested", "off"):
        write_config(tmp_path, {"diagrams": {"sections": value}})
        row = by_id(go(tmp_path, run=plugin), "doctor.diagram.sections")
        assert value in row.message and row.status in (CheckStatus.PASSED, CheckStatus.SKIPPED)
    assert by_id(go(tmp_path, run=plugin), "doctor.diagram.sections").status is CheckStatus.SKIPPED  # off
    ids = [i for i, _ in doctor.CHECKS]
    assert ids.index("doctor.diagram.sections") == ids.index("doctor.diagram.pictures") + 1


def test_invalid_config_error(tmp_path):
    write_config(tmp_path, {"spec_engine": "nonsense"})
    results = go(tmp_path)
    row = by_id(results, "doctor.config")
    assert row.status is CheckStatus.ERROR and "spec_engine" in row.message
    assert by_id(results, "doctor.tool.git").status is CheckStatus.PASSED  # the other checks still ran
    assert by_id(results, "doctor.engine.conflict").status is CheckStatus.PASSED
    assert by_id(results, "doctor.judge").status is CheckStatus.SKIPPED
    assert exit_code(results) == 2


def test_a_crashing_check_becomes_an_error_row(tmp_path, monkeypatch):
    def boom():
        raise RuntimeError("kaput")

    monkeypatch.setattr(doctor, "whisper_engine_status", boom)
    results = go(tmp_path)
    row = by_id(results, "doctor.media.whisper")
    assert row.status is CheckStatus.ERROR and "kaput" in row.message
    assert by_id(results, "doctor.drift").status is CheckStatus.SKIPPED  # later checks ran


def test_drift_is_skipped_without_config(tmp_path):
    row = by_id(go(tmp_path), "doctor.drift")
    assert row.status is CheckStatus.SKIPPED and "doctor.config" in row.message


def test_nothing_is_installed_or_started(tmp_path):
    run = FakeRun()
    go(tmp_path, run=run, present=ALL - {"uv", "jq"})
    for cmd in run.calls:
        assert Path(cmd[0]).stem in ("claude", "openspec", "specify")
        assert not {"install", "pull", "download"} & set(cmd)


def test_json_output_shape(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(doctor_cli, "run_doctor", lambda root: go(root))
    code = doctor_cli.main(["--root", str(tmp_path), "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert payload["exit_code"] == code
    ids = [r["check_id"] for r in payload["results"]]
    for expected in ("doctor.config", "doctor.tool.git", "doctor.tool.cc-review", "doctor.engine.version",
                     "doctor.engine.conflict", "doctor.judge", "doctor.ollama", "doctor.privacy.full",
                     "doctor.media.whisper", "doctor.code-review", "doctor.drift"):
        assert expected in ids
    assert set(payload["results"][0]) == {"check_id", "status", "message", "location"}
    assert {r["status"] for r in payload["results"]} <= {s.value for s in CheckStatus}


def test_table_output_and_exit_code(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(doctor_cli, "run_doctor", lambda root: go(root, present=ALL - {"git"}))
    code = doctor_cli.main(["--root", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1 and out.startswith("| check | status | message | location |")
    assert "doctor.tool.git | failed" in out


def test_engine_mismatch_with_config_error(tmp_path):
    (tmp_path / "openspec").mkdir()
    write_config(tmp_path, {"spec_engine": "speckit"})
    row = by_id(go(tmp_path), "doctor.engine.conflict")
    assert row.status is CheckStatus.ERROR and "openspec" in row.message and ".specify" in row.message
    assert (tmp_path / "openspec").is_dir()
    other = tmp_path / "other"
    (other / ".specify").mkdir(parents=True)
    write_config(other, {"spec_engine": "openspec"})
    row = by_id(go(other), "doctor.engine.conflict")
    assert row.status is CheckStatus.ERROR and "openspec" in row.message and ".specify" in row.message
    assert (other / ".specify").is_dir()
    ok = tmp_path / "ok"
    (ok / ".specify").mkdir(parents=True)
    write_config(ok, {"spec_engine": "speckit"})
    assert by_id(go(ok), "doctor.engine.conflict").status is CheckStatus.PASSED


def test_remote_http_warning_kept_when_unreachable(tmp_path):
    class Down(DownOllama):
        host = "http://10.0.0.5:11434"

    write_config(tmp_path, {"models": {"ollama_host": "http://10.0.0.5:11434"}})
    row = by_id(go(tmp_path, ollama=Down()), "doctor.ollama")
    assert row.status is CheckStatus.SKIPPED and "unencrypted" in row.message and "not reachable" in row.message
    write_config(tmp_path, {"gates": {"judge_model": "ollama"}, "models": {
        "local": "ollama:qwen3:8b", "ollama_host": "http://10.0.0.5:11434"}})
    row = by_id(go(tmp_path, ollama=Down()), "doctor.ollama")
    assert row.status is CheckStatus.FAILED and "unencrypted" in row.message and "not reachable" in row.message


def test_one_failing_tool_check_is_isolated(tmp_path):
    def which(name):
        if name == "gh":
            raise RuntimeError("which broke")
        return f"/bin/{name}"

    results = doctor.run_doctor(tmp_path, which=which, run=FakeRun(), ollama=FakeOllama(), hw=HW)
    assert by_id(results, "doctor.tool.gh").status is CheckStatus.ERROR
    assert by_id(results, "doctor.tool.git").status is CheckStatus.PASSED
    assert by_id(results, "doctor.tool.ollama").status is CheckStatus.PASSED


def test_cc_review_crash_only_hits_its_rows(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("plugin list broke")

    monkeypatch.setattr(doctor, "check_prerequisites", boom)
    results = go(tmp_path)
    assert by_id(results, "doctor.tool.cc-review").status is CheckStatus.ERROR
    assert by_id(results, "doctor.tool.claude").status is CheckStatus.PASSED


def test_specify_version_from_multi_version_output(tmp_path):
    class Multi(FakeRun):
        def __call__(self, cmd, **kwargs):
            if Path(cmd[0]).stem == "specify":
                return subprocess.CompletedProcess(cmd, 0, "Python 3.12.4\nSpecify CLI Version 1.4.8\n", "")
            return super().__call__(cmd, **kwargs)

    write_config(tmp_path, {"spec_engine": "speckit"})
    assert by_id(go(tmp_path, run=Multi()), "doctor.engine.version").status is CheckStatus.PASSED


def test_config_passed_for_valid_and_skipped_when_absent(tmp_path):
    assert by_id(go(tmp_path), "doctor.config").status is CheckStatus.SKIPPED
    write_config(tmp_path, {"language": "en"})
    assert by_id(go(tmp_path), "doctor.config").status is CheckStatus.PASSED


def test_sensitive_remote_http_host_is_never_contacted(tmp_path):
    class Recording:
        host = "http://10.0.0.5:11434"

        def __init__(self):
            self.calls = []

        def version(self):
            self.calls.append("version")
            return "0.6.1"

        def models(self):
            self.calls.append("models")
            return []

    write_config(tmp_path, {"models": {"ollama_host": "http://10.0.0.5:11434", "sensitive_tasks": "local"}})
    client = Recording()
    row = by_id(go(tmp_path, ollama=client), "doctor.ollama")
    assert row.status is CheckStatus.ERROR
    assert "sensitive_tasks" in row.message and "crashed" not in row.message
    assert client.calls == []


def test_client_word_does_not_match_cli_keyword(tmp_path):
    class Noisy(FakeRun):
        def __call__(self, cmd, **kwargs):
            if Path(cmd[0]).stem == "specify":
                return subprocess.CompletedProcess(cmd, 0, "client 9.9.9\nSpecify CLI 1.4.8\n", "")
            return super().__call__(cmd, **kwargs)

    write_config(tmp_path, {"spec_engine": "speckit"})
    assert by_id(go(tmp_path, run=Noisy()), "doctor.engine.version").status is CheckStatus.PASSED


# --- publish rows ---------------------------------------------------------------------------------

def _ledger_entry(unit_id="U-1", state="published", target="clickup"):
    in_flight = state == "in_flight"
    return {"target": target, "unit_id": unit_id, "remote_id": None if in_flight else "r1",
            "remote_url": None if in_flight else "https://example.test/r1", "local_sha": "a" * 8,
            "remote_sha": None if in_flight else "b" * 8, "published_at": "2026-01-01T00:00:00+00:00",
            "operation_id": f"op-{unit_id}", "state": state}


def _write_ledger(root: Path, entries: list[dict]) -> None:
    path = root / ".zavisha" / "publish" / "ledger.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "entries": entries}), encoding="utf-8")


def _clickup_cfg(**extra) -> dict:
    return {"publish": {"target": "clickup", "clickup": {"list_id": "1"}, "field_map": {"identity": "f1"}, **extra}}


def test_doctor_publish_none_skipped(tmp_path):
    results = go(tmp_path)
    assert by_id(results, "doctor.publish.config").status is CheckStatus.SKIPPED
    assert by_id(results, "doctor.publish.ledger").status is CheckStatus.SKIPPED


def test_doctor_publish_missing_key_failed(tmp_path):
    write_config(tmp_path, {"publish": {"target": "clickup"}})
    row = by_id(go(tmp_path), "doctor.publish.config")
    assert row.status is CheckStatus.FAILED
    assert "/publish:publish setup" in row.message


def test_doctor_publish_in_flight_failed(tmp_path):
    write_config(tmp_path, _clickup_cfg())
    _write_ledger(tmp_path, [_ledger_entry("U-1", "in_flight"), _ledger_entry("U-2", "published"),
                             _ledger_entry("U-3", "in_flight", target="jira")])
    row = by_id(go(tmp_path), "doctor.publish.ledger")
    assert row.status is CheckStatus.FAILED
    assert "run /publish:publish status" in row.message
    assert "1" in row.message


def test_doctor_publish_unverified_failed(tmp_path):
    write_config(tmp_path, _clickup_cfg())
    _write_ledger(tmp_path, [_ledger_entry("U-1", "unverified")])
    row = by_id(go(tmp_path), "doctor.publish.ledger")
    assert row.status is CheckStatus.FAILED
    assert "run /publish:publish status" in row.message


def test_doctor_publish_corrupt_ledger_error(tmp_path):
    write_config(tmp_path, _clickup_cfg())
    path = tmp_path / ".zavisha" / "publish" / "ledger.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    row = by_id(go(tmp_path), "doctor.publish.ledger")
    assert row.status is CheckStatus.ERROR
    assert "ledger" in row.message


def test_doctor_publish_valid_passed(tmp_path):
    write_config(tmp_path, _clickup_cfg())
    assert by_id(go(tmp_path), "doctor.publish.config").status is CheckStatus.PASSED
    row = by_id(go(tmp_path), "doctor.publish.ledger")
    assert row.status is CheckStatus.PASSED and "no publishes yet" in row.message
    _write_ledger(tmp_path, [_ledger_entry("U-1", "published")])
    assert by_id(go(tmp_path), "doctor.publish.ledger").status is CheckStatus.PASSED


def test_doctor_never_calls_tracker(tmp_path):
    write_config(tmp_path, _clickup_cfg())
    _write_ledger(tmp_path, [_ledger_entry("U-1", "in_flight")])
    calls: list = []

    def run(cmd, **kwargs):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    results = doctor.run_doctor(tmp_path, which=which_of(set()), run=run, ollama=FakeOllama(), hw=HW)
    publish_rows = [r for r in results if r.check_id.startswith("doctor.publish.")]
    assert len(publish_rows) == 3
    assert all("clickup" not in " ".join(c).lower() and "jira" not in " ".join(c).lower() for c in calls)
    ctx = doctor._Context(tmp_path, which_of(set()), run, FakeOllama(), HW)
    ctx.cfg = doctor.load_config(tmp_path)
    before = len(calls)
    doctor.check_publish_config(ctx)
    doctor.check_publish_ledger(ctx)
    assert len(calls) == before


# --- publish guard python (R27) -------------------------------------------------------------------

def _python_run(code=0, exc=None):
    calls = []

    def run(cmd, **kwargs):
        calls.append((list(cmd), kwargs))
        if Path(cmd[0]).stem != "python":
            return FakeRun()(cmd, **kwargs)
        if exc is not None:
            raise exc
        return subprocess.CompletedProcess(cmd, code, "", "")
    run.calls = calls
    return run


def test_guard_python_skipped_without_publish(tmp_path):
    run = _python_run()
    row = by_id(go(tmp_path, run=run), "doctor.publish.guard_python")
    assert row.status is CheckStatus.SKIPPED
    assert not [c for c, _ in run.calls if Path(c[0]).stem == "python"]


def test_guard_python_passed_when_python_runs(tmp_path):
    write_config(tmp_path, _clickup_cfg())
    run = _python_run()
    row = by_id(go(tmp_path, run=run), "doctor.publish.guard_python")
    assert row.status is CheckStatus.PASSED
    (cmd, kwargs), = [(c, k) for c, k in run.calls if Path(c[0]).stem == "python"]
    assert cmd == ["/bin/python", "-c", "import sys"] and kwargs["timeout"] <= 15


def test_guard_python_missing_failed_with_fix(tmp_path):
    write_config(tmp_path, _clickup_cfg())
    row = by_id(go(tmp_path, present=ALL - {"python"}, run=_python_run()), "doctor.publish.guard_python")
    assert row.status is CheckStatus.FAILED and "run:" in row.message and "python" in row.message


def test_guard_python_store_alias_failed(tmp_path):
    write_config(tmp_path, _clickup_cfg())
    row = by_id(go(tmp_path, run=_python_run(code=9009)), "doctor.publish.guard_python")
    assert row.status is CheckStatus.FAILED and "App Execution Alias" in row.message and "run:" in row.message
    other = by_id(go(tmp_path, run=_python_run(code=1)), "doctor.publish.guard_python")
    assert other.status is CheckStatus.FAILED


def test_guard_python_timeout_unverified_and_oserror_failed(tmp_path):
    write_config(tmp_path, _clickup_cfg())
    slow = _python_run(exc=subprocess.TimeoutExpired(["python"], 10))
    assert by_id(go(tmp_path, run=slow), "doctor.publish.guard_python").status is CheckStatus.UNVERIFIED
    broken = _python_run(exc=OSError("bad exe"))
    assert by_id(go(tmp_path, run=broken), "doctor.publish.guard_python").status is CheckStatus.FAILED
