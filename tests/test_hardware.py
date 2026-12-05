import json
import subprocess
from pathlib import Path

from zavisha_core.hardware import GIB, Hardware, detect_hardware, recommend_model

CATALOG = json.loads((Path(__file__).resolve().parents[1] / "core/zavisha_core/data/ollama_models.json")
                     .read_text(encoding="utf-8"))


def gb(n):
    return int(n * GIB)


def test_recommend_prefers_pulled():
    hw = Hardware(ram_gb=32, vram_gb=None, gpu=None)  # budget 19.2
    pulled = [{"name": "small", "size": gb(2)}, {"name": "mid", "size": gb(9)}, {"name": "huge", "size": gb(30)}]
    model, reason = recommend_model(hw, pulled, CATALOG)
    assert model == "mid" and "not pulled" not in reason


def test_recommend_catalog_when_none_fit():
    hw = Hardware(ram_gb=16, vram_gb=12, gpu="RTX")  # budget 9.6
    model, reason = recommend_model(hw, [{"name": "huge", "size": gb(30)}], CATALOG)
    assert model == "qwen3:8b" and "not pulled" in reason


def test_recommend_nothing_fits():
    assert recommend_model(Hardware(2, None, None), [], CATALOG) == ("", "not enough memory for a local model")


def test_recommend_cpu_only_budget():
    # 0.6 x 20 = 12 GB: a 12.5 GB pulled model does not fit, a catalog 12 GB entry does
    hw = Hardware(ram_gb=20, vram_gb=None, gpu=None)
    model, reason = recommend_model(hw, [{"name": "big", "size": gb(12.5)}], CATALOG)
    assert model == "gemma3:12b" and "not pulled" in reason
    # with a GPU the VRAM budget wins over RAM
    assert recommend_model(Hardware(64, 4, "x"), [], CATALOG)[0] == "llama3.2:3b"  # budget 3.2 GB


def test_detect_hardware_without_nvidia_smi():
    def run(cmd, **kw):
        raise FileNotFoundError("nvidia-smi")

    hw = detect_hardware(run=run)
    assert hw.vram_gb is None and hw.gpu is None and hw.ram_gb >= 0


def test_detect_hardware_with_nvidia_smi():
    out = "NVIDIA GeForce RTX 4070, 12282\n"

    def run(cmd, **kw):
        assert cmd[0] == "nvidia-smi"
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    hw = detect_hardware(run=run)
    assert hw.gpu == "NVIDIA GeForce RTX 4070" and hw.vram_gb == 12.0
