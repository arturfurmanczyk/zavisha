"""Minimal local Ollama client (stdlib only).

`_urllib_json` is the only function that touches the network; everything else takes an injectable
`http` callable. Every failure becomes an `OllamaError` whose `hint` is a ready command for a human to
run (this module never runs or installs anything).
"""
from __future__ import annotations

import http.client
import json
import socket
import urllib.error
import urllib.request
from typing import Callable
from urllib.parse import urlparse

from .config import ConfigError

LOCAL_PREFIX = "ollama:"
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
TIMEOUT_HINT = "ollama ps, then retry; a larger model may need a longer timeout"


class OllamaError(Exception):
    """``status``/``body`` carry an HTTP error answer; ``unreachable`` marks a refused or failed connection."""

    def __init__(self, message: str, hint: str = "", status: int | None = None, body: str = "",
                 unreachable: bool = False) -> None:
        super().__init__(message)
        self.hint = hint
        self.status = status
        self.body = body
        self.unreachable = unreachable


def parse_local_model(value: str | None) -> str | None:
    """`ollama:qwen3:8b` -> `qwen3:8b`; None -> None; anything without the prefix is a ConfigError."""
    if value is None:
        return None
    if not value.startswith(LOCAL_PREFIX) or not value[len(LOCAL_PREFIX):].strip():
        raise ConfigError(f"invalid config key 'models.local': '{value}' must look like 'ollama:<model>'")
    return value[len(LOCAL_PREFIX):].strip()


def is_local_host(url: str) -> bool:
    try:
        host = urlparse(url).hostname
    except ValueError:
        return False
    return host in _LOCAL_HOSTS


def is_unencrypted_remote(host: str) -> bool:
    """True for a host that is neither local nor https:// (a prompt or a probe would travel unencrypted)."""
    return not is_local_host(host) and not str(host).strip().lower().startswith("https://")


class _HttpStatusError(Exception):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"HTTP {status}")
        self.status = status
        self.body = body


def _opener_for(url: str):
    """Local hosts bypass any HTTP(S)_PROXY / system proxy: a prompt must never leave the machine."""
    if is_local_host(url):
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def _safe_host(host: str) -> str:
    """The host without userinfo (user:pass@), for messages."""
    try:
        parts = urlparse(host)
        if parts.username is not None or parts.password is not None:
            return parts._replace(netloc=parts.netloc.rpartition("@")[2]).geturl()
    except ValueError:
        pass
    return host


def _urllib_json(method: str, url: str, body: dict | None, timeout: float) -> dict:
    """The only network access. Raises ConnectionError, TimeoutError, ValueError (not JSON) or
    _HttpStatusError; returns the decoded JSON object."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with _opener_for(url).open(req, timeout=timeout) as resp:  # noqa: S310 - scheme validated by config
            raw = resp.read().decode("utf-8", errors="replace")
            status = resp.status
    except urllib.error.HTTPError as exc:
        raise _HttpStatusError(exc.code, exc.read().decode("utf-8", errors="replace")) from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            raise TimeoutError(str(exc.reason)) from exc
        raise ConnectionError(str(exc.reason)) from exc
    except socket.timeout as exc:
        raise TimeoutError(str(exc)) from exc
    if status != 200:
        raise _HttpStatusError(status, raw)
    return json.loads(raw)


class OllamaClient:
    def __init__(self, host: str, http: Callable = _urllib_json, timeout: float = 120) -> None:
        self.host = host.rstrip("/")
        self._http = http
        self.timeout = timeout

    def _call(self, method: str, path: str, body: dict | None = None, model: str | None = None) -> dict:
        url = f"{self.host}{path}"
        try:
            result = self._http(method, url, body, self.timeout)
        except _HttpStatusError as exc:
            if exc.status == 404 and model:
                raise OllamaError(f"model '{model}' is not available locally", f"ollama pull {model}",
                                  status=404, body=exc.body) from exc
            raise OllamaError(f"Ollama answered HTTP {exc.status} for {path}", "", status=exc.status,
                              body=exc.body) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise OllamaError(f"Ollama did not answer {path} within {self.timeout:g}s",
                              TIMEOUT_HINT + " (set models.ollama_timeout_s in .zavisha/config.yml)") from exc
        except (ConnectionError, urllib.error.URLError, OSError, http.client.HTTPException) as exc:
            raise OllamaError(f"cannot reach Ollama at {_safe_host(self.host)}: {exc}", "ollama serve",
                              unreachable=True) from exc
        except ValueError as exc:  # json.JSONDecodeError
            raise OllamaError(f"Ollama returned a response that is not JSON for {path}", TIMEOUT_HINT) from exc
        if not isinstance(result, dict):
            raise OllamaError(f"Ollama returned unexpected JSON for {path}", "")
        return result

    def version(self) -> str:
        return str(self._call("GET", "/api/version").get("version", ""))

    def models(self) -> list[dict]:
        out = []
        for item in self._call("GET", "/api/tags").get("models") or []:
            if isinstance(item, dict) and item.get("name"):
                out.append({"name": item["name"], "size": item.get("size", 0)})
        return out

    def chat(self, model: str, prompt: str, json_mode: bool = False) -> str:
        body: dict = {"model": model, "messages": [{"role": "user", "content": prompt}], "stream": False}
        if json_mode:
            body["format"] = "json"
        result = self._call("POST", "/api/chat", body, model=model)
        message = result.get("message")
        if isinstance(result.get("error"), str) and "not found" in result["error"]:
            raise OllamaError(f"model '{model}' is not available locally", f"ollama pull {model}")
        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
            raise OllamaError("Ollama chat response has no message content", "")
        return message["content"]

    def chat_turn(self, model: str, messages: list[dict], tools: list[dict] | None = None,
                  options: dict | None = None) -> dict:
        """One non-streaming ``/api/chat`` turn with Ollama-format messages and tools; returns the whole
        decoded answer (``message``, ``done_reason``, ``prompt_eval_count``, ``eval_count``)."""
        body: dict = {"model": model, "messages": messages, "stream": False}
        if tools:
            body["tools"] = tools
        if options:
            body["options"] = options
        return self._call("POST", "/api/chat", body, model=model)
