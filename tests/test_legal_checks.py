import shutil
from datetime import date, datetime, timedelta

import pytest

from zavisha_core import flags, legal_case, legal_checks
from zavisha_core.approval import approve
from zavisha_core.artifact import parse_artifact
from zavisha_core.changes import new_change
from zavisha_core.gates import run_b1
from zavisha_core.knowledge_checks import lint_knowledge
from zavisha_core.results import CheckStatus

TODAY = date.today()
SLUG = "newsletter"
PASSED, FAILED, UNVERIFIED = CheckStatus.PASSED, CheckStatus.FAILED, CheckStatus.UNVERIFIED


def ok(root, op, data):
    result = legal_case.apply(root, SLUG, op, data, TODAY)
    assert result.status is PASSED, result.message


def source(root, sid="S-001", kind="law", text="Art. 5. Zgoda musi byc uprzednia."):
    folder = root / "sources" / sid
    folder.mkdir(parents=True)
    (folder / f"{sid}.md").write_text(f"Article: 5\n\n<!-- page: 1 -->\n\n{text}\n", encoding="utf-8")
    manifest = root / "sources" / "manifest.yml"
    before = manifest.read_text(encoding="utf-8") if manifest.is_file() else "sources:\n"
    extra = f"  act: DU/2000/1\n  article: '5'\n  read_at: '{TODAY.isoformat()}'\n" if kind == "law" else ""
    manifest.write_text(before + f"- id: {sid}\n  kind: {kind}\n  files: [{sid}/{sid}.md]\n{extra}", encoding="utf-8")


def project(root, provision=True):
    """A case with one question LQ-001, a quoted provision and every area looked at."""
    ok(root, "new", {"context": "A newsletter for clients.", "stage": "idea"})
    for area in legal_case.AREAS:
        ok(root, "area", {"area": area, "result": "nothing-seen", "material": "note"})
    fid, _ = flags.add(root, "law", "e-mails are collected", "note", "test", [], TODAY)
    ok(root, "question", {"flag": fid, "question": "Is consent needed?", "needed_by": "before-build",
                          "asks_about": "basis of collection"})
    if provision:
        source(root)
        ok(root, "provision", {"question": "LQ-001", "source": "S-001", "quote": "Zgoda musi byc uprzednia."})
    return root


def answer(root, outcome="clear", text="Yes, with conditions", form="written-outside"):
    data = {"question": "LQ-001", "form": form, "by": "external counsel", "answer": text, "outcome": outcome}
    if form != "oral":
        data["reference"] = "OP/1/2026"
    ok(root, "answer", data)


def edit(root, old, new):
    path = legal_case.case_path(root, SLUG)
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def checks(root, check_id, lang="en"):
    art = parse_artifact(legal_case.case_path(root, SLUG))
    return [r for r in legal_checks.check_case(art, root, lang) if r.check_id == check_id]


def statuses(root, check_id):
    return {r.status for r in checks(root, check_id)}


def rules(root, *cells):
    path = root / "knowledge" / "domain.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = "".join(f"| RULE-{n:03d} | A rule | {cell} |\n" for n, cell in enumerate(cells, 1))
    path.write_text("<!-- section: business-rules -->\n\n| ID | Rule | Source |\n|---|---|---|\n" + rows,
                    encoding="utf-8")
    return legal_checks.legal_rows([(path, ("business-rules",))], root)


def of(results, check_id):
    return {r.status for r in results if r.check_id == check_id}


def test_complete_case_passes(tmp_path):
    project(tmp_path)
    art = parse_artifact(legal_case.case_path(tmp_path, SLUG))
    bad = [r for r in legal_checks.check_case(art, tmp_path, "en") if r.status not in (PASSED, CheckStatus.SKIPPED)]
    assert not bad, bad


@pytest.mark.parametrize("old,new,status", [
    ("| ai | nothing-seen | note |\n", "", FAILED),
    ("| ai | nothing-seen |", "| ai | maybe |", FAILED),
    ("| ai | nothing-seen | note |", "| ai | nothing-seen | - |", FAILED),
    ("| ai | nothing-seen |", "| ai | not-checked |", UNVERIFIED),
    ("| ai | nothing-seen |", "| ai | cannot-tell |", UNVERIFIED)])
def test_areas(tmp_path, old, new, status):
    project(tmp_path)
    assert statuses(tmp_path, "legal.areas") == {PASSED}
    edit(tmp_path, old, new)
    assert statuses(tmp_path, "legal.areas") == {status}


def test_question_needs_a_provision_row_and_a_law_flag(tmp_path):
    project(tmp_path, provision=False)
    assert statuses(tmp_path, "legal.question") == {FAILED}
    ok(tmp_path, "provision-missing", {"question": "LQ-001", "reason": "nothing was found"})
    assert statuses(tmp_path, "legal.question") == {PASSED}
    edit(tmp_path, "| FLAG-001 |", "| FLAG-999 |")
    assert statuses(tmp_path, "legal.question") == {FAILED}


