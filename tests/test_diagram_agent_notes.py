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


# --- render and check explain failures ---------------------------------------------------------------------

def test_help_explains_each_failed_check_once():
    cli = _cli()
    results = [CheckResult("diagram.source", CheckStatus.FAILED, "row 1", "x"),
               CheckResult("diagram.source", CheckStatus.FAILED, "row 2", "x"),
               CheckResult("diagram.orphan-node", CheckStatus.UNVERIFIED, "row 3", "x"),
               CheckResult("diagram.kind", CheckStatus.PASSED, "ok", "x"),
               CheckResult("diagram.picture", CheckStatus.SKIPPED, "no renderer", "x")]
    text = cli._failure_help(results)
    assert text.count("## diagram.source") == 1 and text.count("## diagram.orphan-node") == 1
    assert text.index("## diagram.source") < text.index("## diagram.orphan-node")
    assert "diagram.kind" not in text and "diagram.picture" not in text
    assert text.startswith(MARK) and text.rstrip().endswith("--- end of text for the agent ---")


def test_help_is_empty_without_a_known_failure():
    cli = _cli()
    assert cli._failure_help([CheckResult("diagram.render-unimported", CheckStatus.FAILED, "m", "x")]) == ""
    assert cli._failure_help([CheckResult("diagram.kind", CheckStatus.PASSED, "ok", "x")]) == ""


def _draft(cli, root, kind="data-flow"):
    assert cli.main(["new", "--type", kind, "--slug", "x", "--root", str(root)]) == 0
    return root / "knowledge" / "diagrams" / "x.md"


def _row_without_source(path):
    import re
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^\| <id> \| process .*$", "| a | actor | A |  |  | ASSUMPTION |\n| b | process | B |  |  |  |", text)
    text = re.sub(r"(?m)^\| <from> .*$", "| a | b | sends | order | none |  | ASSUMPTION |", text)
    text = re.sub(r"(?m)^\| <id> \| <name> \| boundary .*\n", "", text)
    path.write_bytes(text.encode("utf-8"))


def test_check_prints_the_section_of_a_failed_check_after_the_table(tmp_path, capsys):
    cli = _cli()
    root = _project(tmp_path)
    path = _draft(cli, root)
    capsys.readouterr()
    _row_without_source(path)
    assert cli.main(["check", str(path), "--explain", "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert "## diagram.source" in out and out.index("diagram.source") < out.index(MARK)
    assert out.index(MARK) < out.index("## diagram.source")


def test_passing_render_prints_no_note_and_sketch_keeps_its_exit_code(tmp_path, capsys):
    cli = _cli()
    root = _project(tmp_path)
    path = _draft(cli, root)
    capsys.readouterr()
    text = path.read_text(encoding="utf-8")
    import re
    text = re.sub(r"(?m)^\| <id> \| process .*$", "| a | actor | A |  |  | ASSUMPTION |\n| b | process | B |  |  | ASSUMPTION |", text)
    text = re.sub(r"(?m)^\| <from> .*$", "| a | b | sends | order | none |  | ASSUMPTION |", text)
    text = re.sub(r"(?m)^\| <id> \| <name> \| boundary .*\n", "", text)
    path.write_bytes(text.encode("utf-8"))
    assert cli.main(["render", str(path), "--explain", "--root", str(root)]) == 0
    assert "for the agent" not in capsys.readouterr().out
    assert cli.main(["sketch", "--slug", "s", "--root", str(root)]) == 0
    capsys.readouterr()
    sketch = root / "knowledge" / "diagrams" / "s.md"
    code = cli.main(["render", str(sketch), "--root", str(root)])
    out = capsys.readouterr().out
    assert code in (0, 1, 2)
    expected = cli.exit_code(cli.render(sketch, root, None))
    assert code == expected


@pytest.mark.parametrize("damage", ["missing", "not-utf8"])
def test_check_survives_an_unreadable_fixes_file(tmp_path, capsys, monkeypatch, damage):
    cli = _cli()
    root = _project(tmp_path)
    path = _draft(cli, root)
    _row_without_source(path)
    capsys.readouterr()
    assert cli.main(["check", str(path), "--explain", "--root", str(root)]) == 1
    healthy = capsys.readouterr().out.split(MARK)[0]
    refs = tmp_path / "references"
    shutil.copytree(REFS, refs)
    target = refs / "fixes.md"
    if damage == "missing":
        target.unlink()
    else:
        target.write_bytes(b"\xff\xfe\x00bad \x80")
    monkeypatch.setattr(cli, "DRAW_REFERENCES", refs)
    assert cli.main(["check", str(path), "--explain", "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert out.startswith(healthy) and str(target) in out and "Traceback" not in out


@pytest.mark.parametrize("command", ["check", "render"])
def test_failures_are_explained_only_on_request(tmp_path, capsys, command):
    """import, promote and sketch show the output unchanged, so they must not get text for the agent."""
    cli = _cli()
    root = _project(tmp_path)
    path = _draft(cli, root)
    _row_without_source(path)
    capsys.readouterr()
    assert cli.main([command, str(path), "--root", str(root)]) == 1
    plain = capsys.readouterr().out
    assert "| diagram.source | failed |" in plain and MARK not in plain
    assert cli.main([command, str(path), "--explain", "--root", str(root)]) == 1
    explained = capsys.readouterr().out
    assert explained.startswith(plain) and "## diagram.source" in explained
