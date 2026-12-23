"""Web page fetching: connect to a checked public IP, verify TLS, and read one answer within limits.

The only name lookup is `resolve_public`; the connection goes to the IP it returns, never to the name.
No proxy is ever used and no proxy setting is read. Every failure is a `WebError` whose message never
contains the address, the host, the query or any byte of the page.
"""
from __future__ import annotations

import html
import http.client
import io
import re
import socket
import ssl
import threading
import time
import urllib.parse
from dataclasses import dataclass

from .web_address import Address, WebError, check_url, resolve_public

TIMEOUT_S = 20.0
MAX_BYTES = 5 * 1024 * 1024
USER_AGENT = "Mozilla/5.0 (compatible; web-page-reader)"

_ACCEPT = "text/html,application/xhtml+xml,text/plain"
_PIECE = 64 * 1024
_FETCH = "sources.fetch"
_DIGITS = frozenset("0123456789")
_HOST_FORBIDDEN = frozenset("[]/?#@\\")


def _fetch_error(message: str) -> WebError:
    return WebError(_FETCH, message)


def _deadline_error() -> WebError:
    return _fetch_error("the page did not arrive in time")


def _remaining(clock, deadline: float) -> float:
    remaining = deadline - clock()
    if not remaining > 0:
        raise _deadline_error()
    return remaining


def _as_fetch_error(exc: BaseException) -> WebError:
    """Turn any failure into a short `WebError` that says nothing about the address or the page."""
    if isinstance(exc, WebError):
        return exc
    if isinstance(exc, ssl.SSLCertVerificationError):
        message = "the server certificate could not be verified"
    elif isinstance(exc, ssl.SSLError):
        message = "the secure connection failed"
    elif isinstance(exc, socket.timeout):
        message = "the server did not answer in time"
    elif isinstance(exc, http.client.IncompleteRead):
        message = "the page arrived incomplete"
    elif isinstance(exc, http.client.RemoteDisconnected):
        message = "the server closed the connection without an answer"
    elif isinstance(exc, http.client.HTTPException):
        message = "the server's answer is not valid HTTP"
    elif isinstance(exc, ConnectionError):
        message = "the connection was reset"
    elif isinstance(exc, OSError):
        message = "the connection failed"
    elif isinstance(exc, (UnicodeError, ValueError)):
        message = "the server's answer could not be read"
    else:
        message = "the page could not be fetched"
    return _fetch_error(message)


def _connect_failure(exc: BaseException | None) -> WebError:
    if isinstance(exc, (ssl.SSLError, socket.timeout)):
        return _as_fetch_error(exc)
    return _fetch_error("could not connect to the server")


def _close_quietly(sock) -> None:
    if sock is None:
        return
    try:
        sock.close()
    except Exception:
        pass


def connect_ip(ip: str, port: int, server_hostname: str | None, timeout: float):
    """Open TCP to the IP literal; for https wrap it in verified TLS for `server_hostname` (SNI)."""
    sock = socket.create_connection((ip, port), timeout)
    if server_hostname is None:
        return sock
    try:
        context = ssl.create_default_context()
        return context.wrap_socket(sock, server_hostname=server_hostname)
    except BaseException:
        _close_quietly(sock)
        raise


class _SocketReader(io.RawIOBase):
    """Raw stream over `sock.recv`; the remaining time is checked and set before every recv."""

    def __init__(self, sock, clock, deadline: float):
        super().__init__()
        self._sock = sock
        self._clock = clock
        self._deadline = deadline

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        view = memoryview(buffer).cast("B")
        size = len(view)
        if size == 0:
            return 0
        self._sock.settimeout(_remaining(self._clock, self._deadline))
        data = bytes(self._sock.recv(size))
        count = len(data)
        if count > size:
            raise OSError("the connection returned more data than asked for")
        view[:count] = data
        return count


class _SocketShim:
    """What `http.client.HTTPResponse` needs from a socket: only `makefile`."""

    def __init__(self, reader):
        self._reader = reader

    def makefile(self, *args, **kwargs):
        return self._reader


def _encode_part(text: str) -> str:
    """Percent-encode non-ASCII (and any space or control character); existing %XX stay as they are."""
    out = []
    for ch in text:
        if 0x21 <= ord(ch) <= 0x7E:
            out.append(ch)
        else:
            out.append("".join(f"%{byte:02X}" for byte in ch.encode("utf-8")))
    return "".join(out)


def _header_value(value: str) -> str:
    if not value or any(not 0x20 <= ord(ch) <= 0x7E for ch in value):
        raise ValueError("unusable header value")
    return value