@pytest.mark.parametrize("old,new", [
    ('S-001 "Zgoda musi byc uprzednia."', "S-001"),
    ('"Zgoda musi byc uprzednia."', '"Another wording."'),
    ("| DU/2000/1 | 5 |", "| DU/2000/1 | 6 |"),
    (f"| {TODAY.isoformat()} | hypothesis |", "| - | hypothesis |")])
def test_provision(tmp_path, old, new):
    project(tmp_path)
    assert statuses(tmp_path, "legal.provision") == {PASSED}
    edit(tmp_path, old, new)
    assert statuses(tmp_path, "legal.provision") == {FAILED}


def test_provision_from_a_source_that_is_not_law(tmp_path):
    project(tmp_path)
    source(tmp_path, "S-002", kind="md")
    edit(tmp_path, 'S-001 "', 'S-002 "')
    assert statuses(tmp_path, "legal.provision") == {FAILED}


def test_quote_from_other_article_fails_provision(tmp_path):
    project(tmp_path)
    source(tmp_path, "S-002", text="Art. 6. Sprzeciw jest skuteczny.")
    edit(tmp_path, '"Zgoda musi byc uprzednia."', '"Sprzeciw jest skuteczny."')
    assert statuses(tmp_path, "legal.provision") == {FAILED}


@pytest.mark.parametrize("days,status", [(90, PASSED), (91, UNVERIFIED)])
def test_age_boundary(tmp_path, days, status):
    project(tmp_path)
    edit(tmp_path, f"| {TODAY.isoformat()} | hypothesis |",
         f"| {(TODAY - timedelta(days=days)).isoformat()} | hypothesis |")
    assert statuses(tmp_path, "legal.provision-age") == {status}


def test_changed_provision_without_a_newer_row(tmp_path):
    project(tmp_path)
    edit(tmp_path, "| hypothesis |", "| changed |")
    assert statuses(tmp_path, "legal.provision-age") == {UNVERIFIED}
    ok(tmp_path, "provision", {"question": "LQ-001", "source": "S-001", "quote": "Zgoda"})
    assert statuses(tmp_path, "legal.provision-age") == {PASSED}


@pytest.mark.parametrize("old,new", [
    ("| written-outside |", "| fax |"),
    ("| external counsel |", "| - |"),
    (f"| {TODAY.isoformat()} | OP/1/2026 |", "| - | OP/1/2026 |"),
    ("| written-outside |", "| written |")])
def test_answer_form(tmp_path, old, new):
    project(tmp_path)
    answer(tmp_path)
    assert statuses(tmp_path, "legal.answer") == {PASSED}
    edit(tmp_path, old, new)
    assert FAILED in statuses(tmp_path, "legal.answer")


def test_oral_only_answers_are_listed_in_message(tmp_path):
    project(tmp_path)
    answer(tmp_path, form="oral")
    answer(tmp_path, form="oral")
    [row] = checks(tmp_path, "legal.answer")
    assert "LA-002" in row.message and row.status is CheckStatus.PASSED


def test_oral_answer_that_differs_from_the_written_one(tmp_path):
    project(tmp_path)
    answer(tmp_path, "conditional")
    answer(tmp_path, "clear", form="oral")
    [row] = checks(tmp_path, "legal.answer")
    assert row.status is UNVERIFIED and "LA-001" in row.message and "LA-002" in row.message


@pytest.mark.parametrize("text", [
    "To jest zgodne z prawem.", "Formularz zgodny z prawem", "Zgodna z RODO", "Brak ryzyka.", "brak ryzyk",
    "To jest legalne", "To jest nielegalne", "The form is **compliant**", "No legal risk", "no risk",
    "It is legal.", "This is illegal", "Nie wiem, czy zapytano. To jest legalne."])
def test_verdict_phrases_are_found(text):
    assert legal_checks.verdict_phrases(text)


def test_question_about_compliance_is_allowed(tmp_path):
    for text in ("Czy przetwarzanie jest zgodne z prawem?", "Czy zapis z art. 6 jest zgodne z RODO?",
                 "| LQ-001 | Is it legal to collect it? |"):
        assert legal_checks.verdict_phrases(text) == []


def test_article_title_with_zgodnosc_in_quote_is_not_a_verdict(tmp_path):
    assert legal_checks.verdict_phrases("Art. 6 „Zgodność przetwarzania z prawem”") == []
    assert legal_checks.verdict_phrases('The article says "processing is legal".') == []


def test_lawyers_words_are_not_a_verdict(tmp_path):  # RF-5
    project(tmp_path)
    answer(tmp_path, text="To jest zgodne z prawem, brak ryzyka")
    edit(tmp_path, "A newsletter for clients.", "The lawyer wrote „it is compliant”.")
    assert statuses(tmp_path, "legal.no-verdict") == {PASSED}
    edit(tmp_path, "The lawyer wrote „it is compliant”.", "The newsletter is compliant.")
    assert statuses(tmp_path, "legal.no-verdict") == {FAILED}


def test_check_verdicts_skips_only_the_named_sections(tmp_path):
    project(tmp_path)
    answer(tmp_path, text="it is legal")
    art = parse_artifact(legal_case.case_path(tmp_path, SLUG))
    assert of(legal_checks.check_verdicts(art, ()), "legal.no-verdict") == {FAILED}
    assert of(legal_checks.check_verdicts(art, ("answers",)), "legal.no-verdict") == {PASSED}


