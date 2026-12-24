"""web_fetch.download: redirects, deadline, status, type and bot-check rules (fake network, never real DNS)."""
import ipaddress
import socket

import pytest

from zavisha_core.web_address import WebError
from zavisha_core.web_fetch import TIMEOUT_S, Page, download

PUBLIC_HOSTS = {
    "example.com": "93.184.216.34",
    "other.example": "93.184.216.35",
    "internal.example": "10.0.0.5",
    "loop.example": "127.0.0.1",
}


class FakeClock:
    def __init__(self, start=1000.0):
        self.now = start

    def __call__(self):
        return self.now


class FakeSocket:
    """Gives the head chunk first and the body chunk only on a later recv."""

    def __init__(self, chunks, clock, step):
        self.chunks = [bytes(chunk) for chunk in chunks if chunk]
        self.index = 0
        self.clock = clock
        self.step = step
        self.sent = b""
        self.timeouts = []
        self.closed = False
        self.body_touched = False

    def settimeout(self, timeout):
        self.timeouts.append(timeout)

    def sendall(self, data):
        self.sent += bytes(data)

    def recv(self, size):
        self.clock.now += self.step
        if self.index >= len(self.chunks):
            return b""
        if self.index >= 1:
            self.body_touched = True
        chunk = self.chunks[self.index]
        piece, rest = chunk[:size], chunk[size:]
        if rest:
            self.chunks[self.index] = rest
        else:
            self.index += 1
        return piece

    def close(self):
        self.closed = True


def respond(status, headers=(), body=b"", step=0.0):
    lines = [f"HTTP/1.1 {status} Reason"]
    lines += [f"{name}: {value}" for name, value in headers]
    lines.append(f"Content-Length: {len(body)}")
    head = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")
    return [head, body], step


def html_page(body, status=200, content_type="text/html; charset=utf-8", extra=()):
    if isinstance(body, str):
        body = body.encode("utf-8")
    return respond(status, [("Content-Type", content_type), *extra], body)


def redirect(status, location, extra=()):
    headers = list(extra)
    if location is not None:
        headers.append(("Location", location))
    return respond(status, headers, b"<html>moved</html>")


class FakeNet:
    def __init__(self, *responses, clock=None):
        self.responses = list(responses)
        self.clock = clock or FakeClock()
        self.lookups = []
        self.connects = []
        self.sockets = []

    def resolver(self, host, port, type=0):
        self.lookups.append(host)
        try:
            ipaddress.ip_address(host)
            ip = host
        except ValueError:
            if host not in PUBLIC_HOSTS:
                raise socket.gaierror("unknown host") from None
            ip = PUBLIC_HOSTS[host]
        if ":" in ip:
            return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", (ip, port, 0, 0))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    def connect(self, ip, port, server_hostname, timeout):
        self.connects.append((ip, port, server_hostname, timeout))
        if not self.responses:
            raise AssertionError("unexpected connection")
        chunks, step = self.responses.pop(0)
        sock = FakeSocket(chunks, self.clock, step)
        self.sockets.append(sock)
        return sock

    def all_closed(self):
        return all(sock.closed for sock in self.sockets)


def run(net, url="https://example.com/start"):
    return download(url, resolver=net.resolver, connect=net.connect, clock=net.clock)


def request_line(sock):
    return sock.sent.split(b"\r\n", 1)[0]


# --- pages -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("content_type, mime, charset", [
    ('text/html; charset="ISO-8859-2"', "text/html", "iso-8859-2"),
    ("Text/HTML;charset=UTF-8", "text/html", "utf-8"),
    ("application/xhtml+xml", "application/xhtml+xml", None),
    ("text/plain; format=flowed; charset=us-ascii", "text/plain", "us-ascii"),
])
def test_page_returned_with_type_charset_and_final_url(content_type, mime, charset):
    body = b"<html><head><title>Hello there</title></head><body>text</body></html>"
    net = FakeNet(html_page(body, content_type=content_type))
    page = run(net, "https://example.com/a/page?x=1&y=2#section")

    assert isinstance(page, Page)
    assert page.final_url == "https://example.com/a/page?x=1&y=2"
    assert page.content_type == mime
    assert page.charset == charset
    assert page.body == body
    assert net.connects == [("93.184.216.34", 443, "example.com", TIMEOUT_S)]
    assert request_line(net.sockets[0]) == b"GET /a/page?x=1&y=2 HTTP/1.1"
    assert net.all_closed()


