"""Terms remembered in the project for the next offer: texts by topic, in a file git ignores."""
import subprocess

import pytest

from zavisha_core.offer_terms import TERMS_REL, load_terms, remember_terms
from zavisha_core.results import CheckResult, CheckStatus

SECRET = "98173"
IGNORE = ".zavisha/estimate/\nexports/estimates/\n"
TERMS = {
    "payment": "Payable within 14 days.\nLate payment: see the contract.",
    "liability": "Limited to {{amount.liability}}: no more | no *less*.",
    "warranty": "left-out",
    "other": "Zażółć gęślą jaźń: \"quoted\", 'single' # not a comment",
}


@pytest.fixture(autouse=True)
def no_outer_repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", tmp_path.resolve().as_posix())
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def _git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True,
                          encoding="utf-8").stdout


def _repo(tmp_path, ignore=IGNORE):
    root = tmp_path / "p"
    root.mkdir()
    _git(root, "init")
    if ignore is not None:
        (root / ".gitignore").write_bytes(ignore.encode("utf-8"))
    return root


def _write(root, data):
    path = root / TERMS_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _passed(results):
    assert [r.status for r in results] == [CheckStatus.PASSED], results


def test_no_file_is_empty(tmp_path):
    assert load_terms(_repo(tmp_path)) == {}


# OFF-AC-17
def test_round_trip(tmp_path):
    root = _repo(tmp_path)
    _passed(remember_terms(root, TERMS))
    assert load_terms(root) == TERMS
    assert b"\r" not in (root / TERMS_REL).read_bytes()
    assert _git(root, "status", "--porcelain", "--untracked-files=all").splitlines() == ["?? .gitignore"]


def test_typed_by_hand_with_windows_line_endings(tmp_path):
    root = _repo(tmp_path)
    _write(root, b"\xef\xbb\xbfpayment: |\r\n  First line.\r\n  Second line.\r\nwarranty: left-out\r\n")
    assert load_terms(root) == {"payment": "First line.\nSecond line.", "warranty": "left-out"}


@pytest.mark.parametrize("ignore", [None, "exports/\n"])
def test_file_git_does_not_ignore_is_not_written(tmp_path, ignore):
    root = _repo(tmp_path, ignore)
    results = remember_terms(root, {"payment": SECRET})
    assert results[0].status is CheckStatus.FAILED and results[0].check_id == "estimate.git-ignored"
    assert SECRET not in repr(results)
    assert not (root / TERMS_REL).exists()


def test_tracked_file_is_not_written(tmp_path):
    root = _repo(tmp_path)
    path = _write(root, b"payment: old\n")
    _git(root, "add", "-f", str(path))
    assert remember_terms(root, TERMS)[0].status is CheckStatus.FAILED
    assert path.read_bytes() == b"payment: old\n"


# OFF-AC-17
@pytest.mark.parametrize("answer", ["no data", "No Data", "brak danych", "", "  "])
def test_no_answer_is_not_remembered(tmp_path, answer):
    root = _repo(tmp_path)
    _passed(remember_terms(root, {"payment": answer, "dates": "In June."}))
    assert load_terms(root) == {"dates": "In June."}
    _passed(remember_terms(root, {"dates": answer}))
    assert load_terms(root) == {"dates": "In June."}


def test_nothing_to_remember_makes_no_file(tmp_path):
    root = _repo(tmp_path)
    _passed(remember_terms(root, {"payment": "no data"}))
    assert not (root / TERMS_REL).exists()


# OFF-AC-17
def test_an_earlier_text_is_replaced(tmp_path):
    root = _repo(tmp_path)
    _passed(remember_terms(root, {"payment": "In 14 days.", "dates": "In June."}))
    _passed(remember_terms(root, {"payment": "left-out", "warranty": "A year."}))
    assert load_terms(root) == {"payment": "left-out", "dates": "In June.", "warranty": "A year."}


@pytest.mark.parametrize("data, line", [
    (f"payment: fine\ndates: [{SECRET}]\n".encode(), 2),
    (f"payment: fine\n{SECRET} bad: x\n".encode(), 2),
    (f"payment: fine\npayment: {SECRET}\n".encode(), 2),
    (f"payment: {SECRET}\n  dates: {SECRET}\n".encode(), 2),
    (f"- {SECRET}\n".encode(), 1),
    (b"", None),
    (b"payment: \xb3\n", None),
])
def test_broken_file_is_named_by_line_and_left(tmp_path, data, line):
    root = _repo(tmp_path)
    path = _write(root, data)
    result = load_terms(root)
    assert isinstance(result, CheckResult)
    assert (result.check_id, result.status) == ("offer.terms-file", CheckStatus.ERROR)
    assert result.location == (f"{path}:{line}" if line else str(path))
    assert SECRET not in result.message
    assert remember_terms(root, TERMS) == [result]
    assert path.read_bytes() == data


def test_a_bad_topic_is_refused_without_showing_it(tmp_path):
    root = _repo(tmp_path)
    results = remember_terms(root, {f"Bad {SECRET}": "x"})
    assert results[0].status is CheckStatus.FAILED
    assert SECRET not in repr(results)
    assert not (root / TERMS_REL).exists()


def test_messages_hold_no_text(tmp_path):
    root = _repo(tmp_path)
    results = remember_terms(root, {"payment": f"Pay {SECRET}."})
    assert SECRET not in repr(results)
