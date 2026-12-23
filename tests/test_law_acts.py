"""law_acts: references, state, download and cache (fake services, never the network)."""
import functools
import json
import socket
import urllib.parse
from datetime import date
from pathlib import Path

import pytest

from zavisha_core import law_acts, web_fetch
from zavisha_core.law_acts import ActRef, LawError, Upcoming, find, parse_ref
from zavisha_core.web_address import WebError
from zavisha_core.web_fetch import Page

FIXTURES = Path(__file__).parent / "fixtures" / "law"
TODAY = date(2026, 12, 23)
PL = ActRef("pl", "DU/2014/827")


def sample(name):
    return (FIXTURES / name).read_bytes()


class Get:
    """Fake services: the state answer for JSON requests, a text for the rest; every address is counted."""

    def __init__(self, state="pl_act.json", body=b"%PDF-1", content_type="application/pdf"):
        self.state = sample(state)
        self.body = body
        self.content_type = content_type
        self.states = []
        self.texts = []

    def __call__(self, url, accept, language):
        if "json" in accept:
            self.states.append(url)
            return Page(url, "application/json", None, self.state)
        self.texts.append((url, accept, language))
        return Page(url, self.content_type, None, self.body)


def eu(value):
    return ActRef("eu", value)


def state(ref, today=TODAY, get=None):
    name = "eu_repealed.json" if ref.value == "31995L0046" else "eu_ai_act.json"
    return law_acts.state(ref, "pl", today, get=get or Get(name if ref.kind == "eu" else "pl_act.json"))


def test_references_are_parsed():
    assert parse_ref("DU/2014/827") == PL
    assert parse_ref("32016R0679") == eu("32016R0679")


@pytest.mark.parametrize("bad", ["RODO", "DU/2014", "http://x", "DU/2014/827/../1", "32016R0679'}"])
def test_bad_reference_is_refused(bad):
    get = Get()
    with pytest.raises(LawError) as info:
        parse_ref(bad)
    assert info.value.check_id == "law.act"
    for kind in ("pl", "eu"):
        with pytest.raises(LawError):
            law_acts.state(ActRef(kind, bad), "pl", TODAY, get=get)
    assert get.states == []


def test_polish_state_uses_unified_text():
    s = state(PL)
    assert s.text_url.endswith("/text/U/D20140827Lj.pdf") and s.in_force
    assert s.version == "2026-12-01T10:15:00"


def test_future_amendment_is_upcoming_not_applied():
    assert state(PL).upcoming == (Upcoming("DU/2026/1353", "2027-09-27"),)


def test_amended_act_without_unified_text_is_refused():
    with pytest.raises(LawError) as info:
        state(PL, get=Get("pl_amended_no_unified.json"))
    assert info.value.check_id == "law.current-text"


def test_eu_state_picks_latest_past_consolidation():
    s = state(eu("32024R1689"))
    assert s.version == "02024R1689-20260727" and s.in_force and s.upcoming == ()
    assert s.text_url == "https://publications.europa.eu/resource/celex/02024R1689-20260727"


def test_eu_future_consolidation_is_upcoming():
    s = state(eu("32024R1689"), today=date(2026, 6, 1))
    assert s.version == "02024R1689-20240712"
    assert s.upcoming == (Upcoming("02024R1689-20260727", "2026-07-27"),)


def test_repealed_eu_act_is_not_in_force():
    assert not state(eu("31995L0046")).in_force


def test_same_version_comes_from_cache_but_state_is_asked_again(tmp_path):
    get = Get()
    first = law_acts.text(tmp_path, PL, "pl", TODAY, get=get)
    second = law_acts.text(tmp_path, PL, "pl", TODAY, get=get)
    assert first == second and second.body == b"%PDF-1"
    assert len(get.states) == 2 and len(get.texts) == 1
    assert (tmp_path / ".zavisha/cache/law/pl-DU_2014_827/2026-12-01T10_15_00.pdf").read_bytes() == b"%PDF-1"


def test_changed_version_downloads_again(tmp_path):  # RF-1
    get = Get(body=b"%PDF-old")
    law_acts.text(tmp_path, PL, "pl", TODAY, get=get)
    changed = json.loads(get.state)
    changed["changeDate"] = "2026-12-22T09:00:00"  # changed yesterday, old text still in the cache
    get.state = json.dumps(changed).encode("utf-8")
    get.body = b"%PDF-new"
    assert law_acts.text(tmp_path, PL, "pl", TODAY, get=get).body == b"%PDF-new"
    assert len(get.states) == 2 and len(get.texts) == 2


def test_eu_cache_is_not_shared_between_languages(tmp_path):
    get = Get("eu_ai_act.json", b"<html>x</html>", "application/xhtml+xml")
    for lang in ("pl", "en", "en"):
        law_acts.text(tmp_path, eu("32024R1689"), lang, TODAY, get=get)
    assert [t[2] for t in get.texts] == ["pol", "eng"]
    assert get.texts[0][1] == "application/xhtml+xml, text/html"


def test_find_returns_state_of_each_act():
    calls = []

    def get(url, accept, language):
        calls.append(url)
        name = "pl_search.json" if "/search?" in url else "pl_act.json"
        return Page(url, "application/json", None, sample(name))

    [found] = find("prawach konsumenta", get=get)
    assert found.ref == PL and found.in_force and found.title == "Ustawa o prawach konsumenta"
    assert "title=prawach%20konsumenta" in calls[0]


