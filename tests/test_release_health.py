import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from zavisha_core import release_health as health
from zavisha_core.release_spec import Health, Profile
from zavisha_core.results import CheckStatus
from zavisha_core.web_address import WebError

MB = 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    seen: list[str] = []

    def do_GET(self):
        Handler.seen.append(self.path)
        path = self.path.partition("?")[0]
        if path == "/ok":
            self.answer(200, b'{"ok":true,"secret":"body-text"}')
        elif path == "/down":
            self.answer(503, b"body-text")
        elif path == "/away":
            self.answer(302, b"", {"Location": "http://other.example.com/login?token=abc"})
        elif path == "/near":
            self.answer(301, b"", {"Location": "/ok"})
        elif path == "/polish":
            self.answer(200, "zażółć".encode("iso-8859-2"), {"Content-Type": "text/plain; charset=iso-8859-2"})
        elif path == "/big":
            self.answer(200, b"a" * MB + b"after-the-limit")
        elif path == "/slow":
            time.sleep(1.5)
            self.answer(200, b"late")
        elif path == "/drip":
            self.send_response(200)
            self.end_headers()
            try:
                for _ in range(30):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.1)
            except OSError:
                pass

    def answer(self, status, body, headers=None):
        try:
            self.send_response(status)
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def port():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def forget_requests():
    Handler.seen.clear()


def profile(*addresses):
    return Profile("origin/main", (), (), (), tuple(addresses))


def one(url, status=200, contains=None, **kwargs):
    [row] = health.probe(profile(Health("api", url, status, contains)), **kwargs)
    assert row.check_id == "release.health.api"
    return row


# --- fetch ---

@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "LOCALHOST"])
def test_fetch_reads_a_local_address(port, host):
    assert health.fetch(f"http://{host}:{port}/ok") == (200, '{"ok":true,"secret":"body-text"}')


def test_fetch_uses_no_proxy_for_a_local_address(port, monkeypatch):
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:1")
    assert health.fetch(f"http://127.0.0.1:{port}/ok")[0] == 200


def test_fetch_keeps_the_query(port):
    health.fetch(f"http://127.0.0.1:{port}/ok?deep=1")
    assert Handler.seen == ["/ok?deep=1"]


def test_fetch_reads_an_ipv6_loopback_address(monkeypatch):
    asked = []

    def connect(ip, port, server_hostname, timeout):
        asked.append((ip, port, server_hostname))
        raise ConnectionRefusedError

    with pytest.raises(WebError):
        health.fetch("http://[::1]:8080/", connect=connect)
    assert asked == [("::1", 8080, None)]


def test_localhost_tries_both_loopback_addresses_and_checks_the_certificate_name():
    asked = []

    def connect(ip, port, server_hostname, timeout):
        asked.append((ip, port, server_hostname))
        raise ConnectionRefusedError

    with pytest.raises(WebError):
        health.fetch("https://localhost/", connect=connect)
    assert asked == [("127.0.0.1", 443, "localhost"), ("::1", 443, "localhost")]


def test_fetch_keeps_at_most_one_megabyte(port):
    status, text = health.fetch(f"http://127.0.0.1:{port}/big")
    assert status == 200 and text == "a" * MB


def test_fetch_reads_the_charset(port):
    assert health.fetch(f"http://127.0.0.1:{port}/polish") == (200, "zażółć")


@pytest.mark.parametrize("path", ["/slow", "/drip"])
def test_a_slow_server_is_given_up(port, path):
    started = time.monotonic()
    with pytest.raises(WebError):
        health.fetch(f"http://127.0.0.1:{port}{path}", timeout=0.4)
    assert time.monotonic() - started < 1.4


@pytest.mark.parametrize("url", [
    "http://10.0.0.1/health", "http://192.168.1.10/", "http://169.254.169.254/", "http://127.0.0.2/",
    "http://0.0.0.0/", "http://[fd00::1]/", "http://[::ffff:127.0.0.1]/",
])
def test_an_address_on_another_network_is_refused(url):
    def connect(*args):
        pytest.fail("a connection was opened")

    with pytest.raises(WebError):
        health.fetch(url, connect=connect)


