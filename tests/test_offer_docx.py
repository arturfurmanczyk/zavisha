"""The Word file of an offer (D1). All names, rates and amounts are made up."""
import io
import re
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import docx
import pytest

from test_offer_price import ESTIMATE_REL, build, private, rate_set
from zavisha_core.offer_docx import build_offer
from zavisha_core.offer_price import offer_price
from zavisha_core.offer_private import Party, PrivateOffer
from zavisha_core.offer_spec import load_offer, source_estimate
from zavisha_core.outgoing_check import file_texts

D = Decimal
NBSP = "\u00a0"
TEMPLATE = Path(__file__).resolve().parents[1] / "plugins" / "estimate" / "templates" / "offer" / "offer.md"

SELLER = Party("Example Alfa", "1 Alfa Street\nAlfa Town", "000-111", "office@alfa.example")
CLIENT = Party("Example Beta | * & Sons", "2 Beta Street", "000-222", "hello@beta.example")

DOMAIN = """---
artifact: domain
---
# Domain

<!-- section: roles -->

| ID | Role | Responsibility |
|----|------|----------------|
| ROLE-001 | shop owner | decides |
"""

STAKEHOLDERS = """---
artifact: stakeholders
---
# Stakeholders

<!-- section: stakeholders -->

| ID | Stakeholder | Role | Interest | Influence | Source |
|----|-------------|------|----------|-----------|--------|
| STK-001 | Hidden Person | warehouse lead | stock | high | S-001 |
"""

TERMS = {"payment": "Within 14 days. Extra work: {{amount.extra}} per hour.", "dates": "left-out",
         "warranty": "A year, given by **{{seller}}** to {{client}}.", "other": "left-out"}


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))


def _knowledge(root: Path) -> None:
    _write(root / "knowledge" / "domain.md", DOMAIN)
    _write(root / "knowledge" / "analysis" / "stakeholders.md", STAKEHOLDERS)


def _section(name: str, body: str) -> str:
    return f"<!-- section: {name} -->\n## Internal heading {name}\n\n{body}\n\n"


def _terms(rows: dict[str, str]) -> str:
    return "| Topic | Text |\n|---|---|\n" + "".join(f"| {k} | {v} |\n" for k, v in rows.items())


def scene(root: Path, *, settlement="fixed-price", terms=None, context=None, extra="", number=1, frozen=False):
    """An offer with a stage once and a yearly one, a cost of every treatment, an own role and two client roles."""
    _knowledge(root)
    fixed = settlement == "fixed-price"
    offer, _ = build(
        root, settlement=settlement,
        items=(("WI-001", "build"), ("WI-002", "maintenance")),
        effort=(("SPEC-developer+ai", "WI-001", "10 / 20 / 30"), ("SPEC-developer+ai", "WI-002", "2 / 3 / 4"),
                ("ROLE-001", "WI-001", "5 / 6 / 7"), ("STK-001", "WI-002", "8 / 9 / 11")),
        costs=(("COST-001", "one-off", 100, 200, 300), ("COST-002", "yearly", 71, 83, 97),
               ("COST-003", "one-off", 41, 43, 47), ("COST-004", "one-off", 51, 53, 57)),
        stages=(("1", "once"), ("2", "yearly")), results=(("1", "WI-001"), ("2", "WI-002")),
        treatments=(("COST-001", "included", "1") if fixed else ("COST-001", "internal"), ("COST-002", "passed-on"),
                    ("COST-003", "client-pays"), ("COST-004", "internal"), ("ROLE-001", "client"),
                    ("STK-001", "client")),
        context=context)
    estimate = root / ESTIMATE_REL  # names of costs without their ids, which must never go out
    named = estimate.read_text(encoding="utf-8")
    for at, name in enumerate(("Hosting setup", "Cloud service", "Domain name", "Own tooling"), 1):
        named = named.replace(f"| Cost COST-00{at} |", f"| {name} |")
    _write(estimate, named)
    content = offer.path.read_text(encoding="utf-8")
    content = content.replace("| payment | no data |\n", "".join(f"| {k} | {v} |\n" for k, v in
                                                                  (TERMS if terms is None else terms).items()))
    content = content.replace("| COST-004 | internal |  |  |", "| COST-004 | internal |  | SECRETREASON |")
    content += extra or "".join([
        _section("need", "A shop for {{client}}.\n\n<!-- SECRETCOMMENT -->\n\n- first wish\n- second **wish**"),
        _section("client-part", "Access to the server."),
        _section("excluded", "Photos of goods."),
        _section("assumptions", "One language."),
        _section("changes", "SECRETCHANGES"),
    ])
    content = content.replace("## Open questions\n", "## Open questions\n\nSECRETQUESTION\n")
    if frozen:
        content = content.replace("status: draft", "status: approved")
    path = offer.path
    if number > 1:
        previous = content.replace("2027-02-01", "2027-01-05")
        _write(path, previous)
        path = path.with_name(f"offer-r{number}.md")
    _write(path, content)
    loaded = load_offer(path)
    return loaded, source_estimate(loaded)


