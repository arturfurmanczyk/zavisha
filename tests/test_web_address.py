"""web_address: address checks and public-only resolution, with a fake resolver (never real DNS)."""
import socket

import pytest

from zavisha_core.web_address import (
    MAX_URL,
    Address,
    WebError,
    check_url,
    record_url,
    resolve_public,
)


def fake_resolver(*addresses, calls=None, scope=0):
    """A resolver shaped like socket.getaddrinfo that answers the given addresses."""

    def resolver(host, port, type=0):
        if calls is not None:
            calls.append((host, port, type))
        answers = []
        for address in addresses:
            if ":" in address:
                answers.append((socket.AF_INET6, socket.SOCK_STREAM, 6, "", (address, port, 0, scope)))
            else:
                answers.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port)))
        return answers

    return resolver


def raising_resolver(error):
    def resolver(host, port, type=0):
        raise error

    return resolver


def test_check_url_accepts_http_https_idn_and_ipv6_literal():
    assert check_url("http://Example.COM/a?b=1#c") == Address(
        url="http://Example.COM/a?b=1#c", scheme="http", host="example.com", port=80)
    assert check_url("https://example.com") == Address(
        url="https://example.com", scheme="https", host="example.com", port=443)
    idn = check_url("https://Bücher.example:8443/x")
    assert idn.host == "xn--bcher-kva.example"
    assert idn.port == 8443
    assert idn.scheme == "https"
    literal = check_url("http://[2001:DB8::1]:8080/")
    assert literal.host == "2001:db8::1"
    assert literal.port == 8080
    assert check_url("https://[2001:db8::1]/").port == 443


_PREFIX = "http://example.com/"

REFUSED = [
    pytest.param(None, id="not a str"),
    pytest.param("", id="empty"),
    pytest.param("ftp://example.com/", id="ftp"),
    pytest.param("file:///etc/passwd", id="file"),
    pytest.param("javascript:alert(1)", id="javascript"),
    pytest.param("http:///path", id="no host"),
    pytest.param("http://user@example.com/", id="user"),
    pytest.param("http://user:password@example.com/", id="user:password"),
    pytest.param("http://@example.com/", id="empty userinfo"),
    pytest.param("http://exa mple.com/", id="space"),
    pytest.param("http://example.com/\n", id="newline"),
    pytest.param("http://example.com/\tx", id="tab"),
    pytest.param("http://example.com/\u00a0", id="no-break space"),
    pytest.param("http://example.com/\x00", id="NUL"),
    pytest.param("http://example.com\\@evil.example/", id="backslash"),
    pytest.param("http://example.com:0/", id="port 0"),
    pytest.param("http://example.com:70000/", id="port 70000"),
    pytest.param("http://example.com:abc/", id="port abc"),
    pytest.param("http://[fe80::1%25eth0]/", id="scope id"),
    pytest.param("http://[::1/", id="broken brackets"),
    pytest.param(_PREFIX + "a" * (2001 - len(_PREFIX)), id="2001 characters"),
]


def test_check_url_limit_is_exactly_2000_characters():
    assert MAX_URL == 2000
    longest = _PREFIX + "a" * (2000 - len(_PREFIX))
    assert len(longest) == 2000
    assert check_url(longest).host == "example.com"
    too_long = longest + "a"
    assert len(too_long) == 2001
    with pytest.raises(WebError) as caught:
        check_url(too_long)
    assert caught.value.check_id == "sources.url"


@pytest.mark.parametrize("url", REFUSED)
def test_check_url_refuses(url):
    with pytest.raises(WebError) as caught:
        check_url(url)
    assert caught.value.check_id == "sources.url"


def test_check_url_message_has_no_address():
    secret = "zqsecrethost"
    urls = [
        f"ftp://{secret}.example/",
        f"http://{secret}@{secret}.example/",
        f"http://{secret}.example/ {secret}",
        f"http://{secret}.example:{secret}/",
        f"http://{secret}.example\\{secret}",
        f"http://[{secret}]/",
        f"http://{secret}.example/" + secret * 300,
    ]
    for url in urls:
        with pytest.raises(WebError) as caught:
            check_url(url)
        assert secret not in str(caught.value)
        assert secret not in caught.value.message
        assert str(caught.value) == caught.value.message
    with pytest.raises(WebError) as caught:
        resolve_public(f"{secret}.example", 80, fake_resolver("127.0.0.1"))
    assert secret not in str(caught.value)
    with pytest.raises(WebError) as caught:
        resolve_public(f"{secret}.example", 80, raising_resolver(socket.gaierror(f"no {secret}")))
    assert secret not in str(caught.value)


