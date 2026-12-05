import importlib.util
import json
from argparse import Namespace
from pathlib import Path

from zavisha_core.hardware import Hardware
from zavisha_core.ollama import OllamaError

SPEC = importlib.util.spec_from_file_location(
    "models_cli", Path(__file__).resolve().parents[1] / "plugins/zavisha/scripts/models.py")
models_cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(models_cli)

HW = lambda: Hardware(32, None, None)  # noqa: E731


class Fake:
    def __init__(self, host):
        pass

    def version(self):
        return "0.5"

    def models(self):
        return [{"name": "qwen3:8b", "size": 5 * 1024 ** 3}]


class Down(Fake):
    def version(self):
        raise OllamaError("cannot reach", "ollama serve")


def args(cmd, tmp_path):
    return Namespace(command=cmd, root=str(tmp_path), host=None, json=True)


def test_detect_and_recommend(tmp_path):
    out, code = models_cli.run(args("detect", tmp_path), Fake, HW)
    assert code == 0 and out["version"] == "0.5" and out["host"] == "http://localhost:11434"
    out, code = models_cli.run(args("recommend", tmp_path), Fake, HW)
    assert code == 0 and out["model"] == "qwen3:8b"


def test_unreachable_does_not_crash(tmp_path):
    out, code = models_cli.run(args("detect", tmp_path), Down, HW)
    assert code == 2 and out["result"] == "unverified" and out["hint"] == "ollama serve"
    json.dumps(out)


def test_local_session_prints_only(tmp_path):
    (tmp_path / ".zavisha").mkdir()
    cfgfile = tmp_path / ".zavisha" / "config.yml"
    cfgfile.write_text("models:\n  local: ollama:qwen3:8b\n", encoding="utf-8")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    out, code = models_cli.run(args("local-session", tmp_path), Fake, HW)
    assert code == 0 and out["result"] == "passed" and out["model"] == "qwen3:8b"
    assert "EXPERIMENTAL" in out["warning"] and "best effort" in out["warning"]
    assert "ANTHROPIC_BASE_URL" in out["bash"] and "claude --model qwen3:8b" in out["bash"]
    assert "ANTHROPIC_AUTH_TOKEN" in out["powershell"] and "'Process'" in out["powershell"]
    assert "unverified" in out["compatibility"]
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before  # nothing written


def test_local_session_refusals(tmp_path):
    out, code = models_cli.run(args("local-session", tmp_path), Fake, HW)
    assert code == 2 and out["result"] == "unverified" and "EXPERIMENTAL" in out["warning"]
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text(
        "models:\n  local: ollama:qwen3:8b\n  ollama_host: http://ollama.example.org:11434\n", encoding="utf-8")
    out, code = models_cli.run(args("local-session", tmp_path), Fake, HW)
    assert code == 2 and out["result"] == "error"


def test_local_session_rejects_injection_hosts(tmp_path):
    (tmp_path / ".zavisha").mkdir()
    cfgfile = tmp_path / ".zavisha" / "config.yml"
    for host in ("https://evil.example/$(touch pwned)", "https://x';Remove-Item C:/x;'", "https://x.example/`id`",
                 "https://x.example/a b", "https://x.example/a;b", "https://x.example/a|b", "https://x.example/a&b",
                 "https://x.example/a>b", "http://localhost:11434/\"x"):
        cfgfile.write_text(f"models:\n  local: ollama:qwen3:8b\n  ollama_host: \"{host.replace(chr(34), chr(92) + chr(34))}\"\n",
                           encoding="utf-8")
        out, code = models_cli.run(args("local-session", tmp_path), Fake, HW)
        assert code == 2 and out["result"] == "error" and "bash" not in out and "powershell" not in out, host
    cfgfile.write_text("models:\n  local: ollama:qwen3:8b\n  ollama_host: https://ollama.example.org:8443/base\n",
                       encoding="utf-8")
    out, code = models_cli.run(args("local-session", tmp_path), Fake, HW)
    assert code == 0 and "ANTHROPIC_BASE_URL=https://ollama.example.org:8443/base " in out["bash"]
    assert "'https://ollama.example.org:8443/base'" in out["powershell"]
