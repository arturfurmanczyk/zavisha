"""Scrubbed environments for helper processes that must never see the eval key (ruling R14).

`codex exec` (the eval judge and the gate judge) and `node` (regex graders) get only what they need to run:
the system variables of an allow-list and, for Codex, its own `CODEX_*` settings. `ZAVISHA` and
`ANTHROPIC_API_KEY` are always left out, whatever the allow-list says, so a prompt-injected answer can never
make a judge print the key. Values are copied, never read or logged.
"""
from __future__ import annotations

import os
from collections.abc import Iterable, Mapping

SECRET_VARS = frozenset({"ZAVISHA", "ANTHROPIC_API_KEY"})
# Process basics on Windows and POSIX: search path, home and profile folders, temp, locale, proxies, certificates.
BASE_VARS = frozenset({
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR",
    "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "COMMONPROGRAMFILES", "USERNAME", "USER", "LOGNAME",
    "LANG", "LC_ALL", "LC_CTYPE", "TERM", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS",
    "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS",
})
CODEX_PREFIXES = ("CODEX_",)


def scrubbed_env(base: Mapping[str, str] | None = None, prefixes: Iterable[str] = ()) -> dict[str, str]:
    """Copy of `base` (default os.environ) with only BASE_VARS and names starting with `prefixes`;
    never SECRET_VARS. Names are compared case-insensitively (Windows variable names are)."""
    base = os.environ if base is None else base
    pre = tuple(p.upper() for p in prefixes)
    out: dict[str, str] = {}
    for name, value in base.items():
        upper = name.upper()
        if upper in SECRET_VARS:
            continue
        if upper in BASE_VARS or (pre and upper.startswith(pre)):
            out[name] = value
    return out


def codex_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    return scrubbed_env(base, CODEX_PREFIXES)


def node_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    return scrubbed_env(base)
