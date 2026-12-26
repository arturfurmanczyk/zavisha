from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from zavisha_core import work_traces
from zavisha_core.results import CheckResult, CheckStatus
from zavisha_core.work_traces import Traces, collect, format_traces, resolve_commit

AUTHOR = "Zed Authorname"
EMAIL = "zed.author@example.invalid"


@pytest.fixture(autouse=True)
def _isolated_git(tmp_path, monkeypatch):
    config = tmp_path / "gitconfig"
    config.write_bytes(b"")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", AUTHOR)
        monkeypatch.setenv(f"GIT_{role}_EMAIL", EMAIL)


def git(root: Path, *args: str, day: str = "2026-03-10") -> str:
    env = dict(os.environ, GIT_AUTHOR_DATE=f"{day}T12:00:00", GIT_COMMITTER_DATE=f"{day}T12:00:00")
    done = subprocess.run(["git", "-C", str(root), *args], env=env, check=True, capture_output=True, text=True,
                          encoding="utf-8")
    return done.stdout.strip()


def repo(path: Path) -> Path:
    path.mkdir(exist_ok=True)
    git(path, "init", "-q")
    return path


def write(root: Path, name: str, text: str | None = None) -> None:
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes((f"content of {name}\n" if text is None else text).encode("utf-8"))


def commit(root: Path, subject: str, *names: str, day: str = "2026-03-10") -> str:
    for name in names:
        write(root, name, f"{subject}: {name}\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", subject, day=day)
    return git(root, "rev-parse", "HEAD")


def traces(root: Path, **kwargs) -> Traces:
    found = collect(root, **kwargs)
    assert isinstance(found, Traces), found
    return found


def subjects(found: Traces) -> set[str]:
    return {subject for group in found.groups for _, subject in group.commits}


def files(found: Traces) -> set[str]:
    return {name for group in found.groups for name in group.files}


# AC-30
def test_groups_folders_and_output_without_author_or_dates(tmp_path):
    root = repo(tmp_path / "p")
    commit(root, "root file", "readme.txt")
    commit(root, "deep", "a/b/c/one.py", "a/b/two.py", "z/three.py", day="2026-03-11")
    head = commit(root, f"mail {EMAIL} about it", "a/b/four.py", day="2026-03-12")
    found = traces(root)
    assert [(g.folder, g.total_commits) for g in found.groups] == [("a/b", 2), (".", 1)]
    assert found.groups[0].days == ("2026-03-11", "2026-03-12")
    assert found.head == head
    text = "\n".join(format_traces(found))
    assert text.startswith(f"head: {head}\n")
    assert "mail [email] about it" in text
    assert "a/b: 2 commits, showing 2" in text
    assert "not covered until committed:" in text
    assert text.endswith("left out: 0 generated, vendored or lock files")
    for secret in (AUTHOR, EMAIL, "2026-03"):
        assert secret not in text
    assert AUTHOR not in repr(found) and EMAIL not in repr(found)
    assert "  days: 2026-03-11, 2026-03-12" in format_traces(found, days=True)


# AC-30
def test_reverts_deleted_and_renamed_files(tmp_path):
    root = repo(tmp_path / "p")
    commit(root, "add", "src/old.py", "src/dead.py", "src/stay.py")
    (root / "src" / "dead.py").unlink()
    git(root, "mv", "src/old.py", "src/new.py")
    commit(root, "REVERT the thing")
    found = traces(root)
    assert found.gone == ("src/dead.py", "src/old.py")
    assert found.totals["gone"] == 2
    assert len(found.reverts) == 1 and found.reverts[0].endswith(" REVERT the thing")
    assert "src/new.py" in files(found)


