import json
import socket

import pytest

from zavisha_core.config import ConfigError
from zavisha_core.ollama import OllamaClient, OllamaError, _HttpStatusError, is_local_host, parse_local_model


def test_parse_local_model():
    assert parse_local_model("ollama:qwen3:8b") == "qwen3:8b"
    assert parse_local_model(None) is None
    with pytest.raises(ConfigError):
        parse_local_model("qwen3:8b")
    with pytest.raises(ConfigError):
        parse_local_model("ollama:")


def test_is_local_host():
    assert is_local_host("http://localhost:11434")
    assert is_local_host("http://127.0.0.1:11434")
    assert is_local_host("http://[::1]:11434")
    assert not is_local_host("http://10.0.0.5:11434")


def test_client_models_and_chat():
    calls = []

    def http(method, url, body, timeout):
        calls.append((method, url, body, timeout))
        if url.endswith("/api/version"):
            return {"version": "0.5.1"}
        if url.endswith("/api/tags"):
            return {"models": [{"name": "qwen3:8b", "size": 5_000_000_000, "digest": "x"}]}
        return {"message": {"role": "assistant", "content": '{"ok": true}'}}

    c = OllamaClient("http://localhost:11434/", http=http, timeout=7)
    assert c.version() == "0.5.1"
    assert c.models() == [{"name": "qwen3:8b", "size": 5_000_000_000}]
    assert c.chat("qwen3:8b", "hi", json_mode=True) == '{"ok": true}'
    method, url, body, timeout = calls[-1]
    assert (method, url, timeout) == ("POST", "http://localhost:11434/api/chat", 7)
    assert body["stream"] is False and body["format"] == "json" and body["model"] == "qwen3:8b"
    assert body["messages"] == [{"role": "user", "content": "hi"}]


def test_connection_refused_hint():
    def http(*a):
        raise ConnectionRefusedError("refused")

    with pytest.raises(OllamaError) as exc:
        OllamaClient("http://localhost:11434", http=http).version()
    assert exc.value.hint == "ollama serve"


def test_missing_model_hint():
    def http(*a):
        raise _HttpStatusError(404, '{"error": "model not found"}')

    with pytest.raises(OllamaError) as exc:
        OllamaClient("http://localhost:11434", http=http).chat("qwen3:8b", "hi")
    assert exc.value.hint == "ollama pull qwen3:8b"


def test_non_json_response_error():
    def http(*a):
        raise json.JSONDecodeError("bad", "<html>", 0)

    with pytest.raises(OllamaError, match="not JSON"):
        OllamaClient("http://localhost:11434", http=http).models()


def test_timeout_error():
    def http(*a):
        raise socket.timeout("timed out")

    with pytest.raises(OllamaError, match="did not answer"):
        OllamaClient("http://localhost:11434", http=http, timeout=3).chat("m", "p")


def test_other_status_error():
    def http(*a):
        raise _HttpStatusError(500, "boom")

    with pytest.raises(OllamaError, match="HTTP 500"):
        OllamaClient("http://localhost:11434", http=http).version()
