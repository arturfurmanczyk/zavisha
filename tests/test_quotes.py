from pathlib import Path

from zavisha_core.quotes import SOURCE_REF_RE, check_quotes
from zavisha_core.results import CheckStatus

DOC = """# S-001

<!-- page: 1 -->

Orders ship only after   payment is
confirmed.

<!-- page: 2 -->

Returns take “14 days” – no questions.
"""

CALL = """<!-- time: 00:00:10 -->
[00:00:10] A: hello there

<!-- time: 00:01:00 -->
[00:01:00] B: payment comes before shipping

<!-- time: 00:03:12 -->
[00:03:12] B: the late fee is ten percent

<!-- time: 00:05:00 -->
[00:05:00] A: goodbye
"""

INT = """---
layer: domain
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2026-07-01
status: draft
ai_generated: true
sources: []
artifact: interview-transcript
inputs: []
id: INT-001
---

<!-- section: transcript -->
[00:00:05] A: tell me about returns
[00:00:40] B: we refund within fourteen days
"""


def _project(tmp_path):
    (tmp_path / "sources" / "S-001").mkdir(parents=True, exist_ok=True)
    (tmp_path / "sources" / "S-001" / "S-001.md").write_text(DOC, encoding="utf-8")
    (tmp_path / "sources" / "S-002").mkdir(exist_ok=True)
    (tmp_path / "sources" / "S-002" / "S-002.md").write_text(CALL, encoding="utf-8")
    (tmp_path / "knowledge" / "analysis" / "interviews").mkdir(parents=True, exist_ok=True)
    (tmp_path / "knowledge" / "analysis" / "interviews" / "INT-001-transcript.md").write_text(INT, encoding="utf-8")
    return tmp_path


def _check(tmp_path, body):
    root = _project(tmp_path)
    doc = root / "knowledge" / "note.md"
    doc.write_text("---\nlayer: domain\n---\n\n" + body + "\n", encoding="utf-8")
    return check_quotes(doc, root)


def _statuses(results):
    return [r.status for r in results]


def test_ref_regex_forms():
    forms = ["S-004#page-3", "S-004#sheet-Prices", "S-004#slide-2", "S-004@00:03:12", "INT-012@01:02:03"]
    for form in forms:
        assert SOURCE_REF_RE.search(form).group(0) == form
    m = SOURCE_REF_RE.search('S-004@00:03:12 „płatność przed wysyłką”')
    assert m.group("q2") == "płatność przed wysyłką"
    assert SOURCE_REF_RE.search('S-004 "x"').group("q1") == "x"


def test_quote_found_whole_source(tmp_path):
    assert _statuses(_check(tmp_path, 'S-001 "orders ship only after payment"')) == [CheckStatus.PASSED]


def test_quote_whitespace_and_quotes_normalised(tmp_path):
    body = 'S-001#page-1 "ORDERS ship only after payment is confirmed."\n' \
           'S-001#page-2 „Returns take "14 days" - no questions.”'
    assert _statuses(_check(tmp_path, body)) == [CheckStatus.PASSED, CheckStatus.PASSED]


def test_quote_wrong_page_fails(tmp_path):
    results = _check(tmp_path, 'S-001#page-2 "orders ship only after payment"')
    assert _statuses(results) == [CheckStatus.FAILED]
    assert "S-001#page-2" in results[0].message


def test_quote_missing_page_marker_fails(tmp_path):
    assert _statuses(_check(tmp_path, 'S-001#page-9 "orders"')) == [CheckStatus.FAILED]


def test_quote_not_found_fails(tmp_path):
    results = _check(tmp_path, 'S-001 "refunds within a week"')
    assert _statuses(results) == [CheckStatus.FAILED] and "S-001" in results[0].message


def test_quote_time_window(tmp_path):
    body = ('S-002@00:01:00 "payment comes before shipping"\n'      # exactly at the start
            'S-002@00:00:30 "payment comes before shipping"\n'      # segment at +30 s
            'S-002@00:00:00 "payment comes before shipping"\n'      # segment at +60 s
            'S-002@00:03:12 "late fee is ten percent"\n'
            'S-002@00:03:13 "late fee is ten percent"')            # window starts after the segment
    assert _statuses(_check(tmp_path, body)) == [CheckStatus.PASSED, CheckStatus.PASSED, CheckStatus.PASSED,
                                                 CheckStatus.PASSED, CheckStatus.FAILED]


def test_quote_time_window_too_early_fails(tmp_path):
    assert _statuses(_check(tmp_path, 'S-002@00:00:00 "the late fee is ten percent"')) == [CheckStatus.FAILED]


def test_quote_missing_source_fails(tmp_path):
    results = _check(tmp_path, 'S-099#page-1 "anything"')
    assert _statuses(results) == [CheckStatus.FAILED] and "S-099" in results[0].message


def test_reference_without_quote_not_counted(tmp_path):
    results = _check(tmp_path, "S-099#page-1 and S-001@00:00:01 without quotes")
    assert _statuses(results) == [CheckStatus.PASSED] and "no quoted" in results[0].message


def test_interview_reference(tmp_path):
    body = 'INT-001@00:00:30 "we refund within fourteen days"\nINT-001@00:00:00 "we refund within fourteen days"'
    assert _statuses(_check(tmp_path, body)) == [CheckStatus.PASSED, CheckStatus.PASSED]
    assert _statuses(_check(tmp_path, 'INT-001@00:00:00 "something else"')) == [CheckStatus.FAILED]
    assert _statuses(_check(tmp_path, 'INT-007@00:00:00 "x"')) == [CheckStatus.FAILED]


def test_frontmatter_and_fences_are_not_scanned(tmp_path):
    body = '```\nS-099 "fenced"\n```'
    assert "no quoted" in _check(tmp_path, body)[0].message