def _request_bytes(address: Address, accept: str | None = None, language: str | None = None) -> bytes:
    if address.scheme not in ("http", "https"):
        raise ValueError("unsupported scheme")
    host = address.host
    if not host or any(not 0x21 <= ord(ch) <= 0x7E or ch in _HOST_FORBIDDEN for ch in host):
        raise ValueError("unusable host")
    port = int(address.port)
    if not 1 <= port <= 65535:
        raise ValueError("unusable port")

    parts = urllib.parse.urlsplit(address.url)
    target = _encode_part(parts.path) or "/"
    if not target.startswith("/"):
        target = "/" + target
    if parts.query:
        target += "?" + _encode_part(parts.query)

    host_header = f"[{host}]" if ":" in host else host
    default_port = 443 if address.scheme == "https" else 80
    if port != default_port:
        host_header += f":{port}"

    lines = [
        f"GET {target} HTTP/1.1",
        f"Host: {host_header}",
        f"User-Agent: {USER_AGENT}",
        f"Accept: {_header_value(_ACCEPT if accept is None else accept)}",
        "Accept-Encoding: identity",
        "Connection: close",
    ]
    if language is not None:
        lines.insert(-2, f"Accept-Language: {_header_value(language)}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")


def _resolve(address: Address, resolver, clock, deadline: float) -> list[str]:
    """Run the one lookup in a daemon thread and wait at most the remaining time."""
    outcome: dict = {}

    def lookup() -> None:
        try:
            outcome["ips"] = resolve_public(address.host, address.port, resolver)
        except WebError as exc:
            outcome["error"] = (exc.check_id, exc.message)
        except BaseException:
            outcome["error"] = ("sources.address", "the host could not be resolved")

    remaining = _remaining(clock, deadline)
    worker = threading.Thread(target=lookup, name="web-fetch-lookup", daemon=True)
    worker.start()
    worker.join(remaining)
    if worker.is_alive():
        raise _fetch_error("the host name lookup did not finish in time")
    if "error" in outcome:
        check_id, message = outcome["error"]
        raise WebError(check_id, message) from None
    ips = outcome.get("ips")
    if not ips:
        raise WebError("sources.address", "the host has no address")
    return list(ips)


def _connect_first(ips, port: int, server_hostname, connect, clock, deadline: float):
    last = None
    for ip in ips:
        timeout = _remaining(clock, deadline)
        try:
            return connect(ip, port, server_hostname, timeout)
        except Exception as exc:
            last = exc
    raise _connect_failure(last) from None


class Response:
    """One HTTP answer: `.status`, `.headers` (lower-case names), `.read_body()`, `.close()`."""

    def __init__(self, sock, http_response: http.client.HTTPResponse, status: int, headers: dict[str, str]):
        self.status = status
        self.headers = headers
        self._sock = sock
        self._http = http_response
        self._used = False
        self._closed = False

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._http.close()
        except Exception:
            pass
        _close_quietly(self._sock)

    def read_body(self) -> bytes:
        if self._used or self._closed:
            raise _fetch_error("the page body was already read")
        self._used = True
        try:
            body = self._read_all()
        except BaseException as exc:
            self.close()
            if isinstance(exc, Exception):
                raise _as_fetch_error(exc) from None
            raise
        self.close()
        return body

    def _read_all(self) -> bytes:
        encoding = self.headers.get("content-encoding", "").strip().lower()
        if encoding not in ("", "identity"):
            raise _fetch_error("the page is compressed, which is not supported")
        chunked = bool(self._http.chunked)
        if self.headers.get("transfer-encoding", "").strip() and not chunked:
            raise _fetch_error("the page uses a transfer encoding that is not supported")

        declared = None
        if not chunked:
            if "content-length" in self.headers:
                text = self.headers["content-length"].strip()
                if not text or not all(ch in _DIGITS for ch in text):
                    raise _fetch_error("the declared length of the page is invalid")
                declared = int(text)
                if declared > MAX_BYTES:
                    raise _fetch_error("the page is larger than the size limit")
            # Read until the server closes, whatever Content-Length says; the length is checked below.
            self._http.length = None

        limit = MAX_BYTES
        pieces = []
        total = 0
        while True:
            piece = self._http.read(min(_PIECE, limit + 1 - total))
            if not piece:
                break
            total += len(piece)
            if total > limit:
                raise _fetch_error("the page is larger than the size limit")
            pieces.append(piece)

        if declared is not None and total != declared:
            if total < declared:
                raise _fetch_error("the page arrived incomplete")
            raise _fetch_error("the page is longer than its declared length")
        return b"".join(pieces)


def _collect_headers(http_response: http.client.HTTPResponse) -> dict[str, str]:
    headers: dict[str, str] = {}
    for name, value in http_response.getheaders():
        key = str(name).strip().lower()
        text = str(value)
        headers[key] = f"{headers[key]}, {text}" if key in headers else text
    return headers


def open_response(address: Address, *, resolver=socket.getaddrinfo, connect=connect_ip,
                  clock=time.monotonic, deadline: float | None = None, accept: str | None = None,
                  language: str | None = None) -> Response:
    """Resolve to public IPs, connect to the first that answers, send one GET and parse status and headers."""
    if deadline is None:
        deadline = clock() + TIMEOUT_S
    try:
        request = _request_bytes(address, accept, language)
    except Exception as exc:
        raise _as_fetch_error(exc) from None

    ips = _resolve(address, resolver, clock, deadline)
    server_hostname = address.host if address.scheme == "https" else None
    sock = _connect_first(ips, address.port, server_hostname, connect, clock, deadline)
    try:
        sock.settimeout(_remaining(clock, deadline))
        sock.sendall(request)
        reader = io.BufferedReader(_SocketReader(sock, clock, deadline))
        http_response = http.client.HTTPResponse(_SocketShim(reader), method="GET")
        http_response.begin()
        headers = _collect_headers(http_response)
        return Response(sock, http_response, int(http_response.status), headers)
    except BaseException as exc:
        _close_quietly(sock)
        if isinstance(exc, Exception):
            raise _as_fetch_error(exc) from None
        raise


