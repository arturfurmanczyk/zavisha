from __future__ import annotations

from pathlib import Path

from zavisha_core.artifact import (
    Artifact,
    parse_artifact,
    required_sections,
    validate_metadata,
)
from zavisha_core.results import CheckResult, CheckStatus

FIXTURES = Path(__file__).parent / "fixtures" / "artifacts"

BASE_META = """layer: domain
version: 1
date: 2026-12-04
owner: someone
review_by: 2027-03-01
status: {status}
ai_generated: false
sources: {sources}
{extra}"""


def write(tmp_path: Path, text: str, name: str = "a.md") -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def meta_doc(status="draft", sources="[]", extra="", body="") -> str:
    return "---\n" + BASE_META.format(status=status, sources=sources, extra=extra) + "---\n" + body


def parsed(tmp_path: Path, text: str) -> Artifact:
    a = parse_artifact(write(tmp_path, text))
    assert isinstance(a, Artifact), a
    return a


def by_id(results: list[CheckResult]) -> dict[str, CheckResult]:
    return {r.check_id: r for r in results}


def test_parse_sections_by_marker(tmp_path):
    a = parsed(tmp_path, meta_doc(body="intro\n<!-- section: one -->\nA\n<!--section:two-->\nB\n"))
    assert list(a.sections) == ["one", "two"]
    assert a.sections["one"].strip() == "A"
    assert a.sections["two"].strip() == "B"
    assert a.meta["layer"] == "domain"


def test_duplicate_section_keeps_first(tmp_path):
    a = parsed(tmp_path, meta_doc(body="<!-- section: x -->\nfirst\n<!-- section: x -->\nsecond\n"))
    assert a.sections["x"].strip() == "first"
    results = required_sections(a, ["x"])
    assert any(r.status is CheckStatus.FAILED and "duplicate" in r.message for r in results)


def test_polish_filename_and_content_roundtrip():
    a = parse_artifact(FIXTURES / "Słownik dziedziny.md")
    assert isinstance(a, Artifact)
    assert "Zażółć gęślą jaźń" in a.sections["terms"]
    assert "Zażółć gęślą jaźń" in a.body


def test_missing_frontmatter_is_error_not_exception(tmp_path):
    r = parse_artifact(write(tmp_path, "# no frontmatter\n"))
    assert isinstance(r, CheckResult)
    assert r.status is CheckStatus.ERROR and r.check_id == "artifact.parse"


def test_unclosed_frontmatter_and_non_mapping_are_errors(tmp_path):
    for text in ("---\nlayer: x\n", "---\n- a\n- b\n---\nbody"):
        r = parse_artifact(write(tmp_path, text))
        assert isinstance(r, CheckResult) and r.status is CheckStatus.ERROR


def test_missing_file_and_bad_utf8_are_errors(tmp_path):
    r = parse_artifact(tmp_path / "nope.md")
    assert isinstance(r, CheckResult) and r.status is CheckStatus.ERROR
    bad = tmp_path / "bad.md"
    bad.write_bytes(b"---\nx: \xff\xfe\n---\n")
    r = parse_artifact(bad)
    assert isinstance(r, CheckResult) and r.status is CheckStatus.ERROR


def test_broken_yaml_is_error_with_location(tmp_path):
    p = write(tmp_path, "---\nlayer: domain\nbroken: [unclosed\n---\nbody\n")
    r = parse_artifact(p)
    assert isinstance(r, CheckResult)
    assert r.status is CheckStatus.ERROR and r.check_id == "artifact.parse"
    assert r.location is not None and r.location.startswith(str(p))
    assert r.location.rsplit(":", 1)[1].isdigit()


def test_valid_draft_all_passed(tmp_path):
    a = parsed(tmp_path, meta_doc())
    results = validate_metadata(a)
    assert results and all(r.status is CheckStatus.PASSED for r in results)
    ids = by_id(results)
    for f in ("layer", "version", "date", "owner", "review_by", "status", "ai_generated", "sources"):
        assert f"meta.{f}" in ids


