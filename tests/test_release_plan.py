"""The plan file of a release: created from the template, refreshed by section, read back."""
from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from zavisha_core import release_plan as rp
from zavisha_core.knowledge_checks import lint_knowledge
from zavisha_core.release_spec import (Profile, ReleaseError, RunResult, ScanFinding, ScanResult, Scope, Step,
                                       TraceRow)
from zavisha_core.results import CheckStatus

TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "release" / "templates" / "analysis"
NOW = datetime(2026, 12, 28, 10, 0, tzinfo=timezone.utc)
BASE, TARGET, NEWER = "a" * 40, "b" * 40, "c" * 40
SHOP_KEY = "generic-api-key:src/shop config.py:12:abcdef012345"


def _scope(**kw):
    values = dict(base=BASE, target=TARGET, commits=3, files=("app.py", "db/001.sql"),
                  migrations=("db/001.sql",), changes=("add-cart",), cards=("K-12",))
    values.update(kw)
    return Scope(**values)


def _step(sid, **kw):
    return Step(sid, f"Do {sid}", "manual", "text", "done", "README.md", **kw)


def _profile(**kw):
    values = dict(source_ref="main", tests=(), steps=(_step("build"), _step("migrate", reversible=False)),
                  rollback=(_step("restore"),), health=())
    values.update(kw)
    return Profile(**values)


def _create(root, scope=None, profile=None, **kw):
    return rp.create(root, TEMPLATES, scope or _scope(), profile or _profile(), "p" * 64, "1.2.0", NOW, **kw)


def _run(rid="tests.unit", state="passed", commit=TARGET, note="exit 0, 3 s"):
    return RunResult(rid, state, commit, "2026-12-28T10:00:00+00:00", note)


def _finding(key, what="found a key", place="src/shop config.py:12", severity="critical"):
    return ScanFinding(key, what, place, severity)


def _scan(kind="secrets", state="failed", findings=()):
    return ScanResult(_run(kind, state, note="done"), tuple(findings))


def _secrets(*keys, state="failed"):
    return _scan("secrets", state, [_finding(k) for k in keys])


def _deps(*keys, state="failed"):
    return _scan("dependencies", state, [_finding(k, "old library", "uv.lock", "high") for k in keys])


def _trace():
    return [TraceRow("REQ-001", "knowledge/analysis/requirements.md:9", ("tests/test_a.py:3",), "tested"),
            TraceRow("cart-is-empty", "specs/001-cart/spec.md:4", (), "no-test"),
            TraceRow("REQ-012", "", ("tests/test a, b.py:7",), "unknown-id")]


def _define_requirement(root):
    path = root / "knowledge" / "analysis" / "requirements.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("| ID | Requirement |\n|----|----|\n| REQ-001 | cart |\n", encoding="utf-8")


def _set_status(path, status):
    path.write_bytes(path.read_bytes().replace(b"status: draft", f"status: {status}".encode(), 1))


def _fill(path):
    rp.refresh(path, trace=_trace(), runs=[_run()], scans=[_secrets(SHOP_KEY), _deps("GHSA-1:PyPI/lib")])


# --- create ---

def test_create_fills_frontmatter_scope_and_steps(tmp_path):
    path = _create(tmp_path)
    assert path == tmp_path / "knowledge" / "releases" / "REL-001.md"
    plan = rp.parse(path)
    assert (plan.id, plan.status, plan.base, plan.target) == ("REL-001", "draft", BASE, TARGET)
    assert (plan.release_version, plan.profile_hash, plan.approved_body) == ("1.2.0", "p" * 64, "")
    assert plan.migrations == ("db/001.sql",)
    text = path.read_text(encoding="utf-8")
    assert "date: 2026-12-28" in text
    rows = [line.split("|")[1].strip() for line in _section(text, "scope") if line.startswith("|")][2:]
    assert rows == ["Base", "Target", "Commits", "Files", "Migrations", "Changes", "Cards"]
    assert "| Files | 2 |" in text and "| Changes | `add-cart` |" in text and "| Cards | `K-12` |" in text
    assert "| build | Do build | manual | yes |" in text
    assert "| migrate | Do migrate | manual | no |" in text
    assert "| restore | Do restore | manual | yes |" in text


