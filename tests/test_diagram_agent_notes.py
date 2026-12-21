"""diagram.py prints the rules of a new type and the explanations of failed checks, for the agent."""
import importlib.util
import shutil
from pathlib import Path

import pytest

from zavisha_core.diagram_model import DIAGRAM_TYPES
from zavisha_core.results import CheckResult, CheckStatus

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "diagram" / "scripts" / "diagram.py"
REFS = REPO / "plugins" / "diagram" / "skills" / "draw" / "references"
MARK = "--- for the agent, do not show to the user:"


def _cli():
    spec = importlib.util.spec_from_file_location("diagram_cli_notes", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.find_renderer = lambda pictures: None  # never run a picture renderer installed on this machine
    return mod


def _project(tmp_path):
    root = tmp_path / "p"
    (root / "knowledge").mkdir(parents=True)
    (root / "knowledge" / "index.md").write_text(
        "# Knowledge index\n\n| File | Layer | What it holds | Owner |\n|------|-------|---------------|-------|\n",
        encoding="utf-8")
    return root


def _rules(name):
    return (REFS / "types" / f"{name}.md").read_text(encoding="utf-8").strip()


@pytest.mark.parametrize("name", DIAGRAM_TYPES)
def test_new_prints_only_the_rules_of_its_type(tmp_path, capsys, name):
    cli = _cli()
    root = _project(tmp_path)
    assert cli.main(["new", "--type", name, "--slug", "x", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].endswith("x.md")
    assert out.count(MARK) == 1
    assert _rules(name) in out
    assert all(_rules(other) not in out for other in DIAGRAM_TYPES if other != name)
    assert out.index("diagram.") < out.index(MARK)  # the result table comes before the note
    assert out.rstrip().endswith("--- end of text for the agent ---")


def test_refused_new_prints_no_rules(tmp_path, capsys):
    cli = _cli()
    root = _project(tmp_path)
    assert cli.main(["new", "--type", "context", "--slug", "x", "--root", str(root)]) == 0
    capsys.readouterr()
    assert cli.main(["new", "--type", "context", "--slug", "x", "--root", str(root)]) == 1
    assert "for the agent" not in capsys.readouterr().out


@pytest.mark.parametrize("damage", ["missing", "not-utf8"])
def test_new_survives_an_unreadable_rules_file(tmp_path, capsys, monkeypatch, damage):
    cli = _cli()
    refs = tmp_path / "references"
    shutil.copytree(REFS, refs)
    target = refs / "types" / "sequence.md"
    if damage == "missing":
        target.unlink()
    else:
        target.write_bytes(b"\xff\xfe\x00bad \x80")
    monkeypatch.setattr(cli, "DRAW_REFERENCES", refs)
    root = _project(tmp_path)
    assert cli.main(["new", "--type", "sequence", "--slug", "x", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert (root / "knowledge" / "diagrams" / "x.md").is_file()
    assert str(target) in out
    assert "Traceback" not in out
