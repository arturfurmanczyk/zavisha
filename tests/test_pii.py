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
    # a short name: the capitalised form is masked, the lowercase word is only reported
    assert [(h.text, h.valid) for h in run("ale Ala", persons=["Ala"])] == [("ale", False), ("Ala", True)]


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
    out, _ = anonymize_text("(+48) 600 700 800|+48600700800|48600700800|600\N{EN DASH}700\N{EN DASH}800", WorkshopConfig(), pmap)
    assert len(set(out.split("|"))) == 1


def test_declined_names_share_one_pseudonym(pmap):
    cfg = WorkshopConfig()
    cfg.privacy_dictionary["persons"].append("Anna Kowalska")
    out, _ = anonymize_text("Anna Kowalska|Anny Kowalskiej|Annie Kowalskiej", cfg, pmap)
    assert len(set(out.split("|"))) == 1 and out.startswith("⟦person:")


# --- fix round 2 -----------------------------------------------------------------------------------

def texts(hits, type_="person"):
    return [h.text for h in hits if h.type == type_]


@pytest.mark.parametrize("text, allow, persons, masked", [
    ("Spotkanie: Kowalski i Kowalska", ["Kowalska"], ["Kowalski"], ["Kowalski"]),
    ("Spotkanie: Kowalski i Kowalska", ["Kowalski"], ["Kowalska"], ["Kowalska"]),
    ("Kamil zatwierdził", ["Kamila"], ["Kamil"], ["Kamil"]),
    ("Jana Nowak zatwierdziła", ["Jan Nowak"], ["Jana Nowak"], ["Jana Nowak"]),
])
def test_allowed_person_does_not_hide_other_listed_person(text, allow, persons, masked):
    assert texts(run(text, allow_persons=allow, persons=persons)) == masked


def test_allowed_person_still_protects_its_own_forms():
    assert run("Kowalskiej nie ma", allow_persons=["Kowalska"], persons=["Kowalski"]) == []


@pytest.mark.parametrize("text, name", [
    ("z Nowakiem", "Nowak"), ("z Kowalczykiem", "Kowalczyk"), ("z Janem Nowakiem", "Jan Nowak"),
    ("do Marka", "Marek"), ("z Markiem", "Marek"), ("od Pawła", "Paweł"), ("o Marcie", "Marta"),
    ("o Agnieszce", "Agnieszka"), ("o Oldze", "Olga"), ("o Piotrze", "Piotr"), ("o Michale", "Michał"),
    ("o Barbarze", "Barbara"), ("od Ani", "Ania"), ("od Mai", "Maja"), ("od Poli", "Pola"),
])
def test_declension_alternations(text, name):
    assert texts(run(text, persons=[name])) == [text.split(" ", 1)[1]]


@pytest.mark.parametrize("text, name, reported", [
    ("nie ma ani jednego", "Ania", ["ani"]), ("w maj", "Maja", []), ("w maju", "Maja", []),
    ("pole", "Pola", ["pole"]), ("len", "Lena", []),
])
def test_declension_does_not_over_mask_common_words(text, name, reported):
    """Lowercase changed or short forms are never masked; they are reported as possible persons instead."""
    hits = run(text, persons=[name])
    assert [(h.type, h.valid, h.text) for h in hits] == [("person", False, r) for r in reported]


@pytest.mark.parametrize("text", ["(22) 123 45 67", "+48 (22) 123 45 67", "(022) 123 45 67", "22.123.45.67",
                                  "600.700.800"])
def test_parenthesised_area_codes_and_dots(text):
    hits = run(f"tel. {text}, dzięki")
    assert [(h.type, h.text) for h in hits] == [("phone", text)]


@pytest.mark.parametrize("sep", ["\N{EM DASH}", "\N{FIGURE DASH}", "\N{MINUS SIGN}"])
def test_more_dash_separators(sep):
    assert texts(run(f"tel {sep.join(['600', '700', '800'])}."), "phone") == [sep.join(["600", "700", "800"])]


