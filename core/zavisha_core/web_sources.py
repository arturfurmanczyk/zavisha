"""Web sources: read and check the request file that names what to import from the web.

`read_request` only reads; it never writes or deletes. No `WebError` message contains a key name
from the request, a value or any other content of the file.
"""
import json
import os
import stat
from pathlib import Path

from .web_address import WebError

MAX_REQUEST_BYTES = 10 * 1024 * 1024
MAX_SCREENS = 100

_FETCH_KEYS = frozenset({"url"})
_CAPTURE_KEYS = frozenset({"url", "screens"})
_SCREEN_KEYS = frozenset({"title", "how_reached", "text"})


def _request_error(message: str) -> WebError:
    return WebError("sources.request", message)


class _DuplicateKey(Exception):
    pass


def _no_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateKey()
        result[key] = value
    return result


def _check_file(path: Path, root: Path) -> None:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        raise _request_error("the request file does not exist") from None
    except (OSError, ValueError):
        raise _request_error("the request file cannot be examined") from None
    if stat.S_ISLNK(info.st_mode):
        raise _request_error("the request file is a symbolic link")
    isjunction = getattr(os.path, "isjunction", None)
    if isjunction is not None and isjunction(path):
        raise _request_error("the request file is a junction")
    if not stat.S_ISREG(info.st_mode):
        raise _request_error("the request is not a regular file")
    if path.suffix.lower() != ".json":
        raise _request_error("the request file must have the .json suffix")
    if info.st_size > MAX_REQUEST_BYTES:
        raise _request_error("the request file is larger than 10 MB")
    try:
        resolved = path.resolve(strict=True)
        resolved_root = root.resolve()
    except (OSError, RuntimeError, ValueError):
        raise _request_error("the request file path cannot be resolved") from None
    if resolved == resolved_root or resolved.is_relative_to(resolved_root):
        raise _request_error("the request file must be outside the project")
    try:
        resolved_info = os.stat(resolved)
    except (OSError, ValueError):
        raise _request_error("the request file cannot be examined") from None
    if not stat.S_ISREG(resolved_info.st_mode):
        raise _request_error("the request is not a regular file")


def _read_bytes(path: Path) -> bytes:
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_REQUEST_BYTES + 1)
    except (OSError, ValueError):
        raise _request_error("the request file cannot be read") from None
    if len(data) > MAX_REQUEST_BYTES:
        raise _request_error("the request file is larger than 10 MB")
    return data


def _parse(data: bytes):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _request_error("the request file is not UTF-8") from None
    try:
        return json.loads(text, object_pairs_hook=_no_duplicates)
    except _DuplicateKey:
        raise _request_error("the request repeats a key") from None
    except (ValueError, RecursionError):
        raise _request_error("the request file is not valid JSON") from None


def _check_str(value: str, what: str) -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise _request_error(f"the {what} cannot be encoded as UTF-8") from None


def _check_fetch(obj: dict) -> None:
    if set(obj) != _FETCH_KEYS:
        raise _request_error("a fetch request must have exactly the key url")
    if not isinstance(obj["url"], str):
        raise _request_error("the url must be a string")
    _check_str(obj["url"], "url")


def _check_capture(obj: dict) -> None:
    if set(obj) != _CAPTURE_KEYS:
        raise _request_error("a capture request must have exactly the keys url and screens")
    if not isinstance(obj["url"], str):
        raise _request_error("the url must be a string")
    _check_str(obj["url"], "url")
    screens = obj["screens"]
    if not isinstance(screens, list):
        raise _request_error("screens must be a list")
    if not 1 <= len(screens) <= MAX_SCREENS:
        raise _request_error(f"screens must hold 1 to {MAX_SCREENS} screens")
    for number, screen in enumerate(screens, start=1):
        if not isinstance(screen, dict):
            raise _request_error(f"screen {number} is not an object")
        if set(screen) != _SCREEN_KEYS:
            raise _request_error(
                f"screen {number} must have exactly the keys title, how_reached and text"
            )
        for key in ("title", "how_reached", "text"):
            if not isinstance(screen[key], str):
                raise _request_error(f"screen {number}: {key} must be a string")
            _check_str(screen[key], f"{key} of screen {number}")
        if not screen["text"].strip():
            raise _request_error(f"screen {number}: text is empty")


def read_request(path: Path, root: Path, mode: str) -> dict:
    """Read the request file at `path` (outside `root`) and return it once its shape is checked.

    `mode` is "fetch" (`{"url"}`) or "capture" (`{"url", "screens"}`). The url itself is not checked.
    """
    if mode not in ("fetch", "capture"):
        raise _request_error("the request mode is unknown")
    path = Path(path)
    root = Path(root)
    _check_file(path, root)
    obj = _parse(_read_bytes(path))
    if not isinstance(obj, dict):
        raise _request_error("the request is not a JSON object")
    if mode == "fetch":
        _check_fetch(obj)
    else:
        _check_capture(obj)
    return obj
