from datetime import date, datetime

from zavisha_core import flag_checks, flags
from zavisha_core.changes import new_change
from zavisha_core.results import CheckStatus

NOW = date(2026, 12, 22)
CREATED = datetime(2026, 12, 22, 9, 0)


def _change(root, way="team", title="PESEL form"):
    return new_change(root, title, way, CREATED)


def _add(root, change=None, area="law", source="INT-002@00:14:20", found_by="start: change.md"):
    fid, _ = flags.add(root, area, "Form collects PESEL", source, found_by,
                       [change.name] if change else [], NOW)
    return fid


def _looked(root, change):
    flags.looked(root, change.name, "specify", ["change.md"], {a: "nothing seen" for a in flags.AREAS}, NOW)


def _rows(root, change):
    return {r.check_id: r for r in flag_checks.check_change(root, change / "change.md")}


def _setup(root, way="team"):
    change = _change(root, way)
    _looked(root, change)
    return change


def _decide(root, fid, status, evidence="-"):
    result = flags.decide(root, fid, status, "product owner", "decided in review", evidence, NOW)
    assert result.status is CheckStatus.PASSED, result.message


def _edit_register(root, fn):
    path = flags.register_path(root)
    path.write_text(fn(path.read_text(encoding="utf-8")), encoding="utf-8")


def test_old_record_is_skipped(tmp_path):
    change = _setup(tmp_path)
    path = change / "change.md"
    text = path.read_text(encoding="utf-8")
    start = text.index("<!-- section: flags -->")
    end = text.index("<!-- section: way-changes -->")
    path.write_text(text[:start] + text[end:], encoding="utf-8")
    rows = flag_checks.check_change(tmp_path, path)
    assert [(r.check_id, r.status) for r in rows] == [("flags.open", CheckStatus.SKIPPED)]


def test_no_register_reports_all_areas(tmp_path):
    change = _change(tmp_path)
    rows = _rows(tmp_path, change)
    coverage = rows["flags.coverage"]
    assert coverage.status is CheckStatus.UNVERIFIED
    for area in flags.AREAS:
        assert area in coverage.message
    assert rows["flags.open"].status is CheckStatus.PASSED


def test_open_and_handed_over_are_listed(tmp_path):
    change = _setup(tmp_path)
    first = _add(tmp_path, change)
    second = _add(tmp_path, change, area="security", source="INT-003@00:01:00")
    _decide(tmp_path, second, "handed-over", "lawyer")
    row = _rows(tmp_path, change)["flags.open"]
    assert row.status is CheckStatus.UNVERIFIED
    assert f"{first} (law, open)" in row.message
    assert f"{second} (security, handed-over)" in row.message


def test_other_change_not_reported(tmp_path):
    change = _setup(tmp_path)
    other = _change(tmp_path, title="Other thing")
    _add(tmp_path, other)
    assert _rows(tmp_path, change)["flags.open"].status is CheckStatus.PASSED


def test_way_follows_status(tmp_path):
    # AC-8
    change = _setup(tmp_path, "team")
    (tmp_path / "knowledge").mkdir(exist_ok=True)
    (tmp_path / "knowledge" / "requirements-note.md").write_text(
        "| ID | Text |\n| --- | --- |\n| REQ-001 | Ask for consent |\n", encoding="utf-8")
    fid = _add(tmp_path, change)
    seen = []
    for status, evidence in (("addressed", "REQ-001"), ("accepted", "-"), ("not-applicable", "-")):
        _decide(tmp_path, fid, status, evidence)
        seen.append(_rows(tmp_path, change)["flags.way"].status)
    assert seen == [CheckStatus.UNVERIFIED, CheckStatus.UNVERIFIED, CheckStatus.PASSED]


def test_way_kept_covers_only_listed_flags(tmp_path):
    change = _setup(tmp_path, "team")
    _add(tmp_path, change)
    path = change / "change.md"
    with path.open("a", encoding="utf-8") as fh:
        fh.write("\n- Way kept: team (FLAG-001): low volume, product owner, 2026-12-22\n")
    assert _rows(tmp_path, change)["flags.way"].status is CheckStatus.PASSED
    _add(tmp_path, change, area="money", source="INT-004@00:02:00")
    assert _rows(tmp_path, change)["flags.way"].status is CheckStatus.UNVERIFIED


