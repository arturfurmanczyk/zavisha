"""Web addresses: check an address, resolve its host to public IPs only, and shape it for the record.

This is the security boundary for fetching web pages: the fetcher connects to exactly the IPs that
`resolve_public` returns. No `WebError` message contains the address, the host or any part of them.
"""
import ipaddress
import socket
import urllib.parse
from dataclasses import dataclass

MAX_URL = 2000

_HOST_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789-._")
_DIGITS = frozenset("0123456789")


class WebError(Exception):
    """A refused address. `check_id` names the check; `message` never contains the address."""

    def __init__(self, check_id: str, message: str):
        super().__init__(message)
        self.check_id = check_id
        self.message = message

    def __str__(self) -> str:
        return self.message


@dataclass(frozen=True)
class Address:
    url: str
    scheme: str
    host: str
    port: int


def _url_error(message: str) -> WebError:
    return WebError("sources.url", message)


def _address_error(message: str) -> WebError:
    return WebError("sources.address", message)


def _check_characters(url: str) -> None:
    for ch in url:
        if ch == "\\":
            raise _url_error("the address contains a backslash")
        if ch.isspace() or not ch.isprintable():
            raise _url_error("the address contains whitespace or a control character")


def _parse_port(port_text, scheme: str) -> int:
    if port_text is None or port_text == "":
        return 443 if scheme == "https" else 80
    if len(port_text) > 5 or not all(ch in _DIGITS for ch in port_text):
        raise _url_error("the port is not a number")
    port = int(port_text)
    if not 1 <= port <= 65535:
        raise _url_error("the port is out of range")
    return port


def check_url(url: str) -> Address:
    """Check that `url` is a plain http or https address with a host and nothing ambiguous in it."""
    if not isinstance(url, str):
        raise _url_error("the address is not text")
    if not url:
        raise _url_error("the address is empty")
    if len(url) > MAX_URL:
        raise _url_error(f"the address is longer than {MAX_URL} characters")
    _check_characters(url)
    try:
        parts = urllib.parse.urlsplit(url)
    except (ValueError, UnicodeError):
        raise _url_error("the address cannot be parsed") from None
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise _url_error("only http and https addresses are accepted")
    netloc = parts.netloc
    if not netloc:
        raise _url_error("the address has no host")
    if "@" in netloc:
        raise _url_error("the address must not contain a user name or password")

    if netloc.startswith("["):
        end = netloc.find("]")
        if end < 0:
            raise _url_error("the address has broken IPv6 brackets")
        literal = netloc[1:end]
        rest = netloc[end + 1:]
        if "[" in literal or "[" in rest or "]" in rest:
            raise _url_error("the address has broken IPv6 brackets")
        if rest and not rest.startswith(":"):
            raise _url_error("the address has broken IPv6 brackets")
        port_text = rest[1:] if rest else None
        if not literal:
            raise _url_error("the address has no host")
        if "%" in literal:
            raise _url_error("the host must not contain '%'")
        try:
            host = ipaddress.IPv6Address(literal).compressed
        except ValueError:
            raise _url_error("the address has an invalid IPv6 literal") from None
    else:
        if "[" in netloc or "]" in netloc:
            raise _url_error("the address has broken IPv6 brackets")
        name, sep, port_text = netloc.partition(":")
        if not sep:
            port_text = None
        if not name:
            raise _url_error("the address has no host")
        if "%" in name:
            raise _url_error("the host must not contain '%'")
        try:
            host = name.encode("idna").decode("ascii").lower()
        except (UnicodeError, ValueError):
            raise _url_error("the host cannot be encoded") from None
        if not host.strip(".") or not all(ch in _HOST_CHARS for ch in host):
            raise _url_error("the host is not a valid name")

    port = _parse_port(port_text, scheme)
    return Address(url=url, scheme=scheme, host=host, port=port)


