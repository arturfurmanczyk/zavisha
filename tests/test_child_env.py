"""I4 / R14: codex and node children never see ZAVISHA or ANTHROPIC_API_KEY."""
import subprocess
from pathlib import Path

from zavisha_core import child_env, codex_cli
from zavisha_core.eval import graders
from zavisha_core.eval.judges import CodexJudge, JudgeItem
from zavisha_core.judge import CodexCliJudge

SECRET = "sk-ant-SYNTHETIC-0000"
BASE = {"PATH": "p", "SystemRoot": "C:/Windows", "USERPROFILE": "u", "TEMP": "t", "CODEX_HOME": "c",
        "ZAVISHA": SECRET, "anthropic_api_key": SECRET, "OTHER_TOKEN": "x", "AWS_SECRET_ACCESS_KEY": "y"}


def test_scrubbed_env_keeps_basics_and_drops_keys():
    env = child_env.codex_env(BASE)
    assert env == {"PATH": "p", "SystemRoot": "C:/Windows", "USERPROFILE": "u", "TEMP": "t", "CODEX_HOME": "c"}
    node = child_env.node_env(BASE)
    assert "CODEX_HOME" not in node and node["PATH"] == "p"
    assert SECRET not in child_env.scrubbed_env(BASE, ("ZAVISHA", "ANTHROPIC")).values()


def test_scrubbed_env_defaults_to_os_environ(monkeypatch):
    monkeypatch.setenv("ZAVISHA", SECRET)
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    env = child_env.codex_env()
    assert "ZAVISHA" not in env and "ANTHROPIC_API_KEY" not in env and SECRET not in env.values()


def _fake_codex(seen):
    def run(cmd, **kw):
        seen.append(kw.get("env"))
        Path(cmd[cmd.index("-o") + 1]).write_text('{"verdict": "pass", "reason": "ok"}', encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")
    return run


def test_run_codex_passes_scrubbed_env(monkeypatch):
    monkeypatch.setenv("ZAVISHA", SECRET)
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    seen = []
    res = codex_cli.run_codex("prompt", model=None, timeout_s=5, run=_fake_codex(seen), which=lambda _: "codex")
    assert res.text and isinstance(seen[0], dict)
    assert "ZAVISHA" not in seen[0] and "ANTHROPIC_API_KEY" not in seen[0] and SECRET not in seen[0].values()
    assert "PATH" in seen[0] or "Path" in seen[0]


def test_eval_and_gate_codex_judges_pass_scrubbed_env(monkeypatch):
    monkeypatch.setenv("ZAVISHA", SECRET)
    seen = []
    CodexJudge(run=_fake_codex(seen), which=lambda _: "codex").grade([JudgeItem("i", "c", "a")])
    seen_gate = []

    def gate_run(cmd, **kw):
        seen_gate.append(kw.get("env"))
        return subprocess.CompletedProcess(cmd, 1, "", "boom")
    CodexCliJudge(run=gate_run, which=lambda _: "codex").review("artifact", "context", "I")
    for env in (seen[0], seen_gate[0]):
        assert isinstance(env, dict) and "ZAVISHA" not in env and SECRET not in env.values()


def test_node_regex_grader_gets_scrubbed_env(monkeypatch):
    monkeypatch.setenv("ZAVISHA", SECRET)
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    seen = []

    def run(cmd, **kw):
        seen.append(kw.get("env"))
        return subprocess.CompletedProcess(cmd, 0, '[{"id": "1", "passed": true, "explanation": "m"}]', "")
    monkeypatch.setattr(graders, "run", run)
    out = graders.grade_regex([("1", {"name": "a", "pattern": "x"}, "x")], node="node")
    assert out["1"].status == "passed"
    assert isinstance(seen[0], dict) and "ZAVISHA" not in seen[0] and "ANTHROPIC_API_KEY" not in seen[0]