@pytest.mark.parametrize("ign", ["\N{SOFT HYPHEN}", "\N{ZERO WIDTH SPACE}", "\N{ZERO WIDTH NON-JOINER}", "\N{ZERO WIDTH JOINER}", "\N{WORD JOINER}", "\N{ZERO WIDTH NO-BREAK SPACE}"])
def test_ignorable_characters_inside_numbers(ign, pmap):
    phone = ign.join(["600", "700", "800"])
    p = pesel()
    text = f"tel {phone}, PESEL {p[:6]}{ign}{p[6:]}, x"
    hits = run(text)
    assert [(h.type, h.valid, h.text) for h in hits] == [("phone", True, phone), ("pesel", True, f"{p[:6]}{ign}{p[6:]}")]
    out, results = anonymize_text(text, WorkshopConfig(), pmap)
    assert out.startswith("tel ⟦phone:") and out.endswith(", x") and not any(c.isdigit() for c in out.replace("⟧", "|").split("|")[-1])
    assert [r.status for r in results] == [CheckStatus.PASSED]


def test_safety_net_sees_through_ignorables_and_new_dashes():
    hits = run("ref 1234\N{ZERO WIDTH SPACE}5678\N{EM DASH}9012 end")
    assert [(h.type, h.valid) for h in hits] == [("unknown", False)]


def test_male_and_female_forms_get_own_pseudonyms(pmap):
    cfg = WorkshopConfig()
    cfg.privacy_dictionary["persons"] += ["Kowalska", "Kowalski"]
    out, _ = anonymize_text("Kowalski|Kowalska|Kowalskiego|Kowalskiej", cfg, pmap)
    he, she, he2, she2 = out.split("|")
    assert he != she and he == he2 and she == she2


@pytest.mark.parametrize("text", ["0048 600 700 800", "0048600700800", "48 600 700 800", "(0048) 600 700 800"])
def test_country_code_without_plus(text):
    assert [(h.type, h.text) for h in run(f"tel {text}.")] == [("phone", text)]


def test_account_number_grouped_in_fours_from_start():
    digits = iban_pl()[2:]
    text = spaced(digits)  # 4-4-4-4-4-4-2
    assert [(h.type, h.valid, h.text) for h in run(f"konto {text}.")] == [("iban", True, text)]


# --- fix round 3 -----------------------------------------------------------------------------------

@pytest.mark.parametrize("text, persons, expected", [
    ("rozmawiałem z nowakiem", ["Nowak"], [("nowakiem", True)]),
    ("od kowalskiego", ["Kowalski"], [("kowalskiego", True)]),
    ("pisałem do kowalskiej", ["Kowalska"], [("kowalskiej", True)]),
    ("z piotrem", ["Piotr"], [("piotrem", True)]),
    ("z markiem", ["Marek"], [("markiem", False)]),
    ("marka nie było", ["Marek"], [("marka", False)]),
    ("dzięki Agnieszce kowalskiej", ["Agnieszka Kowalska"], [("Agnieszce kowalskiej", True)]),
    ("dzięki agnieszce Kowalskiej", ["Agnieszka Kowalska"], [("agnieszce Kowalskiej", True)]),
    ("spotkanie z agnieszką kowalską", ["Agnieszka Kowalska"], [("agnieszką kowalską", True)]),
    ("Z NOWAKIEM", ["Nowak"], [("NOWAKIEM", True)]),
    ("dzwonił nowak", ["Nowak"], [("nowak", True)]),
])
def test_lowercase_declined_names_never_pass_silently(text, persons, expected):
    hits = run(text, persons=persons)
    assert [(h.text, h.valid) for h in hits] == expected and all(h.type == "person" for h in hits)


def test_possible_person_is_reported_without_text(pmap):
    cfg = WorkshopConfig()
    cfg.privacy_dictionary["persons"].append("Marek")
    text = "rozmawiałem z markiem"
    out, results = anonymize_text(text, cfg, pmap)
    assert out == text
    unverified = [r for r in results if r.status is CheckStatus.UNVERIFIED]
    assert [r.check_id for r in unverified] == ["privacy.possible-person"]
    assert f"offset {text.index('markiem')}" in unverified[0].message and "mark" not in unverified[0].message.lower()


def test_short_feminine_names_and_owa():
    assert [(h.text, h.valid) for h in run("u Ewy, o Ewie, widzę Ewę", persons=["Ewa"])] == [
        ("Ewy", True), ("Ewie", True), ("Ewę", True)]
    assert [(h.text, h.valid) for h in run("u Oli i Ali", persons=["Ola", "Ala"])] == [("Oli", True), ("Ali", True)]
    assert [(h.text, h.valid) for h in run("pani Nowakowa i Nowakowej", persons=["Nowak"])] == [
        ("Nowakowa", True), ("Nowakowej", True)]


