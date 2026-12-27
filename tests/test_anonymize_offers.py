"""The anonymising script must not be a way around the refusal of offers in the import."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from zavisha_core import anonymize, sources
from zavisha_core.results import CheckStatus

SCRIPT = Path(__file__).resolve().parents[1] / "plugins" / "privacy" / "scripts" / "anonymize.py"
WORDS = "The price of the portal is high\n"


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("ZAVISHA_SECRETS_DIR", str(tmp_path / "sec"))
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    root = tmp_path / "proj"
    (root / "raw" / "offers").mkdir(parents=True)
    (root / ".zavisha").mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / ".gitignore").write_text("/raw/\n/.zavisha/\n/sources/private/\n", encoding="utf-8")
    (root / "raw" / "offers" / "Example Alfa.txt").write_text(WORDS, encoding="utf-8")
    (root / "raw" / "notes.txt").write_text(WORDS, encoding="utf-8")
    return root


def _run(root, src, out, level=None):
    return anonymize.run(root / src, root / out, level, root)


def _refused(results):
    return ([r.status for r in results] == [CheckStatus.ERROR] and results[0].message == sources.OFFERS_REFUSED
            and "Alfa" not in str(results))


# RFP-AC-9
@pytest.mark.parametrize("out", ["sources/a.md", "Sources/a.md", "sources/private/a.md", "knowledge/a.md", "a.md",
                                 "../elsewhere/a.md"])
@pytest.mark.parametrize("src", ["raw/offers/Example Alfa.txt", "RAW/Offers/Example Alfa.txt"])
def test_an_offer_is_not_written_where_git_would_take_it(project, src, out):
    assert _refused(_run(project, src, out))
    assert not (project / out).exists()
    assert (project / "raw" / "offers" / "Example Alfa.txt").is_file()
    assert not (project / "raw" / "_quarantine").exists()


# RFP-AC-9
@pytest.mark.parametrize("level", ["off", "rules", "full"])
def test_an_offer_is_refused_at_every_level(project, level):
    (project / ".zavisha" / "config.yml").write_text(f'privacy:\n  level: "{level}"\n', encoding="utf-8")
    assert _refused(_run(project, "raw/offers/Example Alfa.txt", "sources/a.md"))


# RFP-AC-9
def test_without_git_an_offer_is_not_written(project, tmp_path):
    plain = tmp_path / "plain"
    (plain / "raw" / "offers").mkdir(parents=True)
    (plain / "raw" / "offers" / "o.txt").write_text(WORDS, encoding="utf-8")
    assert _refused(_run(plain, "raw/offers/o.txt", "notes/a.md"))


@pytest.mark.parametrize("out", [".zavisha/estimate/rfp/demo/a.md", "raw/a.md"])
def test_an_offer_may_go_where_git_does_not_look(project, out):
    results = _run(project, "raw/offers/Example Alfa.txt", out)
    assert CheckStatus.ERROR not in {r.status for r in results}
    assert (project / out).read_text(encoding="utf-8") == WORDS


@pytest.mark.parametrize("out", ["sources/a.md", "a.md", "../elsewhere/a.md"])
def test_other_files_are_anonymised_as_before(project, out):
    results = _run(project, "raw/notes.txt", out)
    assert CheckStatus.ERROR not in {r.status for r in results}
    assert (project / out).is_file()


# RFP-AC-9
def test_the_script_refuses_too(project):
    done = subprocess.run([sys.executable, str(SCRIPT), str(project / "raw" / "offers" / "Example Alfa.txt"),
                           "--out", str(project / "sources" / "a.md"), "--root", str(project)],
                          capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 2, done.stderr
    assert "/estimate:compare-offers" in done.stdout and "Alfa" not in done.stdout
    assert not (project / "sources").exists()
