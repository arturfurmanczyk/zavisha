# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Local model helper (read-only): uv run --script models.py {detect|recommend} [--root PATH] [--host URL] [--json]

Never installs, pulls or starts anything; failures print a command for the human to run.
Exit codes: 0 ok, 1 failed, 2 unverified or error.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.hardware import detect_hardware, recommend_model  # noqa: E402
from zavisha_core.ollama import OllamaClient, OllamaError  # noqa: E402

CATALOG = Path(__file__).resolve().parents[1] / "lib" / "zavisha_core" / "data" / "ollama_models.json"


def _emit(payload: dict, as_json: bool) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if as_json:
        sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        return
    for key, value in payload.items():
        sys.stdout.write(f"{key}: {value}\n")


def run(args, client_factory=OllamaClient, hardware=detect_hardware) -> tuple[dict, int]:
    try:
        cfg = load_config(Path(args.root).resolve())
    except ConfigError as exc:
        return {"result": "error", "message": str(exc)}, 2
    host = args.host or cfg.ollama_host
    hw = hardware()
    hw_info = {"ram_gb": hw.ram_gb, "vram_gb": hw.vram_gb, "gpu": hw.gpu}
    client = client_factory(host)
    try:
        version = client.version()
        pulled = client.models()
    except OllamaError as exc:
        return {"result": "unverified", "host": host, "message": str(exc), "hint": exc.hint, "hardware": hw_info}, 2
    if args.command == "detect":
        return {"result": "passed", "host": host, "version": version, "models": pulled, "hardware": hw_info}, 0
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    model, reason = recommend_model(hw, pulled, catalog)
    if not model:
        return {"result": "failed", "host": host, "message": reason, "hardware": hw_info}, 1
    out = {"result": "passed", "host": host, "model": model, "reason": reason, "hardware": hw_info}
    if "not pulled" in reason:
        out["hint"] = f"ollama pull {model}"
    return out, 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Detect Ollama and hardware, recommend a local model (read-only).")
    parser.add_argument("command", choices=["detect", "recommend"])
    parser.add_argument("--root", default=".")
    parser.add_argument("--host", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    payload, code = run(args)
    _emit(payload, args.json)
    return code


if __name__ == "__main__":
    sys.exit(main())
