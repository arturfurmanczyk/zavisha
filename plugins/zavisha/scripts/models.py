# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""Local model helper (read-only): uv run --script models.py {detect|recommend|local-session} [--root PATH] [--host URL] [--json]

`local-session` only prints the command that starts Claude Code on the local Ollama model (it contacts nothing).
Never installs, pulls or starts anything, never writes settings or system variables; failures print a command
for the human to run.
Exit codes: 0 ok, 1 failed, 2 unverified or error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.hardware import detect_hardware, recommend_model  # noqa: E402
from zavisha_core.ollama import OllamaClient, OllamaError, is_unencrypted_remote, parse_local_model  # noqa: E402

CATALOG = Path(__file__).resolve().parents[1] / "lib" / "zavisha_core" / "data" / "ollama_models.json"


def _emit(payload: dict, as_json: bool) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    if as_json:
        sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        return
    for key, value in payload.items():
        sys.stdout.write(f"{key}: {value}\n")


HOST_RE = re.compile(r"^https?://(\[[0-9A-Fa-f:]+\]|[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?)(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?\Z")
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*\Z")
LOCAL_SESSION_WARNING = (
    "EXPERIMENTAL: a whole Claude Code session on a local model. Compatibility of Ollama with the Anthropic "
    "API is documented from Ollama v0.14.0 but is best effort and NOT verified on this machine (a Claude Code "
    "update can break it). Expect weaker tool use and lower answer quality than Claude, and skills, hooks and "
    "MCP tools may not work. For sensitive files prefer hybrid mode: the local-llm MCP server (skill local-mode)."
)
SESSION_VARS = ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY")


def local_session(args) -> tuple[dict, int]:
    """Print (only) the commands that start Claude Code on the local model; nothing is written or run."""
    try:
        cfg = load_config(Path(args.root).resolve())
        model = parse_local_model(cfg.models_local)
    except ConfigError as exc:
        return {"result": "error", "message": str(exc)}, 2
    host = (args.host or cfg.ollama_host).rstrip("/")
    if not HOST_RE.match(host):
        return {"result": "error", "message": "the Ollama host is not a plain http(s) URL (letters, digits, '.', '-', "
                                              "optional port and plain path); refusing to print a command with it"}, 2
    if is_unencrypted_remote(host):
        return {"result": "error", "host": host,
                "message": "the Ollama host is not local and not https://; a session would send everything unencrypted"}, 2
    if not model:
        return {"result": "unverified", "host": host, "warning": LOCAL_SESSION_WARNING,
                "message": "models.local is not set; set it to ollama:<model> (see: models.py recommend)"}, 2
    if not MODEL_RE.match(model):
        return {"result": "error", "message": f"model name '{model}' has characters that are not safe in a command"}, 2
    values = {"ANTHROPIC_BASE_URL": host, "ANTHROPIC_AUTH_TOKEN": "ollama", "ANTHROPIC_API_KEY": ""}
    names = ", ".join(f"'{n}'" for n in SESSION_VARS)
    ps_quote = lambda v: "'" + v.replace("'", "''") + "'"  # noqa: E731
    ps_set = "; ".join(f"$env:{n} = {ps_quote(values[n])}" for n in SESSION_VARS)
    powershell = (f"& {{ $old = @{{}}; foreach ($n in {names}) {{ $old[$n] = "
                  f"[Environment]::GetEnvironmentVariable($n, 'Process') }}; try {{ {ps_set}; "
                  f"claude --model {ps_quote(model)} }} finally {{ foreach ($n in $old.Keys) "
                  f"{{ [Environment]::SetEnvironmentVariable($n, $old[$n], 'Process') }} }} }}")
    bash = (f"ANTHROPIC_BASE_URL={shlex.quote(host)} ANTHROPIC_AUTH_TOKEN=ollama ANTHROPIC_API_KEY= "
            f"claude --model {shlex.quote(model)}")
    return {"result": "passed", "host": host, "model": model, "warning": LOCAL_SESSION_WARNING,
            "compatibility": "unverified here: documented from Ollama v0.14.0, best effort",
            "scope": "variables apply to this one process only; nothing is saved or changed",
            "powershell": powershell, "bash": bash,
            "check": "uv run --script models.py detect"}, 0


def run(args, client_factory=OllamaClient, hardware=detect_hardware) -> tuple[dict, int]:
    try:
        cfg = load_config(Path(args.root).resolve())
    except ConfigError as exc:
        return {"result": "error", "message": str(exc)}, 2
    if args.command == "local-session":
        return local_session(args)
    host = args.host or cfg.ollama_host
    if cfg.sensitive_tasks == "local" and is_unencrypted_remote(host):   # same rule as doctor.ollama
        return {"result": "error", "host": host,
                "message": f"sensitive_tasks is local but the Ollama host {host} is not local and not https://; "
                           "not contacted (sensitive data would travel unencrypted): use a local host or an https:// host"}, 2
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
    parser.add_argument("command", choices=["detect", "recommend", "local-session"])
    parser.add_argument("--root", default=None, help="project root (default: $CLAUDE_PROJECT_DIR or cwd)")
    parser.add_argument("--host", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    args.root = args.root or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    payload, code = run(args)
    _emit(payload, args.json)
    return code


if __name__ == "__main__":
    sys.exit(main())