# AC-30
def test_every_exclusion_rule(tmp_path):
    root = repo(tmp_path / "p")
    left_out = [
        "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "go.sum", "x/poetry.lock", "a.min.js", "a.min.css",
        "a.js.map", "a.pyc", "node_modules/a.js", "x/vendor/a.py", "dist/a.js", "build/a.js", "__pycache__/a.txt",
        ".venv/a.py", "venv/a.py", "plugins/one/lib/a.py", "knowledge/estimates/e.md", "exports/e.csv",
        "gen.txt", "third/a.txt",
    ]
    write(root, ".gitattributes", "gen.txt linguist-generated\nthird/** linguist-vendored=true\n")
    commit(root, "mixed", "src/real.py", *left_out)
    commit(root, "only generated", "yarn.lock")
    found = traces(root)
    assert files(found) == {".gitattributes", "src/real.py"}
    assert subjects(found) == {"mixed"}
    assert found.excluded == len(left_out)
    assert found.uncommitted == ()


# AC-30
def test_copies_keep_only_the_shortest_path(tmp_path):
    root = repo(tmp_path / "p")
    for name in ("dist/a", "lib/a.txt", "lib/b.txt", "other/copy.txt"):
        write(root, name, "same\n")
    write(root, "empty1", "")
    write(root, "empty_two", "")
    commit(root, "copies")
    found = traces(root)
    assert files(found) == {"lib/a.txt", "empty1", "empty_two"}
    assert found.excluded == 3


# AC-30
def test_subject_with_fake_header_and_dash_file(tmp_path):
    root = repo(tmp_path / "p")
    fake = "real \x01" + "a" * 40 + " M fake.py"
    commit(root, fake, "-rf.txt", "src/a.py")
    commit(root, "second", "src/b.py")
    found = traces(root)
    assert sum(g.total_commits for g in found.groups) == 2
    assert fake.replace("\x01", " ") in subjects(found)
    assert files(found) == {"-rf.txt", "src/a.py", "src/b.py"}


# AC-30
def test_path_period_and_since_commit(tmp_path):
    root = repo(tmp_path / "p")
    first = commit(root, "one", "a/1", day="2026-01-01")
    commit(root, "two", "b/2", day="2026-02-01")
    commit(root, "three", "a/3", day="2026-03-01")
    write(root, "a/new")
    write(root, "b/new")
    by_path = traces(root, path="a")
    assert subjects(by_path) == {"one", "three"}
    assert by_path.uncommitted == ("a/new",)
    assert subjects(traces(root, start="2026-02-01", end="2026-03-01")) == {"two", "three"}
    assert subjects(traces(root, end="2026-02-01")) == {"one", "two"}
    assert subjects(traces(root, since_commit=first[:8])) == {"two", "three"}
    assert resolve_commit(root, first[:8].upper()) == first


# AC-30
def test_rewritten_history_is_unverified(tmp_path):
    root = repo(tmp_path / "p")
    commit(root, "base", "a")
    lost = commit(root, "lost", "b")
    git(root, "reset", "-q", "--hard", "HEAD~1")
    commit(root, "instead", "c")
    for rev in (lost, "0123456789abcdef"):
        found = collect(root, since_commit=rev)
        assert isinstance(found, CheckResult)
        assert (found.check_id, found.status) == ("estimate.traces", CheckStatus.UNVERIFIED)
        assert "ask from which day to look" in found.message
        assert resolve_commit(root, rev) is None
    assert resolve_commit(root, "--all") is None


# AC-30
def test_no_commits_yet(tmp_path):
    root = repo(tmp_path / "p")
    write(root, "src/a.py")
    write(root, "yarn.lock")
    found = traces(root)
    assert found.head is None and found.groups == ()
    assert found.uncommitted == ("src/a.py",)
    assert found.excluded == 1
    assert format_traces(found)[:2] == ["head: none", "note: no commits yet: use documents and files"]


# AC-30
def test_shallow_clone_gives_a_note(tmp_path):
    origin = repo(tmp_path / "origin")
    commit(origin, "one", "a")
    commit(origin, "two", "b")
    git(tmp_path, "clone", "-q", "--depth", "1", origin.as_uri(), "copy")
    assert any("shallow" in note for note in traces(tmp_path / "copy").notes)