def test_resolve_public_returns_distinct_ips_in_order():
    calls = []
    resolver = fake_resolver(
        "93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946", "93.184.216.34", "8.8.8.8", calls=calls)
    assert resolve_public("example.com", 443, resolver) == [
        "93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946", "8.8.8.8"]
    assert calls == [("example.com", 443, socket.SOCK_STREAM)]


@pytest.mark.parametrize("address", [
    "127.0.0.1",
    "10.0.0.1",
    "172.16.0.1",
    "192.168.1.1",
    "169.254.169.254",
    "100.64.0.1",
    "0.0.0.0",
    "224.0.0.1",
    "255.255.255.255",
    "::1",
    "::",
    "fe80::1",
    "fc00::1",
    "ff02::1",
    "::ffff:127.0.0.1",
    "2002:7f00:1::",
    # Teredo: server 65.54.227.120 (public), client 192.168.1.1 stored inverted.
    "2001:0:4136:e378:8000:63bf:3f57:fefe",
    "64:ff9b::a00:1",
    "64:ff9b:1::808:808",
    "::127.0.0.1",
])
def test_resolve_public_refuses_non_public(address):
    with pytest.raises(WebError) as caught:
        resolve_public("example.com", 80, fake_resolver(address))
    assert caught.value.check_id == "sources.address"


def test_one_private_answer_refuses_all():
    with pytest.raises(WebError) as caught:
        resolve_public("example.com", 80, fake_resolver("8.8.8.8", "2001:4860:4860::8888", "10.0.0.1"))
    assert caught.value.check_id == "sources.address"


def test_resolve_public_accepts_public_ipv4_ipv6_and_nat64_of_public():
    assert resolve_public("example.com", 80, fake_resolver("8.8.8.8")) == ["8.8.8.8"]
    assert resolve_public("example.com", 80, fake_resolver("2001:4860:4860::8888")) == ["2001:4860:4860::8888"]
    assert resolve_public("example.com", 80, fake_resolver("64:ff9b::808:808")) == ["64:ff9b::808:808"]


def test_decimal_host_is_judged_by_resolved_address():
    calls = []
    address = check_url("http://2130706433/")
    assert address.host == "2130706433"
    with pytest.raises(WebError) as caught:
        resolve_public(address.host, address.port, fake_resolver("127.0.0.1", calls=calls))
    assert caught.value.check_id == "sources.address"
    assert calls == [("2130706433", 80, socket.SOCK_STREAM)]


def test_no_answer_resolver_error_and_scope_id_refused():
    resolvers = [
        fake_resolver(),
        raising_resolver(socket.gaierror("no such host")),
        raising_resolver(OSError("down")),
        raising_resolver(UnicodeError("label too long")),
        raising_resolver(ValueError("bad")),
        fake_resolver("2001:4860:4860::8888", scope=3),
        fake_resolver("2001:4860:4860::8888%eth0"),
        fake_resolver("not-an-ip"),
    ]
    for resolver in resolvers:
        with pytest.raises(WebError) as caught:
            resolve_public("example.com", 80, resolver)
        assert caught.value.check_id == "sources.address"


def test_record_url_drops_fragment_and_query():
    assert record_url("https://Example.com/a/b?x=1&y=2#frag", False) == ("https://Example.com/a/b", True)
    assert record_url("https://example.com/a#frag", False) == ("https://example.com/a", False)
    assert record_url("https://example.com/a?#frag", False) == ("https://example.com/a", False)
    assert record_url("HTTP://example.com:8080/a", False) == ("HTTP://example.com:8080/a", False)


def test_record_url_keeps_query_when_asked():
    assert record_url("https://example.com/a?x=1#frag", True) == ("https://example.com/a?x=1", False)
    assert record_url("https://example.com/a?x=1", True) == ("https://example.com/a?x=1", False)