def _section(text, name):
    return text.split(f"<!-- section: {name} -->")[1].split("<!-- section:")[0].splitlines()


def test_empty_lists_read_as_none(tmp_path):
    path = _create(tmp_path, _scope(migrations=(), changes=(), cards=()))
    assert "| Migrations | none |" in path.read_text(encoding="utf-8")
    assert rp.parse(path).migrations == ()


def test_second_release_gets_the_next_id(tmp_path):
    _create(tmp_path)
    assert _create(tmp_path).name == "REL-002.md"


def test_create_reports_a_missing_template(tmp_path):
    with pytest.raises(ReleaseError) as err:
        rp.create(tmp_path, tmp_path / "nowhere", _scope(), _profile(), "h", "", NOW,
                  knowledge_templates=TEMPLATES.parent / "knowledge")
    assert err.value.check_id == "release.plan"


def test_migrations_with_hard_characters_read_back_exactly(tmp_path):
    names = ("db/a b.sql", "db/x, y.sql", "db/p|q.sql", "db/tick`s.sql", "db/`edge`", "db/zażółć.sql",
             "db/ADR-001.sql", "none")
    path = _create(tmp_path, _scope(migrations=names))
    assert rp.parse(path).migrations == names


def test_version_with_quotes_stays_text(tmp_path):
    path = rp.create(tmp_path, TEMPLATES, _scope(), _profile(), "h", '1.0: "x" #2', NOW)
    assert rp.parse(path).release_version == '1.0: "x" #2'


# --- refresh ---

def test_refresh_twice_gives_the_same_bytes(tmp_path):
    path = _create(tmp_path)
    args = dict(scope=_scope(), trace=_trace(), runs=[_run()], scans=[_secrets(SHOP_KEY)], profile=_profile(),
                profile_hash="p" * 64)
    rp.refresh(path, **args)
    first = path.read_bytes()
    rp.refresh(path, **args)
    assert path.read_bytes() == first


def test_refresh_changes_only_the_sections_of_its_arguments(tmp_path):
    path = _create(tmp_path)
    path.write_text(path.read_text(encoding="utf-8").replace("in 3-6 points.", "in 3-6 points.\n\nMy words | here."),
                    encoding="utf-8", newline="\n")
    before = path.read_text(encoding="utf-8")
    rp.refresh(path, runs=[_run()])
    after = path.read_text(encoding="utf-8")
    for name in ("summary", "scope", "trace", "findings", "threats", "acceptance", "deployment", "rollback"):
        assert _section(after, name) == _section(before, name)
    assert _section(after, "checks") != _section(before, "checks")


def test_trace_rows_are_read_back(tmp_path):
    path = _create(tmp_path)
    rp.refresh(path, trace=_trace())
    assert rp.parse(path).trace == tuple(_trace())
    text = path.read_text(encoding="utf-8")
    assert "| REQ 012 |" in text and "REQ-012" not in text


def test_two_scenarios_with_one_slug_become_one_row(tmp_path):
    path = _create(tmp_path)
    rp.refresh(path, trace=[TraceRow("s", "a.md:1", ("t.py:1",), "tested"), TraceRow("s", "b.md:1", (), "no-test")])
    assert rp.parse(path).trace == (TraceRow("s", "a.md:1", ("t.py:1",), "tested"),)


def test_checks_replace_the_row_with_the_same_id(tmp_path):
    path = _create(tmp_path)
    rp.refresh(path, runs=[_run(state="failed"), _run("tests.lint")])
    rp.refresh(path, runs=[_run(note="exit 0, 9 s")], scans=[_secrets(state="passed")])
    checks = rp.parse(path).checks
    assert [c.id for c in checks] == ["tests.unit", "tests.lint", "secrets"]
    assert checks[0] == _run(note="exit 0, 9 s")


