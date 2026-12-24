"""Small shared text helpers."""
from __future__ import annotations

import unicodedata


def fold_diacritics(text: str) -> str:
    """Remove diacritics (NFKD, combining marks dropped); the Polish l-stroke becomes plain l.

    Known limit: letters with no decomposition (German sharp s, o-stroke, d-stroke, ae ligature) are kept
    as they are and later dropped by `slugify`.
    """
    text = text.replace("ł", "l").replace("Ł", "L")
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
