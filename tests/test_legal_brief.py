import re
from datetime import date

from zavisha_core import analysis_checks, flags, legal_brief, legal_case
from zavisha_core.artifact import parse_artifact
from zavisha_core.legal_brief import similar_forms
from zavisha_core.results import CheckStatus

NOW = date(2026, 3, 1)
SLUG = "newsletter"
QUOTE = "Zgoda musi byc uprzednia."


def ok(root, op, data):
    result = legal_case.apply(root, SLUG, op, data, NOW)
    assert result.status is CheckStatus.PASSED, result.message


def ask(root, needed_by, question):
    fid, _ = flags.add(root, "law", "e-mails are collected", "note", "test", [], NOW)
    ok(root, "question", {"flag": fid, "question": question, "needed_by": needed_by, "asks_about": "collection"})


def project(root):
    folder = root / "sources" / "S-001"
    folder.mkdir(parents=True)
    (folder / "S-001.md").write_text(f"<!-- page: 1 -->\n\nArt. 5. {QUOTE}\n", encoding="utf-8")
    (root / "sources" / "manifest.yml").write_text(
        "sources:\n- id: S-001\n  kind: law\n  files: [S-001/S-001.md]\n  act: DU/2000/1\n  article: '5'\n"
        "  read_at: '2026-02-20T10:00:00Z'\n", encoding="utf-8")
    ok(root, "new", {"stage": "idea"})
    ask(root, "before-build", "is consent needed?")
    ok(root, "provision", {"question": "LQ-001", "source": "S-001", "quote": QUOTE})
    return root


def make(root, audience="internal"):
    path, results = legal_brief.create(root, SLUG, audience, NOW)
    assert not [r for r in results if r.status is CheckStatus.FAILED], results
    return path


def write(path, section, text):
    marker = f"<!-- section: {section} -->\n"
    head, _, tail = path.read_text(encoding="utf-8").partition(marker)
    title, _, rest = tail.partition("\n")
    path.write_bytes(f"{head}{marker}{title}\n\n{text}\n{rest}".encode("utf-8"))


def reword(path, name, described):
    """What Zavisha does before an export: the brief is written without the hidden name."""
    head, marker, tail = path.read_text(encoding="utf-8").partition("<!-- section: confidential -->")
    front, fence, body = head.rpartition("\n---\n")
    body = re.sub(rf"(?<![^\W_]){re.escape(name)}(?![^\W_])", lambda _: described, body, flags=re.IGNORECASE)
    path.write_bytes(f"{front}{fence}{body}{marker}{tail}".encode("utf-8"))


def failed(results):
    return [r for r in results if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)]


def test_create_orders_questions_by_needed_by(tmp_path):
    project(tmp_path)
    ask(tmp_path, "later", "how long?")
    ask(tmp_path, "before-launch", "who reads it?")
    text = make(tmp_path).read_text(encoding="utf-8")
    assert text.index("| LQ-001 |") < text.index("| LQ-003 |") < text.index("| LQ-002 |")


def test_create_does_not_duplicate_a_draft_and_passes_blockers(tmp_path):
    path = make(project(tmp_path))
    again, results = legal_brief.create(tmp_path, SLUG, "internal", NOW)
    assert again == path and failed(results)
    assert not failed(legal_brief.blockers(tmp_path, path))


def test_missing_provision_says_not_found(tmp_path):
    project(tmp_path)
    ask(tmp_path, "later", "how long?")
    ok(tmp_path, "provision-missing", {"question": "LQ-002", "reason": "nothing in the act"})
    text = make(tmp_path).read_text(encoding="utf-8")
    assert "no provision found: nothing in the act" in text


def test_every_untouched_area_is_named_in_not_checked(tmp_path):
    text = make(project(tmp_path)).read_text(encoding="utf-8")
    section = text.split("<!-- section: not-checked -->")[1].split("<!-- section:")[0]
    for area in legal_case.AREAS:
        assert f"- {area}: not-checked" in section