@pytest.mark.parametrize("text", [
    "(22) 1234567", "(22)1234567", "+48 (22) 1234567", "(022) 1234567", "(0-22) 123 45 67", "(22) 123.45.67",
    "(22) 123 4567", "(+48) 600700800", "(+48)600 700 800", "(22) 12 345 67", "(12) 345-67-89", "22/123 45 67",
])
def test_more_landline_shapes(text):
    assert [(h.type, h.valid, h.text) for h in run(f"tel. {text} wew. 1")] == [("phone", True, text)]


def test_safety_net_bridges_parentheses_and_slashes():
    hits = run("nr (123) 456/789 x")
    assert [(h.type, h.valid, h.text) for h in hits] == [("unknown", False, "123) 456/789")]


def test_account_number_after_country_in_parentheses():
    digits = iban_pl()[2:]
    text = digits[:2] + " " + spaced(digits[2:])
    assert [(h.type, h.valid) for h in run(f"konto (PL) {text}")] == [("iban", True)]


# --- fix round 4 -----------------------------------------------------------------------------------

@pytest.mark.parametrize("text, name", [("o Idzie", "Ida"), ("o Adzie", "Ada"), ("o Adze", "Aga")])
def test_locatives_of_three_letter_da_ga_names(text, name):
    assert [(h.text, h.valid) for h in run(text, persons=[name])] == [(text[2:], True)]


def test_lowercase_locative_of_short_name_is_reported():
    assert [(h.text, h.valid) for h in run("to idzie dobrze", persons=["Ida"])] == [("idzie", False)]


@pytest.mark.parametrize("text, name", [("u nowaka", "Nowak"), ("nowakowi", "Nowak"), ("z nowakiem", "Nowak"),
                                        ("u kowala", "Kowal")])
def test_five_letter_names_with_regular_endings_masked_in_lowercase(text, name):
    form = text.split()[-1]
    assert [(h.type, h.text, h.valid) for h in run(text, persons=[name])] == [("person", form, True)]


@pytest.mark.parametrize("text, part", [("rozmawiałem z Nowakiem", "Nowakiem"), ("dzwonił nowak", "nowak"),
                                        ("u Jana w biurze", "Jana")])
def test_single_word_of_multi_word_entry_is_reported(text, part):
    assert [(h.type, h.text, h.valid) for h in run(text, persons=["Jan Nowak"])] == [("person", part, False)]


def test_multi_word_entry_matched_whole_is_one_masked_hit():
    assert [(h.text, h.valid) for h in run("u Jana Nowaka", persons=["Jan Nowak"])] == [("Jana Nowaka", True)]


def test_single_word_listed_on_its_own_is_masked():
    assert [(h.text, h.valid) for h in run("z Nowakiem", persons=["Jan Nowak", "Nowak"])] == [("Nowakiem", True)]


def test_single_word_report_is_a_possible_person(pmap):
    cfg = WorkshopConfig()
    cfg.privacy_dictionary["persons"].append("Jan Nowak")
    text = "rozmawiałem z Nowakiem"
    out, results = anonymize_text(text, cfg, pmap)
    assert out == text
    assert [r.check_id for r in results if r.status is CheckStatus.UNVERIFIED] == ["privacy.possible-person"]


def test_possible_persons_of_one_form_merged_into_one_row(pmap):
    cfg = WorkshopConfig()
    cfg.privacy_dictionary["persons"].append("Marek")
    text = "z markiem, potem z markiem"
    _, results = anonymize_text(text, cfg, pmap)
    rows = [r for r in results if r.check_id == "privacy.possible-person"]
    assert len(rows) == 1
    assert "2 times" in rows[0].message and f"{text.index('markiem')}, {text.rindex('markiem')}" in rows[0].message


def test_square_bracket_area_code():
    assert [(h.type, h.valid, h.text) for h in run("tel. [22] 123 45 67 wew. 1")] == [("phone", True, "[22] 123 45 67")]


def test_safety_net_bridges_square_brackets():
    assert [(h.type, h.valid, h.text) for h in run("nr [123] 456/789 x")] == [("unknown", False, "123] 456/789")]


def test_trunk_zero_after_country_code_shares_pseudonym(pmap):
    out, _ = anonymize_text("22 123 45 67|+48 022 123 45 67|+48 (022) 123 45 67|0048 022 123 45 67",
                            WorkshopConfig(), pmap)
    assert len(set(out.split("|"))) == 1 and out.startswith("⟦phone:")