def test_unassigned_is_a_count(tmp_path):
    change = _setup(tmp_path)
    _add(tmp_path)
    _add(tmp_path, area="money", source="INT-004@00:02:00")
    row = _rows(tmp_path, change)["flags.unassigned"]
    assert row.status is CheckStatus.UNVERIFIED
    assert "2" in row.message and "FLAG-" not in row.message
    assert [r.check_id for r in flag_checks.check_unassigned(tmp_path)] == ["flags.unassigned"]


def test_hand_edited_status_fails(tmp_path):
    # RF-3
    change = _setup(tmp_path)
    _add(tmp_path, change)

    def edit(text):
        return "\n".join(line[:-len("| open |")] + "| accepted |"
                         if line.startswith("| FLAG-001 |") and line.endswith("| open |") else line
                         for line in text.split("\n"))

    _edit_register(tmp_path, edit)
    rows = flag_checks.check_register(tmp_path)
    assert rows and all(r.check_id == "flags.register" and r.status is CheckStatus.FAILED for r in rows)


def test_broken_register_is_error(tmp_path):
    change = _setup(tmp_path)
    _add(tmp_path, change)
    _edit_register(tmp_path, lambda text: text.replace("| FLAG-001 | law", "| BAD | law", 1))
    for rows in (flag_checks.check_register(tmp_path), flag_checks.check_change(tmp_path, change / "change.md")):
        assert [(r.check_id, r.status) for r in rows] == [("flags.register", CheckStatus.ERROR)]


def test_openspec_proposal_finds_record(tmp_path):
    change = _change(tmp_path, title="x")
    _looked(tmp_path, change)
    _add(tmp_path, change)
    proposal = tmp_path / "openspec" / "changes" / "x" / "proposal.md"
    proposal.parent.mkdir(parents=True)
    proposal.write_text("# x\n", encoding="utf-8")
    expected = flag_checks.check_change(tmp_path, change / "change.md")
    assert expected
    assert flag_checks.check_change(tmp_path, proposal) == expected
    assert flag_checks.check_change(tmp_path, proposal.relative_to(tmp_path)) == expected


def test_spec_kit_spec_finds_record(tmp_path):
    change = _change(tmp_path, title="x")
    spec = tmp_path / "specs" / "001-x" / "spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text("# x\n", encoding="utf-8")
    assert flag_checks.change_dir_of(tmp_path, spec) == change
    assert flag_checks.change_dir_of(tmp_path, tmp_path / "README.md") is None


def test_spec_kit_spec_without_prefix_finds_record(tmp_path):
    change = _change(tmp_path, title="x")
    spec = tmp_path / "specs" / "x" / "spec.md"
    spec.parent.mkdir(parents=True)
    spec.write_text("# x\n", encoding="utf-8")
    assert flag_checks.change_dir_of(tmp_path, spec) == change


def test_unreadable_record_is_reported(tmp_path):
    change = _change(tmp_path)
    (change / "change.md").write_text("no frontmatter here\n", encoding="utf-8")
    rows = flag_checks.check_change(tmp_path, change / "change.md")
    assert [(r.check_id, r.status) for r in rows] == [("artifact.parse", CheckStatus.ERROR)]


def test_unassigned_ignores_broken_register(tmp_path):
    change = _setup(tmp_path)
    _add(tmp_path)
    _edit_register(tmp_path, lambda text: text.replace("| FLAG-001 | law", "| BAD | law", 1))
    assert flag_checks.check_unassigned(tmp_path) == []


def test_artifact_with_resolved_flag_passes(tmp_path):
    rel = "knowledge/analysis/interviews/INT-002-transcript.md"
    fid = _add(tmp_path, found_by=f"interview-transcript: {rel}")
    _decide(tmp_path, fid, "not-applicable")
    rows = flag_checks.check_artifact_flags(tmp_path, tmp_path / rel)
    assert [(r.check_id, r.status) for r in rows] == [("flags.open", CheckStatus.PASSED)]


def test_knowledge_artifact_reports_its_flags(tmp_path):
    # AC-2
    rel = "knowledge/analysis/interviews/INT-002-transcript.md"
    fid = _add(tmp_path, found_by=f"interview-transcript: {rel}")
    rows = flag_checks.check_artifact_flags(tmp_path, tmp_path / rel)
    assert [r.check_id for r in rows] == ["flags.open"]
    assert rows[0].status is CheckStatus.UNVERIFIED and fid in rows[0].message
    assert flag_checks.check_artifact_flags(tmp_path, tmp_path / "knowledge" / "other.md") == []


