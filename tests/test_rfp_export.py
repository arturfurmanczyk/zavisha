"""Export of a request: both files or none, and nothing internal in either. All names and numbers are made up."""
import re
import subprocess
import zipfile
from datetime import date
from decimal import Decimal

import pytest

from test_rfp_approval import do_approve
from test_rfp_checks import build, replace, rows
from zavisha_core.outgoing_check import file_texts
from zavisha_core.results import CheckStatus
from zavisha_core.rfp_export import export_request
from zavisha_core.rfp_offers import Value, Version, add_offer, add_version

RATES = """sets:
  main:
    date: 2026-12-01
    currency: PLN
    amounts: net
    rates:
      ROLE-001: "123"
"""
KEPT = "| %s | name | keep | |"
TO_SEND = "exports/estimates/rfp/portal/to-send"


def project(tmp_path, monkeypatch, *, approved=True, language="en", ignore=True, rates=True):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    root, path = build(tmp_path)
    replace(path, "owner: TBD", "owner: ROLE-001")
    replace(path, "sources: []", "sources: [S-001]")
    # words that only open a sentence of the request; the user let them in, so that a clean export asks nothing
    rows(path, "confidential", [KEPT % word for word in ("Example", "Out", "Ordering", "Screens", "Pages", "PLN")])
    (root / ".zavisha" / "config.yml").write_text(f"language: {language}\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / ".gitignore").write_bytes(b".zavisha/estimate/\n" + (b"exports/\n" if ignore else b""))
    if rates:
        (root / ".zavisha" / "estimate").mkdir(parents=True, exist_ok=True)
        (root / ".zavisha" / "estimate" / "rates.yml").write_bytes(RATES.encode("utf-8"))
    if approved:
        do_approve(root, path)
        assert "status: approved" in path.read_text(encoding="utf-8")
    return root, path


def files(root):
    folder = root / TO_SEND
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def export(root, **kwargs):
    return export_request(root, "portal", 1, **kwargs)


def written(results):
    return [r for r in results if r.status is CheckStatus.PASSED]


def stopped(results):
    assert any(r.status is CheckStatus.FAILED or r.status is CheckStatus.ERROR for r in results), results
    return " ".join(f"{r.message} {r.location}" for r in results)


def code_in(results):
    return re.search(r"with the code ([0-9a-f]{12})", " ".join(r.message for r in results)).group(1)


def confirm_all(results):
    return ",".join(re.findall(r"with the code ([0-9a-f]{12})", " ".join(r.message for r in results)))


# RFP-AC-4
@pytest.mark.parametrize("language", ["en", "pl"])
def test_a_clean_approved_request_is_written_without_a_question(tmp_path, monkeypatch, language):
    root, _path = project(tmp_path, monkeypatch, language=language)
    results = export(root)
    assert len(written(results)) == 2, [r.message for r in results]
    assert [r.status for r in results] == [CheckStatus.PASSED] * 2
    assert files(root) == ["offer-form-r1.xlsx", "rfp-r1.docx"]
    for name in files(root):
        assert file_texts(root / TO_SEND / name)


def test_the_files_hold_no_author_or_creator(tmp_path, monkeypatch):
    root, _path = project(tmp_path, monkeypatch)
    export(root)
    for name in files(root):
        with zipfile.ZipFile(root / TO_SEND / name) as archive:
            core = archive.read("docProps/core.xml").decode("utf-8")
        assert "openpyxl" not in core and "python-docx" not in core
        assert not re.search(r"<(?:dc:creator|cp:lastModifiedBy|dc:title)>[^<]", core)


@pytest.mark.parametrize("language,prefix", [("en", "DRAFT-"), ("pl", "ROBOCZE-")])
def test_a_draft_is_named_and_marked(tmp_path, monkeypatch, language, prefix):
    root, _path = project(tmp_path, monkeypatch, approved=False, language=language)
    results = export(root)
    assert len(written(results)) == 2, [r.message for r in results]
    assert files(root) == [f"{prefix}offer-form-r1.xlsx", f"{prefix}rfp-r1.docx"]


def test_a_target_git_does_not_ignore_is_refused(tmp_path, monkeypatch):
    root, _path = project(tmp_path, monkeypatch, ignore=False)
    stopped(export(root))
    assert files(root) == []


def test_old_files_stay_without_overwrite(tmp_path, monkeypatch):
    root, _path = project(tmp_path, monkeypatch)
    export(root)
    before = {n: (root / TO_SEND / n).read_bytes() for n in files(root)}
    results = export(root)
    assert not written(results)
    assert {n: (root / TO_SEND / n).read_bytes() for n in files(root)} == before
    assert len(written(export(root, overwrite=True))) == 2


@pytest.mark.parametrize("secret", [
    "the work costs 123 PLN", "see WI-003 and ROLE-001", "see knowledge/analysis/requirements.md"])
def test_a_refused_place_leaves_no_file(tmp_path, monkeypatch, secret):
    root, path = project(tmp_path, monkeypatch, approved=False)
    replace(path, "- Out: payments", f"- Out: payments\n- {secret}")
    stopped(export(root, confirm="anything"))
    assert files(root) == []


# RFP-AC-5
def test_a_hidden_name_leaves_no_file(tmp_path, monkeypatch):
    root, path = project(tmp_path, monkeypatch, approved=False)
    rows(path, "confidential", ["| Brightshop | name | replace | the shop |"])
    replace(path, "- Out: payments", "- Out: the Brightshop payments")
    assert "Brightshop" in stopped(export(root))
    assert files(root) == []


def with_offer(root, name="Example Alfa"):
    assert add_offer(root, "portal", name).status is CheckStatus.PASSED
    version = Version(1, date(2027, 1, 9), 1, parts={"PART-001": Value("price", amount=Decimal(45600))})
    result = add_version(root, "portal", "OFF-A", version, carry=False)
    assert result.status is CheckStatus.PASSED, result.message


# RFP-AC-5, RFP-AC-9
@pytest.mark.parametrize("secret,found", [("as Example Alfa does", "name"), ("we have 45 600 PLN", "price")])
def test_a_firm_or_its_price_leaves_no_file(tmp_path, monkeypatch, secret, found):
    root, path = project(tmp_path, monkeypatch, approved=False)
    replace(path, "- Out: payments", f"- Out: payments\n- {secret}")
    replace(path, KEPT % "Pages", f"{KEPT % 'Pages'}\n{KEPT % 'Example Alfa'}\n{KEPT % 'Alfa'}")
    do_approve(root, path)      # before the offers came: the round is frozen, so only the file search stops it
    with_offer(root)
    message = stopped(export(root))
    assert files(root) == []
    assert found in message and "Alfa" not in message and "600" not in message


def test_offers_that_cannot_be_read_stop_the_export(tmp_path, monkeypatch):
    root, path = project(tmp_path, monkeypatch)
    folder = root / ".zavisha" / "estimate" / "rfp" / "portal"
    folder.mkdir(parents=True)
    (folder / "offers.yml").write_bytes(b"offers: [")
    stopped(export(root))
    assert files(root) == []


def test_a_broken_rates_file_stops_the_export(tmp_path, monkeypatch):
    root, _path = project(tmp_path, monkeypatch)
    (root / ".zavisha" / "estimate" / "rates.yml").write_bytes(b"sets: [")
    stopped(export(root))
    assert files(root) == []


# RFP-AC-5
def test_no_rates_file_is_told(tmp_path, monkeypatch):
    root, _path = project(tmp_path, monkeypatch, rates=False)
    results = export(root)
    assert len(written(results)) == 2
    assert any("no rates file" in r.message and r.status is CheckStatus.UNVERIFIED for r in results)


# RFP-AC-6
def test_an_other_amount_is_shown_and_passes_only_with_the_code(tmp_path, monkeypatch):
    root, path = project(tmp_path, monkeypatch, approved=False)
    replace(path, "| 12 months |", "| 12 months, a budget of 90 000 PLN |")    # goes into both files
    asked = export(root)
    assert not written(asked) and files(root) == []
    codes = confirm_all(asked)
    assert codes.count(",") == 1
    assert len(written(export(root, confirm=codes))) == 2
    replace(path, "- In: taking orders", "- In: taking orders up to 7 000 PLN")
    again = export(root, confirm=codes, overwrite=True)
    assert not written(again)


def test_a_missing_request_is_refused(tmp_path, monkeypatch):
    root, _path = project(tmp_path, monkeypatch)
    stopped(export_request(root, "portal", 2))
    stopped(export_request(root, "nothing", 1))
    stopped(export_request(root, "../x", 1))


def test_an_edited_approved_round_is_refused(tmp_path, monkeypatch):
    root, path = project(tmp_path, monkeypatch)
    replace(path, "- Out: payments", "- Out: everything")
    stopped(export(root))
    assert files(root) == []