@dataclass(frozen=True)
class Page:
    final_url: str            # after redirects, without fragment, query still present
    content_type: str         # lower-case mime type without parameters
    charset: str | None       # from the Content-Type header
    body: bytes


MAX_REDIRECTS = 5
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_BLOCKED_STATUSES = frozenset({401, 403, 429})
_PAGE_TYPES = frozenset({"text/html", "application/xhtml+xml", "text/plain"})
_HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
_TITLE_SCAN = 64 * 1024
_TITLE_RE = re.compile(r"<title\b[^>]*>(.*?)(?:</title\s*>|\Z)", re.IGNORECASE | re.DOTALL)
_CHALLENGE_TITLES = (
    "just a moment",
    "attention required! | cloudflare",
    "access denied",
    "are you a robot",
    "verify you are human",
    "please verify you are a human",
    "ddos-guard",
    "robot check",
)
_BLOCKED_MESSAGE = (
    "the site refused the automatic reader (an access block or a bot check); "
    "capture the page in a browser instead, or save it as a PDF into raw/ and import it as a file"
)
_TYPE_MESSAGE = "the address is not a web page or plain text; save it in raw/ and import it as a file"


def _blocked_error() -> WebError:
    return WebError("sources.blocked", _BLOCKED_MESSAGE)


def _has_challenge_header(headers: dict[str, str]) -> bool:
    value = headers.get("cf-mitigated", "")
    return any(part.strip().lower() == "challenge" for part in value.split(","))


def _parse_content_type(value: str) -> tuple[str, str | None]:
    parts = value.split(";")
    mime = parts[0].strip().lower()
    charset = None
    for param in parts[1:]:
        name, sep, raw = param.partition("=")
        if not sep or name.strip().lower() != "charset":
            continue
        text = raw.strip().strip('"').strip("'").strip().lower()
        charset = text or None
        break
    return mime, charset


def _is_challenge_page(body: bytes) -> bool:
    text = body[:_TITLE_SCAN].decode("utf-8", errors="replace")
    match = _TITLE_RE.search(text)
    if match is None:
        return False
    title = " ".join(html.unescape(match.group(1)).split()).lower()
    return any(title == marker or title.startswith(marker) for marker in _CHALLENGE_TITLES)


def _redirect_target(base: str, headers: dict[str, str]) -> str:
    location = headers.get("location", "").strip()
    if not location:
        raise _fetch_error("the server redirected without saying where to")
    try:
        target = urllib.parse.urljoin(base, location)
    except (ValueError, UnicodeError):
        raise WebError("sources.url", "the redirect address cannot be parsed") from None
    return target


def download(url: str, *, resolver=socket.getaddrinfo, connect=connect_ip, clock=time.monotonic,
             accept: str | None = None, language: str | None = None, types: frozenset[str] | None = None,
             rewrite=None) -> Page:
    """Fetch one web page, following at most five checked redirects, all within one deadline.

    `accept` and `language` set request headers, `types` replaces the accepted mime types, and `rewrite`
    maps each redirect address before it is checked and connected to (it may refuse with a `WebError`)."""
    allowed_types = _PAGE_TYPES if types is None else types
    deadline = clock() + TIMEOUT_S
    current = url
    redirects = 0
    while True:
        address = check_url(current)
        response = open_response(address, resolver=resolver, connect=connect, clock=clock, deadline=deadline,
                                 accept=accept, language=language)
        try:
            status = response.status
            headers = response.headers
            if _has_challenge_header(headers) or status in _BLOCKED_STATUSES:
                raise _blocked_error()
            if status in _REDIRECT_STATUSES:
                target = _redirect_target(address.url, headers)
                if redirects >= MAX_REDIRECTS:
                    raise _fetch_error(f"the page redirected more than {MAX_REDIRECTS} times")
                redirects += 1
                current = target if rewrite is None else rewrite(target)
                continue
            if status not in (200, 503):
                raise _fetch_error(f"the server answered with status {status}")

            mime, charset = _parse_content_type(headers.get("content-type", ""))
            if status == 503:
                if mime in _HTML_TYPES and _is_challenge_page(response.read_body()):
                    raise _blocked_error()
                raise _fetch_error(f"the server answered with status {status}")
            if mime not in allowed_types:
                raise _fetch_error(_TYPE_MESSAGE)
            body = response.read_body()
            if mime in _HTML_TYPES and _is_challenge_page(body):
                raise _blocked_error()
            return Page(final_url=current.partition("#")[0], content_type=mime, charset=charset, body=body)
        except WebError:
            raise
        except Exception as exc:
            raise _as_fetch_error(exc) from None
        finally:
            response.close()
