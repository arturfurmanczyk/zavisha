"""PII detection and rules-level anonymisation. All numbers are synthetic: check digits are computed here."""
import pytest

from zavisha_core.config import WorkshopConfig
from zavisha_core.pii import anonymize_text, detect
from zavisha_core.pseudonyms import PseudonymMap
from zavisha_core.results import CheckStatus


# --- synthetic number generators -------------------------------------------------------------

def pesel(base: str = "8507151234") -> str:
    s = sum(int(d) * w for d, w in zip(base, (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)))
    return base + str((10 - s % 10) % 10)


def nip(base: str = "526000123") -> str:
    while True:
        s = sum(int(d) * w for d, w in zip(base, (6, 5, 7, 2, 3, 4, 5, 6, 7))) % 11
        if s != 10:
            return base + str(s)
        base = str(int(base) + 1)


def regon(base: str) -> str:
    weights = (8, 9, 2, 3, 4, 5, 6, 7) if len(base) == 8 else (2, 4, 8, 5, 0, 9, 7, 3, 6, 1, 2, 4, 8)
    s = sum(int(d) * w for d, w in zip(base, weights)) % 11
    return base + str(0 if s == 10 else s)


def luhn_ok(number: str) -> bool:
    total = 0
    for i, d in enumerate(reversed(number)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def card(base: str = "411111111111111") -> str:
    return next(base + str(c) for c in range(10) if luhn_ok(base + str(c)))


def iban_pl(bban: str = "102000001234567890123456") -> str:
    check = 98 - int(bban + "252100") % 97
    return f"PL{check:02d}{bban}"


def spaced(s: str, n: int = 4) -> str:
    return " ".join(s[i:i + n] for i in range(0, len(s), n))


def broken(s: str) -> str:
    """Flip the last (check) digit."""
    return s[:-1] + str((int(s[-1]) + 1) % 10)


def types(hits, valid=True):
    return sorted(h.type for h in hits if h.valid is valid)


def run(text, **kw):
    return detect(text, kw.get("allow_terms", []), kw.get("allow_persons", []), kw.get("persons", []))


# --- detection ---------------------------------------------------------------------------------

def test_pesel_valid():
    hits = run(f"PESEL: {pesel()}.")
    assert types(hits) == ["pesel"] and hits[0].text == pesel()


def test_pesel_invalid():
    hits = run(f"PESEL: {broken(pesel())}")
    assert [(h.type, h.valid) for h in hits] == [("pesel", False)]


def test_nip_valid_plain_and_hyphenated():
    n = nip()
    hyph = f"{n[:3]}-{n[3:6]}-{n[6:8]}-{n[8:]}"
    assert types(run(f"NIP {n} and {hyph}")) == ["nip", "nip"]


def test_nip_invalid():
    hits = run(f"NIP {broken(nip())}")
    assert [(h.type, h.valid) for h in hits] == [("nip", False)]


def test_regon_valid_9_and_14():
    assert types(run(f"REGON {regon('12345678')}")) == ["regon"]
    r14 = regon("1234567851234")
    assert not luhn_ok(r14)  # not a card number by accident
    assert types(run(f"REGON {r14}")) == ["regon"]


def test_regon_invalid():
    r14 = broken(regon("1234567851234"))
    assert not luhn_ok(r14)
    hits = run(f"REGON {r14}")
    # 14 plain digits are also card-shaped; both sums fail, card ranks higher. Either way: reported, not masked.
    assert [(h.type, h.valid, h.text) for h in hits] == [("card", False, r14)]
    # A 9-digit run with a bad REGON sum cannot be told apart from a bare phone number: masked as phone.
    assert types(run(f"REGON {broken(regon('12345678'))}")) == ["phone"]


def test_iban_valid():
    hits = run(f"Konto {iban_pl()} dziękuję")
    assert types(hits) == ["iban"] and hits[0].text == iban_pl()


def test_iban_with_spaces():
    text = f"Konto: {spaced(iban_pl())}, dziękuję"
    hits = run(text)
    assert types(hits) == ["iban"] and hits[0].text == spaced(iban_pl())


def test_iban_invalid():
    hits = run(f"Konto: {spaced(broken(iban_pl('109000001234567890123456')))}")
    assert [(h.type, h.valid) for h in hits] == [("iban", False)]
    # An invalid IBAN does not shadow a valid inner card group; the uncovered rest is still reported.
    hits = run(f"Konto: {spaced(broken(iban_pl()))}")
    assert ("card", True) in [(h.type, h.valid) for h in hits]
    assert ("unknown", False) in [(h.type, h.valid) for h in hits]


def test_card_valid_with_separators():
    c = card()
    assert types(run(f"card {spaced(c)} and {'-'.join(spaced(c).split())}")) == ["card", "card"]


def test_card_invalid():
    hits = run(f"card {spaced(broken(card()))}")
    assert [(h.type, h.valid) for h in hits] == [("card", False)]


def test_phone_formats():
    text = "tel. +48 600 700 800, 600-700-800 albo 600700800"
    hits = run(text)
    assert types(hits) == ["phone"] * 3
    assert [h.text for h in hits] == ["+48 600 700 800", "600-700-800", "600700800"]


def test_digits_inside_longer_runs_are_not_matched():
    hits = run("order 6007008001234567890123456")
    assert [(h.type, h.valid, h.start) for h in hits] == [("unknown", False, 6)]


def test_email_polish_chars():
    hits = run("Pisz do zażółć.gęślą@example.pl lub jan@example.com.")
    assert [h.text for h in hits] == ["zażółć.gęślą@example.pl", "jan@example.com"]
    assert types(hits) == ["email", "email"]


def test_persons_whole_word_case_and_diacritics():
    hits = run("Spotkanie: Jan Wiśniewski, WISNIEWSKI i Wiśniewskiplus.", persons=["Jan Wiśniewski", "Wiśniewski"])
    assert [h.text for h in hits] == ["Jan Wiśniewski", "WISNIEWSKI"]
    assert types(hits) == ["person", "person"]


def test_allow_persons_not_masked():
    text = "Ewa Żółtowska i Adam Nowakowski"
    hits = run(text, persons=["Żółtowska", "Nowakowski"], allow_persons=["Zoltowska"])
    assert [h.text for h in hits] == ["Nowakowski"]


def test_allow_terms_never_masked():
    hits = run("Infolinia 600 700 800, mail biuro@example.com", allow_terms=["600 700 800", "BIURO@example.com"])
    assert hits == []


# --- anonymize_text ------------------------------------------------------------------------------

@pytest.fixture
def pmap(tmp_path):
    return PseudonymMap(tmp_path / "secrets")


def test_anonymize_masks_valid_hits(pmap):
    cfg = WorkshopConfig()
    cfg.privacy_dictionary["persons"].append("Wiśniewski")
    text = f"Pan Wiśniewski, tel. +48 600 700 800, PESEL {pesel()}, mail jan@example.com"
    out, results = anonymize_text(text, cfg, pmap)
    assert "Wiśniewski" not in out and "600 700 800" not in out and pesel() not in out
    assert "jan@example.com" not in out
    assert out.startswith("Pan ⟦person:") and "⟦phone:" in out and "⟦pesel:" in out and "⟦email:" in out
    assert [r.status for r in results] == [CheckStatus.PASSED]
    assert "email 1" in results[0].message and "phone 1" in results[0].message


def test_invalid_checksum_unverified_not_masked(pmap):
    bad_pesel, bad_nip = broken(pesel()), broken(nip())
    text = f"PESEL {bad_pesel}, NIP {bad_nip}, tel. 600-700-800"
    out, results = anonymize_text(text, WorkshopConfig(), pmap)
    assert bad_pesel in out and bad_nip in out and "600-700-800" not in out
    unverified = [r for r in results if r.status is CheckStatus.UNVERIFIED]
    assert [r.check_id for r in unverified] == ["privacy.checksum", "privacy.checksum"]
    assert "pesel" in unverified[0].message and f"offset {text.index(bad_pesel)}" in unverified[0].message
    assert "nip" in unverified[1].message and f"offset {text.index(bad_nip)}" in unverified[1].message
    assert all(bad_pesel not in r.message and bad_nip not in r.message for r in results)


def test_anonymize_same_value_same_pseudonym(pmap):
    out, _ = anonymize_text("600 700 800 i +48 600-700-800", WorkshopConfig(), pmap)
    first, second = out.split(" i ")
    assert first == second


# --- fix round 1 -----------------------------------------------------------------------------------

def test_allow_terms_protect_only_whole_spans():
    assert types(run("mail anna.nowak@example.pl", allow_terms=["Example"])) == ["email"]
    assert types(run("mail anna.nowak@client.pl", allow_persons=["Nowak"])) == ["email"]
    assert types(run("tel. +48 600 700 800", allow_terms=["48"])) == ["phone"]
    assert run("tel. +48 600 700 800", allow_terms=["+48 600 700 800"]) == []


@pytest.mark.parametrize("sep", ["\u00a0", "\u202f", "\u2013", "\t", "\u2011"])
def test_unicode_separators(sep):
    phone = sep.join(["600", "700", "800"])
    c = sep.join(spaced(card()).split())
    n = nip()
    nip_text = sep.join([n[:3], n[3:6], n[6:8], n[8:]])
    iban = sep.join(spaced(iban_pl()).split())
    hits = run(f"a {phone} b {c} c {nip_text} d {iban} e")
    assert [(h.type, h.valid) for h in hits] == [("phone", True), ("card", True), ("nip", True), ("iban", True)]


def test_newline_is_not_a_separator():
    assert run("600 700\n800 900 1") == []
    assert run("600 700\r\n800") == []


def test_account_number_without_country_code():
    digits = iban_pl()[2:]
    assert types(run(f"konto {digits}")) == ["iban"]
    two_four = digits[:2] + " " + spaced(digits[2:])
    hits = run(f"konto {two_four}.")
    assert types(hits) == ["iban"] and hits[0].text == two_four


def test_iban_lowercase_and_country_case_insensitive():
    assert types(run(f"iban {iban_pl().lower()}")) == ["iban"]
    assert types(run(f"iban pl{iban_pl()[2:]}")) == ["iban"]


def test_unclassified_long_numbers_reported():
    hits = run("ref 1234 5678 9012 and 12345678901234567890123")
    assert [(h.type, h.valid) for h in hits] == [("unknown", False), ("unknown", False)]
    assert run("ref 12345678") == []  # fewer than 9 digits


def test_invalid_iban_does_not_shadow_valid_nip():
    n = nip("526000124")
    assert n == "5260001246"
    hits = run(f"PL{n}")
    assert [(h.type, h.valid, h.text) for h in hits] == [("nip", True, n)]


def test_card_needs_real_grouping():
    assert types(run("2024-01-15 2024-02-15"), valid=True) == []
    assert "card" not in [h.type for h in run("2024-01-15 2024-02-15")]
    c = card("37828224631000")  # 15 digits, 4-6-5
    assert len(c) == 15
    assert types(run(f"amex {c[:4]} {c[4:10]} {c[10:]}")) == ["card"]


def test_pesel_then_phone_fully_masked(pmap):
    text = f"{pesel()} 600 106 800"
    out, results = anonymize_text(text, WorkshopConfig(), pmap)
    assert not any(ch.isdigit() for ch in out.replace("⟦", "").split("⟧")[-1])
    assert pesel() not in out and "600 106 800" not in out and "106" not in out
    assert [r.status for r in results] == [CheckStatus.PASSED]


def test_persons_declension():
    persons = ["Anna Kowalska", "Wiśniewski", "Jan"]
    text = "Pani Anny Kowalskiej, panu Wiśniewskiemu, z Wiśniewskim, Jana i Janowi."
    hits = run(text, persons=persons)
    assert [h.text for h in hits] == ["Anny Kowalskiej", "Wiśniewskiemu", "Wiśniewskim", "Jana", "Janowi"]
    assert run("Kowalskiej i Kowalską", allow_persons=["Kowalska"], persons=["Kowalska"]) == []
    assert run("ale Ala", persons=["Ala"])[0].text == "Ala"  # short stems keep the vowel


def test_landline_and_country_code_forms():
    text = "tel. 22 123 45 67, +48 22 123 45 67, (+48) 600 700 800, +48600700800, 48600700800"
    hits = run(text)
    assert [h.text for h in hits] == ["22 123 45 67", "+48 22 123 45 67", "(+48) 600 700 800", "+48600700800",
                                      "48600700800"]
    assert types(hits) == ["phone"] * 5


def test_plus_addressed_email_with_subdomains():
    hits = run("to: jan.k+faktury@mail.dzial.example.com.")
    assert [h.text for h in hits] == ["jan.k+faktury@mail.dzial.example.com"]


def test_crlf_kept_and_lines_not_joined(pmap):
    out, results = anonymize_text("600 700 800\r\n600 700 801\r\n", WorkshopConfig(), pmap)
    assert out.count("\r\n") == 2 and "600" not in out
    assert [r.status for r in results] == [CheckStatus.PASSED]


def test_country_code_forms_same_pseudonym(pmap):
    out, _ = anonymize_text("(+48) 600 700 800|+48600700800|48600700800|600–700–800", WorkshopConfig(), pmap)
    assert len(set(out.split("|"))) == 1


def test_declined_names_share_one_pseudonym(pmap):
    cfg = WorkshopConfig()
    cfg.privacy_dictionary["persons"].append("Anna Kowalska")
    out, _ = anonymize_text("Anna Kowalska|Anny Kowalskiej|Annie Kowalskiej", cfg, pmap)
    assert len(set(out.split("|"))) == 1 and out.startswith("⟦person:")