def test_plain_http_page_without_charset():
    net = FakeNet(respond(200, [("Content-Type", "text/plain")], b"just text"))
    page = run(net, "http://example.com:8080/notes.txt")
    assert page == Page("http://example.com:8080/notes.txt", "text/plain", None, b"just text")
    assert net.connects[0][:3] == ("93.184.216.34", 8080, None)


# --- redirects ---------------------------------------------------------------------------------------


def test_relative_and_absolute_redirects_followed():
    net = FakeNet(
        redirect(301, "/b/next?q=2"),
        redirect(302, "c?z=1"),
        redirect(303, "//other.example/deeper"),
        redirect(307, "https://other.example/final#frag"),
        html_page("<title>Final</title>"),
    )
    page = run(net, "https://example.com/start")

    assert page.final_url == "https://other.example/final"
    assert page.body == b"<title>Final</title>"
    lines = [request_line(sock) for sock in net.sockets]
    assert lines == [
        b"GET /start HTTP/1.1",
        b"GET /b/next?q=2 HTTP/1.1",
        b"GET /b/c?z=1 HTTP/1.1",
        b"GET /deeper HTTP/1.1",
        b"GET /final HTTP/1.1",
    ]
    assert net.lookups == ["example.com", "example.com", "example.com", "other.example", "other.example"]
    assert [c[0] for c in net.connects] == ["93.184.216.34"] * 3 + ["93.184.216.35"] * 2
    assert b"Host: other.example\r\n" in net.sockets[-1].sent
    # A redirect body is never read, and every answer is closed.
    assert not any(sock.body_touched for sock in net.sockets[:-1])
    assert net.all_closed()


def test_redirect_308_to_other_port_followed():
    net = FakeNet(redirect(308, "http://other.example:8080/x?y=1"), html_page("ok"))
    page = run(net)
    assert page.final_url == "http://other.example:8080/x?y=1"
    assert net.connects[1][:3] == ("93.184.216.35", 8080, None)


@pytest.mark.parametrize("location", [
    "http://internal.example/admin",
    "https://loop.example/",
    "http://127.0.0.1/admin",
    "http://10.1.2.3:8080/",
    "http://169.254.169.254/latest/meta-data/",
    "http://[::1]/",
    "http://[fd00::1]/x",
    "http://[::ffff:127.0.0.1]/",
])
def test_redirect_to_private_address_refused_and_not_connected(location):
    net = FakeNet(redirect(302, location), html_page("should not be fetched"))
    with pytest.raises(WebError) as info:
        run(net)
    assert info.value.check_id == "sources.address"
    assert len(net.connects) == 1
    assert len(net.responses) == 1
    assert net.all_closed()


@pytest.mark.parametrize("location", [
    "ftp://example.com/file",
    "file:///etc/passwd",
    "javascript:alert(1)",
    "gopher://example.com/",
    "http://user:secret@example.com/",
    "https://user@other.example/",
    "http://example.com\\@internal.example/",
])
def test_redirect_to_other_scheme_or_userinfo_refused(location):
    net = FakeNet(redirect(301, location), html_page("should not be fetched"))
    with pytest.raises(WebError) as info:
        run(net)
    assert info.value.check_id == "sources.url"
    assert len(net.connects) == 1
    assert net.lookups == ["example.com"]
    assert net.all_closed()


def test_five_redirects_ok_six_refused():
    statuses = [301, 302, 303, 307, 308]
    net = FakeNet(*[redirect(s, f"/r{i}") for i, s in enumerate(statuses, 1)], html_page("done"))
    page = run(net)
    assert page.final_url == "https://example.com/r5"
    assert len(net.connects) == 6
    assert net.all_closed()

    net = FakeNet(*[redirect(302, f"/r{i}") for i in range(1, 7)], html_page("never"))
    with pytest.raises(WebError) as info:
        run(net)
    assert info.value.check_id == "sources.fetch"
    assert "redirect" in info.value.message
    assert len(net.connects) == 6
    assert len(net.responses) == 1
    assert not any(sock.body_touched for sock in net.sockets)
    assert net.all_closed()


@pytest.mark.parametrize("location", [None, "", "   "])
def test_redirect_without_location_refused(location):
    net = FakeNet(redirect(302, location), html_page("never"))
    with pytest.raises(WebError) as info:
        run(net)
    assert info.value.check_id == "sources.fetch"
    assert len(net.connects) == 1
    assert net.all_closed()


