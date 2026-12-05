from zavisha_core.quotes import SOURCE_REF_RE, check_quotes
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