_V4_BLOCKED = tuple(ipaddress.IPv4Network(net) for net in (
    "0.0.0.0/8",
    "10.0.0.0/8",
    "100.64.0.0/10",
    "127.0.0.0/8",
    "169.254.0.0/16",
    "172.16.0.0/12",
    "192.0.0.0/24",
    "192.0.2.0/24",
    "192.88.99.0/24",
    "192.168.0.0/16",
    "198.18.0.0/15",
    "198.51.100.0/24",
    "203.0.113.0/24",
    "224.0.0.0/4",
    "240.0.0.0/4",
    "255.255.255.255/32",
))

_V6_MAPPED = ipaddress.IPv6Network("::ffff:0:0/96")
_V6_COMPATIBLE = ipaddress.IPv6Network("::/96")
_V6_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
_V6_NAT64_LOCAL = ipaddress.IPv6Network("64:ff9b:1::/48")
_V6_6TO4 = ipaddress.IPv6Network("2002::/16")
_V6_TEREDO = ipaddress.IPv6Network("2001::/32")
_V6_GLOBAL_UNICAST = ipaddress.IPv6Network("2000::/3")
_V6_BLOCKED = tuple(ipaddress.IPv6Network(net) for net in (
    "2001::/23",
    "2001:db8::/32",
    "3fff::/20",
    "fc00::/7",
    "fe80::/10",
    "fec0::/10",
    "ff00::/8",
    "100::/64",
))

_LOW32 = 0xFFFFFFFF


def _v4_public(ip: ipaddress.IPv4Address) -> bool:
    if any(ip in net for net in _V4_BLOCKED):
        return False
    if (ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_loopback
            or ip.is_link_local or ip.is_private):
        return False
    return ip.is_global


def _v6_public(ip: ipaddress.IPv6Address) -> bool:
    value = int(ip)
    if ip in _V6_MAPPED or ip in _V6_NAT64:
        return _v4_public(ipaddress.IPv4Address(value & _LOW32))
    if ip in _V6_COMPATIBLE or ip in _V6_NAT64_LOCAL:
        return False
    if ip in _V6_6TO4:
        return _v4_public(ipaddress.IPv4Address((value >> 80) & _LOW32))
    if ip in _V6_TEREDO:
        server = ipaddress.IPv4Address((value >> 64) & _LOW32)
        client = ipaddress.IPv4Address(~value & _LOW32)
        return _v4_public(server) and _v4_public(client)
    if ip not in _V6_GLOBAL_UNICAST:
        return False
    if any(ip in net for net in _V6_BLOCKED):
        return False
    if (ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_loopback
            or ip.is_link_local or ip.is_site_local or ip.is_private):
        return False
    return ip.is_global


def _is_public(ip) -> bool:
    if isinstance(ip, ipaddress.IPv4Address):
        return _v4_public(ip)
    return _v6_public(ip)


def resolve_public(host: str, port: int, resolver=socket.getaddrinfo) -> list[str]:
    """Resolve `host` and return its distinct IPs in the resolver's order; refuse if any answer is not public."""
    try:
        answers = list(resolver(host, port, type=socket.SOCK_STREAM))
    except (OSError, UnicodeError, ValueError, TypeError):
        raise _address_error("the host could not be resolved") from None
    if not answers:
        raise _address_error("the host has no address")

    result: list[str] = []
    seen = set()
    for answer in answers:
        try:
            sockaddr = answer[4]
            address = sockaddr[0]
        except (TypeError, IndexError, KeyError):
            raise _address_error("the resolver gave an unusable answer") from None
        if not isinstance(address, str):
            raise _address_error("the resolver gave an unusable answer")
        if "%" in address:
            raise _address_error("an address with a scope id is refused")
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            raise _address_error("the resolver gave an address that is not an IP") from None
        if ip.version == 6:
            scope = sockaddr[3] if len(sockaddr) > 3 else 0
            if scope:
                raise _address_error("an address with a scope id is refused")
        if not _is_public(ip):
            raise _address_error("the host resolves to an address that is not public")
        if ip not in seen:
            seen.add(ip)
            result.append(address)
    return result


def record_url(url: str, keep_query: bool) -> tuple[str, bool]:
    """Return the checked address without its fragment and, unless `keep_query`, without its query."""
    base = url.partition("#")[0]
    if keep_query:
        return base, False
    without_query, _, query = base.partition("?")
    return without_query, bool(query)
