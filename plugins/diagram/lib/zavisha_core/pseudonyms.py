"""Pseudonym map kept outside the project: stable `⟦type:xxxx⟧` pseudonyms from an HMAC key.

Files in the secrets dir: `key.bin` (32 random bytes), `map.bin` (JSON {pseudonym: value}) and, while a
run creates the key or saves the map, `map.lock`. Saving reloads the map under the lock and merges entries
written meanwhile by another run.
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
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from .pii import IGNORABLE, SEPARATORS
from .spec_engine import slugify
from .textutil import fold_diacritics

KEY_FILE = "key.bin"
MAP_FILE = "map.bin"
LOCK_FILE = "map.lock"
LOCK_TIMEOUT = 10.0  # seconds to wait for another run to finish
LOCK_STALE_AFTER = 120.0  # a lock older than this is left over from a crashed run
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

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    func = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    func.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR if protect else ctypes.c_void_p, ctypes.POINTER(Blob),
                     ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    func.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = Blob()
    if not func(ctypes.byref(blob_in), None, None, None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out)):
        raise PseudonymError(f"DPAPI {'protect' if protect else 'unprotect'} failed (Windows error "
                             f"{ctypes.get_last_error()})")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def dpapi_protect(data: bytes) -> bytes:
    return _dpapi(data, True)


def dpapi_unprotect(data: bytes) -> bytes:
    return _dpapi(data, False)


# --- files -------------------------------------------------------------------------------------------

def _private_dirs(path: Path) -> None:
    """Create `path` and missing parents; on POSIX each created dir gets mode 0o700."""
    missing = [p for p in [path, *path.parents] if not p.exists()]
    for p in reversed(missing):
        p.mkdir(exist_ok=True)
        if sys.platform != "win32":
            os.chmod(p, 0o700)


def _write_secret(path: Path, data: bytes) -> None:
    """Atomic write: private tmp file in the same dir, fsync, replace."""
    _private_dirs(path.parent)
    if sys.platform == "win32":
        data = dpapi_protect(data)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")  # mode 0o600
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _read_secret(path: Path) -> bytes:
    data = path.read_bytes()
    return dpapi_unprotect(data) if sys.platform == "win32" else data


def _give_back(claimed: Path, lock: Path) -> None:
    """Restore a lock renamed by mistake without overwriting a newer one.

    Known limitation: with three or more runs racing for a stale lock, a run may give back a lock in a narrow
    window after a third run has already taken over, so two runs can briefly hold the lock."""
    try:
        if sys.platform == "win32":
            os.rename(claimed, lock)  # fails if `lock` exists
        else:
            os.link(claimed, lock)  # fails if `lock` exists
            claimed.unlink()
    except FileExistsError:
        claimed.unlink(missing_ok=True)


@contextmanager
def _locked(directory: Path):
    # Stale takeover is exact for two runs; with three or more racing runs see `_give_back` (narrow window).
    _private_dirs(directory)
    lock = directory / LOCK_FILE
    deadline = time.monotonic() + LOCK_TIMEOUT
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            break
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > LOCK_STALE_AFTER:
                    # Rename first (atomic): of two runs taking over, only one rename succeeds.
                    claimed = lock.with_name(f"{LOCK_FILE}.stale-{secrets.token_hex(8)}")
                    os.rename(lock, claimed)
                    if time.time() - claimed.stat().st_mtime <= LOCK_STALE_AFTER:
                        _give_back(claimed, lock)  # we took a lock another run created a moment ago
                    else:
                        claimed.unlink(missing_ok=True)
                    continue
            except FileNotFoundError:
                continue
            if time.monotonic() > deadline:
                raise PseudonymError(f"the pseudonym map is locked by another run ({lock}); wait and retry, or "
                                     "delete the lock file if no other run is active") from None
            time.sleep(0.05)
    os.close(fd)
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


# --- the map -----------------------------------------------------------------------------------------

_NUMBER_JUNK = re.compile("[" + re.escape(SEPARATORS + IGNORABLE + ".()") + r"\s]")


def normalize(type_: str, value: str) -> str:
    if type_ in NUMBER_TYPES:
        norm = _NUMBER_JUNK.sub("", value).upper()
        if type_ == "phone":  # one pseudonym for +48 / 0048 / 48 / trunk-0 forms of the same number
            norm = "".join(c for c in norm if c.isdigit())
            for cc in ("0048", "48"):  # country code, only when a 9-10 digit national number remains
                if norm.startswith(cc) and 9 <= len(norm) - len(cc) <= 10:
                    norm = norm[len(cc):]
                    break
            return norm[1:] if norm.startswith("0") and len(norm) == 10 else norm
        if type_ == "iban" and norm.isdigit() and len(norm) == 26:
            return "PL" + norm
        return norm
    if type_ == "email":
        return value.lower()
    return " ".join(fold_diacritics(value).lower().split())


def _digest(key: bytes, type_: str, norm: str) -> str:
    mac = hmac.new(key, f"{type_}\0{norm}".encode("utf-8"), hashlib.sha256).digest()
    return base64.b32encode(mac).decode("ascii").lower().rstrip("=")


def _type_of(pseudo: str) -> str:
    return pseudo[1:-1].split(":", 1)[0]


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

    def _read_key(self, key_path: Path) -> bytes:
        try:
            key = _read_secret(key_path)
        except (OSError, PseudonymError) as exc:
            raise PseudonymError(f"cannot read the pseudonym key {key_path}: {exc}; restore it from "
                                 "a backup (a new key would change every pseudonym)") from exc
        if len(key) != 32:
            raise PseudonymError(f"the pseudonym key {key_path} is corrupt; restore it from a backup "
                                 "(a new key would change every pseudonym)")
        return key

    def _key_bytes(self) -> bytes:
        if self._key is None:
            key_path = self.path / KEY_FILE
            if key_path.is_file():
                self._key = self._read_key(key_path)
                return self._key
            if (self.path / MAP_FILE).exists():
                raise PseudonymError(f"the pseudonym key is missing in {self.path} but a map exists; restore "
                                     "the key from a backup (a new key would change every pseudonym)")
            with _locked(self.path):
                if key_path.is_file():  # created by another run meanwhile
                    self._key = self._read_key(key_path)
                else:
                    key = secrets.token_bytes(32)
                    _write_secret(key_path, key)
                    self._key = key
        return self._key

    def _read_map(self) -> dict[str, str]:
        map_path = self.path / MAP_FILE
        if not map_path.is_file():
            return {}
        self._key_bytes()
        try:
            raw = json.loads(_read_secret(map_path).decode("utf-8"))
            if not isinstance(raw, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                                    for k, v in raw.items()):
                raise ValueError("not a mapping of strings")
        except (OSError, ValueError, PseudonymError) as exc:
            raise PseudonymError(f"the pseudonym map {map_path} is corrupt or cannot be decrypted; restore it "
                                 "from a backup") from exc
        return raw

    def _merge(self, entries: dict[str, str]) -> None:
        for pseudo, value in entries.items():
            key = (_type_of(pseudo), normalize(_type_of(pseudo), value))
            mine = self._values.get(pseudo)
            if mine is not None and normalize(key[0], mine) != key[1] or self._index.get(key, pseudo) != pseudo:
                raise PseudonymError("another run assigned a conflicting pseudonym at the same time; rerun the "
                                     "anonymisation (the output of this run is not written)")
            self._values[pseudo] = value
            self._index[key] = pseudo

    def load(self) -> None:
        self._merge(self._read_map())

    def save(self) -> None:
        self._key_bytes()
        with _locked(self.path):
            self._merge(self._read_map())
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