def test_verdict_location_is_the_line_in_the_file(tmp_path):
    project(tmp_path)
    edit(tmp_path, "A newsletter for clients.", "The newsletter is compliant.")
    path = legal_case.case_path(tmp_path, SLUG)
    lines = path.read_text(encoding="utf-8").splitlines()
    number = next(n for n, line in enumerate(lines, 1) if "is compliant" in line)
    [row] = checks(tmp_path, "legal.no-verdict")
    assert row.location == f"{path}:{number}"


def test_law_as_source(tmp_path):
    project(tmp_path)
    answer(tmp_path, "clear")
    for cell, status in (("S-001", UNVERIFIED), ("S-001, LA-001", PASSED), (f"S-001, user {TODAY}", PASSED)):
        assert of(rules(tmp_path, cell), "legal.law-as-source") == {status}, cell


def test_law_as_source_needs_an_answer_that_settles(tmp_path):
    project(tmp_path)
    answer(tmp_path, "needs-more")
    assert of(rules(tmp_path, "S-001, LA-001"), "legal.law-as-source") == {UNVERIFIED}


def test_oral_answer_in_a_rule(tmp_path):
    project(tmp_path)
    answer(tmp_path, form="oral")
    assert of(rules(tmp_path, 'LA-001 "Yes"'), "legal.decision") == {UNVERIFIED}
    assert of(rules(tmp_path, 'LA-001 (oral) "Yes"'), "legal.decision") == {PASSED}


@pytest.mark.parametrize("reason,status", [
    ("LA-001: consent added", UNVERIFIED), ("LA-001, confirmed orally: consent added", PASSED),
    ("LA-001, potwierdzone ustnie: zgoda dodana", PASSED)])
def test_decision_reason_in_the_register(tmp_path, reason, status):
    project(tmp_path)
    answer(tmp_path, form="oral")
    assert flags.decide(tmp_path, "FLAG-001", "accepted", "owner", reason, "", TODAY).status is PASSED
    assert of(legal_checks.legal_rows([], tmp_path), "legal.decision") == {status}


def with_frontmatter(path):
    """The gate reads the rows of a layer file only when the file parses."""
    head = ('---\nlayer: domain\nversion: "0.1"\ndate: 2026-01-01\nowner: owner\nreview_by: 2027-07-01\n'
            "status: draft\nai_generated: false\nsources: [note]\n---\n\n")
    path.write_text(head + path.read_text(encoding="utf-8"), encoding="utf-8")


def test_project_without_legal_files_gets_no_new_rows(tmp_path):
    source(tmp_path, "S-002", kind="md")
    assert rules(tmp_path, "S-002") == []
    with_frontmatter(tmp_path / "knowledge" / "domain.md")
    results = lint_knowledge(tmp_path, TODAY) + run_b1(tmp_path, [tmp_path / "knowledge" / "domain.md"], None)
    assert results and not [r for r in results if r.check_id.startswith("legal.")]


def test_gate_runs_the_legal_checks(tmp_path):
    project(tmp_path)
    rules(tmp_path, "S-001")
    domain = tmp_path / "knowledge" / "domain.md"
    with_frontmatter(domain)
    for results in (lint_knowledge(tmp_path, TODAY), run_b1(tmp_path, [domain], None)):
        assert of(results, "legal.law-as-source") == {UNVERIFIED}
    assert of(run_b1(tmp_path, [legal_case.case_path(tmp_path, SLUG)], None), "legal.areas") == {PASSED}


def test_change_gate_is_not_blocked_by_legal_rows(tmp_path):
    root, plain = tmp_path / "with", tmp_path / "without"
    project(root)
    rules(root, "S-001")
    now = datetime(TODAY.year, TODAY.month, TODAY.day, 12)
    change = new_change(root, "Newsletter form", "full", now)
    proposal = change / "change.md"
    text = proposal.read_text(encoding="utf-8")
    proposal.write_text(text.replace("owner: TBD", "owner: owner").replace("sources: []", "sources: [note]"),
                        encoding="utf-8")
    shutil.copytree(root, plain)
    shutil.rmtree(legal_case.case_path(plain, SLUG).parent)
    (plain / "knowledge" / "domain.md").unlink()

    def outcome(base):
        target = base / proposal.relative_to(root)
        gate = [(r.check_id, r.status) for r in run_b1(base, [target], None) if r.check_id.startswith("flags.")]
        approval = approve(target, "owner", "", now, base / "knowledge" / "log.md")
        return gate, [(r.check_id, r.status) for r in approval]

    after = outcome(root)
    assert after == outcome(plain)
    assert ("approval.approve", PASSED) in after[1]


def test_provision_that_names_another_act_than_its_source_fails(tmp_path):
    project(tmp_path)
    act = legal_case.load(tmp_path, SLUG).provisions[0].act
    edit(tmp_path, f"| {act} |", "| DU/1964/93 |")
    assert statuses(tmp_path, "legal.provision") == {FAILED}
