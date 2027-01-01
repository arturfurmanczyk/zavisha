"""The commands `estimate.py market ...`, run as a process (MR-AC-3, 7, 10, 13)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from test_estimate_cli import RATES, REPO, Project, _fill, _new, _replace

from zavisha_core.artifact import parse_text
from zavisha_core.estimate_digest import content_digest, set_meta
from zavisha_core.estimate_market import MARKET_REL, load_market
from zavisha_core.estimate_rates import RATES_REL, load_rates
from zavisha_core.work_log_edit import create_log
from zavisha_core.work_log_spec import log_path

DEV, ANALYST = "SPEC-developer", "SPEC-analyst"
FIGURES = ("190.11", "210.37", "260.55")  # publishers A, B and C
# relative to today: the commands run on the real date and judge an observation by its age
PUBLISHED = f"{date.today() - timedelta(days=180):%Y-%m}"


@pytest.fixture
def project(tmp_path, monkeypatch) -> Project:
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    return Project(tmp_path)


def _add(project: Project, *flags: str, spec: str = DEV, code: int = 0, **changes: str | None) -> str:
    values = {"code": spec, "kind": "client-price", "typical": FIGURES[0], "per": "hour", "currency": "PLN",
              "amounts": "net", "country": "PL", "source_type": "report", "publisher": "Publisher A",
              "url": "https://example.com/a", "published": PUBLISHED, "place": "table of rates", **changes}
    args = [part for name, value in values.items() if value is not None
            for part in (f"--{name.replace('_', '-')}", value)]
    return project.run("market", "add", *args, *flags, code=code)


def _three(project: Project, spec: str = DEV, **changes: str) -> None:
    for letter, typical in zip("ABC", FIGURES):
        _add(project, spec=spec, typical=typical, publisher=f"Publisher {letter}",
             url=f"https://example.com/{letter.lower()}", **changes)


def _accept(project: Project, *args: str, name: str = "base", codes: str = DEV, code: int = 0) -> str:
    output = project.run("market", "accept", "--set", name, "--level", "typical", "--codes", codes, *args, code=code)
    assert not any(figure in output for figure in FIGURES), output
    return output


def _files(project: Project) -> tuple[bytes | None, ...]:
    return tuple((project.root / rel).read_bytes() if (project.root / rel).exists() else None
                 for rel in (MARKET_REL, RATES_REL))


def _refused(project: Project, says: str, *args: str, status: int = 1, **options: str) -> None:
    before = _files(project)
    assert says in _accept(project, *args, code=status, **options)
    assert _files(project) == before


def _line(output: str, text: str) -> str:
    found = [line for line in output.splitlines() if text in line]
    assert len(found) == 1, output
    return found[0]


# --- observations and the list ---------------------------------------------------------------------------

def test_observations_are_added_replaced_and_removed(project):
    assert "added MR-001" in _add(project)
    assert "--replace" in _add(project, typical="205", code=1)
    assert "in place of MR-001" in _add(project, "--replace", typical="205", low="150", high="250")
    assert "publisher is missing" in _add(project, publisher=None, code=1)
    assert "removed MR-002" in project.run("market", "remove", "--id", "MR-002")
    project.run("market", "remove", "--id", "MR-002", code=1)
    assert load_market(project.root).observations == ()


def test_the_list_shows_ranges_sources_remarks_and_what_does_not_count(project):
    _three(project)
    _add(project, publisher="Publisher D", url="https://example.com/d", published="2019")
    _add(project, publisher="Publisher E", url="https://example.com/e", typical="1600", per="day", published="unknown")
    _add(project, spec=ANALYST, kind="b2b")
    output = project.run("market", "list")
    group = _line(output, "lowest")
    for text in (DEV, "client-price", "PLN net", "PL", "lowest 190.11", "typical 210.37", "highest 260.55",
                 "mean 220.34", "3 publishers", f"oldest {PUBLISHED}"):
        assert text in group, group
    assert "no data" in _line(output, f"{ANALYST}, b2b")
    assert "no data" in _line(output, f"{ANALYST}, client-price")  # the shown kind has no source
    seen = _line(output, "MR-002:")
    for text in ("Publisher B", "https://example.com/b", "typical 210.37 per hour", "report", f"published {PUBLISHED}",
                 "read ", "table of rates"):
        assert text in seen, seen
    assert "not counted: older than 36 months" in _line(output, "MR-004:")
    assert "not comparable" in _line(output, "MR-005:")

    output = project.run("market", "list", "--hours-per-day", "8", "--hours-per-month", "160")
    assert "lowest 190.11" in output and "4 publishers" in output and "typical 205.19" in output
    assert "MR-005: the publication date is unknown" in output
    assert load_market(project.root).hours_per_day == 8 and load_market(project.root).hours_per_month == 160
    assert "4 publishers" in project.run("market", "list")  # the hours are kept
    before = _files(project)
    project.run("market", "list", "--hours-per-day", "25", code=1)
    assert _files(project) == before


def test_an_empty_list_and_a_malformed_file(project):
    assert "no observations" in project.run("market", "list")
    assert _files(project) == (None, None)
    path = project.root / MARKET_REL
    path.parent.mkdir(parents=True)
    path.write_bytes(f"observations: [{RATES[0]}\n".encode())
    before = _files(project)
    project.run("market", "list", code=2)
    project.run("market", "show", "--kind", "b2b", "--country", "PL", code=2)
    _add(project, code=2)
    assert _files(project) == before


def test_the_list_of_an_estimate_has_only_its_codes_and_the_bases_of_its_modes(project):
    _new(project)
    _fill(project)
    _replace(project.file("estimate-r1.md"), "| ROLE-001 | WI-001 |", f"| {DEV}+ai | WI-001 |")
    _replace(project.file("estimate-r1.md"), "| ROLE-002 | WI-001 |", "| SPEC-tester | WI-001 |")
    _three(project)
    _three(project, ANALYST)
    output = project.run("market", "list", "--slug", "demo")
    assert ANALYST not in output
    group = _line(output, "lowest")
    assert DEV in group and f"also stands for {DEV}+ai, which has no group of its own" in group
    assert "no data" in _line(output, "SPEC-tester, client-price")
    before = _files(project)
    project.run("market", "list", "--slug", "missing", "--hours-per-day", "8", code=1)
    assert _files(project) == before


def test_the_shown_kind_and_country_are_kept(project):
    _three(project)
    assert "shown: client-price, PL" in project.run("market", "list")
    project.run("market", "show", "--kind", "b2b", "--country", "DE")
    assert "shown: b2b, DE" in project.run("market", "list")


# MR-AC-10
def test_the_list_never_shows_an_own_rate_and_nothing_goes_to_knowledge(project):
    before = {p: p.read_bytes() for p in (project.root / "knowledge").rglob("*") if p.is_file()}
    _three(project)
    project.run("rates", "set", "--set", "base", "--currency", "PLN", f"{ANALYST}={RATES[0]}")
    _accept(project)
    project.run("market", "list")  # `process` asserts that no own rate is shown
    assert {p: p.read_bytes() for p in (project.root / "knowledge").rglob("*") if p.is_file()} == before


# --- taking rates ----------------------------------------------------------------------------------------

# MR-AC-7
def test_accept_fills_a_set_and_skips_what_has_a_rate(project):
    _three(project)
    _three(project, ANALYST)
    project.run("rates", "set", "--set", "base", "--currency", "PLN", f"{ANALYST}={RATES[0]}")
    output = _accept(project, codes=f"{DEV}, {ANALYST}")
    assert ANALYST in _line(output, "| skipped |") and DEV in _line(output, "| passed |")
    rates = load_rates(project.root)["base"].rates
    assert (str(rates[ANALYST]), str(rates[DEV])) == (RATES[0], FIGURES[1])


# MR-AC-7
def test_accept_cannot_change_the_set_of_an_approved_round(project):
    _new(project)
    _fill(project)
    _replace(project.file("estimate-r1.md"), "| ROLE-001 | WI-001 |", f"| {DEV}+ai | WI-001 |")
    project.run("confirm", "--slug", "demo", "--items", "WI-001", "--by", "ROLE-003")
    project.run("rates", "set", "--set", "base", "--currency", "PLN", f"{DEV}={RATES[0]}", "ROLE-002=no data")
    project.run("use-rates", "--slug", "demo", "--set", "base")
    project.run("totals", "--slug", "demo")
    project.approve("estimate-r1.md")
    _three(project)
    _three(project, f"{DEV}+ai")
    before = _files(project)
    assert "| skipped |" in _accept(project, codes=f"{DEV},{DEV}+ai")
    assert _files(project) == before
    (project.root / RATES_REL).unlink()
    _refused(project, "restore")  # the set of the round is not made again with other rates
    _replace(project.file("estimate-r1.md"), "---", "")
    _refused(project, "cannot be read", name="other", status=2)  # the unreadable round may be a frozen one


# MR-AC-7, MR-AC-13
@pytest.mark.parametrize("closed", [True, False])
def test_accept_refuses_the_set_of_a_work_log(project, closed):
    root = project.root
    create_log(root, "2026-11", REPO / "plugins" / "estimate" / "templates" / "work-log",
               date(2026, 12, 26), currency="PLN", owner="ROLE-001", pool="10")
    path = log_path(root, "2026-11")
    _replace(path, "| Rate set |  |", "| Rate set | base |")
    if closed:
        text = set_meta(path.read_bytes().decode("utf-8"), "status", "approved")
        text = set_meta(text, "digest", f'"{content_digest(parse_text(text, path))}"')
        path.write_bytes(text.encode("utf-8"))
    project.run("rates", "set", "--set", "other", "--currency", "PLN", f"{ANALYST}={RATES[0]}")
    _three(project)
    _refused(project, "work log")
    _accept(project, name="other")
    path.write_bytes(b"no frontmatter\n")
    _refused(project, "2026-11.md", name="third", status=2)


# MR-AC-13
def test_accept_mixes_no_currency_amounts_or_kind(project):
    _three(project)
    _three(project, ANALYST, kind="b2b")
    project.run("rates", "set", "--set", "euro", "--currency", "EUR", f"{ANALYST}={RATES[0]}")
    project.run("rates", "set", "--set", "gross", "--currency", "PLN", "--amounts", "gross", f"{ANALYST}={RATES[0]}")
    for name in ("euro", "gross"):
        _refused(project, "net or gross", name=name)
    _accept(project)
    _refused(project, "one kind", "--kind", "b2b", codes=ANALYST)
    project.run("market", "show", "--kind", "b2b", "--country", "PL")
    _refused(project, "--kind", name="other", codes=ANALYST)
    _accept(project, "--kind", "b2b", "--country", "PL", name="other", codes=ANALYST)


# MR-AC-7
def test_accept_takes_no_group_without_data(project):
    _add(project)
    _refused(project, "no data")


@pytest.mark.parametrize("args", [
    ("add", "--code", RATES[0], "--kind", RATES[0], "--typical", f"{RATES[0]} zl", "--per", RATES[0]),
    ("remove", "--id", RATES[0]),
    ("list", "--hours-per-day", RATES[0]),
    ("list", "--slug", RATES[0]),
    ("list", RATES[0]),
    ("show", "--kind", RATES[0], "--country", RATES[0]),
    ("accept", "--set", f"{RATES[0]} zl", "--level", "typical", "--codes", DEV),
    ("accept", "--set", "base", "--level", RATES[0], "--codes", DEV),
    ("accept", "--set", "base", "--level", "typical", "--codes", f"{DEV},{RATES[0]}"),
    ("accept", "--set", "base", "--level", "typical", "--codes", DEV, "--kind", RATES[0]),
    ("accept", "--set", "base", "--level", "typical", "--codes", DEV, "--country", RATES[0]),
    ("accept", "--set", "base"),
    (),
])
def test_a_wrong_value_is_refused_and_not_repeated(project, args):
    code, output = project.process("market", *args, "--root", str(project.root))  # it asserts that no rate is shown
    assert code != 0 and "estimate." in output
    assert _files(project) == (None, None)


# MR-AC-14
def test_a_taken_rate_that_the_user_changes_is_recorded_as_replaced(project):
    _three(project)
    _three(project, spec=ANALYST)
    _accept(project, codes=f"{DEV},{ANALYST}")
    project.run("rates", "set", "--set", "base", f"{DEV}=210.37")  # the same number: still the market's
    assert [t.replaced for t in load_market(project.root).taken] == [False, False]
    project.run("rates", "set", "--set", "base", f"{DEV}=300")
    assert {t.code: t.replaced for t in load_market(project.root).taken} == {DEV: True, ANALYST: False}
    project.run("rates", "set", "--set", "base", f"{DEV}=no data")
    _accept(project)
    assert not any(t.replaced for t in load_market(project.root).taken)


# MR-AC-15
def test_staff_leasing_does_not_count_for_the_client_price(project):
    for letter, kind in zip("ABC", ("client-price", "client-price", "staff-leasing")):
        _add(project, kind=kind, publisher=f"Publisher {letter}", url=f"https://example.com/{letter.lower()}")
    assert "2 of the 3 publishers" in _line(project.run("market", "list"), "client-price, PLN net, PL:")
    _refused(project, "no data for client-price")
