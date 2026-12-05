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
