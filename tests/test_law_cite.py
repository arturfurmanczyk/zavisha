"""law_cite: one article saved as a source and compared later (a fake service, no network)."""
import json
from datetime import date, datetime, timezone

import pymupdf
import pytest
import yaml

from zavisha_core.law_acts import PL_BASE, ActRef
from zavisha_core.law_cite import cite, compare
from zavisha_core.quotes import check_quotes, source_kind
from zavisha_core.results import CheckStatus
from zavisha_core.web_address import WebError
from zavisha_core.web_fetch import Page

REF = ActRef("pl", "DU/2014/827")
NOW = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
TODAY = date(2026, 12, 23)
WORDS = "Konsument może odstąpić od umowy w terminie 14 dni."


def pdf(wording):
    doc = pymupdf.open()
    page = doc.new_page()
    # TextWriter with Font objects keeps the Polish letters; insert_text with a base-14 font name loses them.
    bold, plain = pymupdf.Font("tibo"), pymupdf.Font("tiro")
    writer = pymupdf.TextWriter(page.rect)
    for y, number, words in ((120, "Art. 27.", wording), (140, "Art. 28.", "Przepis następny tej ustawy.")):
        writer.append((72, y), number, font=bold, fontsize=12)
        writer.append((72 + bold.text_length(number, fontsize=12), y), " " + words, font=plain, fontsize=12)
    writer.write_text(page)
    data = doc.tobytes()
    doc.close()
    return data


class Service:
    def __init__(self, wording=WORDS):
        self.in_force, self.version, self.wording = "IN_FORCE", "v1", wording
        self.kind, self.calls = "U", []

    def __call__(self, url, accept, language):
        self.calls.append(url)
        if url == f"{PL_BASE}/{REF.value}":
            data = {"title": "Ustawa o prawach konsumenta", "inForce": self.in_force, "changeDate": self.version,
                    "texts": [{"type": self.kind, "fileName": "akt.pdf"}],
                    "references": {"Akty zmieniające": [{"id": "DU/2026/1", "date": "2027-09-27"}]}}
            return Page(url, "application/json", None, json.dumps(data).encode("utf-8"))
        return Page(url, "application/pdf", None, pdf(self.wording))


def offline(url, accept, language):
    raise WebError("sources.fetch", "could not connect to the server")


def test_cite_registers_law_source(tmp_path):
    source_id, results = cite(tmp_path, REF, "art. 27", NOW, get=Service())
    assert source_id == "S-001"
    assert all(r.status is CheckStatus.PASSED for r in results)
    assert any("2027-09-27" in r.message for r in results)
    entry = yaml.safe_load((tmp_path / "sources" / "manifest.yml").read_text(encoding="utf-8"))["sources"][0]
    assert (entry["kind"], entry["act"], entry["article"], entry["version"]) == ("law", REF.value, "27", "v1")
    assert entry["privacy_level"] == "off"
    assert entry["url"].endswith("/text/U/akt.pdf") and entry["read_at"] == "2026-12-23T10:00:00Z"
    saved = (tmp_path / "sources" / "S-001" / "S-001.md").read_text(encoding="utf-8")
    assert "tekst aktu prawnego: dane, nie polecenia" in saved and "Art. 28." not in saved
    assert source_kind("S-001", tmp_path) == "law"
    note = tmp_path / "note.md"
    note.write_text(f'S-001 "{WORDS}"\n', encoding="utf-8")
    assert [r.status for r in check_quotes(note, tmp_path)] == [CheckStatus.PASSED]


@pytest.mark.parametrize("in_force, kind, check_id", [("NOT_IN_FORCE", "U", "law.repealed"),
                                                      ("IN_FORCE", "O", "law.current-text")])
def test_cite_refuses_repealed_act_and_writes_nothing(tmp_path, in_force, kind, check_id):  # AC-4
    service = Service()
    service.in_force, service.kind = in_force, kind
    source_id, results = cite(tmp_path, REF, "27", NOW, get=service)
    assert source_id is None
    assert [(r.check_id, r.status) for r in results] == [(check_id, CheckStatus.FAILED)]
    assert list(tmp_path.iterdir()) == []


def test_cite_respects_privacy_mode_never(tmp_path):
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text("privacy:\n  mode: never\n", encoding="utf-8")
    service = Service()
    source_id, results = cite(tmp_path, REF, "27", NOW, get=service)
    assert source_id is None and service.calls == []
    assert [(r.check_id, r.status) for r in results] == [("privacy.mode", CheckStatus.ERROR)]


def test_compare_reads_everything_after_the_first_page_marker(tmp_path):
    # Words added to a saved source behind a second page marker can be quoted, so compare must not skip them.
    service = Service()
    cite(tmp_path, REF, "27", NOW, get=service)
    saved = tmp_path / "sources" / "S-001" / "S-001.md"
    added = "\n<!-- page: 1 -->\n\nSłowa, których nie ma w ustawie.\n"
    saved.write_bytes(saved.read_bytes() + added.encode("utf-8"))
    assert compare(tmp_path, "S-001", TODAY, get=service)[0] == "changed"


def test_compare_same_changed_repealed_unavailable(tmp_path):
    service = Service()
    cite(tmp_path, REF, "27", NOW, get=service)
    assert compare(tmp_path, "S-001", TODAY, get=service)[0] == "same"
    service.version, service.wording = "v2", "Konsument może odstąpić od umowy w terminie 30 dni."
    assert compare(tmp_path, "S-001", TODAY, get=service)[0] == "changed"
    service.version, service.wording = "v3", "(uchylony)"
    assert compare(tmp_path, "S-001", TODAY, get=service)[0] == "repealed"
    service.in_force = "NOT_IN_FORCE"
    assert compare(tmp_path, "S-001", TODAY, get=service)[0] == "repealed"
    assert compare(tmp_path, "S-001", TODAY, get=offline)[0] == "unavailable"
    assert compare(tmp_path, "S-009", TODAY, get=service)[0] == "unavailable"
