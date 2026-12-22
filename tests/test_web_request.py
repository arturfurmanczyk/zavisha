"""web_sources.read_request: reading and checking the request file."""
import json
import os

import pytest

from zavisha_core.web_address import WebError
from zavisha_core.web_sources import MAX_REQUEST_BYTES, MAX_SCREENS, read_request

URL = "https://example.org/raw/page?a=1&b=2"


@pytest.fixture
def root(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    return proj


@pytest.fixture
def req(tmp_path):
    folder = tmp_path / "req"
    folder.mkdir()
    return folder


def screen(**overrides):
    item = {"title": "Start", "how_reached": "opened the app", "text": "Hello"}
    item.update(overrides)
    return item


def write_json(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")
    return path


def test_fetch_and_capture_requests_read(root, req):
    fetch = write_json(req / "fetch.json", {"url": URL})
    assert read_request(fetch, root, "fetch") == {"url": URL}

    capture_obj = {"url": URL, "screens": [screen(), screen(title="Zażółć", text="  more  ")]}
    capture = write_json(req / "capture.JSON", capture_obj)
    assert read_request(capture, root, "capture") == capture_obj

    bom = req / "bom.json"
    bom.write_bytes(b"\xef\xbb\xbf" + json.dumps({"url": URL}).encode("utf-8"))
    assert read_request(bom, root, "fetch") == {"url": URL}

    many = write_json(req / "many.json", {"url": URL, "screens": [screen()] * MAX_SCREENS})
    assert len(read_request(many, root, "capture")["screens"]) == MAX_SCREENS


def test_request_of_exactly_the_limit_is_read_whole(root, req):
    body = json.dumps({"url": URL}).encode("utf-8")
    content = body[:-1] + b" " * (MAX_REQUEST_BYTES - len(body)) + body[-1:]
    assert len(content) == MAX_REQUEST_BYTES
    path = req / "limit.json"
    path.write_bytes(content)
    assert read_request(path, root, "fetch") == {"url": URL}


def _missing(root, req):
    return req / "missing.json"


def _directory(root, req):
    folder = req / "folder.json"
    folder.mkdir()
    return folder


def _txt(root, req):
    return write_json(req / "request.txt", {"url": URL})


def _inside_root(root, req):
    return write_json(root / "request.json", {"url": URL})


def _inside_root_dotdot(root, req):
    write_json(root / "request.json", {"url": URL})
    return req / ".." / "proj" / "request.json"


def _too_large(root, req):
    path = req / "large.json"
    with open(path, "wb") as handle:
        handle.truncate(MAX_REQUEST_BYTES + 1)
    return path


def _not_utf8(root, req):
    path = req / "latin.json"
    path.write_bytes(b'{"url": "caf\xe9"}')
    return path


def _not_json(root, req):
    path = req / "bad.json"
    path.write_text("{url: nope", encoding="utf-8")
    return path


def _deeply_nested(root, req):
    path = req / "deep.json"
    path.write_text("[" * 200000 + "]" * 200000, encoding="utf-8")
    return path


def _a_list(root, req):
    return write_json(req / "list.json", [{"url": URL}])


@pytest.mark.parametrize(
    "make",
    [
        _missing,
        _directory,
        _txt,
        _inside_root,
        _inside_root_dotdot,
        _too_large,
        _not_utf8,
        _not_json,
        _deeply_nested,
        _a_list,
    ],
)
def test_refused_file(root, req, make):
    path = make(root, req)
    with pytest.raises(WebError) as info:
        read_request(path, root, "fetch")
    assert info.value.check_id == "sources.request"


def test_symlink_refused(root, req):
    target = write_json(req / "target.json", {"url": URL})
    link = req / "link.json"
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("this system cannot create symlinks")
    with pytest.raises(WebError) as info:
        read_request(link, root, "fetch")
    assert info.value.check_id == "sources.request"


FETCH_BAD = [
    {"url": URL, "extra": "x"},
    {},
    {"url": 5},
    {"url": "https://example.org/\ud800"},
]

CAPTURE_BAD = [
    {"url": URL, "screens": [screen()], "extra": 1},
    {"url": URL},
    {"screens": [screen()]},
    {"url": 5, "screens": [screen()]},
    {"url": URL, "screens": "not a list"},
    {"url": URL, "screens": ["not an object"]},
    {"url": URL, "screens": [screen(title=3)]},
    {"url": URL, "screens": [{"title": "a", "text": "b"}]},
    {"url": URL, "screens": [dict(screen(), extra="x")]},
    {"url": URL, "screens": []},
    {"url": URL, "screens": [screen()] * (MAX_SCREENS + 1)},
    {"url": URL, "screens": [screen(text="   \n\t")]},
    {"url": URL, "screens": [screen(title="bad \udc80")]},
    {"url": "https://example.org/\ud800", "screens": [screen()]},
]


@pytest.mark.parametrize(
    "mode,obj",
    [("fetch", obj) for obj in FETCH_BAD] + [("capture", obj) for obj in CAPTURE_BAD],
)
def test_refused_shape(root, req, mode, obj):
    path = req / "request.json"
    path.write_text(json.dumps(obj), encoding="utf-8")
    with pytest.raises(WebError) as info:
        read_request(path, root, mode)
    assert info.value.check_id == "sources.request"


def test_fetch_request_refused_in_capture_mode_and_back(root, req):
    fetch = write_json(req / "fetch.json", {"url": URL})
    capture = write_json(req / "capture.json", {"url": URL, "screens": [screen()]})
    with pytest.raises(WebError):
        read_request(fetch, root, "capture")
    with pytest.raises(WebError):
        read_request(capture, root, "fetch")


SECRET = "zzsecretzz"


@pytest.mark.parametrize(
    "mode,content",
    [
        ("fetch", json.dumps({"url": URL, SECRET + "key": SECRET + "value"})),
        ("fetch", json.dumps({"url": URL, "url2": SECRET})),
        ("fetch", json.dumps({"url": [SECRET]})),
        ("fetch", json.dumps([SECRET])),
        ("fetch", SECRET + " not json"),
        ("fetch", '{"url": "' + SECRET + '\\ud800"}'),
        ("capture", json.dumps({"url": SECRET, "screens": [screen(title=SECRET, text="  ")]})),
        ("capture", json.dumps({"url": SECRET, "screens": [screen(**{SECRET: SECRET})]})),
        ("capture", json.dumps({"url": SECRET, "screens": [screen(how_reached=SECRET + "\udc80")]})),
        ("capture", json.dumps({"url": SECRET, "screens": [screen(text=[SECRET])]})),
    ],
)
def test_message_has_no_request_content(root, req, mode, content):
    path = req / "request.json"
    path.write_text(content, encoding="utf-8", errors="surrogatepass")
    with pytest.raises(WebError) as info:
        read_request(path, root, mode)
    for text in (info.value.message, str(info.value)):
        assert SECRET not in text
        assert URL not in text
        assert "example.org" not in text


def test_read_request_leaves_file(root, req):
    path = write_json(req / "request.json", {"url": URL, "screens": [screen()]})
    before = path.read_bytes()
    stamp = os.stat(path).st_mtime_ns
    listing = sorted(p.name for p in req.iterdir())
    assert read_request(path, root, "capture")["url"] == URL
    with pytest.raises(WebError):
        read_request(path, root, "fetch")
    assert path.read_bytes() == before
    assert os.stat(path).st_mtime_ns == stamp
    assert sorted(p.name for p in req.iterdir()) == listing
    assert list(root.iterdir()) == []
