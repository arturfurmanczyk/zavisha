"""Rules-level PII detection (Polish identifiers, cards, e-mail, phone, listed persons) and masking.

Numbers with the right shape but a wrong checksum are reported (`valid=False`) and never masked, so a
human can check them. Overlapping candidates: valid before invalid, then type priority, then the longer
span; a valid candidate that overlaps an already chosen valid hit widens it to the union of both spans,
so no fragment is left. Digits that are part of a longer digit run are not matched; any run of 9 or more
digits not fully covered by a hit is reported as type `unknown` (`valid=False`), never masked.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .results import CheckResult, CheckStatus
from .textutil import fold_diacritics

TYPES = ("pesel", "nip", "regon", "iban", "card", "email", "phone", "person")
UNKNOWN = "unknown"
# Lower index wins an overlap; REGON-14 and REGON-9 rank differently around NIP.
_PRIORITY = ("email", "iban", "card", "pesel", "regon14", "nip", "regon9", "phone", "person")
# One separator between digit groups: space, tab, no-break spaces, thin space, hyphen and dashes. Never a newline.
SEPARATORS = " \t    -‐‑–"
_S = "[" + re.escape(SEPARATORS) + "]"
# Polish declension endings (diacritics folded) tolerated after a listed name or its stem.
_ENDINGS = ("owie", "owi", "ami", "ach", "ego", "emu", "iej", "ej", "em", "ie", "ow", "om", "im", "ym",
            "a", "y", "i", "e", "u")
_VOWELS = "aeiouy"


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


def _compact(s: str) -> str:
    return re.sub(_S, "", s).upper()


def _iban_ok(s: str) -> bool:
    compact = _compact(s)
    if not 15 <= len(compact) <= 34 or not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]+", compact):
        return False
    rearranged = compact[4:] + compact[:4]
    return int("".join(str(int(c, 36)) for c in rearranged)) % 97 == 1


def _pl_account_ok(d: list[int]) -> bool:
    return _iban_ok("PL" + "".join(map(str, d)))


_NB = r"(?<!\d)"  # no digit before
_NA = r"(?!\d)"  # no digit after
_CC = rf"(?:\(?\+48\)?{_S}?)"  # +48, (+48)
_NUMBER_RULES = (
    ("pesel", "pesel", _NB + r"\d{11}" + _NA, _pesel_ok),
    ("nip", "nip", _NB + rf"(?:\d{{10}}|\d{{3}}{_S}\d{{3}}{_S}\d{{2}}{_S}\d{{2}}|\d{{3}}{_S}\d{{2}}{_S}\d{{2}}{_S}\d{{3}})"
     + _NA, _nip_ok),
    ("regon", "regon9", _NB + r"\d{9}" + _NA, _regon_ok),
    ("regon", "regon14", _NB + r"\d{14}" + _NA, _regon_ok),
    ("card", "card", _NB + rf"(?:\d{{13,19}}|\d{{4}}(?:{_S}\d{{4}}){{3}}(?:{_S}\d{{1,3}})?"
     rf"|\d{{4}}{_S}\d{{6}}{_S}\d{{4,5}})" + _NA, _luhn_ok),
    ("iban", "iban", _NB + rf"(?:\d{{26}}|\d{{2}}(?:{_S}\d{{4}}){{6}})" + _NA, _pl_account_ok),
)
_NUMBER_RULES = tuple((t, r, re.compile(rx), check) for t, r, rx, check in _NUMBER_RULES)
_PHONE_RES = (
    re.compile(r"(?<![\d+(])" + rf"{_CC}?\d{{3}}{_S}?\d{{3}}{_S}?\d{{3}}" + _NA),  # mobile 3-3-3
    re.compile(r"(?<![\d+(])" + rf"{_CC}?\d{{2}}{_S}\d{{3}}{_S}\d{{2}}{_S}\d{{2}}" + _NA),  # landline 2-3-2-2
    re.compile(_NB + r"48\d{9}" + _NA),  # country code without '+'
)
_IBAN_RE = re.compile(rf"(?<![A-Za-z0-9])[A-Za-z]{{2}}\d{{2}}(?:{_S}?[A-Za-z0-9]{{4}}){{2,7}}"
                      rf"(?:{_S}?[A-Za-z0-9]{{1,3}})?(?![A-Za-z0-9])")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_DIGIT_RUN_RE = re.compile(rf"\d(?:{_S}?\d)*")


def _fold(text: str) -> str:
    """Lowercase and drop diacritics character by character, keeping every offset of `text`."""
    out = []
    for c in text:
        f = fold_diacritics(c).lower()
        out.append(f if len(f) == 1 else c)
    return "".join(out)


def _edge(term: str, before: bool) -> str:
    """Whole-token boundary, only where the term itself starts or ends with a word character."""
    c = term[0] if before else term[-1]
    if not re.match(r"\w", c):
        return ""
    return r"(?<!\w)" if before else r"(?!\w)"


def _term_re(term: str) -> re.Pattern[str] | None:
    words = _fold(term).split()
    if not words:
        return None
    body = r"\s+".join(map(re.escape, words))
    return re.compile(_edge(words[0], True) + body + _edge(words[-1], False))


def _declined(word: str) -> str:
    stems = {word}
    if word[-1] in _VOWELS and len(word) - 1 >= 3:
        stems.add(word[:-1])
    alts = "|".join(map(re.escape, sorted(stems, key=len, reverse=True)))
    return f"(?:{alts})(?:{'|'.join(_ENDINGS)})?"


def _name_re(name: str) -> re.Pattern[str] | None:
    words = _fold(name).split()
    if not words:
        return None
    return re.compile(r"(?<!\w)" + r"\s+".join(_declined(w) for w in words) + r"(?!\w)")


def _spans(folded: str, patterns: list[re.Pattern[str] | None]) -> list[tuple[int, int]]:
    return [m.span() for rx in patterns if rx for m in rx.finditer(folded)]


def _iban_candidates(text: str) -> list[_Candidate]:
    found = []
    for m in _IBAN_RE.finditer(text):
        s = m.group()
        if sum(c.isdigit() for c in s) < 12:
            continue  # words that happen to fit the letter-digit pattern
        # A trailing word can look like one more group: prefer the longest valid prefix at a separator.
        cuts = [len(s)] + [i for i in range(len(s) - 1, 14, -1) if s[i] in SEPARATORS]
        end = next((c for c in cuts if _iban_ok(s[:c])), None)
        valid = end is not None
        end = end if valid else len(s)
        found.append(_Candidate(Hit("iban", m.start(), m.start() + end, s[:end], valid), "iban"))
    return found


def _candidates(text: str, folded: str, persons: list[str]) -> list[_Candidate]:
    found = [_Candidate(Hit("email", m.start(), m.end(), m.group(), True), "email") for m in _EMAIL_RE.finditer(text)]
    found += _iban_candidates(text)
    for type_, rank, rx, check in _NUMBER_RULES:
        for m in rx.finditer(text):
            found.append(_Candidate(Hit(type_, m.start(), m.end(), m.group(), check(_digits(m.group()))), rank))
    for rx in _PHONE_RES:
        found += [_Candidate(Hit("phone", m.start(), m.end(), m.group(), True), "phone") for m in rx.finditer(text)]
    found += [_Candidate(Hit("person", a, b, text[a:b], True), "person")
              for a, b in _spans(folded, [_name_re(p) for p in persons])]
    return found


def _overlaps(a: Hit, b: Hit) -> bool:
    return a.start < b.end and b.start < a.end


def _select(text: str, candidates: list[_Candidate]) -> list[Hit]:
    candidates.sort(key=lambda c: (not c.hit.valid, _PRIORITY.index(c.rank), c.hit.start - c.hit.end, c.hit.start))
    chosen: list[Hit] = []
    for c in candidates:
        touching = [h for h in chosen if _overlaps(c.hit, h)]
        if not touching:
            chosen.append(Hit(**vars(c.hit)))
        elif c.hit.valid:  # all chosen hits are valid at this point: widen to the union, never leave a fragment
            keep = touching[0]
            keep.start = min([c.hit.start] + [h.start for h in touching])
            keep.end = max([c.hit.end] + [h.end for h in touching])
            keep.text = text[keep.start:keep.end]
            chosen = [h for h in chosen if h is keep or h not in touching]
    return chosen


def _unclassified(text: str, covered: list[tuple[int, int]]) -> list[Hit]:
    found = []
    for m in _DIGIT_RUN_RE.finditer(text):
        digits = [i for i in range(m.start(), m.end()) if text[i].isdigit()]
        if len(digits) >= 9 and not all(any(a <= i < b for a, b in covered) for i in digits):
            found.append(Hit(UNKNOWN, m.start(), m.end(), m.group(), False))
    return found


def detect(text: str, allow_terms: list[str], allow_persons: list[str], persons: list[str]) -> list[Hit]:
    folded = _fold(text)
    allowed_names = {" ".join(_fold(p).split()) for p in allow_persons}
    masked_persons = [p for p in persons if " ".join(_fold(p).split()) not in allowed_names]
    protected = _spans(folded, [_term_re(t) for t in allow_terms]) + _spans(folded, [_name_re(p) for p in allow_persons])
    # A candidate is protected only when it lies entirely inside an allowed span.
    candidates = [c for c in _candidates(text, folded, masked_persons)
                  if not any(a <= c.hit.start and c.hit.end <= b for a, b in protected)]
    chosen = _select(text, candidates)
    chosen += _unclassified(text, protected + [(h.start, h.end) for h in chosen])
    return sorted(chosen, key=lambda h: h.start)


def _listed_name(found: str, persons: list[str]) -> str:
    """The dictionary entry a (possibly declined) name was found by, so every form gets one pseudonym."""
    folded = _fold(found)
    return next((p for p in persons if (rx := _name_re(p)) and rx.fullmatch(folded)), found)


def anonymize_text(text: str, cfg, pmap) -> tuple[str, list[CheckResult]]:
    """Replace valid hits with pseudonyms; report invalid checksums and unclassified numbers as `unverified`."""
    d = cfg.privacy_dictionary
    hits = detect(text, d.get("allow_terms", []), d.get("allow_persons", []), d.get("persons", []))
    out = text
    for h in sorted((h for h in hits if h.valid), key=lambda h: h.start, reverse=True):
        value = _listed_name(h.text, d.get("persons", [])) if h.type == "person" else h.text
        out = out[:h.start] + pmap.pseudonym(h.type, value) + out[h.end:]
    counts = Counter(h.type for h in hits if h.valid)
    summary = ", ".join(f"{t} {counts[t]}" for t in TYPES if counts[t]) or "nothing found"
    results = [CheckResult("privacy.anonymize", CheckStatus.PASSED, f"masked {sum(counts.values())}: {summary}")]
    for h in hits:
        if h.valid:
            continue
        if h.type == UNKNOWN:
            results.append(CheckResult("privacy.unclassified-number", CheckStatus.UNVERIFIED,
                                       f"number of unknown type at offset {h.start} left unmasked; check it by hand"))
        else:
            results.append(CheckResult("privacy.checksum", CheckStatus.UNVERIFIED,
                                       f"{h.type}-shaped number with a wrong checksum at offset {h.start} left "
                                       "unmasked; check it by hand"))
    return out, results
