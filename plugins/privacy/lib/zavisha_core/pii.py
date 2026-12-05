"""Rules-level PII detection (Polish identifiers, cards, e-mail, phone, listed persons) and masking.

Numbers with the right shape but a wrong checksum are reported (`valid=False`) and never masked, so a
human can check them. Overlapping candidates: valid before invalid, then type priority, then the longer
span; a valid candidate that overlaps an already chosen valid hit widens it to the union of both spans,
so no fragment is left. Digits that are part of a longer digit run are not matched; any run of 9 or more
digits not fully covered by a hit is reported as type `unknown` (`valid=False`), never masked. Invisible
characters (soft hyphen, zero-width) are ignored for matching. Each found name belongs to the dictionary
entry that explains it best (`persons` win ties); a form that may not be the name (lowercase changed stem or
short word, or one word of a multi-word entry seen alone) is reported as a possible person (`valid=False`),
never dropped.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from typing import Callable

from .results import CheckResult, CheckStatus
from .textutil import fold_diacritics

TYPES = ("pesel", "nip", "regon", "iban", "card", "email", "phone", "person", "org", "address")
UNKNOWN = "unknown"
# Lower index wins an overlap; REGON-14 and REGON-9 rank differently around NIP.
_PRIORITY = ("email", "iban", "card", "pesel", "regon14", "nip", "regon9", "phone", "person")
# One separator between digit groups: space, tab, no-break spaces, thin space, hyphen and dashes. Never a newline.
SEPARATORS = (" \t\N{NO-BREAK SPACE}\N{FIGURE SPACE}\N{THIN SPACE}\N{NARROW NO-BREAK SPACE}"
              "-\N{HYPHEN}\N{NON-BREAKING HYPHEN}\N{FIGURE DASH}\N{EN DASH}\N{EM DASH}\N{MINUS SIGN}")
_S = "[" + re.escape(SEPARATORS) + "]"
_SP = "[" + re.escape(SEPARATORS + ".") + "]"  # phones may also be written 600.700.800
# Invisible characters dropped before matching; offsets are mapped back to the original text.
IGNORABLE = ("\N{SOFT HYPHEN}\N{ZERO WIDTH SPACE}\N{ZERO WIDTH NON-JOINER}\N{ZERO WIDTH JOINER}"
             "\N{WORD JOINER}\N{ZERO WIDTH NO-BREAK SPACE}")
# Polish declension endings (diacritics folded) tolerated after a listed name or its stem.
_ENDINGS = ("owie", "owi", "ami", "ach", "ego", "emu", "iej", "iem", "ej", "em", "ie", "ow", "om", "im", "ym",
            "a", "y", "i", "e", "u")
_LONG_WORD = 5  # a listed word this long is masked with regular endings even in lowercase
_FEMININE_ENDINGS = ("y", "i", "ie", "iej", "ej", "e", "o", "om", "ami", "ach")  # after dropping the final -a
_VOWELS = "aeiouy"
# Stem alternations before -e (folded): Agnieszka -> Agnieszce, Olga -> Oldze, Marta -> Marcie,
# Magda -> Magdzie, Barbara -> Barbarze, Piotr -> Piotrze. (Michal -> Michale needs none: l is folded.)
_ALTERNATIONS = (("ka", "c"), ("ga", "dz"), ("ta", "ci"), ("da", "dzi"), ("ra", "rz"), ("r", "rz"))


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
_CC = rf"(?:\(?(?:\+|00)48\)?{_SP}?|48{_SP})"  # +48, (+48), 0048, '48 ' before the number
_NUMBER_RULES = (
    ("pesel", "pesel", _NB + r"\d{11}" + _NA, _pesel_ok),
    ("nip", "nip", _NB + rf"(?:\d{{10}}|\d{{3}}{_S}\d{{3}}{_S}\d{{2}}{_S}\d{{2}}|\d{{3}}{_S}\d{{2}}{_S}\d{{2}}{_S}\d{{3}})"
     + _NA, _nip_ok),
    ("regon", "regon9", _NB + r"\d{9}" + _NA, _regon_ok),
    ("regon", "regon14", _NB + r"\d{14}" + _NA, _regon_ok),
    # no card issuer number starts with 0 (keeps 0048... phone numbers out)
    ("card", "card", _NB + rf"(?!0)(?:\d{{13,19}}|\d{{4}}(?:{_S}\d{{4}}){{3}}(?:{_S}\d{{1,3}})?"
     rf"|\d{{4}}{_S}\d{{6}}{_S}\d{{4,5}})" + _NA, _luhn_ok),
    ("iban", "iban", _NB + rf"(?:\d{{26}}|\d{{2}}(?:{_S}\d{{4}}){{6}}|\d{{4}}(?:{_S}\d{{4}}){{5}}{_S}\d{{2}})" + _NA,
     _pl_account_ok),
)
_NUMBER_RULES = tuple((t, r, re.compile(rx), check) for t, r, rx, check in _NUMBER_RULES)
# landline: area code (optionally 0-prefixed, in round or square brackets or followed by '/') and a 7-digit local number
_AREA = rf"(?:[(\[]0?{_SP}?\d{{2}}[)\]]{_SP}?|0?\d{{2}}(?:{_SP}|/))"
_LOCAL = rf"(?:\d{{3}}{_SP}\d{{2}}{_SP}\d{{2}}|\d{{3}}{_SP}\d{{4}}|\d{{2}}{_SP}\d{{3}}{_SP}\d{{2}}|\d{{7}})"
_PHONE_RES = (
    re.compile(r"(?<![\d+(])" + rf"{_CC}?\d{{3}}{_SP}?\d{{3}}{_SP}?\d{{3}}" + _NA),  # mobile 3-3-3
    re.compile(r"(?<![\d+(])" + rf"{_CC}?{_AREA}{_LOCAL}" + _NA),
    re.compile(_NB + r"48\d{9}" + _NA),  # country code without '+'
)
_IBAN_RE = re.compile(rf"(?<![A-Za-z0-9])[A-Za-z]{{2}}\d{{2}}(?:{_S}?[A-Za-z0-9]{{4}}){{2,7}}"
                      rf"(?:{_S}?[A-Za-z0-9]{{1,3}})?(?![A-Za-z0-9])")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# safety net: digits joined by up to 3 separators, dots, round or square brackets or slashes
_DIGIT_RUN_RE = re.compile(r"\d(?:[" + re.escape(SEPARATORS + ".()[]/") + r"]{0,3}\d)*")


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


def _word_forms(word: str) -> dict[str, int]:
    """Accepted forms of one folded name word -> score: 0 as listed, 1 listed + ending, 2 changed stem."""
    forms: dict[str, int] = {word: 0}

    def add(form: str, score: int) -> None:
        forms[form] = min(score, forms.get(form, score))

    last = word[-1]
    if last == "i":  # adjectival masculine: Kowalski -> Kowalskiego, Kowalskiemu, Kowalskim
        for e in ("ego", "emu", "m"):
            add(word + e, 1)
    elif last == "y":  # Bialy -> Bialego, Bialemu, Bialym
        add(word + "m", 1)
        for e in ("ego", "emu"):
            add(word[:-1] + e, 1)
    elif last == "a":  # Kowalska -> Kowalskiej, Anna -> Anny, Ewa -> Ewie; never the bare stem
        for e in _FEMININE_ENDINGS:
            add(word[:-1] + e, 1)
    elif last in _VOWELS:
        for e in _ENDINGS:
            add(word + e, 1)
        if len(word) > 3:
            for e in _ENDINGS:
                add(word[:-1] + e, 2)
    else:  # consonant: Nowak -> Nowaka, Nowakiem, Nowakowi, Nowakowa
        for e in _ENDINGS + ("owa", "owej"):
            add(word + e, 1)
        if len(word) >= 4 and word[-2] == "e":  # fleeting e: Marek -> Marka, Pawel -> Pawla
            for e in _ENDINGS:
                add(word[:-2] + last + e, 2)
    for tail, repl in _ALTERNATIONS:
        if word.endswith(tail) and len(word) > len(tail):  # also 1-letter stems: Ida -> Idzie, Aga -> Adze
            add(word[:-len(tail)] + repl + "e", 2)
    if word.endswith("ia") and len(word) > 3:
        add(word[:-1], 2)  # Ania -> Ani
    if word.endswith("ja") and len(word) > 3:
        add(word[:-2] + "i", 2)  # Maja -> Mai
    return forms


@dataclass
class _NameMatcher:
    name: str
    regex: re.Pattern[str]
    words: list[str]
    forms: list[dict[str, int]]

    def evaluate(self, text: str, m: re.Match[str]) -> tuple[int, bool]:
        """(score, maskable). Every word of a multi-word entry matched, an exact form, or a regular ending on a
        word of 5+ letters is masked in any case; a changed stem or a short word must start with a capital."""
        total, maskable = 0, True
        for i, (word, table) in enumerate(zip(self.words, self.forms), start=1):
            score = table[m.group(i)]
            total += score
            if len(self.words) > 1 or score == 0 or (score == 1 and len(word) >= _LONG_WORD):
                continue
            if not text[m.start(i)].isupper():
                maskable = False
        return total, maskable


def _name_matcher(name: str) -> _NameMatcher | None:
    words = _fold(name).split()
    if not words:
        return None
    forms = [_word_forms(w) for w in words]
    groups = ["(" + "|".join(map(re.escape, sorted(f, key=len, reverse=True))) + ")" for f in forms]
    return _NameMatcher(name, re.compile(r"(?<!\w)" + r"\s+".join(groups) + r"(?!\w)"), words, forms)


def _best_entry(text: str, folded: str, span: tuple[int, int], entries: list[tuple[str, bool]]):
    """(score, allowed, name, maskable) of the entry that explains `span` best; `persons` wins ties."""
    best = None
    for name, allowed in entries:
        matcher = _name_matcher(name)
        m = matcher.regex.fullmatch(folded, *span) if matcher else None
        if m:
            score, maskable = matcher.evaluate(text, m)
            if best is None or (score, allowed) < best[:2]:
                best = (score, allowed, name, maskable)
    return best


def _person_spans(text: str, folded: str, persons: list[str], allow_persons: list[str]):
    """Person spans with `valid` (masked) or not (reported as possible persons), and spans protected because
    an allowed entry explains them best."""
    allowed = {" ".join(_fold(p).split()) for p in allow_persons}
    # The same name in both lists is allowed; different names compete by how well they fit (persons win ties).
    entries = [(p, False) for p in persons if " ".join(_fold(p).split()) not in allowed]
    entries += [(p, True) for p in allow_persons]
    spans: set[tuple[int, int]] = set()
    for name, _ in entries:
        matcher = _name_matcher(name)
        if matcher:
            spans |= {m.span() for m in matcher.regex.finditer(folded)}
    found, protected = [], []
    for span in sorted(spans):
        best = _best_entry(text, folded, span, entries)
        if best and best[1]:
            protected.append(span)
        elif best:
            found.append((span, best[3]))
    # One word of a multi-word entry seen alone (`Nowakiem` for `Jan Nowak`) is reported, not masked: masking
    # it would mask a common first name everywhere. A word listed on its own is masked by its own entry.
    taken = [s for s, _ in found] + protected
    for name, allowed in entries:
        words = name.split()
        if allowed or len(words) < 2:
            continue
        for word in words:
            matcher = _name_matcher(word)
            for m in matcher.regex.finditer(folded) if matcher else ():
                if not any(_overlap(m.span(), s) for s in taken):
                    found.append((m.span(), False))
                    taken.append(m.span())
    return found, protected


def _overlap(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] < b[1] and b[0] < a[1]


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


def _candidates(text: str, persons: list[tuple[tuple[int, int], bool]]) -> list[_Candidate]:
    found = [_Candidate(Hit("email", m.start(), m.end(), m.group(), True), "email") for m in _EMAIL_RE.finditer(text)]
    found += _iban_candidates(text)
    for type_, rank, rx, check in _NUMBER_RULES:
        for m in rx.finditer(text):
            found.append(_Candidate(Hit(type_, m.start(), m.end(), m.group(), check(_digits(m.group()))), rank))
    for rx in _PHONE_RES:
        found += [_Candidate(Hit("phone", m.start(), m.end(), m.group(), True), "phone") for m in rx.finditer(text)]
    found += [_Candidate(Hit("person", a, b, text[a:b], valid), "person") for (a, b), valid in persons]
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
    keep = [i for i, c in enumerate(text) if c not in IGNORABLE]
    hits = _detect_clean("".join(text[i] for i in keep), allow_terms, allow_persons, persons)
    if len(keep) == len(text):
        return hits
    mapped = []
    for h in hits:  # back to offsets of the original text
        a, b = keep[h.start], keep[h.end - 1] + 1
        mapped.append(Hit(h.type, a, b, text[a:b], h.valid))
    return mapped


def _detect_clean(text: str, allow_terms: list[str], allow_persons: list[str], persons: list[str]) -> list[Hit]:
    folded = _fold(text)
    person_spans, protected = _person_spans(text, folded, persons, allow_persons)
    protected += _spans(folded, [_term_re(t) for t in allow_terms])
    # A candidate is protected only when it lies entirely inside an allowed span.
    candidates = [c for c in _candidates(text, person_spans)
                  if not any(a <= c.hit.start and c.hit.end <= b for a, b in protected)]
    chosen = _select(text, candidates)
    chosen += _unclassified(text, protected + [(h.start, h.end) for h in chosen])
    return sorted(chosen, key=lambda h: h.start)


def _listed_name(found: str, persons: list[str]) -> str:
    """The entry that explains a (possibly declined) name best (exact form first): one pseudonym per entry."""
    clean = "".join(c for c in found if c not in IGNORABLE)
    best = _best_entry(clean, _fold(clean), (0, len(clean)), [(p, False) for p in persons])
    return best[2] if best else found


NER_TYPES = ("person", "org", "address")


def _ner_allowed(label: str, surface: str, allow_terms: list[str], allow_persons: list[str]) -> bool:
    """`allow_terms` frees only organisations and `allow_persons` only persons (whole span, diacritics folded)."""
    folded = _fold("".join(c for c in surface if c not in IGNORABLE)).strip()
    if label == "org":
        return any(rx.fullmatch(folded) for rx in (_term_re(t) for t in allow_terms) if rx)
    if label == "person":
        return any(m.regex.fullmatch(folded) for m in (_name_matcher(p) for p in allow_persons) if m)
    return False


def _free_parts(start: int, end: int, blockers: list[Hit]) -> list[tuple[int, int]]:
    """The parts of [start, end) that no rule hit covers."""
    parts, cursor = [], start
    for b in sorted((h for h in blockers if h.start < end and start < h.end), key=lambda h: h.start):
        if b.start > cursor:
            parts.append((cursor, b.start))
        cursor = max(cursor, b.end)
    if cursor < end:
        parts.append((cursor, end))
    return parts


def merge_ner(text: str, hits: list[Hit], spans, allow_terms: list[str], allow_persons: list[str]) -> list[Hit]:
    """Rule hits plus NER hits (valid, masked). A valid rule hit always wins an overlap: an NER span keeps only
    the parts it does not cover. Rule hits that mask nothing (`valid=False`: possible persons, wrong checksums,
    unclassified numbers) do not block NER; one that an NER hit covers entirely is dropped, as it is masked now.
    Overlapping NER spans: the better-scored span keeps the overlap and the other keeps only its uncovered
    parts, so no character of any span stays in clear text. `spans` hold `start`, `end`, `label` (person, org,
    address) and `score` on the whole text."""
    blockers = [h for h in hits if h.valid]
    taken: list[Hit] = []  # accepted NER hits
    for sp in sorted(spans, key=lambda s: (-getattr(s, "score", 0.0), -(s.end - s.start), s.start)):
        if sp.label not in NER_TYPES or not 0 <= sp.start < sp.end <= len(text):
            continue
        if _ner_allowed(sp.label, text[sp.start:sp.end], allow_terms, allow_persons):
            continue
        for a, b in _free_parts(sp.start, sp.end, blockers + taken):
            while a < b and text[a].isspace():
                a += 1
            while b > a and text[b - 1].isspace():
                b -= 1
            if a < b:
                taken.append(Hit(sp.label, a, b, text[a:b], True))
    kept = [h for h in hits if h.valid or not any(t.start <= h.start and h.end <= t.end for t in taken)]
    return sorted(kept + taken, key=lambda h: h.start)


def anonymize_text(text: str, cfg, pmap, ner: Callable | None = None) -> tuple[str, list[CheckResult]]:
    """Replace valid hits with pseudonyms; report invalid checksums and unclassified numbers as `unverified`.

    With `ner` (`text -> spans`) its person, org and address spans are masked as well; rule hits win overlaps
    and the rules run exactly as without `ner`. A `NerUnavailable` from `ner` propagates (nothing is returned)."""
    d = cfg.privacy_dictionary
    hits = detect(text, d.get("allow_terms", []), d.get("allow_persons", []), d.get("persons", []))
    ner_hits: list[Hit] = []
    if ner is not None:
        merged = merge_ner(text, hits, ner(text), d.get("allow_terms", []), d.get("allow_persons", []))
        ner_hits = [h for h in merged if h.type in NER_TYPES and h.valid and not any(h is r for r in hits)]
        hits = merged
    out = text
    for h in sorted((h for h in hits if h.valid), key=lambda h: h.start, reverse=True):
        value = _listed_name(h.text, d.get("persons", [])) if h.type == "person" else h.text
        out = out[:h.start] + pmap.pseudonym(h.type, value) + out[h.end:]
    counts = Counter(h.type for h in hits if h.valid)
    summary = ", ".join(f"{t} {counts[t]}" for t in TYPES if counts[t]) or "nothing found"
    results = [CheckResult("privacy.anonymize", CheckStatus.PASSED, f"masked {sum(counts.values())}: {summary}")]
    if ner is not None:
        by_type = Counter(h.type for h in ner_hits)
        detail = ", ".join(f"{t} {by_type[t]}" for t in NER_TYPES if by_type[t]) or "nothing found"
        results.append(CheckResult("privacy.ner", CheckStatus.PASSED,
                                   f"NER masked {len(ner_hits)}: {detail}; quality on Polish is unverified and "
                                   "regex rules stay in force"))
    possible: dict[str, list[int]] = {}  # one row per word form, never the form itself
    for h in hits:
        if not h.valid and h.type == "person":
            possible.setdefault(_fold(h.text), []).append(h.start)
    for offsets in possible.values():
        where = (f"at offset {offsets[0]}" if len(offsets) == 1
                 else f"{len(offsets)} times at offsets {', '.join(map(str, offsets))}")
        results.append(CheckResult("privacy.possible-person", CheckStatus.UNVERIFIED,
                                   f"person-like word form {where} left unmasked (lowercase or short form of a "
                                   "listed name, or one word of a multi-word name); check it by hand"))
    for h in hits:
        if h.valid or h.type == "person":
            continue
        if h.type == UNKNOWN:
            results.append(CheckResult("privacy.unclassified-number", CheckStatus.UNVERIFIED,
                                       f"number of unknown type at offset {h.start} left unmasked; check it by hand"))
        else:
            results.append(CheckResult("privacy.checksum", CheckStatus.UNVERIFIED,
                                       f"{h.type}-shaped number with a wrong checksum at offset {h.start} left "
                                       "unmasked; check it by hand"))
    return out, results
