"""analyst_check.py on a knowledge layer file (domain.md) runs the knowledge lint once."""
import importlib.util
import shutil
from pathlib import Path

import pytest

TEMPLATES = Path(__file__).resolve().parents[1] / "plugins" / "zavisha" / "templates" / "knowledge"
SCRIPT = Path(__file__).resolve().parents[1] / "plugins" / "analyst" / "scripts" / "analyst_check.py"

FRONT = "---\nlayer: domain\nversion: '0.1'\ndate: 2026-01-01\nowner: TBD\nreview_by: 2099-01-01\nstatus: draft\nai_generated: true\nsources: []\n---\n"

DOMAIN = """---
layer: domain
version: "0.1"
date: 2026-01-01
owner: TBD
review_by: 2099-01-01
status: draft
ai_generated: true
sources: []
---

# Domain knowledge

<!-- section: glossary -->
## Glossary

| ID | Term | Definition | Source |
|----|------|------------|--------|
| TERM-001 | Parcel claim | A request to compensate a damaged parcel | ASSUMPTION |
{extra_terms}
<!-- section: business-rules -->
## Business rules

| ID | Rule | Applies to | Source |
|----|------|------------|--------|
| RULE-001 | A refund is issued only after inspection | {ref} | ASSUMPTION |
"""


@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("analyst_check_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _domain(tmp_path, extra_terms="", ref="TERM-001"):
    path = tmp_path / "knowledge" / "domain.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(DOMAIN.format(extra_terms=extra_terms, ref=ref), encoding="utf-8")
    return path


def test_valid_domain_passes(check, tmp_path, capsys):
    shutil.copytree(TEMPLATES, tmp_path / "knowledge")
    for md in (tmp_path / "knowledge").glob("*.md"):
        md.write_text(md.read_text(encoding="utf-8").replace("review_by: 2026-07-01", "review_by: 2099-01-01"),
                      encoding="utf-8")
    path = tmp_path / "knowledge" / "domain.md"
    assert check.main([str(path), "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "analysis.type" not in out and "knowledge.term-duplicate" in out


def test_duplicate_term_fails(check, tmp_path, capsys):
    path = _domain(tmp_path, extra_terms="| TERM-002 | parcel  claim! | The same thing | ASSUMPTION |")
    assert check.main([str(path), "--root", str(tmp_path)]) == 1
    assert "knowledge.term-duplicate | failed" in capsys.readouterr().out


def test_dead_ref_fails(check, tmp_path, capsys):
    path = _domain(tmp_path, ref="TERM-099")
    assert check.main([str(path), "--root", str(tmp_path)]) == 1
    assert "knowledge.dead-ref | failed" in capsys.readouterr().out


def test_naming_domain_twice_lints_once(check, tmp_path, capsys):
    path = _domain(tmp_path)
    check.main([str(path)] * 2 + ["--root", str(tmp_path)])
    once = len(check.run(tmp_path, [path]))
    assert len(check.run(tmp_path, [path, path])) == once


def test_other_file_without_artifact_still_errors(check, tmp_path, capsys):
    other = tmp_path / "notes.md"
    other.write_text(FRONT + "# Notes\n", encoding="utf-8")
    assert check.main([str(other), "--root", str(tmp_path)]) == 2
    assert "analysis.type" in capsys.readouterr().out
    nested = tmp_path / "knowledge" / "analysis" / "domain.md"
    nested.parent.mkdir(parents=True)
    nested.write_text(FRONT + "# Not a layer file\n", encoding="utf-8")
    assert check.main([str(nested), "--root", str(tmp_path)]) == 2