def resolves_to(ip):
    return lambda host, port, type: [(socket.AF_INET, type, 6, "", (ip, port))]


def test_a_name_that_points_to_a_private_address_is_refused():
    def connect(*args):
        pytest.fail("a connection was opened")

    with pytest.raises(WebError):
        health.fetch("http://shop.example.com/", resolver=resolves_to("127.0.0.1"), connect=connect)


def test_a_public_address_goes_to_the_checked_ip(port):
    asked = []

    def connect(ip, asked_port, server_hostname, timeout):
        asked.append((ip, asked_port))
        return socket.create_connection(("127.0.0.1", port), timeout)

    answer = health.fetch("http://shop.example.com/ok", resolver=resolves_to("93.184.216.34"), connect=connect)
    assert answer[0] == 200
    assert asked == [("93.184.216.34", 80)]


@pytest.mark.parametrize("url", ["ftp://shop.example.com/", "http://user:pw@127.0.0.1/", "nonsense"])
def test_a_bad_address_is_refused(url):
    with pytest.raises(WebError):
        health.fetch(url)


# --- probe ---

def test_no_addresses_is_skipped_not_passed():
    [row] = health.probe(profile())
    assert (row.check_id, row.status) == ("release.health", CheckStatus.SKIPPED)


def test_one_row_per_address_in_order(port):
    rows = health.probe(profile(Health("api", f"http://127.0.0.1:{port}/ok"),
                                Health("web", f"http://127.0.0.1:{port}/down")))
    assert [(r.check_id, r.status) for r in rows] == [
        ("release.health.api", CheckStatus.PASSED), ("release.health.web", CheckStatus.FAILED)]


def test_status_and_text_as_expected(port):
    assert one(f"http://127.0.0.1:{port}/ok", contains='"ok":true').status == CheckStatus.PASSED


def test_an_expected_error_status_passes(port):
    assert one(f"http://127.0.0.1:{port}/down", status=503).status == CheckStatus.PASSED


def test_a_wrong_status_fails_and_quotes_neither_body_nor_query(port):
    row = one(f"http://127.0.0.1:{port}/down?token=abc")
    assert row.status == CheckStatus.FAILED
    assert "200" in row.message and "503" in row.message
    assert "body-text" not in row.message and "abc" not in row.message


def test_a_missing_text_fails_without_quoting_anything(port):
    row = one(f"http://127.0.0.1:{port}/ok?token=abc", contains="ready")
    assert row.status == CheckStatus.FAILED
    assert not any(word in row.message for word in ("ready", "body-text", "abc"))


def test_a_redirect_to_another_host_is_not_followed(port):
    row = one(f"http://127.0.0.1:{port}/away")
    assert row.status == CheckStatus.FAILED
    assert "302" in row.message and "other.example.com" in row.message
    assert "login" not in row.message and "abc" not in row.message
    assert Handler.seen == ["/away"]


def test_an_expected_redirect_passes_and_is_not_followed(port):
    assert one(f"http://127.0.0.1:{port}/near", status=301).status == CheckStatus.PASSED
    assert Handler.seen == ["/near"]


def test_no_answer_fails_with_the_reason():
    def fetch(url):
        raise WebError("sources.fetch", "could not connect to the server")

    row = one("https://shop.example.com/health?token=abc", fetch=fetch)
    assert row.status == CheckStatus.FAILED
    assert "could not connect to the server" in row.message and "abc" not in row.message


def test_a_private_address_fails_in_the_probe():
    assert one("http://10.0.0.1/health").status == CheckStatus.FAILED


def test_a_plain_tuple_from_fetch_is_enough():
    assert one("https://shop.example.com/", fetch=lambda url: (302, "")).status == CheckStatus.FAILED
    assert one("https://shop.example.com/", fetch=lambda url: (200, "fine"),
               contains="fine").status == CheckStatus.PASSED
