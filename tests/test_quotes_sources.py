from zavisha_core.quotes import (SOURCE_REF_RE, check_quotes, picture_page_exists, source_kind,
                                 transcript_findings, transcript_sources)
from zavisha_core.results import CheckStatus

from test_quotes import _check, _project, _statuses


def test_manifest_lookup_with_raw_file_name_folder(tmp_path):
    root = _project(tmp_path)
    (root / "sources" / "Notatki").mkdir()
    (root / "sources" / "Notatki" / "Notatki.md").write_text(
        "<!-- page: 1 -->\nPlatnosc przed wysylka\n", encoding="utf-8")
    (root / "sources" / "manifest.yml").write_text(
        "sources:\n- id: S-005\n  files:\n  - Notatki/Notatki.md\n", encoding="utf-8")
    assert _statuses(_check(tmp_path, 'S-005#page-1 "platnosc przed wysylka"')) == [CheckStatus.PASSED]
    assert _statuses(_check(tmp_path, 'S-005#page-1 "nope"')) == [CheckStatus.FAILED]


def test_broken_or_silent_manifest_falls_back_to_folder(tmp_path):
    root = _project(tmp_path)
    manifest = root / "sources" / "manifest.yml"
    for text in ("sources: [unclosed\n", "sources:\n- id: S-001\n  files: [../../x.md]\n", "- just a list\n",
                 "sources:\n- id: S-009\n  files: [S-009/S-009.md]\n"):
        manifest.write_text(text, encoding="utf-8")
        assert _statuses(_check(tmp_path, 'S-001 "orders ship only after payment"')) == [CheckStatus.PASSED], text


def test_sheet_name_with_spaces(tmp_path):
    root = _project(tmp_path)
    (root / "sources" / "S-003").mkdir()
    (root / "sources" / "S-003" / "S-003.md").write_text(
        "<!-- sheet: Cennik 2024 -->\nbasic fee 10\n<!-- sheet: Other -->\nzzz\n", encoding="utf-8")
    body = ('S-003#sheet-Cennik_2024 "basic fee 10"\n'
            'S-003#sheet-Cennik-2024 "basic fee 10"\n'
            'S-003#sheet-Cennik_2024 "zzz"\n'
            'S-003#sheet-Other: "zzz".')
    assert _statuses(_check(tmp_path, body)) == [CheckStatus.PASSED, CheckStatus.PASSED,
                                                 CheckStatus.FAILED, CheckStatus.PASSED]


def test_separator_trailing_dot_pipe_and_ellipsis(tmp_path):
    root = _project(tmp_path)
    (root / "sources" / "S-004").mkdir()
    (root / "sources" / "S-004" / "S-004.md").write_text(
        "<!-- page: 3 -->\nchoose A | B and then wait... done\n", encoding="utf-8")
    body = ('S-004#page-3: "choose A | B"\n'
            'S-004#page-3, "choose A \\| B"\n'
            'See S-004#page-3 "choose A | B".\n'
            'S-004#page-3 "wait… done"')
    assert _statuses(_check(tmp_path, body)) == [CheckStatus.PASSED] * 4
    assert SOURCE_REF_RE.search("S-004#page-3.").group("name") == "3"


def test_undecodable_source_fails_without_raising(tmp_path):
    root = _project(tmp_path)
    (root / "sources" / "S-006").mkdir()
    (root / "sources" / "S-006" / "S-006.md").write_bytes(bytes([255, 254, 0, 98]))
    assert _statuses(_check(tmp_path, 'S-006 "anything"')) == [CheckStatus.FAILED]


def test_source_kind_mapping(tmp_path):
    (tmp_path / "sources").mkdir()
    kinds = {"S-001": "pdf", "S-002": "xlsx", "S-003": "image", "S-004": "audio", "S-005": "tracker"}
    body = "".join(f"- id: {i}\n  kind: {k}\n" for i, k in kinds.items())
    (tmp_path / "sources" / "manifest.yml").write_text("sources:\n" + body, encoding="utf-8")
    got = [source_kind(i, tmp_path) for i in kinds]
    assert got == ["document", "data", "picture", "recording", "document"]
    assert source_kind("INT-001", tmp_path) == "interview"
    assert source_kind("S-009", tmp_path) is None
    (tmp_path / "sources" / "manifest.yml").write_text("sources: [unclosed\n", encoding="utf-8")
    assert source_kind("S-001", tmp_path) is None


