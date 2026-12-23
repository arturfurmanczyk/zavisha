from datetime import date
from pathlib import Path

import yaml

from zavisha_core.analysis_checks import check_artifact
from zavisha_core.analysis_spec import create_artifact
from zavisha_core.artifact import parse_artifact
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "analyst" / "templates" / "analysis"
CERT = "analysis.feature-certainty"
DEC = "analysis.reference-decision"

SOURCES = ["| S-001 | product | page 1 |", "| S-002 | description | page 1 |"]
FEATURES = [
    '| FEA-001 | Room choice | seen | S-001#page-1 "choose a room" |',
    '| FEA-002 | Room blocking | described | S-002#page-1 "rooms can be blocked for a week" |',
    "| FEA-003 | Waitlist | guess | |",
]
DECISIONS = [
    "| FEA-001 | Does the client want it? | want | Guests need it | INT-001@00:00:10 |",
    '| FEA-002 | Same? | change | Client blocks longer | S-004#page-1 "We always block rooms" |',
    "| FEA-003 | Is there one? | unknown | not known | |",
]
QUESTIONS = ["| Q-001 | Does FEA-003 exist? | TBD | open |"]


def _project(tmp_path):
    root = tmp_path
    pages = {
        "S-001": "<!-- page: 1 -->\nThe booking page lets a guest choose a room.\n",
        "S-002": "<!-- page: 1 -->\nThe vendor says rooms can be blocked for a week.\n",
        "S-004": "<!-- page: 1 -->\nWe always block rooms for a month.\n",
    }
    entries = []
    for sid, text in pages.items():
        (root / "sources" / sid).mkdir(parents=True, exist_ok=True)
        (root / "sources" / sid / f"{sid}.md").write_text(text, encoding="utf-8")
        entries.append({"id": sid, "kind": "web", "files": [f"{sid}/{sid}.md"]})
    (root / "sources" / "S-003").mkdir(parents=True, exist_ok=True)
    (root / "sources" / "S-003" / "S-003.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    entries.append({"id": "S-003", "kind": "image", "files": ["S-003/S-003.png"]})
    (root / "sources" / "manifest.yml").write_text(yaml.safe_dump({"sources": entries}), encoding="utf-8")
    interviews = root / "knowledge" / "analysis" / "interviews"
    interviews.mkdir(parents=True, exist_ok=True)
    (interviews / "INT-001-transcript.md").write_text(
        "---\nartifact: interview-transcript\nstatus: draft\n---\n\n<!-- section: transcript -->\n"
        "[00:00:10] We need room blocking.\n", encoding="utf-8")
    return root


def _table(header, rows):
    sep = "|" + "|".join("---" for _ in header.strip("|").split("|")) + "|"
    return "\n".join([header, sep, *rows]) + "\n"


def _write(root, name="shop.md", status="draft", context="First round.", sources=SOURCES, features=FEATURES,
           decisions=DECISIONS, questions=QUESTIONS, flow="1. Opened the booking page.", missing=None):
    folder = root / "knowledge" / "analysis" / "references"
    folder.mkdir(parents=True, exist_ok=True)
    missing = ["| Offline mode | ASSUMPTION |"] if missing is None else missing
    text = (f"---\nartifact: reference-review\nstatus: {status}\n---\n\n"
            f"<!-- section: context -->\n{context}\n\n"
            f"<!-- section: sources -->\n{_table('| Source | Shows | Checked |', sources)}\n"
            f"<!-- section: flow -->\n{flow}\n\n"
            f"<!-- section: features -->\n{_table('| ID | Feature | Certainty | Source |', features)}\n"
            f"<!-- section: decisions -->\n"
            f"{_table('| Feature | Question | Decision | Why | Source |', decisions)}\n"
            f"<!-- section: missing -->\n{_table('| Need | Source |', missing)}\n"
            f"<!-- section: open-questions -->\n{_table('| ID | Question | Owner | Status |', questions)}")
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def _run(path, root, check_id):
    results = check_artifact(parse_artifact(path), root, "en")
    return [r for r in results if r.check_id == check_id]


def _bad(results):
    return [r for r in results if r.status is not CheckStatus.PASSED]


def _msgs(results):
    return " || ".join(r.message for r in _bad(results))


def _with(rows, index, new):
    out = list(rows)
    out[index] = new
    return out


def test_complete_review_passes_both_checks(tmp_path):
    root = _project(tmp_path)
    path = _write(root)
    for check in (CERT, DEC):
        assert [r.status for r in _run(path, root, check)] == [CheckStatus.PASSED], _msgs(_run(path, root, check))


def test_fresh_template_fails(tmp_path):
    root = tmp_path
    path, _ = create_artifact(root, "reference-review", TEMPLATES, date(2026, 3, 1), slug="shop")
    assert any(r.status is CheckStatus.FAILED for r in _run(path, root, "analysis.id"))
    assert any(r.status is CheckStatus.FAILED for r in _run(path, root, DEC))


def test_unknown_certainty_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, features=_with(FEATURES, 0, '| FEA-001 | Room choice | sure | S-001#page-1 "choose a room" |'))
    assert "sure" in _msgs(_run(path, root, CERT))


