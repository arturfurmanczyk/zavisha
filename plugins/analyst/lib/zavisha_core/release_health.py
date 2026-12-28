"""Health checks after a deployment or a rollback: one GET for every address of the profile.

A redirect is never followed: the 3xx is the answer. A public address is reached through `web_fetch`, which connects
only to checked public IPs. `localhost`, `127.0.0.1` and `[::1]`, as written in the profile, are reached directly on
the loopback. Every other address that is not public is refused. No message quotes a body, a query or a full address.
"""
from __future__ import annotations

import http.client
import io
import socket
import time
import urllib.parse

from .release_spec import Health, Profile
from .results import CheckResult, CheckStatus
from .web_address import Address, WebError, check_url
from .web_fetch import (TIMEOUT_S, Response, _as_fetch_error, _collect_headers, _connect_failure, _request_bytes,
                        _SocketReader, _SocketShim, connect_ip, open_response)

MAX_TEXT = 1024 * 1024
_LOOPBACK = {"localhost": ("127.0.0.1", "::1"), "127.0.0.1": ("127.0.0.1",), "::1": ("::1",)}


class _Answer(tuple):
    """`(status, text)` that also knows where a redirect points, for the message only."""

    redirect_host = ""


def fetch(url: str, *, timeout: float = TIMEOUT_S, resolver=socket.getaddrinfo, connect=connect_ip) -> tuple[int, str]:
    """One GET within `timeout` seconds: the status and at most 1 MB of text. `WebError` on failure."""
    address = check_url(url)
    deadline = time.monotonic() + timeout
    if address.host in _LOOPBACK:
        response = _open_loopback(address, deadline, connect)
    else:
        response = open_response(address, resolver=resolver, connect=connect, deadline=deadline, accept="*/*")
    try:
        body = response.read_body()[:MAX_TEXT]
        answer = _Answer((response.status, _decode(body, response.headers.get("content-type", ""))))
        if 300 <= response.status < 400:
            answer.redirect_host = _target_host(url, response.headers.get("location", ""))
        return answer
    finally:
        response.close()


def probe(profile: Profile, fetch=fetch) -> list[CheckResult]:
    if not profile.health:
        return [CheckResult("release.health", CheckStatus.SKIPPED, "the profile has no health address")]
    return [_check(address, fetch) for address in profile.health]


def _check(health: Health, fetch) -> CheckResult:
    check_id = f"release.health.{health.id}"
    try:
        answer = fetch(health.url)
    except WebError as exc:
        return CheckResult(check_id, CheckStatus.FAILED, f"no answer: {exc.message}")
    status, text = answer
    if status != health.status:
        message = f"expected status {health.status}, got {status}"
        host = getattr(answer, "redirect_host", "")
        if host:
            message += f" (redirect to {host}, not followed)"
        return CheckResult(check_id, CheckStatus.FAILED, message)
    if health.contains is not None and health.contains not in text:
        return CheckResult(check_id, CheckStatus.FAILED, f"status {status}, but the expected text is missing")
    return CheckResult(check_id, CheckStatus.PASSED, f"status {status} as expected")


def _open_loopback(address: Address, deadline: float, connect) -> Response:
    """`open_response` without the public-address rule, for the loopback only. No proxy, no name lookup."""
    server_hostname = address.host if address.scheme == "https" else None
    sock, last = None, None
    for ip in _LOOPBACK[address.host]:
        try:
            sock = connect(ip, address.port, server_hostname, max(deadline - time.monotonic(), 0.001))
            break
        except Exception as exc:
            last = exc
    if sock is None:
        raise _connect_failure(last) from None
    try:
        sock.settimeout(max(deadline - time.monotonic(), 0.001))
        sock.sendall(_request_bytes(address, "*/*"))
        reader = io.BufferedReader(_SocketReader(sock, time.monotonic, deadline))
        answer = http.client.HTTPResponse(_SocketShim(reader), method="GET")
        answer.begin()
        return Response(sock, answer, int(answer.status), _collect_headers(answer))
    except BaseException as exc:
        sock.close()
        if isinstance(exc, Exception):
            raise _as_fetch_error(exc) from None
        raise


def _decode(body: bytes, content_type: str) -> str:
    charset = content_type.lower().partition("charset=")[2].split(";")[0].strip(" \"'")
    try:
        return body.decode(charset or "utf-8", errors="replace")
    except (LookupError, ValueError):
        return body.decode("utf-8", errors="replace")


def _target_host(url: str, location: str) -> str:
    """The host a redirect points to, only when it is a plain host name; never the address."""
    try:
        return check_url(urllib.parse.urljoin(url, location.strip())).host if location.strip() else ""
    except (WebError, ValueError):
        return ""
