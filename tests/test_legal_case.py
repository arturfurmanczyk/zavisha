from concurrent.futures import ThreadPoolExecutor
from datetime import date

import pytest

from zavisha_core import flags, legal_case
from zavisha_core.knowledge_checks import check_dead_refs, check_unique_ids
from zavisha_core.results import CheckStatus

NOW = date(2026, 3, 1)
LATER = date(2026, 4, 1)
SLUG = "newsletter"


def ok(root, op, data, now=NOW):
    result = legal_case.apply(root, SLUG, op, data, now)
    assert result.status is CheckStatus.PASSED, result.message
    return result


def refused(root, op, data):
    path = legal_case.case_path(root, SLUG)
    before = path.read_bytes()
    result = legal_case.apply(root, SLUG, op, data, NOW)
    assert result.status is CheckStatus.FAILED, result.message
    assert path.read_bytes() == before
    return result


def law_source(root):
    folder = root / "sources" / "S-001"
    folder.mkdir(parents=True)
    (folder / "S-001.md").write_text(
        "Act: DU/2000/1\nArticle: 5\n\n<!-- page: 1 -->\n\nArt. 5. Zgoda musi byc uprzednia.\n", encoding="utf-8")
    (root / "sources" / "manifest.yml").write_text(
        "sources:\n- id: S-001\n  kind: law\n  files: [S-001/S-001.md]\n  act: DU/2000/1\n  article: '5'\n"
        "  read_at: '2026-02-20T10:00:00Z'\n", encoding="utf-8")


def project(root):
    """A case with one question, LQ-001."""
    ok(root, "new", {"context": "A newsletter for clients.", "stage": "idea"})
    fid, _ = flags.add(root, "law", "e-mails are collected", "note", "test", [], NOW)
    ok(root, "question", {"flag": fid, "question": "Is consent needed?", "needed_by": "before-build",
                          "asks_about": "basis of collection"})
    return root


def answer(root, outcome, text="Yes, with conditions", form="written-outside"):
    data = {"question": "LQ-001", "form": form, "by": "external counsel", "answer": text, "outcome": outcome}
    if form != "oral":
        data["reference"] = "OP/1/2026"
    ok(root, "answer", data)


def case(root):
    return legal_case.load(root, SLUG)


def test_new_case_lists_every_area_as_not_checked(tmp_path):
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text(
        "legal: {extra_areas: [{id: pharmacy, look_for: leki}]}\n", encoding="utf-8")
    ok(tmp_path, "new", {"context": "A shop.", "stage": "idea"})
    c = case(tmp_path)
    assert [r.area for r in c.areas] == [*legal_case.AREAS, "pharmacy"]
    assert {r.result for r in c.areas} == {"not-checked"}
    assert (c.context, c.stage, c.change) == ("A shop.", "idea", "-")


def test_question_needs_an_existing_law_flag(tmp_path):
    ok(tmp_path, "new", {"stage": "idea"})
    money, _ = flags.add(tmp_path, "money", "a fee is charged", "note", "test", [], NOW)
    data = {"question": "Is it allowed?", "needed_by": "later", "asks_about": "fees"}
    for flag in ("FLAG-999", money):
        refused(tmp_path, "question", {**data, "flag": flag})


def test_unknown_key_and_missing_value_write_nothing(tmp_path):
    project(tmp_path)
    refused(tmp_path, "material", {"material": "note", "extra": "x"})
    refused(tmp_path, "material", {})


def test_area_row_is_replaced(tmp_path):
    project(tmp_path)
    refused(tmp_path, "area", {"area": "ai", "result": "nothing-seen"})
    ok(tmp_path, "area", {"area": "ai", "result": "nothing-seen", "material": "note"})
    rows = [r for r in case(tmp_path).areas if r.area == "ai"]
    assert [(r.result, r.material) for r in rows] == [("nothing-seen", "note")]


