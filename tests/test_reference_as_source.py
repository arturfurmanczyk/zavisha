"""analysis.reference-as-source: a requirement-like row may not rest on a reference source alone."""
import zavisha_core.reference_checks  # noqa: F401  (the core code is used, not the plugin's vendored copy)

import importlib.util
from pathlib import Path

import pytest

from zavisha_core import gates
from zavisha_core.artifact import parse_artifact
from zavisha_core.reference_checks import knowledge_reference_rows, layer_reference_rows, reference_rows
from zavisha_core.results import CheckStatus

SCRIPT = Path(__file__).resolve().parents[1] / "plugins" / "analyst" / "scripts" / "analyst_check.py"
ID = "analysis.reference-as-source"
FRONT = "---\nlayer: {layer}\nversion: '0.1'\ndate: 2026-01-01\nowner: TBD\nreview_by: 2099-01-01\nstatus: draft\nai_generated: true\nsources: []\n---\n"
SCOPES = {
    "user-stories": ("stories", "acceptance-criteria"),
    "requirements-spec": ("functional", "non-functional"),
    "problem-frame": ("problems", "proposed-goals", "proposed-first-version"),
}


@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("analyst_check_script_ras", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _review(root, name="booking.md", status="draft", context="First round.", decisions=(("FEA-001", "want"),
            ("FEA-002", "reject")), raw=None):
    folder = root / "knowledge" / "analysis" / "references"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    if raw is not None:
        path.write_text(raw, encoding="utf-8")
        return path
    feas = [f for f, _ in decisions]
    path.write_text("\n".join([
        f"---\nstatus: {status}\nartifact: reference-review\n---\n",
        f"<!-- section: context -->\n{context}\n",
        "<!-- section: sources -->\n| Source | Shows | Checked |\n|---|---|---|\n| S-001 | Product | 2026-01-01 |\n",
        "<!-- section: features -->\n| ID | Feature | Certainty | Source |\n|---|---|---|---|\n"
        + "".join(f"| {f} | Name of {f} | Seen | S-001 |\n" for f in feas),
        "<!-- section: decisions -->\n| Feature | Question | Decision | Why | Source |\n|---|---|---|---|---|\n"
        + "".join(f"| {f} | Q? | {d} | because | user 2026-01-02 |\n" for f, d in decisions)]), encoding="utf-8")
    return path


def _project(tmp_path, status="approved", **kw):
    (tmp_path / "sources").mkdir()
    (tmp_path / "sources" / "S-001").write_text("vendor page", encoding="utf-8")
    (tmp_path / "sources" / "S-002").write_text("client words", encoding="utf-8")
    (tmp_path / "sources" / "manifest.md").write_text("# manifest\n", encoding="utf-8")
    _review(tmp_path, status=status, **kw)
    return tmp_path


def _table(section, rows, head="| ID | Text | Source |"):
    return (f"<!-- section: {section} -->\n## {section}\n\n{head}\n|---|---|---|\n"
            + "".join(f"{r}\n" for r in rows) + "\n")


def _artifact(root, kind, rows, name="a.md", sections=None):
    folder = root / "knowledge" / "analysis" / "x"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    body = "".join(_table(s, rows) for s in (sections or SCOPES[kind][:1]))
    path.write_text(f"---\nartifact: {kind}\nstatus: draft\n---\n\n{body}", encoding="utf-8")
    return parse_artifact(path)


def _story(root, cell, **kw):
    return reference_rows(_artifact(root, "user-stories", [f"| US-001 | As a user I book | {cell} |"], **kw), root)


def _only(results):
    assert len(results) == 1, results
    return results[0]


def test_story_with_only_the_reference_source_fails(tmp_path):
    r = _only(_story(_project(tmp_path), "S-001"))
    assert r.check_id == ID and r.status is CheckStatus.FAILED
    assert "cites reference source S-001; cite the FEA- the client decided on" in r.message
    assert r.location.endswith("a.md:" + r.location.rsplit(":", 1)[1])


def test_second_source_or_assumption_does_not_replace_the_fea(tmp_path):
    root = _project(tmp_path)
    for cell in ("S-001 S-002", "S-001, Q-004", "S-001 ASSUMPTION"):
        assert _only(_story(root, cell)).status is CheckStatus.FAILED, cell


def test_fea_alone_is_a_valid_source(tmp_path):
    root = _project(tmp_path)
    r = _only(_story(root, "FEA-001"))
    assert r.status is CheckStatus.PASSED
    assert _only(_story(root, "S-001 FEA-001")).status is CheckStatus.PASSED


def test_rejected_pending_or_unknown_fea_fails(tmp_path):
    root = _project(tmp_path, decisions=(("FEA-001", "want"), ("FEA-002", "reject"), ("FEA-003", "pending"),
                                         ("FEA-004", "unknown")))
    for fea, word in (("FEA-002", "reject"), ("FEA-003", "pending"), ("FEA-004", "unknown")):
        r = _only(_story(root, fea))
        assert r.status is CheckStatus.FAILED and word in r.message and "booking.md" in r.message


def test_draft_only_decision_is_unverified(tmp_path):
    r = _only(_story(_project(tmp_path, status="draft"), "FEA-001"))
    assert r.status is CheckStatus.UNVERIFIED
    assert "no approved round: the draft booking.md says want" in r.message


def test_newer_draft_gives_unverified_naming_both(tmp_path):
    root = _project(tmp_path)
    _review(root, name="booking-2.md", status="draft", context="Follows booking.md",
            decisions=(("FEA-001", "reject"),))
    r = _only(_story(root, "FEA-001"))
    assert r.status is CheckStatus.UNVERIFIED
    for word in ("booking.md", "booking-2.md", "want", "reject"):
        assert word in r.message


def test_unknown_fea_fails(tmp_path):
    r = _only(_story(_project(tmp_path), "FEA-099"))
    assert r.status is CheckStatus.FAILED and "FEA-099" in r.message


def test_every_scope_is_checked(tmp_path):
    root = _project(tmp_path)
    bad = ["| X-1 | text | S-001 |"]
    for kind, sections in SCOPES.items():
        art = _artifact(root, kind, bad, name=f"{kind}.md", sections=sections)
        results = reference_rows(art, root)
        assert [r.status for r in results] == [CheckStatus.FAILED] * len(sections), kind
    k = root / "knowledge"
    for name, sections in (("product", ("goals", "first-version")), ("domain", ("business-rules",))):
        (k / f"{name}.md").write_text(FRONT.format(layer=name) + "".join(_table(s, bad) for s in sections),
                                      encoding="utf-8")
    results = knowledge_reference_rows(root)
    assert [r.status for r in results] == [CheckStatus.FAILED] * 3
    assert len(layer_reference_rows(k / "product.md", root)) == 2
    assert reference_rows(_artifact(root, "stakeholders", bad, name="s.md", sections=("stories",)), root) == []


def test_client_source_needs_no_fea(tmp_path):
    assert _only(_story(_project(tmp_path), "S-002")).status is CheckStatus.PASSED


def test_user_date_as_a_row_source_fails(tmp_path):
    r = _only(_story(_project(tmp_path), "FEA-001 user 2026-01-02"))
    assert r.status is CheckStatus.FAILED and "user" in r.message


def test_project_without_reviews_gets_no_result(tmp_path):
    (tmp_path / "knowledge").mkdir()
    assert _story(tmp_path, "S-001") == []
    assert _story(tmp_path, "user 2026-01-02") == []


def test_unreadable_review_is_unverified(tmp_path):
    root = _project(tmp_path)
    _review(root, name="bad.md", raw="---\nstatus: [oops\n---\nbody\n")
    results = _story(root, "S-002")
    unverified = [r for r in results if r.status is CheckStatus.UNVERIFIED]
    assert len(unverified) == 1 and "bad.md" in unverified[0].message + str(unverified[0].location)


def _layers(root):
    k = root / "knowledge"
    (k / "product.md").write_text(FRONT.format(layer="product") + _table("goals", ["| GOAL-1 | Book | S-001 |"]),
                                  encoding="utf-8")
    (k / "domain.md").write_text(FRONT.format(layer="domain")
                                 + _table("business-rules", ["| RULE-1 | Pay | S-001 |"]), encoding="utf-8")
    _artifact(root, "user-stories", ["| US-001 | As a user I book | S-001 |"], name="us.md")


def _bad(results, suffix=None):
    return [r for r in results if r.check_id == ID and r.status is CheckStatus.FAILED
            and (suffix is None or (r.location or "").replace("\\", "/").rsplit(":", 1)[0].endswith(suffix))]


def test_full_b1_reports_each_row_once(tmp_path):
    root = _project(tmp_path)
    _layers(root)
    results = gates.run_b1(root, None, None)
    assert len(_bad(results, "product.md")) == 1
    assert len(_bad(results, "domain.md")) == 1
    assert len(_bad(results, "us.md")) == 1
    assert len(_bad(results)) == 3


def test_targeted_b1_on_product_and_domain_reports_the_row(tmp_path):
    root = _project(tmp_path)
    _layers(root)
    assert len(_bad(gates.run_b1(root, [Path("knowledge/product.md")], None))) == 1
    assert len(_bad(gates.run_b1(root, [Path("knowledge/domain.md")], None))) == 1


def test_analyst_check_without_paths_reports_layer_rows_once(check, tmp_path):
    root = _project(tmp_path)
    _layers(root)
    results = check.run(root)
    assert len(_bad(results, "product.md")) == 1
    assert len(_bad(results, "domain.md")) == 1
    assert len(_bad(results, "us.md")) == 1


def test_analyst_check_on_named_domain_reports_the_row_once(check, tmp_path):
    root = _project(tmp_path)
    _layers(root)
    results = check.run(root, [root / "knowledge" / "domain.md"])
    assert len(_bad(results, "domain.md")) == 1
    assert len(_bad(results, "product.md")) == 1  # the lint covers both layer files, once
    assert len(_bad(results)) == 2
