import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from zavisha_core.local_llm import MCP_PROTOCOL_VERSION
from zavisha_core.spec_engine import run_bounded

REPO = Path(__file__).resolve().parents[1]
SERVER = REPO / "plugins" / "zavisha" / "scripts" / "local_llm_mcp.py"
LIB = REPO / "plugins" / "zavisha" / "lib"
EMAIL = "anna.nowak@example.org"


def pesel(base: str = "8507151234") -> str:
    s = sum(int(d) * w for d, w in zip(base, (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)))
    return base + str((10 - s % 10) % 10)


PESEL = pesel()


@pytest.fixture
def fake_ollama():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, payload):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._send({"version": "9.9.9"})

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self._send({"message": {"role": "assistant", "content": f"Reach {EMAIL}, PESEL {PESEL}."}})

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def make_project(tmp_path, host):
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text(
        f"models:\n  local: ollama:test-model\n  ollama_host: {host}\n", encoding="utf-8")
    (tmp_path / "sources").mkdir()
    (tmp_path / "sources" / "a.md").write_text("A synthetic note.\n", encoding="utf-8")
    return tmp_path


def rpc(project, secrets, *messages):
    return run_input(project, secrets, "".join(json.dumps(m) + "\n" for m in messages))


def run_input(project, secrets, data, cwd=None, project_dir=None):
    import os
    env = dict(os.environ, ZAVISHA_SECRETS_DIR=str(secrets), PYTHONPATH=str(LIB), PYTHONIOENCODING="utf-8",
               NO_PROXY="127.0.0.1,localhost")
    env.pop("CLAUDE_PROJECT_DIR", None)
    if project_dir is not None:
        env["CLAUDE_PROJECT_DIR"] = str(project_dir)
    done = run_bounded([sys.executable, str(SERVER)], timeout=60, cwd=cwd or project, env=env, input=data)
    return done


def lines(done):
    return [json.loads(line) for line in done.stdout.splitlines() if line.strip()]


INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": MCP_PROTOCOL_VERSION, "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
INITIALIZED = {"jsonrpc": "2.0", "method": "notifications/initialized"}


def test_initialize_and_list_tools(tmp_path, fake_ollama):
    proj = make_project(_mk(tmp_path), fake_ollama)
    done = rpc(proj, tmp_path / "sec", INIT, INITIALIZED,
               {"jsonrpc": "2.0", "id": 2, "method": "ping"},
               {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
    out = lines(done)
    assert len(out) == 3  # the notification gets no answer
    assert out[0]["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION
    assert out[0]["result"]["capabilities"] == {"tools": {}}
    assert out[1] == {"jsonrpc": "2.0", "id": 2, "result": {}}
    names = {t["name"] for t in out[2]["result"]["tools"]}
    assert names == {"local_llm_run", "local_llm_status"}


def _mk(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    return p


def test_call_returns_masked_answer(tmp_path, fake_ollama):
    proj = make_project(_mk(tmp_path), fake_ollama)
    done = rpc(proj, tmp_path / "sec", INIT,
               {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "local_llm_run", "arguments": {"task": "summarise", "paths": ["sources/a.md"]}}},
               {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "local_llm_run", "arguments": {"task": "x", "paths": ["../a.md"]}}},
               {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": "local_llm_status", "arguments": {}}})
    out = {m["id"]: m for m in lines(done)}
    result = out[2]["result"]
    assert result["isError"] is False
    payload = json.loads(result["content"][0]["text"])
    assert payload["ok"] and payload["masked"] == 2
    assert PESEL not in done.stdout and EMAIL not in done.stdout
    assert out[3]["result"]["isError"] is True
    status = json.loads(out[4]["result"]["content"][0]["text"])
    assert status["reachable"] is True and status["version"] == "9.9.9" and status["model"] == "ollama:test-model"
    log = (proj / ".zavisha" / "local-llm.log").read_text(encoding="utf-8")
    assert PESEL not in log and EMAIL not in log


def test_unknown_method_error(tmp_path, fake_ollama):
    proj = make_project(_mk(tmp_path), fake_ollama)
    done = rpc(proj, tmp_path / "sec", {"jsonrpc": "2.0", "id": 7, "method": "no/such"})
    err = lines(done)[0]
    assert err["id"] == 7 and err["error"]["code"] == -32601


def test_server_survives_malformed_input(tmp_path, fake_ollama):
    proj = make_project(_mk(tmp_path), fake_ollama)
    nested = "[" * 100000 + "]" * 100000
    done = run_input(proj, tmp_path / "sec",
                     json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": ["x"]}}) + "\n"
                     + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": {"a": 1}}}) + "\n"
                     + json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                   "params": {"name": "local_llm_run", "arguments": ["x"]}}) + "\n"
                     + nested + "\n"
                     + json.dumps({"jsonrpc": "2.0", "id": [1], "method": "ping"}) + "\n"
                     + json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"}) + "\n")
    out = lines(done)
    assert [m.get("id") for m in out] == [1, 2, 3, None, None, 9]
    assert [m["error"]["code"] for m in out[:3]] == [-32602] * 3
    assert out[3]["error"]["code"] == -32700 and out[4]["error"]["code"] == -32600
    assert out[5] == {"jsonrpc": "2.0", "id": 9, "result": {}}
    assert done.returncode == 0


def test_stdout_only_jsonrpc(tmp_path, monkeypatch, capsys):
    """A handler that prints must not reach the JSON-RPC stream (stdout is redirected to stderr)."""
    import importlib.util
    import io

    spec = importlib.util.spec_from_file_location("local_llm_mcp_inproc", SERVER)
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.syspath_prepend(str(LIB))
    spec.loader.exec_module(mod)

    def noisy(_args):
        print("LEAK-TO-STDOUT")
        return mod._text_result({"ok": True}, False)

    monkeypatch.setitem(mod.HANDLERS, "local_llm_status", noisy)
    out_buf, err_buf = io.BytesIO(), io.StringIO()
    stdin = io.TextIOWrapper(io.BytesIO((json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "local_llm_status"}}) + "\n").encode()))
    stdout = io.TextIOWrapper(out_buf, encoding="utf-8", write_through=True)
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", err_buf)
    assert mod.main() == 0
    sys.stdout.flush() if sys.stdout is stdout else None
    monkeypatch.undo()
    stream = out_buf.getvalue().decode("utf-8")
    assert "LEAK-TO-STDOUT" not in stream and "LEAK-TO-STDOUT" in err_buf.getvalue()
    for line in stream.splitlines():
        assert json.loads(line)["jsonrpc"] == "2.0"


def test_root_comes_from_claude_project_dir(tmp_path, fake_ollama):
    proj = make_project(_mk(tmp_path), fake_ollama)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    data = "".join(json.dumps(m) + "\n" for m in (
        INIT, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
               "params": {"name": "local_llm_status", "arguments": {}}}))
    done = run_input(proj, tmp_path / "sec", data, cwd=elsewhere, project_dir=proj)
    status = json.loads({m["id"]: m for m in lines(done)}[4]["result"]["content"][0]["text"])
    assert status["model"] == "ollama:test-model" and status["reachable"] is True