def test_seen_on_a_description_source_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, features=_with(FEATURES, 0, '| FEA-001 | Room | seen | S-002#page-1 "rooms can be blocked" |'))
    assert "Shows: product" in _msgs(_run(path, root, CERT))


def test_described_on_a_product_source_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, features=_with(FEATURES, 1, '| FEA-002 | Blocking | described | S-001#page-1 "choose a room" |'))
    assert "FEA-002" in _msgs(_run(path, root, CERT))


def test_cited_source_missing_from_sources_table_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, sources=SOURCES[:1])
    assert "S-002" in _msgs(_run(path, root, CERT))


def test_text_source_without_quote_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, features=_with(FEATURES, 0, "| FEA-001 | Room choice | seen | S-001#page-1 |"))
    assert "verbatim quote" in _msgs(_run(path, root, CERT))


def test_picture_page_without_quote_passes(tmp_path):
    root = _project(tmp_path)
    path = _write(root, sources=[*SOURCES, "| S-003 | product | photo |"],
                  features=[*FEATURES, "| FEA-004 | Floor plan | seen | S-003#page-1 |"],
                  decisions=[*DECISIONS, "| FEA-004 | Want? | reject | Not needed | INT-001@00:00:10 |"])
    assert [r.status for r in _run(path, root, CERT)] == [CheckStatus.PASSED], _msgs(_run(path, root, CERT))


def test_missing_page_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, features=_with(FEATURES, 0, '| FEA-001 | Room choice | seen | S-001#page-9 "choose a room" |'))
    assert "page-9" in _msgs(_run(path, root, CERT))


def test_unknown_shows_value_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, sources=_with(SOURCES, 0, "| S-001 | screenshot | page 1 |"))
    assert "screenshot" in _msgs(_run(path, root, CERT))


def test_guess_with_source_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, features=_with(FEATURES, 2, '| FEA-003 | Waitlist | guess | S-001#page-1 "choose a room" |'))
    assert "guess" in _msgs(_run(path, root, CERT))


def test_guess_without_open_question_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, questions=["| Q-001 | Anything else? | TBD | open |"])
    assert "FEA-003" in _msgs(_run(path, root, CERT))


def test_fea_without_decision_and_with_two_decisions_fail(tmp_path):
    root = _project(tmp_path)
    path = _write(root, decisions=DECISIONS[1:])
    assert "FEA-001: no row" in _msgs(_run(path, root, DEC))
    path = _write(root, decisions=[*DECISIONS, DECISIONS[0]])
    assert "2 rows" in _msgs(_run(path, root, DEC))


def test_unknown_decision_value_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, decisions=_with(DECISIONS, 0, "| FEA-001 | Q? | maybe | because | INT-001@00:00:10 |"))
    assert "maybe" in _msgs(_run(path, root, DEC))


def test_pending_is_unverified(tmp_path):
    root = _project(tmp_path)
    path = _write(root, decisions=_with(DECISIONS, 0, "| FEA-001 | Q? | pending | | |"))
    results = _run(path, root, DEC)
    assert [r.status for r in results] == [CheckStatus.UNVERIFIED]
    assert "FEA-001: no decision yet" in results[0].message


def test_unknown_without_open_question_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, questions=["| Q-001 | Anything else? | TBD | open |"])
    assert "FEA-003" in _msgs(_run(path, root, DEC))


def test_want_without_why_or_source_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, decisions=_with(DECISIONS, 0, "| FEA-001 | Q? | want | | |"))
    msgs = _msgs(_run(path, root, DEC))
    assert "Why is empty" in msgs and "Source must be" in msgs
    path = _write(root, decisions=_with(DECISIONS, 0, "| FEA-001 | Q? | want | no data | INT-001@00:00:10 |"))
    assert "Why is empty" in _msgs(_run(path, root, DEC))


def test_user_date_in_decision_source_passes(tmp_path):
    root = _project(tmp_path)
    path = _write(root, decisions=_with(DECISIONS, 0, "| FEA-001 | Q? | want | Guests need it | user 2026-02-03 |"))
    assert [r.status for r in _run(path, root, DEC)] == [CheckStatus.PASSED], _msgs(_run(path, root, DEC))


def test_impossible_user_date_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, decisions=_with(DECISIONS, 0, "| FEA-001 | Q? | want | Guests need it | user 2026-02-30 |"))
    assert "2026-02-30" in _msgs(_run(path, root, DEC))


