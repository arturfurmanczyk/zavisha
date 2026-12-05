"""Technology profiles for the architect (extended in a later task); for now the secret-file patterns.

Files matching `SECRET_PATTERNS` are never read or printed by architect scripts and skills; an
inventory lists them only as excluded (path without content).
"""
from __future__ import annotations

from fnmatch import fnmatchcase

SECRET_PATTERNS: tuple[str, ...] = (
    ".env", ".env.*",
    "app/etc/env.php",
    "auth.json",
    "*.pem", "*.key", "*.p12", "*.pfx",
    "id_rsa*",
    "secrets.*",
    "credentials*",
    "*.tfstate",
)


def is_secret_path(rel: str) -> bool:
    r"""True when the path, its basename or one of its directory names matches `SECRET_PATTERNS`.

    Matching is case-insensitive and treats `\` and `/` alike; a pattern with a slash also matches at
    the end of a longer path (`shop/app/etc/env.php`)."""
    path = rel.replace("\\", "/").strip().lower()
    parts = [p for p in path.split("/") if p and p != "."]
    if not parts:
        return False
    joined = "/".join(parts)
    for pattern in SECRET_PATTERNS:
        if "/" in pattern:
            if joined == pattern or joined.endswith("/" + pattern):
                return True
        elif any(fnmatchcase(part, pattern) for part in parts):
            return True
    return False