def data(settlement="fixed-price", **kwargs) -> PrivateOffer:
    base = private(reserve="10" if settlement == "fixed-price" else None)
    settings = replace(base.settings, amounts={"extra": D("1234.5")})
    return replace(base, seller=SELLER, client=CLIENT, settings=settings, **kwargs)


RATES = {"SPEC-developer": "100", "SPEC-developer+ai": "100"}


def made(root, lang="en", *, settlement="fixed-price", letterhead=None, draft=False, own=None, **kwargs):
    offer, est = scene(root, settlement=settlement, **kwargs)
    own = own or data(settlement)
    price = offer_price(offer, est, own, rate_set(RATES))
    return build_offer(offer, est, own, price, lang, letterhead=letterhead, draft=draft)


def texts(document, tmp_path) -> str:
    path = tmp_path / "made.docx"
    document.save(str(path))
    return "\n".join(text for _, text in file_texts(path))


def body(document) -> str:
    """Paragraphs and table rows in the order of the file."""
    lines = []
    for block in document.iter_inner_content():
        if isinstance(block, docx.table.Table):
            lines += [" | ".join(cell.text for cell in row.cells) for row in block.rows]
        else:
            lines.append(block.text)
    return "\n".join(lines).replace(NBSP, " ")


# OFF-AC-10
def test_the_sections_stand_in_their_order(tmp_path):
    document, kept = made(tmp_path, context={"AI": "yes"})
    shown = body(document)
    wanted = ["Example shop", "Parties", "Date of the offer: 2027-02-01", "Offer valid until: 2027-03-01",
              "What you need", "Scope", "Stage 1: Stage name 1", "A result", "Price", "All prices are net, in PLN.",
              "What you provide", "Access to the server.", "What the price does not include", "Photos of goods.",
              "Assumptions", "One language.", "Terms", "Part of the work is done with AI tools."]
    at = [shown.index(each) for each in wanted]
    assert at == sorted(at)
    assert kept == ()
    assert "Internal heading" not in shown and "replaces version" not in shown
    assert document.paragraphs[0].style.name == "Title"


# OFF-AC-3, OFF-AC-6
def test_fixed_price_with_stages_sums_and_yearly_apart(tmp_path):
    shown = body(made(tmp_path)[0])
    # 20 h at 100, 10 % reserve and the included 200
    assert "Stage 1: Stage name 1 | 2,400.00" not in shown
    assert "Stage 1: Stage name 1 | 2 400.00" in shown
    assert "Total | 2 400.00" in shown
    assert "Stage 2: Stage name 2 | 330.00 per year" in shown
    assert "Total per year | 330.00 per year" in shown
    assert "Cloud service | 83.00 per year" in shown
    assert "Forecast costs beside the price" in shown
    assert "What you buy yourselves\nDomain name" in shown
    assert "developer" not in shown and "Rate per hour" not in shown
    for hidden in ("Hosting setup", "Own tooling", "200.00", "53.00", "43.00"):
        assert hidden not in shown


# OFF-AC-4
def test_hours_worked_with_rates_lines_sums_and_forecast(tmp_path):
    shown = body(made(tmp_path, settlement="time-and-material", context={"AI": "no"})[0])
    assert "Who | Rate per hour | Hours from | Hours to | Amount from | Amount to" in shown
    assert "developer | 100.00 | 10 | 30 | 1 000.00 | 3 000.00" in shown
    assert "Total |  |  |  | 1 000.00 | 3 000.00" in shown
    assert "developer | 100.00 | 2 | 4 | 200.00 | 400.00" in shown
    assert "This is a forecast. Hours really worked are billed." in shown
    assert "AI" not in shown.replace("Amount", "")
    assert "Stage 1: Stage name 1 |" not in shown  # stages show the scope only


