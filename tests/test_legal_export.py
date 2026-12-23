"""The brief in Word: exported, saved and read back."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import zipfile
from datetime import date
from pathlib import Path

import pytest

from zavisha_core.artifact import parse_artifact
from zavisha_core import flags, legal_brief, legal_case, legal_export
from zavisha_core.legal_brief import Term
from zavisha_core.legal_export import export, leaks, replace_terms
from zavisha_core.results import CheckStatus
from zavisha_core.spec_engine import run_bounded

docx = pytest.importorskip("docx")

NOW = date(2026, 3, 1)
SLUG = "newsletter"
QUOTE = "Zgoda musi byc uprzednia."
SCRIPT = Path(__file__).resolve().parents[1] / "plugins" / "legal" / "scripts" / "legal.py"


def T(term, replace_with="bank", decision="replace", kind="name"):
    return Term(term, kind, decision, replace_with)


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True, text=True, encoding="utf-8")


def ok(root, op, data):
    result = legal_case.apply(root, SLUG, op, data, NOW)
    assert result.status is CheckStatus.PASSED, result.message


def ask(root, question):
    fid, _ = flags.add(root, "law", "e-mails are collected", "note", "test", [], NOW)
    ok(root, "question", {"flag": fid, "question": question, "needed_by": "before-build", "asks_about": "collection"})


def write(path, section, text):
    marker = f"<!-- section: {section} -->\n"
    head, _, tail = path.read_text(encoding="utf-8").partition(marker)
    title, _, rest = tail.partition("\n")
    path.write_bytes(f"{head}{marker}{title}\n\n{text}\n{rest}".encode("utf-8"))


def edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_bytes(text.replace(old, new, 1).encode("utf-8"))


def make(root, config="", decide=True, ignore="exports/\n"):
    """An external brief with one question and the term Allegro in prose, a heading, a table and a description."""
    _git(root, "init", "-b", "main")
    (root / ".gitignore").write_text(ignore, encoding="utf-8")
    if config:
        (root / ".zavisha").mkdir()
        (root / ".zavisha" / "config.yml").write_text(config, encoding="utf-8")
    folder = root / "sources" / "S-001"
    folder.mkdir(parents=True)
    (folder / "S-001.md").write_text(f"<!-- page: 1 -->\n\nArt. 5. {QUOTE}\n", encoding="utf-8")
    (root / "sources" / "manifest.yml").write_text(
        "sources:\n- id: S-001\n  kind: law\n  files: [S-001/S-001.md]\n  act: DU/2000/1\n  article: '5'\n"
        "  read_at: '2026-02-20T10:00:00Z'\n", encoding="utf-8")
    ok(root, "new", {"stage": "idea"})
    ask(root, "is consent needed?")
    ok(root, "provision", {"question": "LQ-001", "source": "S-001", "quote": QUOTE})
    path, _ = legal_brief.create(root, SLUG, "external", NOW)
    write(path, "summary", "### Allegro orders\n\nWe sell through **Allegro** and _allegro_ (FLAG-001, INT-001@00:01:02).")
    write(path, "what-we-build", "| part | shop |\n|---|---|\n| orders | ALLEGRO |")
    edit(path, "| note | - |", "| INT-001 | talk with the allegro team in spring |")
    assert legal_brief.refresh_terms(root, path).status is CheckStatus.PASSED
    if decide:
        result = legal_brief.decide_terms(root, path, [
            {"term": "Allegro", "decision": "replace", "replace_with": "a marketplace"}])
        assert result.status is CheckStatus.PASSED, result.message
    return path


def exported(root):
    folder = root / "exports" / "legal"
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def the_file(root):
    [name] = exported(root)
    return root / "exports" / "legal" / name


def words(path):
    return "\n".join(legal_export._texts(path))


def written(results):
    assert results[0].check_id == "legal.export" and results[0].status is CheckStatus.PASSED, results
    assert not [r for r in results if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)], results
    assert results[-1].check_id == "legal.names" and results[-1].status is CheckStatus.UNVERIFIED
    return results


def refused(results):
    assert results[0].check_id == "legal.export" and results[0].status is CheckStatus.FAILED, results
    return results[0].message


# --- terms ------------------------------------------------------------------------------------------------------

def test_replaced_term_is_nowhere_in_the_file(tmp_path):  # AC-6
    make(tmp_path)
    written(export(tmp_path, SLUG, 1))
    path = the_file(tmp_path)
    with zipfile.ZipFile(path) as archive:  # every part, so also headers, footers and properties
        everything = "".join(archive.read(n).decode("utf-8", "replace") for n in archive.namelist())
    assert "allegro" not in everything.lower()
    text = words(path)
    assert "a marketplace orders" in text and "We sell through a marketplace and a marketplace" in text
    assert "talk with the a marketplace team in spring" in text


def test_open_term_makes_no_file(tmp_path):  # AC-6
    make(tmp_path, decide=False)
    assert "legal.brief-confidential" in refused(export(tmp_path, SLUG, 1))
    assert not (tmp_path / "exports").exists()


def test_leak_split_over_runs_is_found(tmp_path):  # RF-3
    document = docx.Document()
    paragraph = document.add_paragraph("sold on ")
    paragraph.add_run("Alle").bold = True
    paragraph.add_run("gro")
    document.save(str(tmp_path / "split.docx"))
    assert leaks(tmp_path / "split.docx", [T("Allegro"), T("PKO")]) == ["Allegro"]


@pytest.mark.parametrize("place", ["header", "footer", "table", "property", "soft hyphen"])
def test_leak_outside_plain_paragraphs_is_found(tmp_path, place):  # RF-3
    document = docx.Document()
    if place == "header":
        document.sections[0].header.paragraphs[0].text = "ALLEGRO"
    elif place == "footer":
        document.sections[0].footer.paragraphs[0].text = "allegro"
    elif place == "table":
        document.add_table(rows=1, cols=1).cell(0, 0).text = "Allegro"
    elif place == "property":
        document.core_properties.title = "Allegro"
    else:
        document.add_paragraph("Alle\u00adgro")
    document.save(str(tmp_path / "x.docx"))
    assert leaks(tmp_path / "x.docx", [T("Allegro")]) == ["Allegro"]
    assert leaks(tmp_path / "x.docx", [T("Allegro", decision="keep")]) == []


def test_term_split_by_markup_stops_the_export(tmp_path):  # RF-3, AC-6
    path = make(tmp_path)
    write(path, "assumptions", "sold on **alle**gro")
    written(export(tmp_path, SLUG, 1))
    assert "allegro" not in words(the_file(tmp_path)).lower()


def test_short_term_does_not_damage_other_words():
    assert replace_terms("PKO i PKOWIEC", [T("PKO")]) == "bank i PKOWIEC"


def test_longest_term_wins_and_a_line_break_does_not_hide_it():
    terms = [T("Allegro", "a shop"), T("Allegro Pay", "a payment")]
    assert replace_terms("allegro\npay, Allegro", terms) == "a payment, a shop"


def test_amount_is_not_replaced_inside_a_longer_number():
    terms = [T("100 zł", "a small fee", kind="amount")]
    assert replace_terms("100 zł, 2.100 zł", terms) == "a small fee, 2.100 zł"


def test_replacement_is_shown_as_written(tmp_path):
    path = make(tmp_path, decide=False)
    legal_brief.decide_terms(tmp_path, path, [
        {"term": "Allegro", "decision": "replace", "replace_with": "shop *A* | [B]"}])
    written(export(tmp_path, SLUG, 1))
    # heading, two in the sentence, the description in it, the table, the source of the fact
    assert words(the_file(tmp_path)).count("shop *A* | [B]") == 6


# --- content ----------------------------------------------------------------------------------------------------

def test_confidential_table_and_internal_ids_are_absent(tmp_path):
    make(tmp_path)
    written(export(tmp_path, SLUG, 1))
    path = the_file(tmp_path)
    text = words(path)
    for absent in ("FLAG-", "S-001", "INT-", "Confidential", "Replace with"):
        assert absent not in text
    assert "(LQ-001, talk with the a marketplace team in spring)" in text
    assert QUOTE in text and "DU/2000/1, art. 5" in text
    properties = docx.Document(str(path)).core_properties
    assert (properties.author, properties.last_modified_by, properties.comments) == ("", "", "")


def test_answer_box_per_question(tmp_path):
    path = make(tmp_path)
    ask(tmp_path, "how long?")
    ok(tmp_path, "provision-missing", {"question": "LQ-002", "reason": "nothing in the act"})
    row = next(line for line in path.read_text(encoding="utf-8").split("\n") if line.startswith("| LQ-001 |"))
    edit(path, row, f"{row}\n| LQ-002 | later | how long? | no provision found: nothing in the act | - | 2026-03-01 |")
    written(export(tmp_path, SLUG, 1))
    document = docx.Document(str(the_file(tmp_path)))
    boxes = [t.cell(0, 0).text.strip() for t in document.tables if len(t.columns) == 1]
    assert boxes == ["LQ-001. Answer:", "LQ-002. Answer:"]
    assert "no provision found: nothing in the act" in [p.text for p in document.paragraphs]
    assert [row.cells[0].text for row in document.tables[-1].rows] == ["Role:", "Date:", "Reference of the opinion:"]


@pytest.mark.parametrize(("config", "prefix", "header", "labels"), [
    ("language: pl\n", "ROBOCZE-", "WERSJA ROBOCZA, niezatwierdzona",
     ("LQ-001. Odpowiedź:", "przed budową", "Znak opinii:", "Pakiet pytań 1, wersja 0.1, 2026-03-01")),
    ("", "DRAFT-", "DRAFT, not approved",
     ("LQ-001. Answer:", "before build", "Reference of the opinion:", "Brief 1, version 0.1, 2026-03-01")),
])
def test_polish_and_english_labels(tmp_path, config, prefix, header, labels):
    make(tmp_path, config)
    written(export(tmp_path, SLUG, 1))
    path = the_file(tmp_path)
    assert path.name == f"{prefix}newsletter-1.docx"
    text = words(path)
    assert all(label in text for label in (header, *labels))


def test_every_label_has_a_polish_translation():
    polish = legal_export._labels("pl")
    assert polish.keys() == legal_export.LABELS.keys()
    assert not [key for key, text in legal_export.LABELS.items() if polish[key] == text]


# --- draft and approved -----------------------------------------------------------------------------------------

def test_draft_is_marked_in_name_and_header(tmp_path):
    make(tmp_path)
    written(export(tmp_path, SLUG, 1))
    assert exported(tmp_path) == ["DRAFT-newsletter-1.docx"]
    sections = docx.Document(str(the_file(tmp_path))).sections
    assert [s.header.paragraphs[0].text for s in sections] == ["DRAFT, not approved"]


def approve(root, path):
    stamp = legal_brief.body_hash(parse_artifact(path))
    edit(path, "status: draft", f"status: approved\napproved_body: {stamp}")
    edit(path, 'version: "0.1"', 'version: "0.2"')
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "approved")


def test_approved_brief_has_no_draft_mark(tmp_path):
    approve(tmp_path, make(tmp_path))
    written(export(tmp_path, SLUG, 1))
    assert exported(tmp_path) == ["newsletter-1.docx"]
    text = words(the_file(tmp_path))
    assert "DRAFT" not in text and "version 0.2" in text


def test_brief_edited_after_approval_is_not_exported_as_approved(tmp_path):
    path = make(tmp_path)
    approve(tmp_path, path)
    write(path, "assumptions", "one more thing")
    results = written(export(tmp_path, SLUG, 1))
    assert exported(tmp_path) == ["DRAFT-newsletter-1.docx"]
    assert any("changed after its approval" in r.message for r in results)


# --- writing ----------------------------------------------------------------------------------------------------

def test_folder_not_ignored_is_refused(tmp_path):
    make(tmp_path, ignore="other/\n")
    assert "not ignored" in refused(export(tmp_path, SLUG, 1))
    assert not (tmp_path / "exports").exists()


def test_missing_git_is_a_refusal(tmp_path):
    make(tmp_path)

    def no_git(cmd, **kwargs):
        raise FileNotFoundError("git")

    assert "git is not installed" in refused(export(tmp_path, SLUG, 1, run=no_git))
    assert not (tmp_path / "exports").exists()


def test_existing_file_kept_without_overwrite(tmp_path):
    make(tmp_path)
    written(export(tmp_path, SLUG, 1))
    path = the_file(tmp_path)
    path.write_bytes(b"notes of the user")
    [row] = export(tmp_path, SLUG, 1)
    assert row.status is CheckStatus.UNVERIFIED and "already exists; ask the user" in row.message
    assert path.read_bytes() == b"notes of the user"
    written(export(tmp_path, SLUG, 1, overwrite=True))
    assert path.read_bytes() != b"notes of the user"


def test_failure_leaves_no_file(tmp_path, monkeypatch):
    make(tmp_path)
    monkeypatch.setattr(legal_export, "leaks", lambda path, terms: ["Allegro"])
    assert "'Allegro'" in refused(export(tmp_path, SLUG, 1))
    assert exported(tmp_path) == []


@pytest.mark.parametrize("lost", ["brief", "case"])
def test_brief_or_case_lost_after_the_checks_is_refused(tmp_path, monkeypatch, lost):
    path = make(tmp_path)
    check = legal_brief.blockers

    def then_lost(root, brief):
        results = check(root, brief)
        if lost == "brief":
            path.write_bytes(b"no frontmatter\n")
        else:
            legal_case.case_path(tmp_path, SLUG).unlink()
        return results

    monkeypatch.setattr(legal_brief, "blockers", then_lost)
    assert "the brief or its case cannot be read" in refused(export(tmp_path, SLUG, 1))
    assert exported(tmp_path) == []


def test_personal_data_in_the_finished_file_leaves_no_file(tmp_path, monkeypatch):
    make(tmp_path)
    monkeypatch.setattr(legal_export, "_texts", lambda path: ["the number is 44051401359"])
    message = refused(export(tmp_path, SLUG, 1))
    assert "pesel" in message and "44051401359" not in message
    assert exported(tmp_path) == []


def test_locked_file_gives_plain_message(tmp_path, monkeypatch):  # RF-4
    make(tmp_path)
    written(export(tmp_path, SLUG, 1))
    path = the_file(tmp_path)
    before = path.read_bytes()

    def locked(source, target):
        raise PermissionError("in use")

    monkeypatch.setattr(legal_export.os, "replace", locked)
    message = refused(export(tmp_path, SLUG, 1, overwrite=True))
    assert "close it in Word" in message and "nothing was written" in message
    assert exported(tmp_path) == [path.name] and path.read_bytes() == before


def test_replaced_term_in_the_file_name_is_reported(tmp_path):
    path = make(tmp_path)
    result = legal_brief.decide_terms(tmp_path, path, [
        {"term": "newsletter", "decision": "replace", "replace_with": "a mailing"}])
    assert result.status is CheckStatus.PASSED, result.message
    results = written(export(tmp_path, SLUG, 1))
    assert any("rename the file" in r.message for r in results)


def test_names_row_differs_when_the_local_model_ran(tmp_path):
    make(tmp_path, "privacy: {level: full}\n")
    exit_codes = [0, 3]

    def run(cmd, **kwargs):
        if cmd[0] != "uv":
            return run_bounded(cmd, **kwargs)
        start = json.loads(kwargs["input"])["text"].index("consent")
        spans = [{"start": start, "end": start + 7, "label": "person", "score": 0.9}]
        return subprocess.CompletedProcess(cmd, exit_codes.pop(0), json.dumps({"spans": spans}), "")

    ran = written(export(tmp_path, SLUG, 1, run=run))[-1].message
    missing = written(export(tmp_path, SLUG, 1, overwrite=True, run=run))[-1].message
    assert "marked 1 possible name" in ran and "consent" not in ran
    assert "names of people are not detected" in missing and "did not run" in missing


def test_script_exports_the_newest_brief(tmp_path, monkeypatch, capsys):
    make(tmp_path)
    monkeypatch.setattr(sys, "path", [*sys.path])
    spec = importlib.util.spec_from_file_location("legal_script_export", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert script.main(["export", "--slug", SLUG, "--root", str(tmp_path)]) == 2  # names are always unverified
    assert exported(tmp_path) == ["DRAFT-newsletter-1.docx"]
    assert "legal.names" in capsys.readouterr().out
    assert '"python-docx>=1.2.0"' in SCRIPT.read_text(encoding="utf-8").split("# ///\n")[0]