# --- findings ---

def test_findings_keep_decisions_drop_the_gone_and_never_reuse_numbers(tmp_path):
    path = _create(tmp_path)
    rp.refresh(path, scans=[_secrets("r:a.py:1:abcdef012345", "r:b.py:2:files"), _deps("GHSA-1:PyPI/lib")])
    assert [f.id for f in rp.parse(path).findings] == ["SEC-001", "SEC-002", "SEC-003"]
    rp.set_finding(path, "SEC-001", "accept", "test value", "Ann")
    rp.set_finding(path, "SEC-003", "fix", "upgrade", "Ann")

    # the secrets scan runs again without b.py and with a new one; dependencies are not scanned
    rp.refresh(path, scans=[_secrets("r:a.py:1:abcdef012345", "r:c.py:3:files")])
    rows = rp.parse(path).findings
    assert [(f.id, f.decision) for f in rows] == [("SEC-001", "accept"), ("SEC-003", "fix"), ("SEC-004", "")]
    assert (rows[0].reason, rows[0].by) == ("test value", "Ann")

    # the highest number goes away and is not given out again
    rp.refresh(path, scans=[_secrets("r:a.py:1:abcdef012345")])
    rp.refresh(path, scans=[_secrets("r:a.py:1:abcdef012345", "r:d.py:4:files")])
    assert [f.id for f in rp.parse(path).findings] == ["SEC-001", "SEC-003", "SEC-005"]


def test_key_is_the_first_word_also_for_a_path_with_spaces(tmp_path):
    path = _create(tmp_path)
    rp.refresh(path, scans=[_secrets(SHOP_KEY)])
    rp.set_finding(path, "SEC-001", "accept", "fake", "Ann")
    row = rp.parse(path).findings[0]
    assert row.finding == f"{rp.finding_key(SHOP_KEY)} found a key"
    assert " " not in rp.finding_key(SHOP_KEY)
    rp.refresh(path, scans=[_secrets(SHOP_KEY)])
    assert [(f.id, f.decision) for f in rp.parse(path).findings] == [("SEC-001", "accept")]


def test_maven_key_belongs_to_the_dependency_scan(tmp_path):
    path = _create(tmp_path)
    rp.refresh(path, scans=[_deps("GHSA-1:Maven/org.x:lib")])
    rp.refresh(path, scans=[_secrets(state="passed")])
    assert len(rp.parse(path).findings) == 1
    rp.refresh(path, scans=[_deps(state="passed")])
    assert rp.parse(path).findings == ()


def test_a_scan_that_did_not_finish_removes_nothing(tmp_path):
    path = _create(tmp_path)
    rp.refresh(path, scans=[_secrets(SHOP_KEY)])
    rp.set_finding(path, "SEC-001", "fix", "rotate", "Ann")
    rp.refresh(path, scans=[_secrets(state="unverified")])
    rp.refresh(path, scans=[_secrets("scan:secrets", state="skipped")])
    assert [f.id for f in rp.parse(path).findings] == ["SEC-001", "SEC-002"]
    rp.refresh(path, scans=[_secrets(state="passed")])
    assert rp.parse(path).findings == ()


def test_a_kept_finding_takes_the_new_severity(tmp_path):
    path = _create(tmp_path)
    rp.refresh(path, scans=[_deps("GHSA-1:PyPI/lib")])
    rp.set_finding(path, "SEC-001", "accept", "not used", "Ann")
    rp.refresh(path, scans=[_scan("dependencies", findings=[_finding("GHSA-1:PyPI/lib", "old library", "uv.lock")])])
    row = rp.parse(path).findings[0]
    assert (row.severity, row.decision) == ("critical", "accept")


# --- acceptance ---

