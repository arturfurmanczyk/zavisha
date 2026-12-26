"""The commands for past work, run as a process: traces, cover, drop, new and status."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from test_estimate_cli import Project, _fill

SLUG = ("--slug", "demo")


class Past(Project):
    """A project whose git commands have an author of their own and no settings of the machine."""

    def __init__(self, tmp_path: Path) -> None:
        super().__init__(tmp_path)
        config = tmp_path / "gitconfig"
        config.write_bytes(b"")
        self.env.update(GIT_CONFIG_GLOBAL=str(config), GIT_CONFIG_NOSYSTEM="1")
        for role in ("AUTHOR", "COMMITTER"):
            self.env[f"GIT_{role}_NAME"] = "ROLE-001"
            self.env[f"GIT_{role}_EMAIL"] = "role-001@example.invalid"

    def git(self, *args: str) -> str:
        done = subprocess.run(["git", "-C", str(self.root), *args], env=self.env, check=True, capture_output=True,
                              text=True, encoding="utf-8")
        return done.stdout.strip()

    def commit(self, subject: str, name: str) -> str:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"{subject}\n".encode("utf-8"))
        self.git("add", name)
        self.git("commit", "-q", "-m", subject)
        return self.git("rev-parse", "HEAD")

    def estimate(self) -> str:
        return self.file("estimate-r1.md").read_bytes().decode("utf-8")

    def edit(self, old: str, new: str) -> None:
        content = self.estimate()
        assert old in content, old
        self.file("estimate-r1.md").write_bytes(content.replace(old, new, 1).encode("utf-8"))


@pytest.fixture
def past(tmp_path: Path) -> Past:
    return Past(tmp_path)


def _new(project: Past) -> None:
    project.run("new", *SLUG, "--estimated", "Order portal", "--currency", "PLN", "--basis", "past-work",
                "--covered", "the order form")


def _confirmed(project: Past) -> None:
    _new(project)
    _fill(project)
    project.run("confirm", *SLUG, "--rows", "ROLE-001:WI-001,ROLE-002:WI-001", "--by", "ROLE-003")


def _rows(text: str, start: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith(start)]


# AC-33
def test_ac_33_cover_then_traces_shows_only_new_commits(past):
    first = past.commit("first piece", "src/a.py")
    _new(past)
    past.run("cover", *SLUG, "--last-commit", first[:8])
    status = past.run("status", *SLUG)
    assert "basis: past work" in status and "covered: the order form" in status
    assert f"last commit: {first}" in status
    past.commit("second piece", "src/b.py")
    found = past.run("traces", "--since-commit", first)
    assert "second piece" in found and "first piece" not in found


# AC-33
def test_ac_33_cover_refuses_a_commit_that_is_not_in_the_history(past):
    past.commit("first piece", "src/a.py")
    _new(past)
    before = past.estimate()
    assert "this commit is not in the history" in past.run("cover", *SLUG, "--last-commit", "0" * 40, code=1)
    assert past.estimate() == before


# AC-33
def test_ac_33_a_new_item_leaves_confirmed_rows_byte_identical(past):
    _confirmed(past)
    before = _rows(past.estimate(), "| ROLE-")
    past.edit("| WI-001 | Order form | build | first | REQ-001 | S-001 |",
              "| WI-001 | Order form | build | first | REQ-001 | S-001 |\n"
              "| WI-002 | Order list | build | first | REQ-001 | S-001 |")
    past.run("effort", "set", *SLUG, "--item", "WI-002", "--role", "ROLE-001", "--proposed", "1 / 2 / 3",
             "--reason", "list of past orders")
    after = _rows(past.estimate(), "| ROLE-")
    assert after[:2] == before and len(after) == 3 and "WI-002" in after[2]


# AC-33
def test_ac_33_new_hours_for_a_confirmed_row(past):
    _confirmed(past)
    other = _rows(past.estimate(), "| ROLE-002 |")
    past.run("effort", "set", *SLUG, "--item", "WI-001", "--role", "ROLE-001", "--proposed", "20 / 30 / 40",
             "--reason", "more work was found")
    row = _rows(past.estimate(), "| ROLE-001 |")[0]
    assert "20 / 30 / 40" in row and "proposed" in row and "confirmed" not in row
    assert _rows(past.estimate(), "| ROLE-002 |") == other
    past.run("totals", *SLUG)
    assert "covered:" not in past.estimate()


# AC-33
def test_ac_33_drop(past):
    _confirmed(past)
    past.edit("| WI-001 | Order form | build | first | REQ-001 | S-001 |",
              "| WI-001 | Order form | build | first | REQ-001 | S-001 |\n"
              "| WI-002 | Order list | build | first | REQ-001 | S-001 |")
    past.edit("| build | WI-001 |  |", "| build | WI-001, WI-002 |  |")
    past.run("effort", "set", *SLUG, "--item", "WI-002", "--role", "ROLE-001", "--proposed", "1 / 2 / 3",
             "--reason", "list of past orders")

    before = past.estimate()
    for reason in ("", "replaced by WI-001 later"):
        past.run("drop", *SLUG, "--item", "WI-001", "--reason", reason, code=1)
        assert past.estimate() == before

    past.run("drop", *SLUG, "--item", "WI-001", "--reason", "it was never built")
    text = past.estimate()
    assert "WI-001" not in text
    assert "| build | WI-002 |  |" in text
    assert "| Order form | it was never built |" in text
    assert "<REQ- or NFR- id>" not in text

    past.run("drop", *SLUG, "--item", "WI-002", "--reason", "it was thrown away")
    text = past.estimate()
    assert "WI-002" not in text and not _rows(text, "| ROLE-")
    assert "| build | none | not done |" in text
    assert "| Order list | it was thrown away |" in text


# AC-33
def test_ac_33_drop_is_refused_for_requirements(past):
    past.run("new", *SLUG, "--estimated", "Order portal", "--currency", "PLN")
    _fill(past)
    before = past.estimate()
    past.run("drop", *SLUG, "--item", "WI-001", "--reason", "it was never built", code=1)
    assert past.estimate() == before
    assert "basis:" not in past.run("status", *SLUG)


# AC-33
def test_ac_33_a_commit_lost_by_amend_asks_for_a_day(past):
    first = past.commit("first piece", "src/a.py")
    _new(past)
    past.run("cover", *SLUG, "--last-commit", first)
    past.git("commit", "--amend", "-q", "-m", "first piece reworded")
    lost = past.run("traces", "--since-commit", first, code=2)
    assert "ask from which day to look" in lost
    assert "first piece reworded" in past.run("traces", "--from", "2000-01-01")


# AC-33
def test_ac_33_no_commit_at_all(past):
    _new(past)
    assert "last commit: none" in past.run("status", *SLUG)
    found = past.run("traces")
    assert "head: none" in found and "no commits yet" in found


# AC-30
@pytest.mark.parametrize("missing, named", [(".zavisha/config.yml", "/zavisha:init"),
                                            (".gitignore", "/zavisha:upgrade")])
def test_ac_30_traces_refused_before_the_history_is_read(past, missing, named):
    past.commit("first piece", "src/a.py")
    (past.root / missing).unlink()
    refused = past.run("traces", code=1)
    assert named in refused and "estimate.traces" in refused
    assert "first piece" not in refused and "head:" not in refused


# AC-30
@pytest.mark.parametrize("kept", [".zavisha/estimate/\n", "exports/estimates/\n"])
def test_ac_30_traces_needs_both_ignore_lines(past, kept):
    past.commit("first piece", "src/a.py")
    (past.root / ".gitignore").write_bytes(kept.encode("utf-8"))
    refused = past.run("traces", code=1)
    assert "/zavisha:upgrade" in refused and "first piece" not in refused