@pytest.mark.parametrize("words", ["a b c d e f g", "jan@example.com", "umowa 44051401359", "   "])
def test_find_refuses_seven_words_and_personal_data(words):
    get = Get()
    with pytest.raises(LawError):
        find(words, get=get)
    assert get.states == [] and get.texts == []


def test_service_error_message_has_no_query():
    def get(url, accept, language):
        raise WebError("sources.fetch", "the server answered with status 500")

    with pytest.raises(LawError) as info:
        find("tajne slowa", get=get)
    assert info.value.check_id == "law.fetch"
    for fragment in ("tajne", "slowa", "title", "api.sejm"):
        assert fragment not in info.value.message


@pytest.mark.parametrize("body", [b"<html>error</html>", b"\xff\xfe\x00", b"[]"])
def test_unreadable_answer_is_a_law_error(body):
    def get(url, accept, language):
        return Page(url, "application/json", None, body)

    with pytest.raises(LawError) as info:
        law_acts.state(PL, "pl", TODAY, get=get)
    assert info.value.check_id == "law.service"


def test_repealed_polish_act_without_texts_has_empty_text_url():
    data = json.loads(sample("pl_act.json"))
    data["inForce"] = "NOT_IN_FORCE"
    data["texts"] = []
    get = Get()
    get.state = json.dumps(data).encode("utf-8")
    s = state(PL, get=get)
    assert not s.in_force and s.text_url == ""


@pytest.mark.parametrize("end, in_force", [("2026-12-22", False), ("2026-12-23", True), ("2026-12-24", True)])
def test_eu_end_of_validity_date_ends_the_act_after_that_day(end, in_force):
    row = {"celex": {"value": "32016R0679"}, "force": {"value": "1"}, "end": {"value": end}}
    get = Get()
    get.state = json.dumps({"results": {"bindings": [row]}}).encode("utf-8")
    assert state(eu("32016R0679"), get=get).in_force is in_force


def test_eu_act_with_an_old_and_an_open_end_date_is_in_force():
    rows = [{"celex": {"value": "32011L0083"}, "force": {"value": "1"}, "end": {"value": end}}
            for end in ("2021-12-31", "9999-12-31")]
    get = Get()
    get.state = json.dumps({"results": {"bindings": [{}, *rows]}}).encode("utf-8")
    assert state(eu("32011L0083"), get=get).in_force


def test_eu_query_asks_by_exact_values():
    get = Get("eu_ai_act.json")
    state(eu("32024R1689"), get=get)
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(get.states[0]).query)["query"][0]
    assert "FILTER" not in query and "act_consolidated_consolidates_resource_legal" in query
    assert '"32024R1689"^^<http://www.w3.org/2001/XMLSchema#string>' in query


def test_polish_text_is_asked_for_with_any_type(tmp_path):
    get = Get()
    law_acts.text(tmp_path, PL, "pl", TODAY, get=get)
    assert get.texts[0][1] == "*/*"


class Socket:
    def __init__(self, answer):
        self.answer = answer
        self.sent = b""

    def settimeout(self, timeout):
        pass

    def sendall(self, data):
        self.sent += bytes(data)

    def recv(self, size):
        piece, self.answer = self.answer[:size], self.answer[size:]
        return piece

    def close(self):
        pass


def wire(monkeypatch, *answers):
    """Put a fake network under the real `download`; returns the list of connections made."""
    queue = list(answers)
    connects = []

    def resolver(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    def connect(ip, port, server_hostname, timeout):
        connects.append((port, server_hostname))
        return Socket(queue.pop(0))

    monkeypatch.setattr(web_fetch, "download",
                        functools.partial(web_fetch.download, resolver=resolver, connect=connect))
    return connects


def moved(location):
    return f"HTTP/1.1 303 See Other\r\nLocation: {location}\r\nContent-Length: 0\r\n\r\n".encode("ascii")


OK = b"HTTP/1.1 200 OK\r\nContent-Type: application/xhtml+xml\r\nContent-Length: 4\r\n\r\ntext"
START = "https://publications.europa.eu/resource/celex/32016R0679"


def test_redirect_to_http_is_upgraded_to_https(monkeypatch):
    connects = wire(monkeypatch, moved("http://publications.europa.eu/resource/cellar/x"), OK)
    page = law_acts.fetch(START, "application/xhtml+xml", "pol")
    assert page.final_url == "https://publications.europa.eu/resource/cellar/x" and page.body == b"text"
    assert connects == [(443, "publications.europa.eu")] * 2


@pytest.mark.parametrize("location", ["https://example.com/x", "http://publications.europa.eu:8080/x"])
def test_redirect_to_other_host_is_refused(monkeypatch, location):
    connects = wire(monkeypatch, moved(location), OK)
    with pytest.raises(LawError) as info:
        law_acts.fetch(START, "application/xhtml+xml", "pol")
    assert info.value.check_id == "law.host"
    assert len(connects) == 1


@pytest.mark.parametrize("url", ["http://api.sejm.gov.pl/eli/acts", "https://example.com/"])
def test_other_first_address_is_refused(monkeypatch, url):
    connects = wire(monkeypatch)
    with pytest.raises(LawError) as info:
        law_acts.fetch(url, "application/json", "pl")
    assert info.value.check_id == "law.host" and connects == []