def test_acceptance_gets_a_row_per_id_and_keeps_hand_edits(tmp_path):
    path = _create(tmp_path)
    rp.refresh(path, trace=_trace())
    rows = rp.parse(path).acceptance
    assert [(r.id, r.requirement) for r in rows] == [("ACC-001", "REQ-001"), ("ACC-002", "cart-is-empty"),
                                                     ("ACC-003", "REQ-012")]
    text = path.read_text(encoding="utf-8")
    text = text.replace("| ACC-001 |  | REQ-001 |  |", "| ACC-001 | Cart adds up | REQ-001 | open `/cart` \\| look |")
    text = text.replace("<!-- section: deployment -->",
                        "| ACC-009 | By hand |  | click |  |  |  |  |\n\n<!-- section: deployment -->")
    path.write_text(_join_tables(text), encoding="utf-8", newline="\n")
    rp.refresh(path, trace=_trace()[:1] + [TraceRow("REQ-002", "x.md:1", (), "no-test")])
    rows = rp.parse(path).acceptance
    assert [r.id for r in rows] == ["ACC-001", "ACC-002", "ACC-003", "ACC-009", "ACC-010"]
    assert (rows[0].criterion, rows[0].how) == ("Cart adds up", "open `/cart` | look")
    assert rows[3].criterion == "By hand" and rows[4].requirement == "REQ-002"


def _join_tables(text):
    """Remove blank lines that separate a hand-added row from its table."""
    return re.sub(r"\|\n\n+(\| ACC-009)", r"|\n\1", text)


def test_set_acceptance_and_finding(tmp_path):
    path = _create(tmp_path)
    _fill(path)
    rp.set_acceptance(path, "ACC-001", "pass", "", "Ann", date(2026, 12, 28))
    row = rp.parse(path).acceptance[0]
    assert (row.result, row.note, row.by, row.date) == ("pass", "", "Ann", "2026-12-28")


@pytest.mark.parametrize("args", [
    ("ACC-099", "pass", "", "Ann"),
    ("ACC-001", "maybe", "", "Ann"),
    ("ACC-001", "", "", "Ann"),
    ("ACC-001", "pass", "", "  "),
    ("ACC-001", "fail", "", "Ann"),
    ("ACC-001", "not-checked", " <!-- --> ", "Ann"),
])
def test_set_acceptance_refuses(tmp_path, args):
    path = _create(tmp_path)
    _fill(path)
    before = path.read_bytes()
    with pytest.raises(ReleaseError) as err:
        rp.set_acceptance(path, *args, date(2026, 12, 28))
    assert err.value.check_id == "release.plan" and path.read_bytes() == before


@pytest.mark.parametrize("args", [
    ("SEC-099", "fix", "r", "Ann"),
    ("SEC-001", "ignore", "r", "Ann"),
    ("SEC-001", "", "r", "Ann"),
    ("SEC-001", "fix", "", "Ann"),
    ("SEC-001", "accept", " ", "Ann"),
    ("SEC-001", "accept", "r", ""),
])
def test_set_finding_refuses(tmp_path, args):
    path = _create(tmp_path)
    _fill(path)
    before = path.read_bytes()
    with pytest.raises(ReleaseError):
        rp.set_finding(path, *args)
    assert path.read_bytes() == before


def test_new_target_clears_results_and_checks(tmp_path):
    path = _create(tmp_path)
    _fill(path)
    rp.set_acceptance(path, "ACC-001", "fail", "broken", "Ann", date(2026, 12, 28))
    rp.refresh(path, scope=_scope())
    assert rp.parse(path).acceptance[0].result == "fail" and rp.parse(path).checks
    rp.refresh(path, scope=_scope(target=NEWER))
    plan = rp.parse(path)
    assert plan.target == NEWER and plan.checks == ()
    assert [r.id for r in plan.acceptance] == ["ACC-001", "ACC-002", "ACC-003"]
    assert all((r.result, r.note, r.by, r.date) == ("", "", "", "") for r in plan.acceptance)
    assert plan.findings


def test_new_target_and_its_runs_in_one_call(tmp_path):
    path = _create(tmp_path)
    _fill(path)
    rp.refresh(path, scope=_scope(target=NEWER), runs=[_run(commit=NEWER)])
    assert [c.commit for c in rp.parse(path).checks] == [NEWER]