def test_the_mode_is_named_when_the_offer_speaks_of_ai(tmp_path):
    shown = body(made(tmp_path, settlement="time-and-material", context={"AI": "yes"})[0])
    assert "developer (with AI's help)" in shown


def test_hours_of_the_clients_people_by_the_name_of_the_role(tmp_path):
    shown = body(made(tmp_path)[0])
    assert "Hours of your own people" in shown
    assert "shop owner | 5 | 7" in shown
    assert "warehouse lead (per year) | 8 | 11" in shown  # maintenance
    assert "Hidden Person" not in shown
    assert "ROLE-" not in shown and "STK-" not in shown


def test_an_own_role_is_shown_by_its_name(tmp_path):
    _knowledge(tmp_path)
    offer, est = build(tmp_path, settlement="time-and-material", effort=(("ROLE-001", "WI-001", "1 / 2 / 3"),),
                       treatments=(("ROLE-001", "ours"),))
    own = data("time-and-material")
    price = offer_price(offer, est, own, rate_set({"ROLE-001": "50"}))
    shown = body(build_offer(offer, est, own, price, "en", letterhead=None, draft=True)[0])
    assert "shop owner | 50.00 | 1 | 3 | 50.00 | 150.00" in shown
    assert "ROLE-" not in shown


@pytest.mark.parametrize("ident", ["ROLE-007", "STK-007"])
def test_a_role_without_a_name_stops_the_build(tmp_path, ident):
    _knowledge(tmp_path)
    offer, est = build(tmp_path, effort=(("SPEC-developer", "WI-001", "1 / 2 / 3"), (ident, "WI-001", "1 / 2 / 3")),
                       treatments=((ident, "client"),))
    own = data()
    price = offer_price(offer, est, own, rate_set())
    with pytest.raises(ValueError, match=ident):
        build_offer(offer, est, own, price, "en", letterhead=None, draft=True)


def test_placeholders_are_filled_after_the_text_is_split(tmp_path):
    shown = body(made(tmp_path)[0])
    assert "A shop for Example Beta | * & Sons." in shown
    assert "A year, given by Example Alfa to Example Beta | * & Sons." in shown
    assert "Extra work: 1 234.50 per hour." in shown
    assert "Name | Example Alfa | Example Beta | * & Sons" in shown
    assert "{{" not in shown


@pytest.mark.parametrize("placeholder", ["{{amount.missing}}", "{{price.once}}", "{{partner}}", "{{client"])
def test_an_unknown_placeholder_raises(tmp_path, placeholder):
    with pytest.raises(ValueError, match="placeholder") as caught:
        made(tmp_path, terms={"payment": f"Text {placeholder}"})
    assert "Example" not in str(caught.value)


def test_terms_left_out_are_absent_and_no_data_shows_in_a_draft_only(tmp_path):
    terms = {"payment": "no data", "dates": "left-out", "liability": "Up to the price."}
    shown = body(made(tmp_path, terms=terms, draft=True)[0])
    assert "Payment | to be filled in" in shown
    assert "Liability | Up to the price." in shown
    assert "Dates |" not in shown and "left-out" not in shown
    with pytest.raises(ValueError, match="payment"):
        made(tmp_path, terms=terms, draft=False)


def test_a_missing_party_shows_in_a_draft_only(tmp_path):
    own = replace(data(), client=Party())
    assert "Name | Example Alfa | to be filled in" in body(made(tmp_path, own=own, draft=True)[0])
    with pytest.raises(ValueError):
        made(tmp_path, own=own, draft=False)


def test_the_draft_mark(tmp_path):
    document, _ = made(tmp_path, draft=True)
    assert document.sections[0].header.paragraphs[0].text == "DRAFT, not approved"
    assert "DRAFT" not in body(document)  # one mark on a page, not two
    final, _ = made(tmp_path)
    assert "DRAFT" not in texts(final, tmp_path)


# OFF-AC-16
def test_a_later_version_says_what_it_replaces(tmp_path):
    shown = body(made(tmp_path, number=2)[0])
    assert "Version 2, replaces version 1 of 2027-01-05" in shown


def test_a_frozen_offer_takes_its_amounts_from_the_private_file(tmp_path):
    offer, est = scene(tmp_path, frozen=True)
    kept = {"price.stage.1": D(7001), "price.stage.2": D(0), "price.once": D(7001), "price.yearly": D(0),
            "cost.COST-002": D(7003)}
    document, _ = build_offer(offer, est, data(prices=kept), None, "en", letterhead=None, draft=False)
    shown = body(document)
    assert "Stage 1: Stage name 1 | 7 001.00" in shown and "2 400.00" not in shown
    assert "Stage 2: Stage name 2 | included in the price" in shown
    assert "7 003.00 per year" in shown