def test_provision_reads_act_and_date_from_manifest(tmp_path):
    project(tmp_path)
    law_source(tmp_path)
    ok(tmp_path, "provision", {"question": "LQ-001", "source": "S-001", "quote": "Zgoda musi byc uprzednia."})
    p = case(tmp_path).provisions[0]
    assert (p.act, p.provision, p.checked, p.state) == ("DU/2000/1", "5", "2026-02-20", "hypothesis")


def test_provision_refuses_ordinary_source(tmp_path):
    project(tmp_path)
    folder = tmp_path / "sources" / "S-002"
    folder.mkdir(parents=True)
    (folder / "S-002.md").write_text("some text\n", encoding="utf-8")
    refused(tmp_path, "provision", {"question": "LQ-001", "source": "S-002", "quote": "some text"})


def test_provision_verdict_needs_an_answer(tmp_path):
    project(tmp_path)
    law_source(tmp_path)
    ok(tmp_path, "provision", {"question": "LQ-001", "source": "S-001", "quote": "Zgoda"})
    verdict = {"question": "LQ-001", "source": "S-001", "state": "confirmed", "answer": "LA-001"}
    refused(tmp_path, "provision-verdict", verdict)
    answer(tmp_path, "clear")
    ok(tmp_path, "provision-verdict", verdict)
    assert (case(tmp_path).provisions[0].state, case(tmp_path).provisions[0].answer) == ("confirmed", "LA-001")


def test_pipe_newline_and_polish_survive_in_answer(tmp_path):  # RF-5
    project(tmp_path)
    answer(tmp_path, "clear", "Zgodne z prawem | tak,\njeśli zgoda <!-- section: answers --> jest wcześniej")
    answers = case(tmp_path).answers
    assert len(answers) == 1
    assert answers[0].answer == "Zgodne z prawem | tak, jeśli zgoda < !-- section: answers --> jest wcześniej"
    assert answers[0].outcome == "clear"


def test_answers_are_only_added(tmp_path):
    project(tmp_path)
    answer(tmp_path, "conditional")
    answer(tmp_path, "clear")
    assert [a.id for a in case(tmp_path).answers] == ["LA-001", "LA-002"]
    knowledge = tmp_path / "knowledge"
    bad = [r.message for r in check_unique_ids(knowledge) + check_dead_refs(knowledge)
           if r.status is CheckStatus.FAILED and r.message.startswith(("LQ-", "LA-", "FLAG-"))]
    assert not bad, bad


def test_new_says_which_case_was_created(tmp_path):
    assert ok(tmp_path, "new", {"stage": "idea"}).message == f"case {SLUG} created"


def test_written_answer_cites_a_document_but_never_a_law_source(tmp_path):
    project(tmp_path)
    law_source(tmp_path)
    folder = tmp_path / "sources" / "S-002"
    folder.mkdir()
    (folder / "S-002.md").write_text("Consent is required.\n", encoding="utf-8")
    data = {"question": "LQ-001", "form": "written", "by": "external counsel", "answer": "yes", "outcome": "clear",
            "reference": "OP/1/2026"}
    refused(tmp_path, "answer", {**data, "source": "S-001", "quote": "Zgoda musi byc uprzednia."})
    ok(tmp_path, "answer", {**data, "source": "S-002", "quote": "Consent is required."})
    [stored] = case(tmp_path).answers
    assert (stored.form, stored.source) == ("written", 'S-002 "Consent is required."')


def test_oral_never_replaces_written(tmp_path):
    project(tmp_path)
    answer(tmp_path, "conditional")
    answer(tmp_path, "clear", form="oral")
    holds, other = legal_case.effective_answer(case(tmp_path), "LQ-001")
    assert (holds.id, other.id) == ("LA-001", "LA-002")
    assert other.source == "user 2026-03-01"


def test_needs_more_reopens_question(tmp_path):
    project(tmp_path)
    answer(tmp_path, "clear")
    answer(tmp_path, "needs-more")
    assert legal_case.effective_answer(case(tmp_path), "LQ-001") == (None, None)


