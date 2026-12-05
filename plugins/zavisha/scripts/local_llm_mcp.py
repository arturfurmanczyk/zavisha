# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6", "jsonschema>=4"]
# ///
"""MCP server `local-llm` (stdio, JSON-RPC 2.0, one message per line; the server itself uses only the standard library
plus the vendored zavisha_core, which needs pyyaml and jsonschema for config).

Runs a task on the local Ollama model over project files and returns ONLY a masked answer, so the cloud
session never reads sensitive files itself. The project root is `$CLAUDE_PROJECT_DIR`, falling back to the
current directory of the process. Only JSON-RPC responses go to stdout; logs go to stderr.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

from zavisha_core.config import ConfigError, load_config  # noqa: E402
from zavisha_core.local_llm import MCP_PROTOCOL_VERSION, run_local_task  # noqa: E402
from zavisha_core.ollama import OllamaClient, OllamaError, is_unencrypted_remote  # noqa: E402

SERVER_NAME = "local-llm"
SERVER_VERSION = "0.1.0"

TOOLS = [
    {
        "name": "local_llm_run",
        "description": ("Run a task on the local Ollama model over project files (sources/, knowledge/, and the "
                        "unprocessed folder only when models.sensitive_tasks is local). Returns only a masked "
                        "answer. Use it instead of reading sensitive files yourself."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "What the local model should do with the files."},
                "paths": {"type": "array", "items": {"type": "string"},
                          "description": "Files relative to the project root."},
            },
            "required": ["task", "paths"],
        },
    },
    {
        "name": "local_llm_status",
        "description": "Report the Ollama address, local model, sensitive_tasks setting, reachability and version.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _root() -> Path:
    """`$CLAUDE_PROJECT_DIR`, else the current directory."""
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


def log(message: str) -> None:
    sys.stderr.write(f"[{SERVER_NAME}] {message}\n")
    sys.stderr.flush()


def _text_result(payload: dict, is_error: bool) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}], "isError": is_error}


def tool_run(args: dict) -> dict:
    task, paths = args.get("task"), args.get("paths")
    if not isinstance(task, str) or not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
        return _text_result({"ok": False, "error": "task must be a string and paths a list of strings"}, True)
    result = run_local_task(_root(), task, paths)
    return _text_result(result, not result["ok"])


def tool_status(_args: dict) -> dict:
    root = _root()
    try:
        cfg = load_config(root)
    except ConfigError as exc:
        return _text_result({"ok": False, "error": f"config error: {exc}"}, True)
    info = {"host": cfg.ollama_host, "model": cfg.models_local, "sensitive_tasks": cfg.sensitive_tasks,
            "reachable": False, "version": None}
    if is_unencrypted_remote(cfg.ollama_host):
        info.update(ok=False, error="host is not local and not https://; not contacted")
        return _text_result(info, True)
    try:
        info["version"] = OllamaClient(cfg.ollama_host, timeout=5).version()
        info["reachable"] = True
    except OllamaError as exc:
        info["error"] = str(exc) + (f"; run: {exc.hint}" if exc.hint else "")
    info["ok"] = info["reachable"]
    return _text_result(info, False)


HANDLERS = {"local_llm_run": tool_run, "local_llm_status": tool_status}


def _error(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle(message: object) -> dict | None:
    """The JSON-RPC response for one message, or None for a notification."""
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _error(message.get("id") if isinstance(message, dict) else None, -32600, "invalid request")
    method, msg_id = message["method"], message.get("id")
    if "id" in message and not (msg_id is None or isinstance(msg_id, str)
                                or (isinstance(msg_id, int) and not isinstance(msg_id, bool))):
        return _error(None, -32600, "invalid request: id must be a string, an integer or null")
    params = message.get("params") if isinstance(message.get("params"), dict) else {}
    if "id" not in message:  # notification: never answered
        return None
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {
            "protocolVersion": MCP_PROTOCOL_VERSION, "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION}}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name, arguments = params.get("name"), params.get("arguments", {})
        if not isinstance(name, str) or not isinstance(arguments, dict):
            return _error(msg_id, -32602, "invalid params: name must be a string and arguments an object")
        handler = HANDLERS.get(name)
        if handler is None:
            return _error(msg_id, -32602, f"unknown tool: {name[:80]}")
        try:
            return {"jsonrpc": "2.0", "id": msg_id, "result": handler(arguments)}
        except Exception as exc:  # noqa: BLE001 - the server must survive; no content in the message
            log(f"tool {name} failed: {type(exc).__name__}")
            return {"jsonrpc": "2.0", "id": msg_id,
                    "result": _text_result({"ok": False, "error": f"tool failed: {type(exc).__name__}"}, True)}
    return _error(msg_id, -32601, f"method not found: {method}")


def main() -> int:
    out = sys.stdout
    sys.stdout = sys.stderr  # a stray print can never corrupt the JSON-RPC stream
    stdin = sys.stdin.buffer
    for raw_line in stdin:
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except Exception:  # noqa: BLE001 - ValueError, RecursionError, ...: a bad line never stops the server
            response = _error(None, -32700, "parse error")
        else:
            try:
                response = handle(message)
            except Exception as exc:  # noqa: BLE001
                log(f"internal error: {type(exc).__name__}")
                response = _error(message.get("id") if isinstance(message, dict) and isinstance(
                    message.get("id"), (str, int)) and not isinstance(message.get("id"), bool) else None,
                    -32603, "internal error")
        if response is not None:
            out.buffer.write((json.dumps(response, ensure_ascii=True) + "\n").encode("ascii"))
            out.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