def test_messages_never_claim_safety(tmp_path):
    # AC-11
    messages = []
    change = _change(tmp_path)
    messages += [r.message for r in flag_checks.check_change(tmp_path, change / "change.md")]
    _looked(tmp_path, change)
    _add(tmp_path, change)
    _add(tmp_path, area="money", source="INT-004@00:02:00")
    rel = "knowledge/analysis/interviews/INT-002-transcript.md"
    _add(tmp_path, change, area="security", source="INT-005@00:03:00", found_by=f"interview-transcript: {rel}")
    messages += [r.message for r in flag_checks.check_change(tmp_path, change / "change.md")]
    messages += [r.message for r in flag_checks.check_register(tmp_path)]
    messages += [r.message for r in flag_checks.check_artifact_flags(tmp_path, tmp_path / rel)]
    _decide(tmp_path, "FLAG-001", "not-applicable")
    messages += [r.message for r in flag_checks.check_change(tmp_path, change / "change.md")]
    _edit_register(tmp_path, lambda text: text.replace("| FLAG-002 | money", "| BAD | money", 1))
    messages += [r.message for r in flag_checks.check_register(tmp_path)]
    assert messages
    for message in messages:
        low = message.lower()
        for word in ("no risk", "compliant", "safe"):
            assert word not in low, message


def _drop_section(change):
    path = change / "change.md"
    text = path.read_text(encoding="utf-8")
    path.write_text(text[:text.index("<!-- section: flags -->")] + text[text.index("<!-- section: way-changes -->"):],
                    encoding="utf-8")
    return path


def test_record_without_the_section_but_with_a_flag_is_checked(tmp_path):
    change = _setup(tmp_path)
    fid = _add(tmp_path, change)
    _drop_section(change)
    row = _rows(tmp_path, change)["flags.open"]
    assert row.status is CheckStatus.UNVERIFIED and fid in row.message


def test_record_without_the_section_reports_a_broken_register(tmp_path):
    change = _setup(tmp_path)
    _add(tmp_path, change)
    _drop_section(change)
    _edit_register(tmp_path, lambda text: text.replace("| FLAG-001 | law", "| BAD | law", 1))
    assert _rows(tmp_path, change)["flags.register"].status is CheckStatus.ERROR


def test_missing_or_unknown_way_does_not_hide_the_flags(tmp_path):
    change = _setup(tmp_path, "team")
    _add(tmp_path, change)
    path = change / "change.md"
    text = path.read_text(encoding="utf-8")
    for way in ("way: tem", "way:"):
        path.write_text(text.replace("way: team", way, 1), encoding="utf-8")
        assert _rows(tmp_path, change)["flags.way"].status is CheckStatus.UNVERIFIED, way


def test_doubled_flag_and_unknown_decision_fail(tmp_path):
    change = _setup(tmp_path)
    fid = _add(tmp_path, change)
    _decide(tmp_path, fid, "accepted")

    def double(text):
        row = next(ln for ln in text.split("\n") if ln.startswith("| FLAG-001 | law"))
        return text.replace(row, row + "\n" + row, 1)

    register = flags.register_path(tmp_path)
    good = register.read_text(encoding="utf-8")
    _edit_register(tmp_path, double)
    assert any(r.status is CheckStatus.FAILED and "more than once" in r.message
               for r in flag_checks.check_register(tmp_path))
    register.write_text(good, encoding="utf-8")
    _edit_register(tmp_path, lambda t: t.replace("| FLAG-001 | 2026-12-22 | accepted", "| FLAG-009 | 2026-12-22 | accepted", 1))
    assert any("FLAG-009" in r.message for r in flag_checks.check_register(tmp_path) if r.status is CheckStatus.FAILED)


def test_coverage_naming_an_unknown_flag_fails(tmp_path):
    change = _setup(tmp_path)
    fid = _add(tmp_path, change)
    flags.looked(tmp_path, change.name, "plan", ["change.md"], {"law": fid}, NOW)
    assert [r.status for r in flag_checks.check_register(tmp_path)] == [CheckStatus.PASSED]
    _edit_register(tmp_path, lambda t: t.replace(f"flags: {fid}", "flags: FLAG-999", 1))
    assert any("FLAG-999" in r.message for r in flag_checks.check_register(tmp_path) if r.status is CheckStatus.FAILED)