def test_decision_prefix_says_the_answer_was_oral(tmp_path):  # AC-8
    project(tmp_path)
    answer(tmp_path, "clear", form="oral")
    holds, _ = legal_case.effective_answer(case(tmp_path), "LQ-001")
    assert legal_case.decision_prefix(holds, "pl") == "LA-001, potwierdzone ustnie: "
    assert legal_case.decision_prefix(holds, "en") == "LA-001, confirmed orally: "


def test_name_like_role_is_not_stored(tmp_path):
    project(tmp_path)
    (tmp_path / ".zavisha" / "config.yml").write_text(
        "privacy: {dictionary: {persons: [Jan Testowy]}}\n", encoding="utf-8")
    refused(tmp_path, "answer", {"question": "LQ-001", "form": "oral", "by": "counsel Testowy", "answer": "yes",
                                 "outcome": "clear"})
    folder = tmp_path / "sources" / "S-002"
    folder.mkdir(parents=True)
    (folder / "S-002.md").write_text("Consent is required. Jan Testowy, counsel.\n", encoding="utf-8")
    refused(tmp_path, "answer", {"question": "LQ-001", "form": "written", "by": "external counsel", "answer": "yes",
                                 "outcome": "clear", "reference": "OP/1/2026", "source": "S-002",
                                 "quote": "Consent is required. Jan Testowy, counsel."})


@pytest.mark.parametrize("verdict,state,status", [
    ("same", "hypothesis", CheckStatus.PASSED), ("changed", "changed", CheckStatus.FAILED),
    ("repealed", "repealed", CheckStatus.FAILED), ("unavailable", "hypothesis", CheckStatus.UNVERIFIED)])
def test_recheck_keeps_the_row_and_offline_changes_nothing(tmp_path, verdict, state, status):
    project(tmp_path)
    law_source(tmp_path)
    ok(tmp_path, "provision", {"question": "LQ-001", "source": "S-001", "quote": "Zgoda"})
    before = legal_case.case_path(tmp_path, SLUG).read_bytes()
    results = legal_case.recheck(tmp_path, SLUG, LATER, compare=lambda *a: (verdict, "described"))
    assert [r.status for r in results] == [status]
    [p] = case(tmp_path).provisions
    assert p.state == state
    if verdict == "unavailable":
        assert legal_case.case_path(tmp_path, SLUG).read_bytes() == before
    else:
        assert p.checked == LATER.isoformat()


def test_parallel_writes_keep_both_rows(tmp_path):
    project(tmp_path)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda name: ok(tmp_path, "material", {"material": name}), ["first", "second"]))
    assert sorted(m[0] for m in case(tmp_path).material) == ["first", "second"]


def test_case_open_in_another_program_loses_nothing(tmp_path, monkeypatch):  # RF-4
    project(tmp_path)

    def locked(path, text):
        raise PermissionError("in use")

    monkeypatch.setattr(legal_case, "_atomic_write", locked)
    result = refused(tmp_path, "material", {"material": "note"})
    assert "other programs" in result.message


def test_malformed_case_is_error_not_skipped(tmp_path):
    project(tmp_path)
    path = legal_case.case_path(tmp_path, SLUG)
    path.write_text(path.read_text(encoding="utf-8").replace("| LQ-001 |", "| LQ-001 | extra |"), encoding="utf-8")
    with pytest.raises(legal_case.CaseError):
        legal_case.cases(tmp_path)
    assert legal_case.apply(tmp_path, SLUG, "material", {"material": "note"}, NOW).status is CheckStatus.ERROR


def test_region_tag_of_the_language_keeps_the_polish_prefix():
    answer = legal_case.Answer("LA-001", "LQ-001", "oral", "radca", "2026-12-23", "-", "Tak", "clear", "-", 1)
    assert legal_case.decision_prefix(answer, "pl-PL") == "LA-001, potwierdzone ustnie: "
