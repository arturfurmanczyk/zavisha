"""web_fetch: one connection to a checked IP, with a fake resolver, fake sockets and a fake clock (no network)."""
import itertools
import socket
import ssl
import threading
import time
import urllib.request

import pytest

from zavisha_core import web_fetch
from zavisha_core.web_address import WebError, check_url
from zavisha_core.web_fetch import MAX_BYTES, TIMEOUT_S, USER_AGENT, connect_ip, open_response

PUBLIC_IP = "93.184.216.34"
OK_HELLO = b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 5\r\n\r\nhello"
ALLOWED_HEADER_NAMES = ["Host", "User-Agent", "Accept", "Accept-Encoding", "Connection"]


class FakeClock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


class FakeSocket:
    """Serves prepared byte chunks through recv; after them returns EOF or raises `end`."""

    def __init__(self, chunks=(), end=None, clock=None, recv_cost=0.0, send_error=None):
        self._chunks = iter(chunks)
        self._current = b""
        self._offset = 0
        self.end = end
        self.clock = clock
        self.recv_cost = recv_cost
        self.send_error = send_error
        self.sent = bytearray()
        self.timeouts = []
        self.recv_calls = 0
        self.served = 0
        self.closed = False

    def sendall(self, data):
        if self.send_error is not None:
            raise self.send_error
        self.sent += data

    def settimeout(self, seconds):
        self.timeouts.append(seconds)

    def recv(self, n):
        self.recv_calls += 1
        if self.clock is not None:
            self.clock.now += self.recv_cost
        while self._offset >= len(self._current):
            try:
                self._current = next(self._chunks)
                self._offset = 0
            except StopIteration:
                if self.end is not None:
                    raise self.end
                return b""
        piece = self._current[self._offset:self._offset + n]
        self._offset += len(piece)
        self.served += len(piece)
        return piece

    def close(self):
        self.closed = True


