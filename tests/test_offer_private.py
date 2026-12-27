"""The private file of an offer: prices and parties, never tracked by git and never shown."""
import dataclasses
import logging
import subprocess
import traceback
from datetime import date
from decimal import Decimal

import pytest

from zavisha_core.offer_private import (
    PRIVATE_REL,
    Looked,
    Party,
    PrivateOffer,
    Settings,
    all_private,
    load_private,
    new_private,
    private_digest,
    private_number,
    private_path,
    save_private,
    seal,
)
from zavisha_core.results import CheckResult, CheckStatus

SECRET = "98173"  # the digits of every amount that must stay hidden
NAME = "Example Alfa"
KEY = "ab" * 32
IGNORE = ".zavisha/estimate/\nexports/estimates/\n"


@pytest.fixture(autouse=True)
def no_outer_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True,
                          encoding="utf-8").stdout


def _repo(tmp_path, ignore=IGNORE):
    root = tmp_path / "p"
    root.mkdir()
    _git(root, "init")
    if ignore is not None:
        (root / ".gitignore").write_bytes(ignore.encode("utf-8"))
    return root


def _full() -> PrivateOffer:
    return PrivateOffer(
        seller=Party(NAME, "1 Sample Street\n00-000 Exampletown", "000-000-00-00", "office@example.invalid"),
        client=Party("Example Beta Łódź", "2 Sample Street", "111-111-11-11", "ROLE-001"),
        settings=Settings(reserve=Decimal("15"), step=Decimal("100"), own_total=None,
                          own_stages={"1": Decimal(f"{SECRET}.50"), "2": Decimal("200")}, cost_set="own-2026",
                          amounts={"liability": Decimal(SECRET)}),
        prices={"stage.1": Decimal(SECRET), "stage.2": Decimal("0"), "rate.SPEC-developer": Decimal("99.125")},
        letterhead="c" * 64,
        looked=Looked("d" * 64, "e" * 64, "f" * 64, "AB12CD", date(2026, 12, 27)),
        key=KEY,
    )


def _write(root, text, slug="example", number=1):
    path = private_path(root, slug, number)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _passed(results):
    assert [r.status for r in results] == [CheckStatus.PASSED], results


# --- numbers ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text, value", [("12 500,00", "12500"), ("12500", "12500"), ("0.5", "0.5"),
                                         ("12\u00a0500.00", "12500"), ("99.1250", "99.125")])
def test_private_number(text, value):
    assert private_number(text) == Decimal(value)


# Review focus: an amount typed as 12.500 is refused as unclear, 12 500,00 is 12500.
@pytest.mark.parametrize("text", ["12.500", "12,500", "1 200.500", f"{SECRET}.500", f"{SECRET} zł", f"{SECRET}e3",
                                  "", "-"])
def test_private_number_refuses_without_the_value(text):
    with pytest.raises(ValueError) as caught:
        private_number(text)
    shown = "".join(traceback.format_exception(caught.value)).split("Traceback")[-1]
    assert SECRET not in str(caught.value) and "500" not in str(caught.value)
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    assert SECRET not in shown.splitlines()[-1]


# --- the store ----------------------------------------------------------------------------------------

def test_private_path(tmp_path):
    assert private_path(tmp_path, "example", 2) == tmp_path / PRIVATE_REL / "example-r2.yml"


@pytest.mark.parametrize("slug, number", [("../x", 1), ("a/b", 1), ("a\\b", 1), ("C:x", 1), ("", 1), (".x", 1),
                                          ("example", 0)])
def test_private_path_refuses_a_bad_name(tmp_path, slug, number):
    with pytest.raises(ValueError):
        private_path(tmp_path, slug, number)


# OFF-AC-15
@pytest.mark.parametrize("value", [
    _full(),
    dataclasses.replace(_full(), settings=Settings(own_total=Decimal("5000")), looked=None, prices={}, letterhead=""),
    PrivateOffer(key=KEY),
])
def test_round_trip(tmp_path, value):
    root = _repo(tmp_path)
    _passed(save_private(root, "example", 1, value))
    loaded = load_private(root, "example", 1)
    assert loaded == value
    assert seal(loaded) == seal(value)


def test_new_private_round_trip_with_comments(tmp_path):
    root = _repo(tmp_path)
    value = new_private()
    assert len(value.key) == 64 and int(value.key, 16) >= 0 and value.key != new_private().key
    assert value.settings.step == Decimal(1)
    _passed(save_private(root, "example", 1, value))
    text = private_path(root, "example", 1).read_bytes()
    assert b"\r" not in text
    assert text.count(b"\n#") >= 5
    assert load_private(root, "example", 1) == value


# Review focus: a file typed by hand, unquoted and in another order, is the same file.
def test_typed_by_hand(tmp_path):
    root = _repo(tmp_path)
    _write(root, f"""\
key: {KEY}
client:
  name: Example Beta
seller:
settings:
  reserve: 15
  own_total: 12 500,00
  own_stages:
  amounts: {{liability: 1000}}
""")
    loaded = load_private(root, "example", 1)
    assert loaded == PrivateOffer(client=Party(name="Example Beta"), key=KEY, settings=Settings(
        reserve=Decimal(15), own_total=Decimal(12500), amounts={"liability": Decimal(1000)}))