@pytest.mark.parametrize("text, phone", [
    ("[600 700 800]", "600 700 800"),
    ("[22 123 45 67]", "22 123 45 67"),
    ("[600-700-800]", "600-700-800"),
    ("tel.[600700800]", "600700800"),
    ("[+48 600 700 800]", "+48 600 700 800"),
    ("[48 600 700 800]", "48 600 700 800"),
])
def test_bracketed_phone_is_masked(pmap, text, phone):
    assert [(h.type, h.valid, h.text) for h in run(text)] == [("phone", True, phone)]
    out, results = anonymize_text(text, WorkshopConfig(), pmap)
    assert phone not in out and "⟦phone:" in out
    assert not [r for r in results if r.status is CheckStatus.UNVERIFIED]


def test_markdown_phone_link_is_masked(pmap):
    text = "[600 700 800](tel:+48600700800)"
    hits = run(text)
    assert hits and all(h.type == "phone" and h.valid for h in hits)
    out, results = anonymize_text(text, WorkshopConfig(), pmap)
    assert "600 700 800" not in out and "48600700800" not in out and out.count("⟦phone:") == 2
    assert not [r for r in results if r.status is CheckStatus.UNVERIFIED]


@pytest.mark.parametrize("text, phone", [
    ("[22] 123 45 67", "[22] 123 45 67"),
    ("[022] 123 45 67", "[022] 123 45 67"),
    ("+48 [22] 123 45 67", "+48 [22] 123 45 67"),
    ("[22]1234567", "[22]1234567"),
])
def test_square_bracket_area_code_still_masked(pmap, text, phone):
    assert [(h.type, h.valid, h.text) for h in run(text)] == [("phone", True, phone)]
    out, results = anonymize_text(text, WorkshopConfig(), pmap)
    assert phone not in out and not [r for r in results if r.status is CheckStatus.UNVERIFIED]


# --- NER spans (a fake NER; the real model is never loaded here) ---------------------------------------------

from zavisha_core.ner import Span  # noqa: E402


def fake_ner(text, *surfaces):
    """A NER that marks every occurrence of the given (surface, label) pairs."""
    def ner(_text):
        spans = []
        for surface, label in surfaces:
            at = text.find(surface)
            while at != -1:
                spans.append(Span(at, at + len(surface), label, 0.9))
                at = text.find(surface, at + 1)
        return spans
    return ner


def test_ner_spans_pseudonymised(pmap):
    text = "Zoe Example met Example Corp at 5 Sample Street, Testville."
    ner = fake_ner(text, ("Zoe Example", "person"), ("Example Corp", "org"), ("5 Sample Street, Testville", "address"))
    out, results = anonymize_text(text, WorkshopConfig(), pmap, ner=ner)
    assert "Zoe" not in out and "Example Corp" not in out and "Sample Street" not in out
    assert "⟦person:" in out and "⟦org:" in out and "⟦address:" in out
    assert [r.check_id for r in results] == ["privacy.anonymize", "privacy.ner"]
    assert "org 1" in results[0].message and "Polish" in results[1].message and "NER masked 3" in results[1].message
    again, _ = anonymize_text(text, WorkshopConfig(), pmap, ner=ner)
    assert again == out  # stable pseudonyms


def test_rule_wins_on_overlap(pmap):
    num = pesel()
    text = f"Contact Zoe Example zoe@example.com PESEL {num}"
    # the NER wrongly labels e-mail and number as part of a person / address span
    ner = fake_ner(text, ("Zoe Example zoe@example.com", "person"), (f"PESEL {num}", "address"))
    out, _ = anonymize_text(text, WorkshopConfig(), pmap, ner=ner)
    assert "⟦email:" in out and "⟦pesel:" in out  # the rules masked the identifiers
    assert "zoe@example.com" not in out and num not in out and "Zoe Example" not in out  # no fragment left
    assert out.count("⟦pesel:") == 1 and out.count("⟦email:") == 1 and "⟦person:" in out
    assert "⟦address:" in out  # the label word left over after the rule hit


def test_allow_terms_only_orgs(pmap):
    cfg = WorkshopConfig()
    cfg.privacy_dictionary["allow_terms"].append("Example Corp")
    text = "Example Corp and Person Example"
    ner = fake_ner(text, ("Example Corp", "org"), ("Person Example", "person"))
    out, _ = anonymize_text(text, cfg, pmap, ner=ner)
    assert out.startswith("Example Corp and ⟦person:")
    text2 = "Example Corp"  # the same text labelled as a person is not freed by allow_terms
    out2, _ = anonymize_text(text2, cfg, pmap, ner=fake_ner(text2, ("Example Corp", "person")))
    assert out2.startswith("⟦person:")