# --- status, atomic writes, line endings ---

@pytest.mark.parametrize("status", ["approved", "superseded"])
def test_an_approved_plan_is_untouched(tmp_path, status):
    path = _create(tmp_path)
    _fill(path)
    _set_status(path, status)
    before = path.read_bytes()
    for call in (lambda: rp.refresh(path, scope=_scope(target=NEWER)),
                 lambda: rp.set_acceptance(path, "ACC-001", "pass", "", "Ann", date(2026, 12, 28)),
                 lambda: rp.set_finding(path, "SEC-001", "accept", "r", "Ann")):
        with pytest.raises(ReleaseError) as err:
            call()
        assert err.value.check_id == "release.plan"
    assert path.read_bytes() == before
    assert rp.parse(path).status == status and rp.body_hash(path)


def test_in_review_can_change(tmp_path):
    path = _create(tmp_path)
    _set_status(path, "in-review")
    rp.refresh(path, runs=[_run()])
    assert rp.parse(path).checks


def test_a_crlf_file_stays_crlf(tmp_path):
    path = _create(tmp_path)
    lf_hash = rp.body_hash(path)
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert rp.body_hash(path) == lf_hash
    _fill(path)
    rp.set_finding(path, "SEC-001", "accept", "r", "Ann")
    rp.set_acceptance(path, "ACC-001", "pass", "", "Ann", date(2026, 12, 28))
    raw = path.read_bytes()
    assert b"\n" not in raw.replace(b"\r\n", b"")
    assert rp.parse(path).acceptance[0].result == "pass"


def test_body_hash_is_of_the_text_after_the_frontmatter(tmp_path):
    path = tmp_path / "p.md"
    path.write_bytes(b"---\r\nstatus: draft\r\n---\r\n\r\nbody\r\n")
    assert rp.body_hash(path) == hashlib.sha256(b"\nbody\n").hexdigest()


def test_a_failed_write_keeps_the_old_file(tmp_path, monkeypatch):
    path = _create(tmp_path)
    before = path.read_bytes()

    def crash(*_args):
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", crash)
    with pytest.raises(ReleaseError):
        rp.refresh(path, runs=[_run()])
    assert path.read_bytes() == before and list(path.parent.iterdir()) == [path]


# --- hostile values ---

def test_values_cannot_add_rows_or_sections(tmp_path):
    path = _create(tmp_path, _scope(cards=("K|1\n<!-- section: checks -->", "x\n| Base | evil |")))
    bad = "a|b\n| SEC-900 | x |\n<!-- section: checks -->\n## Checks"
    rp.refresh(path, runs=[_run(note=bad)], scans=[_scan(findings=[_finding("r:a.py:1:files", bad, bad)])])
    rp.refresh(path, trace=[TraceRow("s", bad, (bad,), "tested")])
    rp.set_finding(path, "SEC-001", "accept", bad, bad)
    rp.set_acceptance(path, "ACC-001", "fail", bad, bad, date(2026, 12, 28))
    plan = rp.parse(path)
    text = path.read_text(encoding="utf-8")
    assert len(re.findall(r"(?m)^<!-- section: checks -->$", text)) == 1
    assert text.count("<!-- section: checks -->") == 1
    assert [c.id for c in plan.checks] == ["tests.unit", "secrets"]
    assert len(plan.findings) == 1 and len(plan.acceptance) == 1
    assert plan.findings[0].reason.startswith("a|b | SEC-900 | x |")
    assert plan.base == BASE


# --- reading a hand-edited file ---

@pytest.mark.parametrize("old, new", [
    ("| build | Do build | manual | yes |", "| build | Do build | manual |"),
    ("| build | Do build | manual | yes |", "| build | Do | build | manual | yes |"),
    ("| migrate | Do migrate |", "| build | Do migrate |"),
    ("| build | Do build | manual | yes |\n", "| build | Do build | manual | yes |\n\n"),
    ("<!-- section: threats -->", "<!-- section: threat -->"),
    ("<!-- section: threats -->", "<!-- section: checks -->"),
])
def test_a_damaged_table_is_refused(tmp_path, old, new):
    path = _create(tmp_path)
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")
    before = path.read_bytes()
    with pytest.raises(ReleaseError) as err:
        rp.parse(path)
    assert err.value.check_id == "release.plan"
    with pytest.raises(ReleaseError):
        rp.refresh(path, runs=[_run()])
    assert path.read_bytes() == before


