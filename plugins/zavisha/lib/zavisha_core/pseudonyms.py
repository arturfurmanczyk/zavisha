"""Pseudonym map kept outside the project: stable `⟦type:xxxx⟧` pseudonyms from an HMAC key.

Files in the secrets dir: `key.bin` (32 random bytes) and `map.bin` (JSON {pseudonym: value}).
On Windows both are DPAPI-protected for the current user; elsewhere they are created with mode 0o600.
A missing, corrupt or undecryptable key or map is an error: a new key would silently break stable
pseudonyms, so it is never recreated on its own.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
from pathlib import Path

from .spec_engine import slugify
from .textutil import fold_diacritics

KEY_FILE = "key.bin"
MAP_FILE = "map.bin"
NUMBER_TYPES = {"pesel", "nip", "regon", "iban", "card", "phone"}
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


class PseudonymError(RuntimeError):
    """The pseudonym key or map cannot be used; the message says what the user should do."""


# --- secrets location ------------------------------------------------------------------------------

def project_slug(root: Path) -> str:
    resolved = Path(root).resolve()
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:8]
    return f"{slugify(resolved.name) or 'project'}-{digest}"


def secrets_dir(root: Path) -> Path:
    """`$ZAVISHA_SECRETS_DIR/<slug>` or `~/.secrets/zavisha/<slug>`; never inside the project root."""
    env = os.environ.get("ZAVISHA_SECRETS_DIR")
    base = Path(env) if env else Path.home() / ".secrets" / "zavisha"
    path = base / project_slug(root)
    if path.resolve().is_relative_to(Path(root).resolve()):
        raise PseudonymError("the pseudonym secrets dir is inside the project; set ZAVISHA_SECRETS_DIR elsewhere")
    return path


# --- DPAPI (Windows) -------------------------------------------------------------------------------

def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = Blob()
    func = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = func(ctypes.byref(blob_in), None, None, None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
    if not ok:
        raise PseudonymError(f"DPAPI {'protect' if protect else 'unprotect'} failed (Windows error "
                             f"{ctypes.GetLastError()})")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def dpapi_protect(data: bytes) -> bytes:
    return _dpapi(data, True)


def dpapi_unprotect(data: bytes) -> bytes:
    return _dpapi(data, False)


def _write_secret(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if sys.platform == "win32":
        data = dpapi_protect(data)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def _read_secret(path: Path) -> bytes:
    data = path.read_bytes()
    return dpapi_unprotect(data) if sys.platform == "win32" else data


# --- the map -----------------------------------------------------------------------------------------

def normalize(type_: str, value: str) -> str:
    if type_ in NUMBER_TYPES:
        norm = re.sub(r"[\s-]", "", value).upper()
        return norm[3:] if type_ == "phone" and norm.startswith("+48") else norm
    if type_ == "email":
        return value.lower()
    return " ".join(fold_diacritics(value).lower().split())


def _digest(key: bytes, type_: str, norm: str) -> str:
    mac = hmac.new(key, f"{type_}\0{norm}".encode("utf-8"), hashlib.sha256).digest()
    return base64.b32encode(mac).decode("ascii").lower().rstrip("=")


class PseudonymMap:
    """Pseudonyms of one project; `path` is its secrets dir (see `secrets_dir`)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._key: bytes | None = None
        self._values: dict[str, str] = {}  # pseudonym -> value as first seen
        self._index: dict[tuple[str, str], str] = {}  # (type, normalized value) -> pseudonym

    @classmethod
    def for_project(cls, root: Path) -> "PseudonymMap":
        return cls(secrets_dir(root))

    def _key_bytes(self) -> bytes:
        if self._key is None:
            key_path = self.path / KEY_FILE
            if key_path.is_file():
                try:
                    key = _read_secret(key_path)
                except (OSError, PseudonymError) as exc:
                    raise PseudonymError(f"cannot read the pseudonym key {key_path}: {exc}; restore it from "
                                         "a backup (a new key would change every pseudonym)") from exc
                if len(key) != 32:
                    raise PseudonymError(f"the pseudonym key {key_path} is corrupt; restore it from a backup "
                                         "(a new key would change every pseudonym)")
            elif (self.path / MAP_FILE).exists():
                raise PseudonymError(f"the pseudonym key is missing in {self.path} but a map exists; restore "
                                     "the key from a backup (a new key would change every pseudonym)")
            else:
                key = secrets.token_bytes(32)
                _write_secret(key_path, key)
            self._key = key
        return self._key

    def load(self) -> None:
        map_path = self.path / MAP_FILE
        if not map_path.is_file():
            return
        self._key_bytes()
        try:
            raw = json.loads(_read_secret(map_path).decode("utf-8"))
            if not isinstance(raw, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                    for k, v in raw.items()):
                raise ValueError("not a mapping of strings")
        except (OSError, ValueError, PseudonymError) as exc:
            raise PseudonymError(f"the pseudonym map {map_path} is corrupt or cannot be decrypted; restore it "
                                 "from a backup") from exc
        self._values = dict(raw)
        self._index = {}
        for pseudo, value in raw.items():
            type_ = pseudo[1:-1].split(":", 1)[0]
            self._index[(type_, normalize(type_, value))] = pseudo

    def save(self) -> None:
        self._key_bytes()
        _write_secret(self.path / MAP_FILE, json.dumps(self._values, ensure_ascii=False).encode("utf-8"))

    def pseudonym(self, type_: str, value: str) -> str:
        norm = normalize(type_, value)
        known = self._index.get((type_, norm))
        if known:
            return known
        digest = _digest(self._key_bytes(), type_, norm)
        for n in range(4, len(digest) + 1):
            candidate = f"⟦{type_}:{digest[:n]}⟧"
            if candidate not in self._values:
                break
        else:  # pragma: no cover - 52 characters of HMAC colliding
            raise PseudonymError("pseudonym collision could not be resolved")
        self._values[candidate] = value
        self._index[(type_, norm)] = candidate
        return candidate