def test_draft_allows_empty_sources(tmp_path):
    a = parsed(tmp_path, meta_doc(status="draft", sources="[]"))
    assert by_id(validate_metadata(a))["meta.sources"].status is CheckStatus.PASSED


def test_approved_requires_verified_by_and_sources(tmp_path):
    a = parsed(tmp_path, meta_doc(status="approved", sources="[]"))
    ids = by_id(validate_metadata(a))
    assert ids["meta.verified_by"].status is CheckStatus.FAILED
    assert ids["meta.sources"].status is CheckStatus.FAILED
    ok = parsed(tmp_path, meta_doc(status="approved", sources="[doc.md]", extra="verified_by: me\n"))
    assert all(r.status is CheckStatus.PASSED for r in validate_metadata(ok))


def test_placeholder_owner_fails_only_when_approved(tmp_path):
    draft = parsed(tmp_path, meta_doc().replace("owner: someone", "owner: TBD"))
    assert by_id(validate_metadata(draft))["meta.owner"].status is CheckStatus.PASSED
    approved = parsed(tmp_path, meta_doc(status="approved", sources="[doc.md]", extra="verified_by: me\n")
                      .replace("owner: someone", "owner: tbd"))
    result = by_id(validate_metadata(approved))["meta.owner"]
    assert result.status is CheckStatus.FAILED and "placeholder" in result.message


def test_invalid_values_fail(tmp_path):
    text = meta_doc().replace("status: draft", "status: final").replace("layer: domain", "layer: ui")
    text = text.replace("ai_generated: false", "ai_generated: maybe").replace("owner: someone", "owner: ''")
    ids = by_id(validate_metadata(parsed(tmp_path, text)))
    for f in ("status", "layer", "ai_generated", "owner"):
        assert ids[f"meta.{f}"].status is CheckStatus.FAILED, f


def test_missing_field_fails(tmp_path):
    text = meta_doc().replace("owner: someone\n", "")
    ids = by_id(validate_metadata(parsed(tmp_path, text)))
    assert ids["meta.owner"].status is CheckStatus.FAILED
    assert ids["meta.owner"].location == str(tmp_path / "a.md")


def test_required_section_missing_fails(tmp_path):
    a = parsed(tmp_path, meta_doc(body="<!-- section: one -->\nA\n<!-- section: empty -->\n\n"))
    ids = by_id(required_sections(a, ["one", "two", "empty"]))
    assert ids["section.one"].status is CheckStatus.PASSED
    assert ids["section.two"].status is CheckStatus.FAILED
    assert ids["section.empty"].status is CheckStatus.FAILED



def test_invalid_date_is_error_not_exception(tmp_path):
    r = parse_artifact(write(tmp_path, "---\ndate: 2026-13-45\n---\nbody\n"))
    assert isinstance(r, CheckResult)
    assert r.status is CheckStatus.ERROR and r.check_id == "artifact.parse"


def test_crlf_line_endings(tmp_path):
    text = meta_doc(body="<!-- section: one -->\nA\n").replace("\n", "\r\n")
    p = tmp_path / "crlf.md"
    p.write_bytes(text.encode("utf-8"))
    a = parse_artifact(p)
    assert isinstance(a, Artifact)
    assert a.sections["one"].strip() == "A"
    assert a.meta["status"] == "draft"


def test_utf8_bom_at_start(tmp_path):
    p = tmp_path / "bom.md"
    p.write_bytes(b"\xef\xbb\xbf" + meta_doc(body="<!-- section: one -->\nA\n").encode("utf-8"))
    a = parse_artifact(p)
    assert isinstance(a, Artifact)
    assert a.meta["layer"] == "domain"


def test_parse_text_matches_parse_artifact(tmp_path):
    from zavisha_core.artifact import parse_text

    text = "---\nstatus: draft\n---\n<!-- section: a -->\nhi\n"
    f = tmp_path / "a.md"
    f.write_text(text, encoding="utf-8")
    assert parse_text(text, f) == parse_artifact(f)
    assert parse_text("no frontmatter", f).check_id == "artifact.parse"