class Connector:
    """A fake `connect`: records every call and answers with the next socket or raises the next error."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def __call__(self, ip, port, server_hostname, timeout):
        self.calls.append((ip, port, server_hostname, timeout))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def fake_resolver(*addresses, calls=None):
    def resolver(host, port, type=0):
        if calls is not None:
            calls.append((host, port, type))
        answers = []
        for address in addresses:
            if ":" in address:
                answers.append((socket.AF_INET6, socket.SOCK_STREAM, 6, "", (address, port, 0, 0)))
            else:
                answers.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port)))
        return answers

    return resolver


def open_with(url, connector, *, ips=(PUBLIC_IP,), clock=None, budget=10.0, calls=None):
    if not isinstance(connector, Connector):
        connector = Connector(connector)
    clock = clock or FakeClock()
    response = open_response(check_url(url), resolver=fake_resolver(*ips, calls=calls), connect=connector,
                             clock=clock, deadline=clock.now + budget)
    return response, connector


def parse_request(raw):
    head, sep, rest = bytes(raw).partition(b"\r\n\r\n")
    assert sep == b"\r\n\r\n"
    assert rest == b""
    lines = head.decode("ascii").split("\r\n")
    headers = [tuple(line.split(": ", 1)) for line in lines[1:]]
    return lines[0], headers


def test_constants():
    assert TIMEOUT_S == 20.0
    assert MAX_BYTES == 5 * 1024 * 1024
    assert USER_AGENT == "Mozilla/5.0 (compatible; web-page-reader)"


@pytest.mark.parametrize("url, port, server_hostname", [
    ("https://example.com/page", 443, "example.com"),
    ("http://example.com/page", 80, None),
])
def test_connects_to_checked_ip_with_original_host_name_and_one_lookup(monkeypatch, url, port, server_hostname):
    def forbidden(*args, **kwargs):
        raise AssertionError("a second name lookup happened")

    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(socket, "gethostbyname", forbidden)
    calls = []
    sock = FakeSocket([OK_HELLO])
    response, connector = open_with(url, sock, ips=(PUBLIC_IP, "2606:2800:220:1:248:1893:25c8:1946"), calls=calls)

    assert calls == [("example.com", port, socket.SOCK_STREAM)]
    assert connector.calls == [(PUBLIC_IP, port, server_hostname, 10.0)]
    assert response.status == 200
    assert response.headers == {"content-type": "text/html", "content-length": "5"}
    assert response.read_body() == b"hello"
    assert sock.closed
    request_line, headers = parse_request(sock.sent)
    assert request_line == "GET /page HTTP/1.1"
    assert ("Host", "example.com") in headers


@pytest.mark.parametrize("url, ips, request_line, host", [
    ("http://example.com:8080/zażółć/%41%2f?q=ł&x=%20#fragment", (PUBLIC_IP,),
     "GET /za%C5%BC%C3%B3%C5%82%C4%87/%41%2f?q=%C5%82&x=%20 HTTP/1.1", "example.com:8080"),
    ("https://example.com", (PUBLIC_IP,), "GET / HTTP/1.1", "example.com"),
    ("http://example.com:80/a#only-fragment", (PUBLIC_IP,), "GET /a HTTP/1.1", "example.com"),
    ("https://[2606:4700::1]/", ("2606:4700::1",), "GET / HTTP/1.1", "[2606:4700::1]"),
    ("http://[2606:4700::1]:8080/x?y", ("2606:4700::1",), "GET /x?y HTTP/1.1", "[2606:4700::1]:8080"),
    ("https://bücher.example/", (PUBLIC_IP,), "GET / HTTP/1.1", "xn--bcher-kva.example"),
])
def test_request_headers_are_exactly_the_allowed_set(url, ips, request_line, host):
    sock = FakeSocket([b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"])
    response, _ = open_with(url, sock, ips=ips)
    response.close()

    line, headers = parse_request(sock.sent)
    assert line == request_line
    assert [name for name, _ in headers] == ALLOWED_HEADER_NAMES
    assert dict(headers) == {
        "Host": host,
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,text/plain",
        "Accept-Encoding": "identity",
        "Connection": "close",
    }
    assert "fragment" not in sock.sent.decode("ascii")


def test_host_characters_at_printable_boundaries():
    from zavisha_core.web_address import Address

    def open_address(host):
        sock = FakeSocket([b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n"])
        connector = Connector(sock)
        clock = FakeClock()
        address = Address(url=f"http://{host}/", scheme="http", host=host, port=80)
        response = open_response(address, resolver=fake_resolver(PUBLIC_IP), connect=connector,
                                 clock=clock, deadline=clock.now + 10.0)
        response.close()
        return sock

    for host in ("a!b.example", "a~b.example"):
        sock = open_address(host)
        _, headers = parse_request(sock.sent)
        assert dict(headers)["Host"] == host

    for host in ("a b.example", "a\x7fb.example", "a\x1fb.example"):
        with pytest.raises(WebError) as caught:
            open_address(host)
        assert caught.value.check_id == "sources.fetch"
        assert "example" not in caught.value.message


def test_proxy_environment_is_ignored(monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.setenv(name, "http://10.9.9.9:3128")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)

    def no_proxies(*args, **kwargs):
        raise AssertionError("proxy settings were read")

    monkeypatch.setattr(urllib.request, "getproxies", no_proxies)

    for url, port, server_hostname in (("https://example.com/page?x=1", 443, "example.com"),
                                       ("http://example.com/page?x=1", 80, None)):
        sock = FakeSocket([OK_HELLO])
        response, connector = open_with(url, sock)
        assert response.read_body() == b"hello"
        assert connector.calls == [(PUBLIC_IP, port, server_hostname, 10.0)]
        line, headers = parse_request(sock.sent)
        assert line == "GET /page?x=1 HTTP/1.1"
        assert [name for name, _ in headers] == ALLOWED_HEADER_NAMES

    created = []

    def fake_create_connection(address, timeout=None, *args, **kwargs):
        created.append((address, timeout))
        return FakeSocket()

    monkeypatch.setattr(socket, "create_connection", fake_create_connection)
    connect_ip(PUBLIC_IP, 80, None, 5.0)
    assert created == [((PUBLIC_IP, 80), 5.0)]


@pytest.mark.parametrize("url, ips", [
    ("https://example.com/", ("10.0.0.1",)),
    ("https://example.com/", (PUBLIC_IP, "127.0.0.1")),
    ("https://example.com/", ("::ffff:192.168.1.1",)),
    ("http://[::1]/", ("::1",)),
    ("http://169.254.169.254/latest/", ("169.254.169.254",)),
])
def test_private_address_never_connects(url, ips):
    connector = Connector(FakeSocket([OK_HELLO]))
    with pytest.raises(WebError) as caught:
        open_with(url, connector, ips=ips)
    assert caught.value.check_id == "sources.address"
    assert connector.calls == []
    assert caught.value.__cause__ is None


class FakeRawSocket:
    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


class FakeContext:
    def __init__(self, error=None):
        self.check_hostname = True
        self.verify_mode = ssl.CERT_REQUIRED
        self.error = error
        self.wrapped = []

    def wrap_socket(self, sock, server_hostname=None, **kwargs):
        self.wrapped.append((sock, server_hostname, kwargs))
        if self.error is not None:
            raise self.error
        return ("tls", sock)


def test_connect_ip_verifies_tls_for_host_name(monkeypatch):
    created = []
    raw_sockets = []
    contexts = []
    context_error = []

    def fake_create_connection(address, timeout=None, *args, **kwargs):
        created.append((address, timeout, args, kwargs))
        raw = FakeRawSocket()
        raw_sockets.append(raw)
        return raw

    def fake_default_context(*args, **kwargs):
        assert args == () and kwargs == {}
        context = FakeContext(context_error[0] if context_error else None)
        contexts.append(context)
        return context

    monkeypatch.setattr(socket, "create_connection", fake_create_connection)
    monkeypatch.setattr(ssl, "create_default_context", fake_default_context)

    result = connect_ip(PUBLIC_IP, 443, "example.com", 7.5)
    assert created == [((PUBLIC_IP, 443), 7.5, (), {})]
    assert len(contexts) == 1
    context = contexts[0]
    assert context.wrapped == [(raw_sockets[0], "example.com", {})]
    assert context.check_hostname is True
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert result == ("tls", raw_sockets[0])
    assert not raw_sockets[0].closed

    plain = connect_ip("2606:4700::1", 80, None, 3.0)
    assert plain is raw_sockets[1]
    assert created[1][0] == ("2606:4700::1", 80)
    assert len(contexts) == 1

    context_error.append(ssl.SSLCertVerificationError(1, "certificate verify failed"))
    with pytest.raises(ssl.SSLCertVerificationError):
        connect_ip(PUBLIC_IP, 443, "example.com", 7.5)
    assert raw_sockets[2].closed


def test_next_checked_ip_tried_when_one_fails():
    ips = (PUBLIC_IP, "93.184.216.35", "93.184.216.36")
    sock = FakeSocket([OK_HELLO])
    connector = Connector(ConnectionRefusedError(111, "refused"), socket.timeout("timed out"), sock)
    response, _ = open_with("https://example.com/", connector, ips=ips)
    assert [call[0] for call in connector.calls] == list(ips)
    assert all(call[2] == "example.com" for call in connector.calls)
    assert response.read_body() == b"hello"

    connector = Connector(ConnectionRefusedError(111, "refused"), OSError("no route"))
    with pytest.raises(WebError) as caught:
        open_with("https://example.com/", connector, ips=ips[:2])
    assert caught.value.check_id == "sources.fetch"
    assert "could not connect" in caught.value.message
    assert [call[0] for call in connector.calls] == list(ips[:2])
    for text in ips + ("example.com",):
        assert text not in caught.value.message


def test_slow_dns_stops_at_deadline():
    release = threading.Event()
    started = threading.Event()

    def slow_resolver(host, port, type=0):
        started.set()
        release.wait(30)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_IP, port))]

    connector = Connector(FakeSocket([OK_HELLO]))
    clock = FakeClock()
    begun = time.monotonic()
    try:
        with pytest.raises(WebError) as caught:
            open_response(check_url("https://example.com/"), resolver=slow_resolver, connect=connector,
                          clock=clock, deadline=clock.now + 0.05)
        elapsed = time.monotonic() - begun
    finally:
        release.set()
    assert started.wait(5)
    assert caught.value.check_id == "sources.fetch"
    assert "in time" in caught.value.message
    assert elapsed < 5
    assert connector.calls == []


def test_trickled_headers_stop_at_deadline():
    clock = FakeClock()
    trickle = itertools.chain((bytes([byte]) for byte in b"HTTP/1.1 200 OK\r\n"),
                              (bytes([byte]) for byte in itertools.cycle(b"X-Slow: yes\r\n")))
    sock = FakeSocket(trickle, clock=clock, recv_cost=1.0)
    with pytest.raises(WebError) as caught:
        open_with("https://example.com/", sock, clock=clock, budget=10.0)
    assert caught.value.check_id == "sources.fetch"
    assert "in time" in caught.value.message
    assert sock.recv_calls == 10
    assert sock.timeouts[-10:] == [10.0, 9.0, 8.0, 7.0, 6.0, 5.0, 4.0, 3.0, 2.0, 1.0]
    assert sock.closed


def test_trickled_body_stops_at_deadline():
    clock = FakeClock()
    head = b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n"
    sock = FakeSocket(itertools.chain([head], itertools.repeat(b"a", 1000)), clock=clock, recv_cost=1.0)
    response, _ = open_with("https://example.com/", sock, clock=clock, budget=5.0)
    assert response.status == 200
    with pytest.raises(WebError) as caught:
        response.read_body()
    assert caught.value.check_id == "sources.fetch"
    assert "in time" in caught.value.message
    assert sock.recv_calls == 5
    assert all(0 < seconds <= 5.0 for seconds in sock.timeouts)
    assert sock.closed


@pytest.mark.parametrize("head, stream", [
    (b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\n", itertools.repeat(b"a" * 4096)),
    (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n",
     itertools.repeat(b"1000\r\n" + b"a" * 4096 + b"\r\n")),
    (b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n", itertools.repeat(b"a" * 4096)),
    (b"HTTP/1.1 200 OK\r\nContent-Length: 99999999\r\n\r\n", itertools.repeat(b"a" * 4096)),
], ids=["small-content-length", "chunked", "close-delimited", "large-content-length"])
def test_body_over_limit_refused_despite_small_content_length(monkeypatch, head, stream):
    monkeypatch.setattr(web_fetch, "MAX_BYTES", 10_000)
    sock = FakeSocket(itertools.chain([head], stream))
    response, _ = open_with("https://example.com/", sock)
    with pytest.raises(WebError) as caught:
        response.read_body()
    assert caught.value.check_id == "sources.fetch"
    assert "size limit" in caught.value.message
    assert sock.served < 10_000 + 200_000
    assert sock.closed


@pytest.mark.parametrize("answer", [
    b"HTTP/1.1 200 OK\r\nContent-Length: 10000\r\n\r\n" + b"a" * 10_000,
    b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + b"2710\r\n" + b"a" * 10_000 + b"\r\n0\r\n\r\n",
    b"HTTP/1.1 200 OK\r\n\r\n" + b"a" * 10_000,
], ids=["content-length", "chunked", "close-delimited"])
def test_body_at_limit_accepted(monkeypatch, answer):
    monkeypatch.setattr(web_fetch, "MAX_BYTES", 10_000)
    sock = FakeSocket([answer])
    response, _ = open_with("https://example.com/", sock)
    assert response.read_body() == b"a" * 10_000
    assert sock.closed


@pytest.mark.parametrize("chunks, end, expected", [
    ([b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n", b"a" * 50], None, "incomplete"),
    ([b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nabc"], None, "incomplete"),
    ([b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n"], None, "incomplete"),
    ([b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\nabc\r\n0\r\n\r\n"], None, "incomplete"),
    ([b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nabcdefghij"], None, "longer than"),
    ([b"HTTP/1.1 200 OK\r\nContent-Length: abc\r\n\r\nabc"], None, "declared length"),
    ([b"HTTP/1.1 200 OK\r\nContent-Length: -3\r\n\r\nabc"], None, "declared length"),
    ([b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n", b"a" * 50], ConnectionResetError(104, "reset"), "reset"),
], ids=["short-length", "cut-chunk", "missing-last-chunk", "broken-chunk-size", "longer-than-declared",
        "invalid-length", "negative-length", "reset-mid-body"])
def test_truncated_body_refused(chunks, end, expected):
    sock = FakeSocket(chunks, end=end)
    response, _ = open_with("https://example.com/", sock)
    with pytest.raises(WebError) as caught:
        response.read_body()
    assert caught.value.check_id == "sources.fetch"
    assert expected in caught.value.message
    assert caught.value.__cause__ is None
    assert sock.closed


@pytest.mark.parametrize("header", [
    b"Content-Encoding: gzip",
    b"Content-Encoding: br",
    b"Content-Encoding: deflate",
    b"Content-Encoding: identity, gzip",
    b"Transfer-Encoding: gzip, chunked",
])
def test_compressed_answer_refused(header):
    body = b"\x1f\x8b\x08\x00compressed"
    sock = FakeSocket([b"HTTP/1.1 200 OK\r\n" + header + b"\r\nContent-Length: %d\r\n\r\n" % len(body) + body])
    response, _ = open_with("https://example.com/", sock)
    with pytest.raises(WebError) as caught:
        response.read_body()
    assert caught.value.check_id == "sources.fetch"
    assert "not supported" in caught.value.message
    assert sock.closed


def test_identity_encoding_and_chunked_body_are_read():
    sock = FakeSocket([b"HTTP/1.1 200 OK\r\nContent-Encoding: identity\r\nContent-Length: 3\r\n\r\nabc"])
    response, _ = open_with("https://example.com/", sock)
    assert response.read_body() == b"abc"

    sock = FakeSocket([b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n",
                       b"3\r\nabc\r\n", b"4;ext=1\r\ndefg\r\n", b"0\r\nX-Trailer: yes\r\n\r\n"])
    response, _ = open_with("https://example.com/", sock)
    assert response.read_body() == b"abcdefg"
    assert sock.closed


SECRET_URL = "https://secret-host.example:8443/secret-path?token=abc123"
SECRETS = ("secret-host", "secret-path", "token", "abc123", PUBLIC_IP, "8443")
GARBAGE = b"\x00\xffsecret-host.example /secret-path?token=abc123\r\n\r\n"


@pytest.mark.parametrize("connect_error, chunks, end, send_error", [
    (ssl.SSLCertVerificationError(1, "certificate is not valid for 'secret-host.example'"), None, None, None),
    (ssl.SSLError(1, "[SSL: WRONG_VERSION_NUMBER] secret-host.example"), None, None, None),
    (ConnectionRefusedError(111, "refused by secret-host.example"), None, None, None),
    (socket.timeout("secret-host.example timed out"), None, None, None),
    (None, [], ConnectionResetError(104, "reset by secret-host.example"), None),
    (None, [b"HTTP/1.1 200 OK\r\nContent-Length: 10\r\n\r\nab"], ssl.SSLError(1, "bad record mac"), None),
    (None, [], None, None),
    (None, [GARBAGE], None, None),
    (None, [b"HTTP/1.1 2x0 secret-host.example\r\n\r\n"], None, None),
    (None, [b"HTTP/1.1 200 OK\r\nX-Long: " + b"a" * 70_000 + b"\r\n\r\n"], None, None),
    (None, [b"HTTP/1.1 200 OK\r\n" + b"X-Many: secret-host\r\n" * 101 + b"\r\n"], None, None),
    (None, [b"HTTP/1.1 200 OK\r\n"], socket.timeout("timed out"), None),
    (None, [], ValueError("secret-host.example"), None),
    (None, [], UnicodeError("secret-host.example"), None),
    (None, [], None, BrokenPipeError(32, "broken pipe to secret-host.example")),
], ids=["certificate", "tls-handshake", "refused", "connect-timeout", "reset-before-answer", "tls-error-in-body",
        "empty-answer", "garbage", "bad-status", "long-header", "too-many-headers", "read-timeout",
        "value-error", "unicode-error", "send-fails"])
def test_tls_reset_and_garbage_become_weberror_without_address(connect_error, chunks, end, send_error):
    sock = None if connect_error is not None else FakeSocket(chunks, end=end, send_error=send_error)
    connector = Connector(connect_error if connect_error is not None else sock)
    with pytest.raises(WebError) as caught:
        response, _ = open_with(SECRET_URL, connector)
        response.read_body()
    error = caught.value
    assert error.check_id == "sources.fetch"
    assert error.message
    for text in SECRETS:
        assert text not in error.message
        assert text not in str(error)
    assert error.__cause__ is None
    assert error.__suppress_context__ is True
    if sock is not None:
        assert sock.closed