def test_redirects_share_one_deadline():
    # The first answer takes 15 s: the second request only has the 5 s that are left.
    clock = FakeClock()
    first, _ = redirect(302, "/next")
    net = FakeNet((first, 15.0), html_page("late but in time"), clock=clock)
    page = run(net)
    assert page.body == b"late but in time"
    assert [c[3] for c in net.connects] == [TIMEOUT_S, 5.0]
    assert net.sockets[1].timeouts and max(net.sockets[1].timeouts) <= 5.0

    # The first answer takes 25 s: the redirect is not even looked up, although each request alone fits.
    clock = FakeClock()
    first, _ = redirect(302, "/next")
    net = FakeNet((first, 25.0), html_page("too late"), clock=clock)
    with pytest.raises(WebError) as info:
        run(net)
    assert info.value.check_id == "sources.fetch"
    assert len(net.connects) == 1
    assert net.lookups == ["example.com"]
    assert net.all_closed()

    # The time also runs out while reading the final body.
    clock = FakeClock()
    first, _ = redirect(302, "/next")
    second, _ = html_page("x" * 100)
    net = FakeNet((first, 12.0), (second, 9.0), clock=clock)
    with pytest.raises(WebError) as info:
        run(net)
    assert info.value.check_id == "sources.fetch"
    assert len(net.connects) == 2
    assert net.all_closed()


def test_no_cookie_and_no_referer_after_redirect():
    net = FakeNet(
        redirect(302, "/second", extra=[("Set-Cookie", "session=abc123; Path=/"),
                                        ("Set-Cookie", "other=1")]),
        redirect(301, "https://other.example/third", extra=[("Set-Cookie", "more=2; Domain=example")]),
        html_page("final"),
    )
    run(net)
    assert len(net.sockets) == 3
    for sock in net.sockets:
        sent = sock.sent.lower()
        assert b"cookie" not in sent
        assert b"referer" not in sent
        assert b"abc123" not in sent


# --- blocked -----------------------------------------------------------------------------------------


def _assert_blocked(info, net):
    assert info.value.check_id == "sources.blocked"
    message = info.value.message
    assert "browser" in message
    assert "PDF" in message
    assert "raw/" in message
    assert len(net.connects) == 1
    assert net.all_closed()


@pytest.mark.parametrize("status", [401, 403, 429])
def test_401_403_429_blocked_after_one_request(status):
    net = FakeNet(html_page("<title>Forbidden</title>", status=status), html_page("second try"))
    with pytest.raises(WebError) as info:
        run(net)
    _assert_blocked(info, net)
    assert len(net.responses) == 1
    assert not net.sockets[0].body_touched


@pytest.mark.parametrize("status, headers, body", [
    (200, [("Content-Type", "text/html"), ("cf-mitigated", "challenge")], b"<title>Fine</title>"),
    (503, [("Content-Type", "text/html"), ("CF-Mitigated", "Challenge")], b"<title>x</title>"),
    (302, [("Location", "/elsewhere"), ("cf-mitigated", "challenge")], b""),
    (404, [("cf-mitigated", "challenge")], b""),
    (200, [("Content-Type", "text/html")], b"<html><head><TITLE>\n  Just a   moment...</TITLE>"),
    (503, [("Content-Type", "text/html; charset=utf-8")], b"<title>Attention Required! | Cloudflare</title>"),
    (200, [("Content-Type", "application/xhtml+xml")], b'<title lang="en">Access Denied</title>'),
    (503, [("Content-Type", "text/html")], b"<title>DDoS-Guard</title>"),
    (200, [("Content-Type", "text/html")], b"<title>Are you a robot?</title>"),
    (200, [("Content-Type", "text/html")], b"<title>Verify you are human</title>"),
    (200, [("Content-Type", "text/html")], b"<title>Please verify you are a human</title>"),
    (200, [("Content-Type", "text/html")], b"<title>Robot Check</title>"),
    (200, [("Content-Type", "text/html")], b"<title>Just a moment&hellip;</title>"),
])
def test_cf_mitigated_and_challenge_title_blocked(status, headers, body):
    net = FakeNet(respond(status, headers, body), html_page("second try"))
    with pytest.raises(WebError) as info:
        run(net)
    _assert_blocked(info, net)
    assert len(net.responses) == 1