def test_external_with_open_term_cannot_be_approved(tmp_path):
    path = make(project(tmp_path), "external")
    write(path, "summary", "We sell through Allegro.")
    assert legal_brief.refresh_terms(tmp_path, path).status is CheckStatus.PASSED
    before = path.read_bytes()
    rows = legal_brief.blockers(tmp_path, path)
    assert [r for r in failed(rows) if r.check_id == "legal.brief-confidential"]
    assert path.read_bytes() == before
    result = legal_brief.decide_terms(tmp_path, path,
                                      [{"term": "Allegro", "decision": "replace", "replace_with": "a marketplace"}])
    assert result.status is CheckStatus.PASSED, result.message
    assert not failed(legal_brief.blockers(tmp_path, path))


def test_internal_defaults_to_keep(tmp_path):
    path = make(project(tmp_path))
    write(path, "summary", "We sell through Allegro.")
    legal_brief.refresh_terms(tmp_path, path)
    assert [(t.term, t.decision) for t in legal_brief.terms(path)] == [("Allegro", "keep-internal")]


def test_similar_forms_finds_polish_inflection():
    assert similar_forms("Allegro", "w Allegrze i na Allegro") == ["Allegrze"]


def test_refresh_keeps_decisions_and_adds_new_terms(tmp_path):
    path = make(project(tmp_path), "external")
    write(path, "summary", "We sell through Allegro.")
    legal_brief.refresh_terms(tmp_path, path)
    legal_brief.decide_terms(tmp_path, path, [{"term": "Allegro", "decision": "keep"}])
    write(path, "what-we-build", "The offers in Allegrze cost 100 zł.")
    legal_brief.refresh_terms(tmp_path, path)
    found = {t.term: t.decision for t in legal_brief.terms(path)}
    assert found == {"Allegro": "keep", "Allegrze": "", "100 zł": ""}  # "keep" is never taken over


def test_term_inside_a_law_quote_cannot_be_replaced(tmp_path):
    path = make(project(tmp_path), "external")
    before = path.read_bytes()
    result = legal_brief.decide_terms(tmp_path, path,
                                      [{"term": "Zgoda", "decision": "replace", "replace_with": "a permission"}])
    assert result.status is CheckStatus.FAILED and "more exact term" in result.message
    assert path.read_bytes() == before


def test_pesel_in_brief_blocks_and_is_not_printed(tmp_path):
    path = make(project(tmp_path))
    write(path, "summary", "the number is 44051401359")
    rows = legal_brief.blockers(tmp_path, path)
    hits = [r for r in failed(rows) if r.check_id == "legal.brief"]
    assert hits and "pesel" in hits[0].message
    assert not any("44051401359" in r.message for r in rows)


def test_changed_or_repealed_provision_blocks(tmp_path):
    path = make(project(tmp_path))
    for verdict in ("changed", "repealed"):
        legal_case.recheck(tmp_path, SLUG, NOW, compare=lambda *_, v=verdict: (v, "new wording"))
        assert [r for r in failed(legal_brief.blockers(tmp_path, path)) if r.check_id == "legal.brief"]


def test_possible_personal_data_blocks_too(tmp_path):
    path = make(project(tmp_path))
    write(path, "summary", "the number is 44051401358")  # wrong checksum
    assert [r for r in failed(legal_brief.blockers(tmp_path, path)) if r.check_id == "legal.brief"]


def test_brief_older_than_the_case_blocks(tmp_path):
    project(tmp_path)
    ask(tmp_path, "later", "how long?")
    path = make(tmp_path)

    def messages():
        return " / ".join(r.message for r in failed(legal_brief.blockers(tmp_path, path)))

    assert "does not record it" in messages()
    ok(tmp_path, "provision", {"question": "LQ-002", "source": "S-001", "quote": QUOTE})
    assert "has a current provision" in messages()
    ask(tmp_path, "later", "who reads it?")
    assert "LQ-003 of the case is not in the brief" in messages()


def test_dropped_provision_row_blocks(tmp_path):
    path = make(project(tmp_path))
    lines = path.read_text(encoding="utf-8").split("\n")
    row = next(line for line in lines if line.startswith("| LQ-001 |"))
    cells = row.split("|")
    cells[4:7] = [" no provision found ", " - ", " - "]
    path.write_bytes("\n".join("|".join(cells) if line == row else line for line in lines).encode("utf-8"))
    messages = [r.message for r in failed(legal_brief.blockers(tmp_path, path))]
    assert any("is not in the brief" in m for m in messages)