def test_assumption_is_not_a_decision_source(tmp_path):
    root = _project(tmp_path)
    path = _write(root, decisions=_with(DECISIONS, 0,
                                        "| FEA-001 | Q? | want | Guests need it | ASSUMPTION user 2026-02-03 |"))
    assert "ASSUMPTION" in _msgs(_run(path, root, DEC))


def test_reference_source_of_this_review_cannot_decide(tmp_path):
    root = _project(tmp_path)
    path = _write(root, decisions=_with(DECISIONS, 0,
                                        '| FEA-001 | Q? | want | Guests need it | S-001#page-1 "choose a room" |'))
    assert "S-001" in _msgs(_run(path, root, DEC))
    _write(root, name="mall.md", sources=[*SOURCES, "| S-004 | product | page 1 |"])
    second = _write(root, name="mall-2.md", context="Follows mall.md.", sources=SOURCES[:1],
                    features=FEATURES[:1],
                    decisions=['| FEA-001 | Q? | want | Guests need it | S-004#page-1 "We always block rooms" |'],
                    questions=QUESTIONS)
    assert "S-004" in _msgs(_run(second, root, DEC))


def test_interview_reference_is_a_decision_source(tmp_path):
    root = _project(tmp_path)
    path = _write(root, decisions=_with(DECISIONS, 0, "| FEA-001 | Q? | want | Guests need it | INT-001@00:00:10 |"))
    assert [r.status for r in _run(path, root, DEC)] == [CheckStatus.PASSED], _msgs(_run(path, root, DEC))


def test_user_date_outside_the_decision_source_fails(tmp_path):
    root = _project(tmp_path)
    in_features = _write(root, features=_with(
        FEATURES, 0, '| FEA-001 | Room choice | seen | S-001#page-1 "choose a room" user 2026-01-05 |'))
    assert "only in the Source column" in _msgs(_run(in_features, root, DEC))
    in_why = _write(root, decisions=_with(
        DECISIONS, 0, "| FEA-001 | Q? | want | user 2026-01-05 said so | INT-001@00:00:10 |"))
    assert "only in the Source column" in _msgs(_run(in_why, root, DEC))
    in_context = _write(root, context="The client (user 2026-01-05) asked.")
    assert "only in the Source column" in _msgs(_run(in_context, root, DEC))


def test_newer_draft_that_differs_from_approved_is_unverified_and_names_both(tmp_path):
    root = _project(tmp_path)
    _write(root, name="shop.md", status="approved")
    draft = _write(root, name="shop-2.md", context="Follows shop.md.", features=FEATURES[:1],
                   decisions=["| FEA-001 | Q? | reject | Not needed | INT-001@00:00:10 |"], questions=QUESTIONS)
    results = [r for r in _run(draft, root, DEC) if r.status is CheckStatus.UNVERIFIED]
    assert len(results) == 1
    assert "shop-2.md" in results[0].message and "shop.md" in results[0].message
    assert "reject" in results[0].message and "want" in results[0].message


def test_interview_time_without_a_segment_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, decisions=_with(DECISIONS, 0, "| FEA-001 | Q? | want | Guests need it | INT-001@00:09:59 |"))
    assert "no transcript segment at 00:09:59" in _msgs(_run(path, root, DEC))


def test_example_decision_row_for_an_unknown_feature_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, decisions=[*DECISIONS, "| FEA-009 | Example: question | want | Example: why | user 2026-02-03 |"])
    assert "'FEA-009' is not a FEA-" in _msgs(_run(path, root, DEC))


def test_fea_of_an_unrelated_review_fails(tmp_path):
    root = _project(tmp_path)
    _write(root, name="shop.md")
    other = _write(root, name="hotel.md", context="Another product.")
    msgs = _msgs(_run(other, root, CERT))
    assert "shop.md" in msgs and "context" in msgs


def test_source_row_without_an_id_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, sources=[*SOURCES, "| the vendor's page | description | page 1 |"])
    assert "names no S-NNN" in _msgs(_run(path, root, CERT))


def test_source_listed_twice_with_different_shows_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, sources=[*SOURCES, "| S-002 | product | page 1 |"])
    assert "S-002 is listed twice" in _msgs(_run(path, root, CERT))


def test_emphasised_user_date_outside_the_decision_source_fails(tmp_path):
    root = _project(tmp_path)
    path = _write(root, context="Said by **user** 2026-01-05.")
    assert "accepted only in the Source column" in _msgs(_run(path, root, DEC))


def test_open_question_must_name_the_whole_id(tmp_path):
    root = _project(tmp_path)
    path = _write(root, questions=["| Q-001 | Does FEA-003_old exist? | TBD | open |"])
    assert "a guess needs an open question" in _msgs(_run(path, root, CERT))