def test_ordinary_titles_and_late_titles_not_blocked():
    for body in (b"<title>Access to justice</title>", b"<title>My robot check list</title>",
                 b"x" * (64 * 1024) + b"<title>Just a moment</title>"):
        net = FakeNet(html_page(body))
        assert run(net).body == body
    # A challenge-looking title in plain text is not an HTML page.
    net = FakeNet(respond(200, [("Content-Type", "text/plain")], b"<title>Just a moment</title>"))
    assert run(net).content_type == "text/plain"


# --- other statuses and types ------------------------------------------------------------------------


@pytest.mark.parametrize("status, headers, body", [
    (404, [("Content-Type", "text/html")], b"<title>Not found</title>"),
    (500, [("Content-Type", "text/html")], b""),
    (418, [], b""),
    (204, [("Content-Type", "text/html")], b""),
    (304, [], b""),
    (503, [("Content-Type", "text/html")], b"<title>Down for maintenance</title>"),
    (503, [("Content-Type", "application/pdf")], b"%PDF"),
])
def test_other_status_named_in_error(status, headers, body):
    net = FakeNet(respond(status, headers, body))
    with pytest.raises(WebError) as info:
        run(net)
    assert info.value.check_id == "sources.fetch"
    assert str(status) in info.value.message
    assert len(net.connects) == 1
    assert net.all_closed()
    if status != 503 or "html" not in str(headers):
        assert not net.sockets[0].body_touched


@pytest.mark.parametrize("content_type", [
    "application/pdf",
    None,
    "",
    "image/png",
    "application/octet-stream",
    "text/htmlx",
    "application/json; charset=utf-8",
])
def test_pdf_or_missing_type_refused_with_file_advice(content_type):
    headers = [] if content_type is None else [("Content-Type", content_type)]
    net = FakeNet(respond(200, headers, b"%PDF-1.7 secret page bytes"))
    with pytest.raises(WebError) as info:
        run(net, "https://example.com/report.pdf")
    assert info.value.check_id == "sources.fetch"
    assert "save it in raw/ and import it as a file" in info.value.message
    assert "secret" not in info.value.message
    assert not net.sockets[0].body_touched
    assert net.all_closed()


# --- messages ----------------------------------------------------------------------------------------

SECRET_URL = "https://example.com/page?token=SECRET123&x=/raw/"


@pytest.mark.parametrize("responses", [
    [html_page("<title>Not found</title>", status=404)],
    [html_page("<title>Forbidden</title>", status=403)],
    [respond(200, [("Content-Type", "application/pdf; name=SECRET123")], b"%PDF")],
    [html_page("<title>Just a moment SECRET123</title>")],
    [redirect(302, "http://internal.example/?token=SECRET123")],
    [redirect(302, "ftp://example.com/?token=SECRET123")],
    [redirect(302, "/again?token=SECRET123") for _ in range(6)],
    [redirect(302, None)],
    [redirect(302, "/next?token=SECRET123"), html_page("<title>gone</title>", status=410)],
])
def test_messages_hold_no_query(responses):
    net = FakeNet(*responses)
    with pytest.raises(WebError) as info:
        run(net, SECRET_URL)
    text = f"{info.value} {info.value.message} {info.value.args}"
    for fragment in ("SECRET123", "token", "example.com", "internal.example", "x=/raw/", "?", "/page"):
        assert fragment not in text
    assert net.all_closed()


def test_download_defaults_unchanged():
    net = FakeNet(html_page("ok"))
    run(net)
    assert net.sockets[0].sent == (
        b"GET /start HTTP/1.1\r\nHost: example.com\r\n"
        b"User-Agent: Mozilla/5.0 (compatible; web-page-reader)\r\n"
        b"Accept: text/html,application/xhtml+xml,text/plain\r\n"
        b"Accept-Encoding: identity\r\nConnection: close\r\n\r\n"
    )


def test_download_extra_parameters():
    net = FakeNet(redirect(302, "http://other.example/x"), respond(200, [("Content-Type", "application/pdf")], b"%PDF"))
    page = download("https://example.com/start", resolver=net.resolver, connect=net.connect, clock=net.clock,
                    accept="application/pdf", language="pol", types=frozenset({"application/pdf"}),
                    rewrite=lambda url: url.replace("http://", "https://"))
    assert page.body == b"%PDF" and page.final_url == "https://other.example/x"
    for sock in net.sockets:
        assert b"Accept: application/pdf\r\n" in sock.sent and b"Accept-Language: pol\r\n" in sock.sent


def test_query_kept_in_final_url():
    net = FakeNet(html_page("<title>fine</title>"))
    assert run(net, SECRET_URL + "#frag").final_url == SECRET_URL