# AC-30
def test_no_repository_no_git_and_timeout(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()

    def missing(cmd, **kwargs):
        raise FileNotFoundError

    def slow(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 30)

    for kwargs, word in (({}, "not a git repository"), ({"run": missing}, "not installed"),
                         ({"run": slow}, "timed out")):
        found = collect(plain, **kwargs)
        assert isinstance(found, CheckResult) and found.status is CheckStatus.ERROR
        assert word in found.message


# AC-30
@pytest.mark.parametrize("kwargs", [
    {"since_commit": "--output=x"}, {"since_commit": "abc"}, {"start": "20260101"}, {"end": "2026-13-01"},
    {"start": "2026-02-01", "end": "2026-01-01"}, {"since_commit": "abcd", "start": "2026-01-01"},
    {"path": "../secret"}, {"path": "/secret"}, {"path": "-secret"}, {"path": "C:secret"}, {"path": "se\ncret"},
])
def test_wrong_argument_runs_no_git(tmp_path, kwargs):
    def forbidden(cmd, **_):
        raise AssertionError("git must not run")

    found = collect(tmp_path, run=forbidden, **kwargs)
    assert isinstance(found, CheckResult) and found.status is CheckStatus.ERROR
    assert "secret" not in found.message and "--output" not in found.message


# AC-30
def test_limits_cut_the_lists_and_say_so(tmp_path, monkeypatch):
    root = repo(tmp_path / "p")
    for number in range(4):
        commit(root, f"Revert {number}", f"d{number % 3}/a{number}", f"d{number % 3}/b{number}")
    for number in range(3):
        write(root, f"new{number}")
    for name in ("MAX_GROUPS", "MAX_SUBJECTS", "MAX_FILES", "MAX_LIST"):
        monkeypatch.setattr(work_traces, name, 1)
    monkeypatch.setattr(work_traces, "MAX_TEXT", 12)
    found = traces(root)
    assert found.total_groups == 3 and len(found.groups) == 1
    assert found.totals == {"reverts": 4, "gone": 0, "uncommitted": 3}
    lines = format_traces(found)
    assert "d0: 2 commits, showing 1" in lines
    for line in ("  ... 1 more not shown", "    ... 3 more not shown", "... 2 more not shown",
                 "  ... 3 more not shown", "  ... 2 more not shown"):
        assert line in lines
    assert all(len(item) <= 12 for item in found.reverts)
    monkeypatch.setattr(work_traces, "MAX_SCAN", 2)
    cut = traces(root)
    assert "only the newest 2 commits were read" in cut.notes
    assert cut.totals["reverts"] == 2


# AC-30
def test_at_most_5000_commits_are_read(tmp_path):
    root = repo(tmp_path / "p")
    commit(root, "one", "src/a")

    # git's answer to `log` is made up, so that no thousands of real commits are needed
    def read(count: int) -> Traces:
        output = "".join(f"\x01{'a' * 40}\0abc{n}\x002026-03-10\0s\0\0\nM\0src/a\0" for n in range(count))

        def run(cmd, **kwargs):
            if "log" in cmd:
                return subprocess.CompletedProcess(cmd, 0, output, "")
            return work_traces.run_bounded(cmd, **kwargs)

        return traces(root, run=run)

    full = read(5000)
    assert full.groups[0].total_commits == 5000 and full.notes == ()
    cut = read(5001)
    assert cut.groups[0].total_commits == 5000
    assert cut.notes == ("only the newest 5000 commits were read",)


# AC-30
def test_project_in_a_subfolder(tmp_path):
    top = repo(tmp_path / "p")
    commit(top, "outside", "other/a")
    commit(top, "inside", "app/src/b.py", "app/yarn.lock", "other/c")
    write(top, "app/new.txt")
    write(top, "other/new.txt")
    found = traces(top / "app")
    assert subjects(found) == {"inside"}
    assert files(found) == {"src/b.py"}
    assert found.uncommitted == ("new.txt",)
    assert found.excluded == 1
    assert found.gone == ()


# AC-30
def test_a_git_setting_cannot_hide_the_first_commit(tmp_path):
    root = repo(tmp_path / "p")
    git(root, "config", "log.showroot", "false")
    commit(root, "first", "src/a.py")
    assert files(traces(root)) == {"src/a.py"}
