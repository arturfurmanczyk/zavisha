import importlib.util
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "plugins" / "diagram" / "scripts" / "diagram.py"


def _cli():
    spec = importlib.util.spec_from_file_location("diagram_cli", SCRIPT)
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


def _fill(path):
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^\| <id> \| process .*$",
                  "| user | actor | Customer |  |  | ASSUMPTION |\n| app | process | Shop app |  |  | ASSUMPTION |", text)
    text = re.sub(r"(?m)^\| <from> .*$", "| user | app | orders | order | none |  | ASSUMPTION |", text)
    text = re.sub(r"(?m)^\| <id> \| <name> \| boundary .*\n", "", text)
    path.write_bytes(text.encode("utf-8"))


def test_new_render_check_round_trip(tmp_path, capsys):
    cli = _cli()
    root = _project(tmp_path)
    assert cli.main(["new", "--type", "data-flow", "--slug", "Order flow", "--root", str(root)]) == 0
    path = root / "knowledge" / "diagrams" / "order-flow.md"
    assert path.is_file() and str(path) in capsys.readouterr().out.splitlines()[0]
    _fill(path)
    assert cli.main(["render", str(path), "--root", str(root)]) == 0
    assert (path.parent / "order-flow.business.mmd").is_file()
    assert (path.parent / "order-flow.tech.drawio").is_file()
    assert cli.main(["check", str(path), "--root", str(root)]) == 0


def test_check_exit_1_on_failed(tmp_path, capsys):
    cli = _cli()
    root = _project(tmp_path)
    cli.main(["new", "--type", "context", "--slug", "ctx", "--root", str(root)])
    path = root / "knowledge" / "diagrams" / "ctx.md"
    _fill(path)
    # never rendered: generated files are missing, so the check fails
    assert cli.main(["check", str(path), "--root", str(root)]) == 1


def test_sketch_and_refusal_to_overwrite(tmp_path, capsys):
    cli = _cli()
    root = _project(tmp_path)
    assert cli.main(["sketch", "--slug", "idea", "--audience", "tech", "--root", str(root)]) == 0
    assert (root / "knowledge" / "diagrams" / "sketches" / "idea.md").is_file()
    assert cli.main(["sketch", "--slug", "idea", "--root", str(root)]) == 1


def test_check_non_diagram_artifact_is_error(tmp_path, capsys):
    cli = _cli()
    root = _project(tmp_path)
    other = root / "knowledge" / "other.md"
    other.write_text("---\nartifact: product\n---\n# x\n", encoding="utf-8")
    assert cli.main(["check", str(other), "--root", str(root)]) == 2
    assert "diagram.file" in capsys.readouterr().out