def test_a_hand_written_unknown_result_is_refused(tmp_path):
    path = _create(tmp_path)
    rp.refresh(path, trace=_trace()[:1])
    path.write_text(path.read_text(encoding="utf-8").replace("| REQ-001 |  |  |", "| REQ-001 |  | ok |"),
                    encoding="utf-8", newline="\n")
    with pytest.raises(ReleaseError):
        rp.parse(path)


def test_headings_may_be_translated_and_threats_are_read(tmp_path):
    path = _create(tmp_path)
    text = path.read_text(encoding="utf-8").replace("## Threats", "## Zagrożenia")
    text = text.replace("|------|------|\n\n<!-- section: acceptance",
                        "|------|------|\n| THR-001 | form | injection | escape | app.py:3 | test_a | security |\n\n"
                        "<!-- section: acceptance")
    path.write_text(text, encoding="utf-8", newline="\n")
    assert rp.parse(path).threats[0].place == "app.py:3"


def test_missing_and_unreadable_files_are_refused(tmp_path):
    with pytest.raises(ReleaseError):
        rp.parse(tmp_path / "REL-001.md")
    bad = tmp_path / "REL-002.md"
    bad.write_bytes(b"\xff\xfe")
    for call in (rp.parse, rp.body_hash, lambda p: rp.refresh(p, runs=[_run()])):
        with pytest.raises(ReleaseError):
            call(bad)


# --- the knowledge checks and other languages ---

@pytest.mark.parametrize("language", ["en", "pl"])
def test_a_filled_plan_passes_the_knowledge_checks(tmp_path, language):
    (tmp_path / ".zavisha").mkdir()
    (tmp_path / ".zavisha" / "config.yml").write_text(f"language: {language}\n", encoding="utf-8")
    (tmp_path / ".zavisha" / "release.yml").write_text("x: 1\n", encoding="utf-8")
    _define_requirement(tmp_path)
    cited = "docs/ADR-007.md for REQ-999"
    path = _create(tmp_path, _scope(migrations=("db/ADR-001.sql",), changes=("REQ-500",), cards=("Q-3",)))
    rp.refresh(path, trace=_trace(), runs=[_run(note=cited)],
               scans=[_scan(findings=[_finding("r:ADR-009.md:1:files", cited, cited)])])
    rp.set_finding(path, "SEC-001", "accept", cited, "Ann")
    rp.set_acceptance(path, "ACC-001", "fail", cited, "Ann", date(2026, 12, 28))
    index = tmp_path / "knowledge" / "index.md"  # list the file the test itself added
    index.write_text(index.read_text(encoding="utf-8") + "| analysis/requirements.md | product | spec | TBD |\n",
                     encoding="utf-8")
    failed = [r for r in lint_knowledge(tmp_path, NOW.date()) if r.status is CheckStatus.FAILED]
    assert not failed
    plan = rp.parse(path)
    assert plan.checks[0].note == cited and plan.findings[0].reason == cited
    assert plan.migrations == ("db/ADR-001.sql",)


def test_a_requirement_that_loses_its_definition_stops_being_a_reference(tmp_path):
    path = _create(tmp_path)
    rp.refresh(path, trace=_trace()[:1])
    rp.refresh(path, trace=[TraceRow("REQ-001", "", ("t.py:1",), "unknown-id")])
    assert "REQ-001" not in path.read_text(encoding="utf-8")
    assert [r.requirement for r in rp.parse(path).acceptance] == ["REQ-001"]
    rp.refresh(path, trace=_trace()[:1])
    assert "| ACC-001 |  | REQ-001 |" in path.read_text(encoding="utf-8")
