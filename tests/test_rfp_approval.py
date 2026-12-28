"""Approval, digest and "sent" of a request for proposal. All names and numbers are made up."""
import re
import subprocess
from datetime import date, datetime

import pytest

from test_rfp_checks import build as build_checked, replace, rows
from zavisha_core.approval import approve
from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_approval import approval_problems, is_digest_type, is_estimate_type
from zavisha_core.estimate_digest import check_frozen, content_digest, mark_sent
from zavisha_core.results import CheckStatus
from zavisha_core.rfp_export import export_request
from zavisha_core.rfp_new import mark_request_sent, next_round

NOW = datetime(2027, 1, 5, 12, 0)
DAY = date(2027, 1, 6)


def build(tmp_path):
    """A request that passes the checks, with the owner and the source that an approval asks for."""
    root, path = build_checked(tmp_path)
    replace(path, "owner: TBD", "owner: ROLE-001")
    replace(path, "sources: []", "sources: [S-001]")
    return root, path


def do_approve(root, path):
    return approve(path, "ROLE-001", "", NOW, root / "knowledge" / "log.md")


def approved(root, path):
    return parse_artifact(path).meta.get("status") == "approved"


def refused(results):
    return [r for r in results if r.status is CheckStatus.FAILED]


def statuses(results):
    return [(r.check_id, r.status) for r in results]


# RFP-AC-2
def test_approval_writes_a_digest(tmp_path):
    root, path = build(tmp_path)
    results = do_approve(root, path)
    assert approved(root, path), results
    art = parse_artifact(path)
    assert is_digest_type(art) and not is_estimate_type(art)
    assert art.meta["digest"] == content_digest(art)
    assert statuses(check_frozen(art)) == [("rfp.frozen", CheckStatus.PASSED)]


@pytest.mark.parametrize("section, table, check_id", [
    ("criteria", ["| CRIT-001 | price | 30 | yes |"], "rfp.criteria"),
    ("parts", [], "rfp.parts"),
    ("confidential", ["| Example Alfa | name |  | |"], "rfp.confidential"),
])
def test_a_failing_check_stops_the_approval(tmp_path, section, table, check_id):
    root, path = build(tmp_path)
    rows(path, section, table)
    before = path.read_bytes()
    results = do_approve(root, path)
    assert check_id in {r.check_id for r in refused(results)}
    assert path.read_bytes() == before


def test_a_hidden_name_in_the_text_stops_the_approval(tmp_path):
    root, path = build(tmp_path)
    rows(path, "confidential", ["| Brightshop | name | replace | the shop |"])
    replace(path, "- Out: payments", "- Out: payments of Brightshop")
    before = path.read_bytes()
    assert "rfp.confidential" in {r.check_id for r in refused(do_approve(root, path))}
    assert path.read_bytes() == before


def test_a_remark_does_not_stop_the_approval(tmp_path):
    root, path = build(tmp_path)
    rows(path, "parts", ["| PART-001 | Ordering | Screens | one-off | first | REQ-001, REQ-002, NFR-001, NFR-002 |"]
         + [f"| PART-{n:03d} | Extra | more | one-off | later | |" for n in range(2, 17)])
    assert approval_problems(parse_artifact(path), root) == []


@pytest.mark.parametrize("label", ["estimate", "cost-case", "work-log", "requirements-spec", "RFP", "r fp", "other"])
def test_a_request_under_another_label_is_refused(tmp_path, label):
    root, path = build(tmp_path)
    replace(path, "artifact: rfp", f"artifact: {label}")
    before = path.read_bytes()
    assert refused(do_approve(root, path))
    assert path.read_bytes() == before


@pytest.mark.parametrize("target", [
    "knowledge/analysis/rfp-r1.md", "knowledge/rfps/rfp-r1.md", "knowledge/rfps/portal/copy.md",
])
def test_the_label_outside_its_folder_is_refused(tmp_path, target):
    root, path = build(tmp_path)
    other = root / target
    other.parent.mkdir(parents=True, exist_ok=True)
    other.write_bytes(path.read_bytes())
    before = other.read_bytes()
    assert refused(do_approve(root, other))
    assert other.read_bytes() == before


def test_a_request_outside_the_project_is_refused(tmp_path):
    root, path = build(tmp_path)
    outside = tmp_path / "elsewhere" / "knowledge" / "rfps" / "portal" / "rfp-r1.md"
    outside.parent.mkdir(parents=True)
    outside.write_bytes(path.read_bytes())
    assert refused(do_approve(root, outside))
    assert not approved(root, outside)


# RFP-AC-3
def test_sent_is_written_only_into_an_approved_request(tmp_path):
    root, path = build(tmp_path)
    before = path.read_bytes()
    assert statuses(mark_request_sent(path, DAY)) == [("rfp.sent", CheckStatus.FAILED)]
    assert path.read_bytes() == before
    do_approve(root, path)
    assert statuses(mark_request_sent(path, DAY)) == [("rfp.sent", CheckStatus.PASSED)]
    art = parse_artifact(path)
    assert str(art.meta["sent"]) == "2027-01-06" and art.meta["status"] == "approved"
    assert statuses(check_frozen(art)) == [("rfp.frozen", CheckStatus.PASSED)]
    sent = path.read_bytes()
    assert statuses(mark_request_sent(path, date(2027, 1, 9))) == [("rfp.sent", CheckStatus.SKIPPED)]
    assert path.read_bytes() == sent
    second, results = next_round(root, "portal", DAY)
    assert {r.status for r in results} == {CheckStatus.PASSED}, results
    assert "sent" not in parse_artifact(second).meta


def test_sent_is_refused_for_an_edited_round(tmp_path):
    root, path = build(tmp_path)
    do_approve(root, path)
    replace(path, "taking orders", "taking all orders")
    before = path.read_bytes()
    assert statuses(mark_request_sent(path, DAY)) == [("rfp.sent", CheckStatus.FAILED)]
    assert path.read_bytes() == before


def test_the_estimate_marking_refuses_a_request(tmp_path):
    root, path = build(tmp_path)
    before = path.read_bytes()
    assert statuses(mark_sent(path, NOW)) == [("estimate.sent", CheckStatus.FAILED)]
    assert path.read_bytes() == before


def test_a_request_that_passes_the_draft_check_is_exported_after_approval(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    root, path = build(tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    (root / ".gitignore").write_bytes(b".zavisha/estimate/\nexports/\n")
    # words the export only asks about: a budget and words that open a sentence
    replace(path, "- Out: payments", "- Out: payments. Hosting stays with us, up to 7 000 PLN.")
    do_approve(root, path)
    assert approved(root, path)
    asked = export_request(root, "portal", 1)
    codes = ",".join(re.findall(r"with the code ([0-9a-f]{12})", " ".join(r.message for r in asked)))
    results = export_request(root, "portal", 1, confirm=codes)
    assert [r.status for r in results if r.status in (CheckStatus.FAILED, CheckStatus.ERROR)] == [], results
    assert sorted(p.name for p in (root / "exports/estimates/rfp/portal/to-send").iterdir()) == [
        "offer-form-r1.xlsx", "rfp-r1.docx"]