def test_a_frozen_offer_without_a_kept_amount_raises(tmp_path):
    offer, est = scene(tmp_path, frozen=True)
    with pytest.raises(ValueError, match="price.stage.1"):
        build_offer(offer, est, data(), None, "en", letterhead=None, draft=False)


# OFF-AC-10, OFF-AC-18
@pytest.mark.parametrize("lang", ["en", "pl"])
@pytest.mark.parametrize("settlement", ["fixed-price", "time-and-material"])
def test_nothing_internal_is_in_the_file(tmp_path, lang, settlement):
    context = {"AI": "no", "Title": "Shop for {{client}}"}
    document, _ = made(tmp_path, lang, settlement=settlement, context=context)
    found = texts(document, tmp_path)
    for hidden in ("SECRETREASON", "SECRETCOMMENT", "SECRETCHANGES", "SECRETQUESTION", "Internal heading", "WI-0",
                   "COST-0", "ROLE-", "STK-", "SPEC-", "Item WI", "why", "no data", "left-out", "{{", "<!--",
                   "included", "internal", "client-pays", "passed-on", "Hidden Person",
                   "python-docx", "Own tooling", "Hosting setup"):
        assert hidden not in found, hidden
    assert "Shop for Example Beta" in found
    if lang == "pl":
        assert "Czego Państwo potrzebują" in found and "What you need" not in found
        assert "2\u00a0400,00" in found if settlement == "fixed-price" else "100,00" in found
    assert "AI" not in re.sub(r"[A-Z]{3,}", "", found)


def test_the_hints_of_the_template_do_not_go_out(tmp_path):
    source = TEMPLATE.read_text(encoding="utf-8")
    hints = []
    extra = ""
    for name in ("need", "client-part", "excluded", "assumptions"):
        part = source.split(f"<!-- section: {name} -->")[1].split("<!-- section:")[0]
        hint = part.strip().split("\n\n", 1)[1].strip()
        hints.append(hint)
        extra += f"<!-- section: {name} -->{part}"
    shown = body(made(tmp_path, extra=extra)[0])
    for hint in hints:
        assert hint not in shown
    assert "Assumptions" not in shown and "What the price does not include" not in shown  # nothing written there


def test_properties_are_empty(tmp_path):
    properties = made(tmp_path)[0].core_properties
    for name in ("author", "last_modified_by", "title", "subject", "keywords", "comments", "category"):
        assert not getattr(properties, name), name


# OFF-AC-13
def test_a_letterhead_with_a_table_before_the_place_of_the_offer(tmp_path):
    letter = docx.Document()
    letter.sections[0].header.paragraphs[0].text = "Example Alfa header"
    table = letter.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "Old table text"
    letter.add_paragraph("{{offer}}")
    letter.add_paragraph("Kind regards, {{client}}")
    path = tmp_path / "letter.docx"
    letter.save(str(path))

    document, kept = made(tmp_path, letterhead=path, draft=True)
    shown = body(document)
    at = [shown.index(each) for each in ("Old table text", "Example shop", "Assumptions", "Kind regards")]
    assert at == sorted(at)
    assert "{{offer}}" not in shown
    assert "Kind regards, {{client}}" in shown  # the owner's own text is not filled
    assert kept == ("Old table text", "Kind regards, {{client}}")
    header = [p.text for p in document.sections[0].header.paragraphs]
    assert header == ["DRAFT, not approved", "Example Alfa header"]


def test_a_price_table_stays_on_one_page_and_text_after_a_table_has_space(tmp_path):
    document = made(tmp_path, context={"AI": "yes"})[0]
    for table in document.tables:
        if table.rows[-1].cells[0].text.startswith("Total"):
            assert all(row.cells[0].paragraphs[0].paragraph_format.keep_with_next for row in table.rows[:-1])
    ai = next(p for p in document.paragraphs if p.text.startswith("Part of the work"))
    assert ai.paragraph_format.space_before


def test_the_file_opens_again(tmp_path):
    document, _ = made(tmp_path, "pl")
    stream = io.BytesIO()
    document.save(stream)
    assert docx.Document(io.BytesIO(stream.getvalue())).paragraphs