def test_no_file_is_none(tmp_path):
    assert load_private(_repo(tmp_path), "example", 1) is None


# OFF-AC-14
@pytest.mark.parametrize("ignore", [None, "exports/\n"])
def test_file_git_does_not_ignore_is_not_written(tmp_path, ignore):
    root = _repo(tmp_path, ignore)
    results = save_private(root, "example", 1, _full())
    assert results[0].status is CheckStatus.FAILED and results[0].check_id == "estimate.git-ignored"
    assert SECRET not in repr(results)
    assert not private_path(root, "example", 1).exists()


# OFF-AC-14
def test_tracked_file_is_not_written(tmp_path):
    root = _repo(tmp_path)
    path = _write(root, f"key: {KEY}\n")
    _git(root, "add", "-f", str(path))
    results = save_private(root, "example", 1, _full())
    assert results[0].status is CheckStatus.FAILED
    assert path.read_bytes() == f"key: {KEY}\n".encode()


# OFF-AC-14
def test_saved_file_is_invisible_to_git(tmp_path):
    root = _repo(tmp_path)
    _passed(save_private(root, "example", 1, _full()))
    _passed(save_private(root, "example", 1, _full()))
    assert _git(root, "status", "--porcelain", "--untracked-files=all").splitlines() == ["?? .gitignore"]
    assert [p.name for p in private_path(root, "example", 1).parent.iterdir()] == ["example-r1.yml"]


def test_a_draft_left_by_a_crash_stays_invisible(tmp_path, monkeypatch):
    root = _repo(tmp_path, ".zavisha/estimate/offers/*.yml\n")

    def crash(*_args, **_kwargs):
        raise OSError(SECRET)

    monkeypatch.setattr("zavisha_core.estimate_rates.os.replace", crash)
    monkeypatch.setattr("zavisha_core.estimate_rates.shutil.rmtree", lambda *a, **k: None)
    results = save_private(root, "example", 1, _full())
    assert results[0].status is CheckStatus.ERROR and SECRET not in repr(results)
    assert _git(root, "status", "--porcelain", "--untracked-files=all").splitlines() == ["?? .gitignore"]


@pytest.mark.parametrize("change", [
    {"reserve": Decimal("101")}, {"reserve": Decimal("-1")}, {"step": Decimal(0)}, {"own_total": Decimal(0)},
    {"own_total": Decimal(SECRET)},  # together with own_stages
    {"own_stages": {"1": Decimal(0)}}, {"amounts": {"liability": Decimal(f"-{SECRET}")}},
    {"amounts": {f"Bad Name {SECRET}": Decimal(1)}},
])
def test_save_refuses_a_value_that_breaks_a_rule(tmp_path, change):
    root = _repo(tmp_path)
    value = dataclasses.replace(_full(), settings=dataclasses.replace(_full().settings, **change))
    results = save_private(root, "example", 1, value)
    assert results[0].status is CheckStatus.FAILED and results[0].check_id == "offer.private-file"
    assert SECRET not in repr(results)
    assert not private_path(root, "example", 1).exists()


BROKEN = [
    (f"key: {KEY}\nsettings:\n  own_total: {SECRET}\n   bad: {SECRET}\n", 4),
    (f"key: {KEY}\nsettings:\n  own_total: {SECRET}.500\n", 3),
    (f"key: {KEY}\nsettings:\n  reserve: 101\n", 3),
    (f"key: {KEY}\nsettings:\n  step: 0\n", 3),
    (f"key: {KEY}\nsettings:\n  own_total: {SECRET}\n  own_stages: {{'1': {SECRET}}}\n", 3),
    (f"key: {KEY}\nsettings:\n  amounts:\n    Bad {SECRET}: 1\n", 4),
    (f"key: {KEY}\nprices:\n  stage.1: {SECRET} zł\n", 3),
    (f"key: {KEY}\nprices:\n  stage.1: [{SECRET}]\n", 3),
    (f"key: {KEY}\n{SECRET}: 1\n", 2),
    (f"key: {KEY}\nclient:\n  {NAME}: {SECRET}\n", 3),
    (f"key: {KEY}\nclient:\n  name: x\n  name: {NAME}\n", 4),
    (f"key: {KEY}\nclient:\n  name: [{NAME}]\n", 3),
    (f"key: {SECRET}\n", 1),
    (f"client:\n  name: {NAME}\n", 1),
    (f"key: {KEY}\nlooked:\n  text: a\n  private: b\n  letterhead: c\n  code: {SECRET}\n  day: {SECRET}\n", 7),
    (f"key: {KEY}\nlooked:\n  text: {SECRET}\n", 3),
    ("", None),
    (f"- {SECRET}\n", 1),
]


