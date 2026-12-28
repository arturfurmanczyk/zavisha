"""Approval and freezing of an offer (C3). All names, rates and amounts are made up."""
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from test_offer_checks import change, path_of, scene, state, write
from test_offer_export import all_passed, export_offer, folder, said
from test_offer_new import no_outer_repository  # noqa: F401
from zavisha_core.approval import approve
from zavisha_core.artifact import parse_artifact
from zavisha_core.estimate_approval import approval_problems, is_digest_type, is_estimate_type
from zavisha_core.estimate_digest import check_frozen, content_digest, mark_sent
from zavisha_core.offer_edit import set_private
from zavisha_core.offer_export import look
from zavisha_core.offer_private import private_path
from zavisha_core.results import CheckStatus

REPO = Path(__file__).resolve().parents[1]
NOW = datetime(2027, 1, 5, 12, 0)
PASSED, FAILED = CheckStatus.PASSED, CheckStatus.FAILED


def ready(tmp_path: Path, **kwargs) -> Path:
    """A draft offer that was looked at, with the owner and the source that an approval asks for."""
    root = scene(tmp_path, **kwargs)
    change(path_of(root), "owner: TBD", "owner: ROLE-001")
    change(path_of(root), "sources: []", "sources: [S-001]")
    all_passed(look(root, "shop"))
    return root


def do_approve(root: Path, path: Path | None = None):
    return approve(path or path_of(root), "ROLE-001", "", NOW, root / "knowledge" / "log.md")


def approved(path: Path) -> bool:
    return parse_artifact(path).meta.get("status") == "approved"


def refused(results) -> set[str]:
    return {r.check_id for r in results if r.status is FAILED}


# OFF-AC-15
def test_approval_writes_a_digest_and_the_file_can_be_made(tmp_path):
    root = ready(tmp_path)
    results = do_approve(root)
    assert approved(path_of(root)), results
    art = parse_artifact(path_of(root))
    assert is_digest_type(art) and not is_estimate_type(art)
    assert art.meta["digest"] == content_digest(art)
    assert [(r.check_id, r.status) for r in check_frozen(art)] == [("offer.frozen", PASSED)]
    assert state(root, "offer.outgoing") == {PASSED}
    all_passed(export_offer(root, "shop"))
    assert (folder(root) / "to-send" / "offer-r1.docx").is_file()
    change(path_of(root), "within 14 days", "within 30 days")
    assert state(root, "offer.frozen") == {FAILED}
    assert FAILED in {r.status for r in export_offer(root, "shop", overwrite=True)}


# OFF-AC-15
def test_approval_without_the_private_file_is_refused(tmp_path):
    root = ready(tmp_path)
    private_path(root, "shop", 1).unlink()
    before = path_of(root).read_bytes()
    assert {"offer.pricing", "offer.private", "offer.outgoing"} <= refused(do_approve(root))
    assert path_of(root).read_bytes() == before


def test_approval_without_a_look_is_refused(tmp_path):
    root = scene(tmp_path)
    change(path_of(root), "owner: TBD", "owner: ROLE-001")
    change(path_of(root), "sources: []", "sources: [S-001]")
    before = path_of(root).read_bytes()
    assert refused(do_approve(root)) == {"offer.outgoing"}
    assert path_of(root).read_bytes() == before


def test_a_change_after_the_look_is_refused(tmp_path):
    root = ready(tmp_path)
    all_passed(set_private(root, "shop", party={"client": {"contact": "office@beta.example"}}))
    assert "offer.outgoing" in refused(do_approve(root))
    assert not approved(path_of(root))


def test_a_missing_decision_is_refused(tmp_path):
    root = ready(tmp_path)
    change(path_of(root), "| warranty | left-out |", "| warranty | no data |")
    assert "offer.terms" in refused(do_approve(root))
    assert not approved(path_of(root))


def test_a_sent_draft_is_marked_and_frozen(tmp_path):
    root = ready(tmp_path)
    assert [(r.check_id, r.status) for r in mark_sent(path_of(root), NOW)] == [("offer.sent", PASSED)]
    change(path_of(root), "within 14 days", "within 30 days")
    assert "offer.frozen" in refused(do_approve(root))


def test_a_check_that_fails_to_run_refuses_without_its_text(tmp_path, monkeypatch):
    root = ready(tmp_path)

    def broken(*args):
        raise RuntimeError("secret 131")

    monkeypatch.setattr("zavisha_core.offer_checks.check_offer", broken)
    results = do_approve(root)
    assert not approved(path_of(root)) and "131" not in said(results), said(results)


@pytest.mark.parametrize("label", ["estimate", "Offer", "of fer", "note"])
def test_another_label_in_an_offer_file_is_refused(tmp_path, label):
    root = ready(tmp_path)
    change(path_of(root), "artifact: offer", f"artifact: {label}")
    before = path_of(root).read_bytes()
    assert "estimate.approval" in refused(do_approve(root))
    assert path_of(root).read_bytes() == before


@pytest.mark.parametrize("where", ["knowledge/offer-r1.md", "knowledge/offers/offer-r1.md",
                                   "knowledge/offers/shop/note.md", "knowledge/offers/shop/deep/offer-r1.md"])
def test_the_label_outside_its_folder_is_refused(tmp_path, where):
    root = ready(tmp_path)
    path = root / where
    write(path, path_of(root).read_text(encoding="utf-8"))
    before = path.read_bytes()
    assert "estimate.approval" in refused(do_approve(root, path))
    assert path.read_bytes() == before


@pytest.mark.parametrize("name", ["Offer", "of fer", "OFFER"])
def test_a_label_that_hides_the_type_is_refused_anywhere(tmp_path, name):
    root = ready(tmp_path)
    path = root / "knowledge" / "note.md"
    write(path, path_of(root).read_text(encoding="utf-8").replace("artifact: offer", f"artifact: {name}"))
    assert [r.status for r in approval_problems(parse_artifact(path), root)] == []  # not of a checked type
    assert "estimate.approval" in refused(do_approve(root, path))


def test_approve_runs_without_python_docx_and_openpyxl(tmp_path):
    root = ready(tmp_path)
    plugin = tmp_path / "plugin"
    (plugin / "scripts").mkdir(parents=True)
    shutil.copy(REPO / "plugins" / "zavisha" / "scripts" / "approve.py", plugin / "scripts" / "approve.py")
    shutil.copytree(REPO / "core" / "zavisha_core", plugin / "lib" / "zavisha_core",
                    ignore=shutil.ignore_patterns("__pycache__"))
    script = plugin / "scripts" / "approve.py"
    code = ("import runpy, sys; sys.modules['docx'] = None; sys.modules['openpyxl'] = None; "
            f"sys.argv = [{str(script)!r}, *sys.argv[1:]]; runpy.run_path({str(script)!r}, run_name='__main__')")
    done = subprocess.run([sys.executable, "-c", code, str(path_of(root)), "--by", "ROLE-001"],
                          capture_output=True, text=True, encoding="utf-8", cwd=root)
    assert approved(path_of(root)), done.stdout + done.stderr