def test_artifact_checks_include_the_checks_of_a_brief(tmp_path):
    path = make(project(tmp_path))
    write(path, "summary", "the number is 44051401359")
    rows = analysis_checks.check_artifact(parse_artifact(path), tmp_path, "en")
    assert [r for r in failed(rows) if r.check_id == "legal.brief" and "pesel" in r.message]
    assert {"legal.provision", "legal.brief-confidential"} <= {r.check_id for r in rows}


def test_system_and_stakeholder_names_of_knowledge_are_candidates(tmp_path):
    folder = tmp_path / "knowledge"
    folder.mkdir()
    (folder / "architecture.md").write_text(
        "| ID | Name |\n|---|---|\n| SYS-001 | old ledger |\n| STK-001 | sales team |\n", encoding="utf-8")
    text = "<!-- section: summary -->\nthe sales team types orders into the old ledger.\n"
    found = {t.term: t.kind for t in legal_brief.candidates(tmp_path, text)}
    assert found == {"old ledger": "system", "sales team": "party"}


def test_long_brief_and_missing_deadline_only_warn(tmp_path):
    path = make(project(tmp_path))

    def warnings():
        rows = legal_brief.blockers(tmp_path, path)
        assert not failed(rows)
        return [r.message for r in rows if r.status is CheckStatus.UNVERIFIED]

    assert warnings() == ["no date of the decision"]
    write(path, "decision", "decide by 2026-04-01")
    count = legal_brief.word_count(path.read_text(encoding="utf-8"))
    write(path, "summary", " ".join(["word"] * (900 - count)))
    assert warnings() == []
    write(path, "assumptions", "more")
    assert len(warnings()) == 1


def facts(path):
    section = path.read_text(encoding="utf-8").split("<!-- section: facts -->")[1].split("<!-- section:")[0]
    return [line.strip().strip("|").split("|")[-1].strip() for line in section.splitlines()
            if line.startswith("| FLAG-")]


def flag_question(root, source):
    fid, _ = flags.add(root, "law", f"fact from {source}", source, "test", [], NOW)
    ok(root, "question", {"flag": fid, "question": "may we?", "needed_by": "later", "asks_about": "collection"})


def test_described_as_comes_from_the_recorded_sources(tmp_path):
    project(tmp_path)
    manifest = tmp_path / "sources" / "manifest.yml"
    manifest.write_text(manifest.read_text(encoding="utf-8")
                        + "- id: S-002\n  kind: docx\n  date: '2026-01-12'\n  original_name: Jan Kowalski.docx\n"
                        + "- id: S-003\n  kind: audio\n", encoding="utf-8")
    flag_question(tmp_path, 'S-002#page-1 "we send it"')
    flag_question(tmp_path, "INT-001@00:01:02 and S-003")
    flag_question(tmp_path, "S-099")  # not in the manifest: nothing is known about it
    path = make(tmp_path)
    assert facts(path) == ["-",  # "note" is free text
                           "a document added to the project on 2026-01-12", "an interview; a recording", "-"]


def test_described_as_is_in_the_content_language(tmp_path):
    project(tmp_path)
    (tmp_path / ".zavisha").mkdir(exist_ok=True)
    (tmp_path / ".zavisha" / "config.yml").write_text("language: pl\n", encoding="utf-8")
    flag_question(tmp_path, "INT-001")
    assert facts(make(tmp_path))[-1] == "wywiad"


def test_rebuild_rewrites_described_as_and_keeps_words_only_where_no_source_is_recorded(tmp_path):
    project(tmp_path)
    flag_question(tmp_path, "INT-001")
    path = make(tmp_path)
    text = path.read_text(encoding="utf-8").replace("| an interview |", "| a call with the sales department |")
    text = text.replace("| note | - |", "| note | the user's own words |")
    path.write_bytes(text.encode("utf-8"))
    legal_brief.create(tmp_path, SLUG, "internal", NOW, rebuild=True)
    assert facts(path) == ["the user's own words", "an interview"]