# OFF-AC-14
@pytest.mark.parametrize("text, line", BROKEN)
def test_broken_file_is_named_by_line_and_left(tmp_path, caplog, capsys, text, line):
    caplog.set_level(logging.DEBUG)
    root = _repo(tmp_path)
    path = _write(root, text)
    result = load_private(root, "example", 1)
    assert isinstance(result, CheckResult)
    assert (result.check_id, result.status) == ("offer.private-file", CheckStatus.ERROR)
    assert result.location == (f"{path}:{line}" if line else str(path))
    for shown in (result.message, caplog.text, "".join(capsys.readouterr())):
        assert SECRET not in shown and NAME not in shown and KEY not in shown
    assert save_private(root, "example", 1, _full()) == [result]
    assert path.read_bytes() == text.encode("utf-8")


def test_not_utf8(tmp_path):
    root = _repo(tmp_path)
    path = private_path(root, "example", 1)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"client:\n  name: \xb3\n")
    assert load_private(root, "example", 1).status is CheckStatus.ERROR


# OFF-AC-14
def test_repr_shows_nothing():
    value = _full()
    for shown in (repr(value), repr(value.settings), repr(value.client), repr(value.looked), str(value)):
        for secret in (SECRET, NAME, "Example Beta", "Sample Street", "111-111", "99.125", KEY, "AB12CD", "own-2026",
                       "liability"):
            assert secret not in shown


# --- seal ---------------------------------------------------------------------------------------------

def _changes():
    base = _full()
    for part in ("seller", "client"):
        for field in ("name", "address", "tax_number", "contact"):
            party = dataclasses.replace(getattr(base, part), **{field: "other"})
            yield f"{part}.{field}", dataclasses.replace(base, **{part: party})
    for field, new in (("reserve", Decimal(16)), ("step", Decimal(10)), ("own_total", Decimal(5)),
                       ("own_stages", {"1": Decimal(1)}), ("cost_set", "other"), ("amounts", {"liability": Decimal(1)})):
        yield field, dataclasses.replace(base, settings=dataclasses.replace(base.settings, **{field: new}))
    yield "prices", dataclasses.replace(base, prices={**base.prices, "stage.2": Decimal(1)})
    yield "letterhead", dataclasses.replace(base, letterhead="0" * 64)
    yield "looked", dataclasses.replace(base, looked=None)
    for field, new in (("text", "1"), ("private", "1"), ("letterhead", "1"), ("code", "1"), ("day", date(2027, 1, 1))):
        yield f"looked.{field}", dataclasses.replace(base, looked=dataclasses.replace(base.looked, **{field: new}))


# OFF-AC-15
@pytest.mark.parametrize("name, changed", list(_changes()), ids=[n for n, _ in _changes()])
def test_seal_changes_with_each_field(name, changed):
    assert seal(changed) != seal(_full())


def test_seal_needs_the_key():
    other = dataclasses.replace(_full(), key="cd" * 32)
    assert seal(other) != seal(_full()) and private_digest(other) != private_digest(_full())
    with pytest.raises(ValueError):
        seal(dataclasses.replace(_full(), key=""))


def test_seal_is_an_hmac_in_hex():
    assert len(seal(_full())) == 64 and int(seal(_full()), 16) >= 0


def test_seal_ignores_the_way_a_value_is_written():
    value = _full()
    same = dataclasses.replace(value, settings=dataclasses.replace(value.settings, reserve=Decimal("15.00")),
                               prices=dict(reversed(value.prices.items())),
                               client=dataclasses.replace(value.client, name=f" {value.client.name} "))
    assert seal(same) == seal(value)


def test_private_digest_ignores_looked():
    value = _full()
    assert private_digest(value) == private_digest(dataclasses.replace(value, looked=None))
    assert private_digest(value) != private_digest(dataclasses.replace(value, prices={}))
    assert private_digest(value) != seal(value)


# Review focus: Windows line endings give the same seal.
def test_windows_line_endings_give_the_same_seal(tmp_path):
    root = _repo(tmp_path)
    _passed(save_private(root, "example", 1, _full()))
    path = private_path(root, "example", 1)
    text = path.read_bytes()
    path.write_bytes(b"\xef\xbb\xbf" + text.replace(b"\n", b"\r\n"))
    assert seal(load_private(root, "example", 1)) == seal(_full())


# --- all of them --------------------------------------------------------------------------------------

def test_all_private(tmp_path):
    root = _repo(tmp_path)
    assert all_private(root) == {}
    _passed(save_private(root, "example", 1, _full()))
    _passed(save_private(root, "example", 2, PrivateOffer(key=KEY)))
    _passed(save_private(root, "other-r3", 4, PrivateOffer(key=KEY)))
    folder = private_path(root, "example", 1).parent
    (folder / "example-r1.docx").write_bytes(b"letterhead")
    (folder / "notes.yml").write_bytes(b"x")
    found = all_private(root)
    assert sorted(found) == [("example", 1), ("example", 2), ("other-r3", 4)]
    assert found[("example", 1)] == _full()


def test_all_private_stops_at_a_file_that_cannot_be_read(tmp_path):
    root = _repo(tmp_path)
    _passed(save_private(root, "example", 1, _full()))
    path = _write(root, f"client: {SECRET}\n", "broken")
    result = all_private(root)
    assert isinstance(result, CheckResult) and result.location.startswith(str(path))
    assert SECRET not in result.message