def test_allow_persons_only_persons(pmap):
    cfg = WorkshopConfig()
    cfg.privacy_dictionary["allow_persons"].append("Zoe Example")
    text = "Zoe Example"
    out, _ = anonymize_text(text, cfg, pmap, ner=fake_ner(text, ("Zoe Example", "person")))
    assert out == "Zoe Example"
    out2, _ = anonymize_text(text, cfg, pmap, ner=fake_ner(text, ("Zoe Example", "org")))
    assert out2.startswith("⟦org:")


def test_no_ner_unchanged(pmap):
    text = f"Zoe Example, {pesel()}, jan@example.com"
    plain = anonymize_text(text, WorkshopConfig(), pmap)
    none = anonymize_text(text, WorkshopConfig(), pmap, ner=None)
    assert plain[0] == none[0] and [r.check_id for r in none[1]] == ["privacy.anonymize"]
    assert "Zoe Example" in plain[0]  # rules alone do not know this name


def test_ner_bad_spans_ignored(pmap):
    text = "Zoe Example"
    spans = [Span(-1, 3, "person", 1.0), Span(0, 99, "person", 1.0), Span(3, 3, "person", 1.0),
             Span(0, 3, "email", 1.0)]
    out, _ = anonymize_text(text, WorkshopConfig(), pmap, ner=lambda t: spans)
    assert out == text


def test_ner_masks_over_possible_person(pmap):
    """A possible person (valid=False, nothing masked by the rules) does not block the NER span."""
    cfg = WorkshopConfig()
    cfg.privacy_dictionary["persons"].append("Jan Kowalski")
    text = "Spotkanie: Jan przyszedl pozniej."
    at = text.index("Jan")
    assert [(h.type, h.valid) for h in detect(text, [], [], ["Jan Kowalski"])] == [("person", False)]
    out, results = anonymize_text(text, cfg, pmap, ner=lambda t: [Span(at, at + 3, "person", 0.9)])
    assert out.startswith("Spotkanie: ⟦person:") and "Jan" not in out
    assert "privacy.possible-person" not in [r.check_id for r in results]  # it is masked now, nothing to check


def test_ner_masks_over_wrong_checksum_number(pmap):
    bad = broken(pesel())
    text = f"Jan Nowak {bad} mieszka tu"
    ner = lambda t: [Span(0, len("Jan Nowak ") + len(bad), "person", 0.9)]  # noqa: E731
    out, results = anonymize_text(text, WorkshopConfig(), pmap, ner=ner)
    assert bad not in out and "Jan" not in out and out.endswith(" mieszka tu")
    assert "privacy.checksum" not in [r.check_id for r in results]  # covered by the NER span, masked


def test_ner_partly_covered_invalid_hit_stays_reported(pmap):
    bad = broken(pesel())
    text = f"Anna {bad}"
    out, results = anonymize_text(text, WorkshopConfig(), pmap, ner=lambda t: [Span(0, 8, "person", 0.9)])
    assert "privacy.checksum" in [r.check_id for r in results]  # only part of the number was covered


def test_ner_overlapping_spans_of_two_labels_leave_nothing_in_clear(pmap):
    text = "Jan Kowalski ul. Kowalskiego 5 Warszawa"
    spans = [Span(0, 12, "person", 0.9), Span(4, len(text), "address", 0.6)]
    out, _ = anonymize_text(text, WorkshopConfig(), pmap, ner=lambda t: spans)
    assert out.count("⟦person:") == 1 and out.count("⟦address:") == 1
    import re
    rest = re.sub(r"⟦[a-z]+:[a-z2-7]+⟧", "", out)  # what is left outside the pseudonyms
    assert rest.strip() == ""


def test_ner_span_trimmed_around_valid_rule_hit(pmap):
    text = "Contact Zoe Example zoe@example.com done"
    ner = fake_ner(text, ("Zoe Example zoe@example.com", "person"))
    out, _ = anonymize_text(text, WorkshopConfig(), pmap, ner=ner)
    assert "Zoe" not in out and "zoe@example.com" not in out and "⟦email:" in out and "⟦person:" in out