def test_picture_page_exists(tmp_path):
    a = tmp_path / "sources" / "S-003"
    a.mkdir(parents=True)
    (a / "S-003-p2.png").write_bytes(b"x")
    b = tmp_path / "sources" / "S-007"
    b.mkdir()
    (b / "S-007.jpg").write_bytes(b"x")
    assert picture_page_exists("S-003", "2", tmp_path)
    assert not picture_page_exists("S-003", "3", tmp_path)
    assert picture_page_exists("S-007", "1", tmp_path)
    assert not picture_page_exists("S-007", "2", tmp_path)


def test_transcript_findings_and_sources(tmp_path):
    assert transcript_findings("INT-002", tmp_path) is None
    assert transcript_sources("INT-002", tmp_path) is None
    d = tmp_path / "knowledge" / "analysis" / "interviews"
    d.mkdir(parents=True)
    (d / "INT-002-transcript.md").write_text(
        "---\nlayer: domain\nsources: [S-005]\nartifact: interview-transcript\n---\n\n"
        "<!-- section: findings -->\n## Findings\n\n"
        "| ID | Kind | Finding | Time | Speaker |\n|----|------|---------|------|---------|\n"
        "| F-001 | Relation | x | 00:12:40 | ROLE-002 |\n| F-002 | fact | y | n/a | ROLE-002 |\n"
        "| F-NNN | observation | <finding> | 00:00:00 | <speaker> |\n",
        encoding="utf-8")
    assert transcript_findings("INT-002", tmp_path) == [(760, "relation", "ROLE-002")]
    assert transcript_sources("INT-002", tmp_path) == ["S-005"]


def _image_manifest(root, entry_id, files):
    (root / "sources").mkdir(parents=True, exist_ok=True)
    listed = "".join(f"\n    - {f}" for f in files)
    (root / "sources" / "manifest.yml").write_text(
        f"sources:\n- id: {entry_id}\n  kind: image\n  files:{listed}\n", encoding="utf-8")
    for f in files:
        (root / "sources" / f).parent.mkdir(parents=True, exist_ok=True)
        (root / "sources" / f).write_bytes(b"x")


def test_picture_page_raw_file_name_at_level_off(tmp_path):
    _image_manifest(tmp_path, "S-004", ["whiteboard/whiteboard.png"])
    assert picture_page_exists("S-004", "1", tmp_path)
    assert not picture_page_exists("S-004", "2", tmp_path)


def test_picture_page_upper_case_suffix(tmp_path):
    _image_manifest(tmp_path, "S-004", ["whiteboard/whiteboard.PNG"])
    assert picture_page_exists("S-004", "1", tmp_path)
    folder = tmp_path / "b" / "sources" / "S-005"
    folder.mkdir(parents=True)
    (folder / "S-005.JPG").write_bytes(b"x")
    assert picture_page_exists("S-005", "1", tmp_path / "b")


def test_picture_page_multi_page_names_from_manifest(tmp_path):
    _image_manifest(tmp_path, "S-004", ["board/board-p1.png", "board/board-p2.JPEG", "board/board.md"])
    assert picture_page_exists("S-004", "1", tmp_path)
    assert picture_page_exists("S-004", "2", tmp_path)
    assert not picture_page_exists("S-004", "3", tmp_path)


def test_picture_page_manifest_file_outside_sources_ignored(tmp_path):
    _image_manifest(tmp_path, "S-004", ["../outside.png"])
    assert not picture_page_exists("S-004", "1", tmp_path)


def test_transcript_findings_strip_markdown(tmp_path):
    d = tmp_path / "knowledge" / "analysis" / "interviews"
    d.mkdir(parents=True)
    (d / "INT-002-transcript.md").write_text(
        "---\nlayer: domain\nsources: [S-005]\nartifact: interview-transcript\n---\n\n"
        "<!-- section: findings -->\n## Findings\n\n"
        "| ID | Kind | Finding | Time | Speaker |\n|----|------|---------|------|---------|\n"
        "| F-001 | `relation` | x | `00:12:40` | **ROLE-002** |\n",
        encoding="utf-8")
    assert transcript_findings("INT-002", tmp_path) == [(760, "relation", "ROLE-002")]
