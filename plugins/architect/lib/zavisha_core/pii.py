"""Rules-level PII detection (Polish identifiers, cards, e-mail, phone, listed persons) and masking.

Numbers with the right shape but a wrong checksum are reported (`valid=False`) and never masked, so a
human can check them. Overlapping candidates: valid before invalid, then type priority, then the longer
span. Digits that are part of a longer digit run are not matched.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .results import CheckResult, CheckStatus
from .textutil import fold_diacritics

TYPES = ("pesel", "nip", "regon", "iban", "card", "email", "phone", "person")
# Lower index wins an overlap; REGON-14 and REGON-9 rank differently around NIP.
_PRIORITY = ("email", "iban", "card", "pesel", "regon14", "nip", "regon9", "phone", "person")


@dataclass
class Hit:
    type: str
    start: int
    end: int
    text: str
    valid: bool


@dataclass
class _Candidate:
    hit: Hit
    rank: str


def _digits(s: str) -> list[int]:
    return [int(c) for c in s if c.isdigit()]


def _pesel_ok(d: list[int]) -> bool:
    s = sum(x * w for x, w in zip(d, (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)))
    return (10 - s % 10) % 10 == d[10]


def _nip_ok(d: list[int]) -> bool:
    s = sum(x * w for x, w in zip(d, (6, 5, 7, 2, 3, 4, 5, 6, 7))) % 11
    return s != 10 and s == d[9]


def _regon_ok(d: list[int]) -> bool:
    weights = (8, 9, 2, 3, 4, 5, 6, 7) if len(d) == 9 else (2, 4, 8, 5, 0, 9, 7, 3, 6, 1, 2, 4, 8)
    s = sum(x * w for x, w in zip(d, weights)) % 11
    return (0 if s == 10 else s) == d[-1]


def _luhn_ok(d: list[int]) -> bool:
    total = 0
    for i, x in enumerate(reversed(d)):
        n = x * 2 if i % 2 else x
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _iban_ok(s: str) -> bool:
    compact = re.sub(r"\s", "", s).upper()
    if not 15 <= len(compact) <= 34:
        return False
    rearranged = compact[4:] + compact[:4]
    return int("".join(str(int(c, 36)) for c in rearranged)) % 97 == 1


_NB = r"(?<!\d)"  # no digit before
_NA = r"(?!\d)"  # no digit after
_NUMBER_RULES = (
    ("pesel", "pesel", re.compile(_NB + r"\d{11}" + _NA), _pesel_ok),
    ("nip", "nip", re.compile(_NB + r"(?:\d{10}|\d{3}-\d{3}-\d{2}-\d{2}|\d{3}-\d{2}-\d{2}-\d{3})" + _NA), _nip_ok),
    ("regon", "regon9", re.compile(_NB + r"\d{9}" + _NA), _regon_ok),
    ("regon", "regon14", re.compile(_NB + r"\d{14}" + _NA), _regon_ok),
    ("card", "card", re.compile(_NB + r"\d(?:[ -]?\d){12,18}" + _NA), _luhn_ok),
)
_IBAN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?(?![A-Za-z0-9])")
_PHONE_RE = re.compile(r"(?<![\d+])(?:\+48[ -]?)?\d{3}[ -]?\d{3}[ -]?\d{3}" + _NA)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def _fold(text: str) -> str:
    """Lowercase and drop diacritics character by character, keeping every offset of `text`."""
    out = []
    for c in text:
        f = fold_diacritics(c).lower()
        out.append(f if len(f) == 1 else c)
    return "".join(out)


def _phrase_re(phrase: str) -> re.Pattern[str] | None:
    words = _fold(phrase).split()
    if not words:
        return None
    return re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w)")


def _spans(folded: str, phrases: list[str]) -> list[tuple[int, int]]:
    spans = []
    for phrase in phrases:
        rx = _phrase_re(phrase)
        if rx:
            spans += [m.span() for m in rx.finditer(folded)]
    return spans


def _iban_candidates(text: str) -> list[_Candidate]:
    found = []
    for m in _IBAN_RE.finditer(text):
        # A trailing word in capitals can look like one more group: prefer the longest valid prefix.
        s = m.group()
        cuts = [len(s)] + [i for i in range(len(s) - 1, 14, -1) if s[i] == " "]
        end = next((c for c in cuts if _iban_ok(s[:c])), None)
        valid = end is not None
        end = end if valid else len(s)
        found.append(_Candidate(Hit("iban", m.start(), m.start() + end, s[:end], valid), "iban"))
    return found


def _candidates(text: str, persons: list[str]) -> list[_Candidate]:
    found = [_Candidate(Hit("email", m.start(), m.end(), m.group(), True), "email") for m in _EMAIL_RE.finditer(text)]
    ibans = _iban_candidates(text)
    found += ibans
    for type_, rank, rx, check in _NUMBER_RULES:
        for m in rx.finditer(text):
            if any(i.hit.start <= m.start() and m.end() <= i.hit.end for i in ibans):
                continue  # digits of an IBAN-shaped string are judged as the IBAN only
            found.append(_Candidate(Hit(type_, m.start(), m.end(), m.group(), check(_digits(m.group()))), rank))
    found += [_Candidate(Hit("phone", m.start(), m.end(), m.group(), True), "phone") for m in _PHONE_RE.finditer(text)]
    folded = _fold(text)
    found += [_Candidate(Hit("person", a, b, text[a:b], True), "person") for a, b in _spans(folded, persons)]
    return found


def detect(text: str, allow_terms: list[str], allow_persons: list[str], persons: list[str]) -> list[Hit]:
    folded = _fold(text)
    allowed_names = {_fold(" ".join(p.split())) for p in allow_persons}
    masked_persons = [p for p in persons if _fold(" ".join(p.split())) not in allowed_names]
    protected = _spans(folded, allow_terms) + _spans(folded, allow_persons)
    # allow_terms may hold numbers or addresses written with punctuation: also match them literally.
    for term in allow_terms:
        t = _fold(term.strip())
        if t:
            protected += [(m.start(), m.end()) for m in re.finditer(re.escape(t), folded)]

    def overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
        return a[0] < b[1] and b[0] < a[1]

    candidates = [c for c in _candidates(text, masked_persons)
                  if not any(overlaps((c.hit.start, c.hit.end), p) for p in protected)]
    candidates.sort(key=lambda c: (not c.hit.valid, _PRIORITY.index(c.rank), c.hit.start - c.hit.end, c.hit.start))
    chosen: list[Hit] = []
    for c in candidates:
        if not any(overlaps((c.hit.start, c.hit.end), (h.start, h.end)) for h in chosen):
            chosen.append(c.hit)
    return sorted(chosen, key=lambda h: h.start)


def anonymize_text(text: str, cfg, pmap) -> tuple[str, list[CheckResult]]:
    """Replace valid hits with pseudonyms; report invalid checksums as `unverified` with their offset."""
    d = cfg.privacy_dictionary
    hits = detect(text, d.get("allow_terms", []), d.get("allow_persons", []), d.get("persons", []))
    out = text
    for h in sorted((h for h in hits if h.valid), key=lambda h: h.start, reverse=True):
        out = out[:h.start] + pmap.pseudonym(h.type, h.text) + out[h.end:]
    counts = Counter(h.type for h in hits if h.valid)
    summary = ", ".join(f"{t} {counts[t]}" for t in TYPES if counts[t]) or "nothing found"
    results = [CheckResult("privacy.anonymize", CheckStatus.PASSED, f"masked {sum(counts.values())}: {summary}")]
    results += [
        CheckResult("privacy.checksum", CheckStatus.UNVERIFIED,
                    f"{h.type}-shaped number with a wrong checksum at offset {h.start} left unmasked; check it by hand")
        for h in hits if not h.valid
    ]
    return out, results
