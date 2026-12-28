"""Traces since the last commit covered, without the recorded ones (AC-44)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from zavisha_core.results import CheckStatus
from zavisha_core.work_log_edit import add_entries, create_log, recorded_hashes, set_last_commit
from zavisha_core.work_log_spec import load_all, load_work_log, log_path
from zavisha_core.work_traces import Traces, collect

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugins" / "estimate"
TEMPLATES = PLUGIN / "templates" / "work-log"
NOW = date(2026, 12, 24)


@pytest.fixture(autouse=True)
def _isolated_git(tmp_path, monkeypatch):
    config = tmp_path / "gitconfig"
    config.write_bytes(b"")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for role in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{role}_NAME", "ROLE-001")
        monkeypatch.setenv(f"GIT_{role}_EMAIL", "role@example.invalid")


def _git(root: Path, *args: str, day: str = "2026-11-10") -> str:
    env = dict(os.environ, GIT_AUTHOR_DATE=f"{day}T12:00:00", GIT_COMMITTER_DATE=f"{day}T12:00:00")
    done = subprocess.run(["git", "-C", str(root), *args], env=env, check=True, capture_output=True, text=True,
                          encoding="utf-8")
    return done.stdout.strip()


def _commit(root: Path, subject: str, name: str, day: str = "2026-11-10") -> str:
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(f"{subject}\n".encode("utf-8"))
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", subject, day=day)
    return _git(root, "rev-parse", "HEAD")


def _repo(path: Path) -> Path:
    path.mkdir()
    _git(path, "init", "-q")
    (path / ".zavisha").mkdir()
    (path / ".zavisha" / "config.yml").write_bytes(b"language: en\n")
    return path


def _log(root: Path, period: str = "2026-11") -> Path:
    results = create_log(root, period, TEMPLATES, NOW, currency="EUR", owner="ROLE-001", pool="10")
    assert all(r.status is CheckStatus.PASSED for r in results), results
    return log_path(root, period)


def _record(root: Path, evidence: str) -> None:
    entry = {"date": "2026-11-10", "spec": "SPEC-developer", "hours": "1", "work": "Work", "evidence": evidence}
    results = add_entries(root, "2026-11", [entry])
    assert all(r.status is CheckStatus.PASSED for r in results), results


@pytest.fixture
def cli(tmp_path):
    plugin = tmp_path / "plugin"
    shutil.copytree(REPO / "core" / "zavisha_core", plugin / "lib" / "zavisha_core",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (plugin / "scripts").mkdir()
    script = shutil.copy(PLUGIN / "scripts" / "work_log.py", plugin / "scripts" / "work_log.py")
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "PYTHONPATH")}

    def run(root: Path, *args: str, code: int = 0) -> str:
        done = subprocess.run([sys.executable, str(script), *args, "--root", str(root)], capture_output=True,
                              text=True, encoding="utf-8", env=env, timeout=120)
        assert done.returncode == code, done.stdout + done.stderr
        return done.stdout

    return run


# AC-44
def test_ac44_skip_and_work_log_folder(tmp_path):
    root = _repo(tmp_path / "p")
    first = _commit(root, "first", "src/a.py")
    _commit(root, "Revert second", "src/b.py")
    _commit(root, "log only", "knowledge/work-log/2026-11.md")
    found = collect(root, skip={first[:7].upper()})
    assert isinstance(found, Traces)
    assert [s for g in found.groups for _, s in g.commits] == ["Revert second"]
    found = collect(root, skip=[_git(root, "rev-parse", "HEAD~1")])
    assert isinstance(found, Traces) and found.reverts == ()
    assert [s for g in found.groups for _, s in g.commits] == ["first"]


# OFF-AC-19: writing an offer is not project work
def test_offer_folder_is_left_out(tmp_path):
    root = _repo(tmp_path / "p")
    _commit(root, "first", "src/a.py")
    _commit(root, "offer only", "knowledge/offers/shop/offer-r1.md")
    found = collect(root)
    assert isinstance(found, Traces)
    assert [s for g in found.groups for _, s in g.commits] == ["first"]


# AC-44
def test_ac44_recorded_hashes(tmp_path):
    _log(tmp_path)
    _record(tmp_path, "commits ABCDEF1, 1234567; xabcdef12 abc123")
    assert recorded_hashes(load_all(tmp_path)) == {"abcdef1", "1234567"}


# AC-44
def test_ac44_recorded_are_not_offered_and_cover_leaves_new_commits(tmp_path, cli):
    root = _repo(tmp_path / "p")
    _commit(root, "before the period", "src/old.py", day="2026-10-01")
    recorded = _commit(root, "recorded work", "src/a.py")
    _commit(root, "open work", "src/b.py", day="2026-11-11")
    path = _log(root)
    _record(root, recorded[:8])
    output = cli(root, "traces")
    assert "days show when there are traces; they are not an amount of time" in output
    assert "days: 2026-11-11" in output and "open work" in output
    assert "recorded work" not in output and "before the period" not in output
    assert "knowledge/work-log" not in output

    head = _git(root, "rev-parse", "HEAD")
    cli(root, "cover", "--period", "2026-11", "--last-commit", head[:8])
    assert load_work_log(path).settings.last_commit == head
    _commit(root, "newer work", "src/c.py", day="2026-11-12")
    output = cli(root, "traces")
    assert "newer work" in output and "open work" not in output


# AC-44: the printed short hash is what the user records as evidence, so it must belong to its own subject
def test_ac44_a_printed_hash_recorded_as_evidence_hides_only_its_commit(tmp_path, cli):
    root = _repo(tmp_path / "p")
    hashes = {name: _commit(root, f"{name} work", f"src/{name}.py") for name in ("one", "two", "three")}
    _log(root)
    printed = {line_words[i + 1]: line_words[i] for line in cli(root, "traces").splitlines()
               for line_words in [line.replace("|", " ").split()] for i in range(len(line_words) - 1)
               if line_words[i + 1] in hashes}
    assert set(printed) == set(hashes)
    assert all(hashes[name].startswith(short) for name, short in printed.items())
    _record(root, printed["two"])
    output = cli(root, "traces")
    assert "two work" not in output and "one work" in output and "three work" in output


# AC-44
def test_ac44_lost_commit_then_from(tmp_path, cli):
    root = _repo(tmp_path / "p")
    _commit(root, "base", "src/a.py")
    lost = _commit(root, "lost", "src/b.py")
    _log(root)
    cli(root, "cover", "--period", "2026-11", "--last-commit", lost)
    _git(root, "reset", "-q", "--hard", "HEAD~1")
    _commit(root, "instead", "src/c.py")
    assert "ask from which day to look" in cli(root, "traces", code=2)
    output = cli(root, "traces", "--from", "2026-11-01", "--to", "2026-11-30")
    assert "instead" in output and "base" in output


# AC-44
def test_ac44_no_commit_yet(tmp_path, cli):
    root = _repo(tmp_path / "p")
    _log(root)
    assert "no commits yet" in cli(root, "traces")


# AC-44
def test_ac44_refusals(tmp_path, cli):
    root = _repo(tmp_path / "p")
    _commit(root, "base", "src/a.py")
    assert "there is no work log" in cli(root, "traces", code=1)
    path = _log(root)
    before = path.read_bytes()
    cli(root, "cover", "--period", "2026-11", "--last-commit", "0123456789", code=1)
    assert set_last_commit(root, "2026-11", "not a hash")[0].status is CheckStatus.FAILED
    assert path.read_bytes() == before
    (root / ".zavisha" / "config.yml").unlink()
    assert "config.yml" in cli(root, "traces", code=1)
