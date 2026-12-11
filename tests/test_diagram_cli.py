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


# --- diff, import, promote ----------------------------------------------------------------------

def _rendered(cli, tmp_path, slug="of"):
    root = _project(tmp_path)
    cli.main(["new", "--type", "data-flow", "--slug", slug, "--root", str(root)])
    path = root / "knowledge" / "diagrams" / f"{slug}.md"
    _fill(path)
    assert cli.main(["render", str(path), "--root", str(root)]) == 0
    return root, path


def _snapshot(root):
    return {p: p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _edited_mmd(path, view="business"):
    mmd = path.parent / f"{path.stem}.{view}.mmd"
    mmd.write_text(mmd.read_text(encoding="utf-8").replace(
        '  app["Shop app"]\n', '  app["Shop app"]\n  db[("Orders DB")]\n  app --> db\n'), encoding="utf-8")
    return mmd


def test_diff_writes_nothing(tmp_path, capsys):
    cli = _cli()
    root, path = _rendered(cli, tmp_path)
    mmd = _edited_mmd(path)
    path.write_text(path.read_text(encoding="utf-8").replace("status: draft", "status: approved")
                    .replace('version: "0.1"', 'version: "1.0"'), encoding="utf-8")
    before = _snapshot(root)
    capsys.readouterr()
    assert cli.main(["diff", str(mmd), "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "Orders DB" in out and "diagram.diff" in out
    assert "approved; applying makes a new draft version 1.1" in out
    assert _snapshot(root) == before


def test_import_apply_and_render(tmp_path, capsys):
    cli = _cli()
    root, path = _rendered(cli, tmp_path)
    mmd = _edited_mmd(path)
    assert cli.main(["import", str(mmd), "--apply", "--root", str(root)]) == 0
    text = path.read_text(encoding="utf-8")
    assert "Orders DB" in text and "EDIT-001" in text
    edits = (root / "knowledge" / "diagrams" / "edits.md").read_text(encoding="utf-8")
    assert "of.business.mmd" in edits and "| user |" in edits
    assert "diagram.import" in capsys.readouterr().out
    assert cli.main(["render", str(path), "--root", str(root)]) == 0
    assert "Orders DB" in (path.parent / "of.tech.mmd").read_text(encoding="utf-8")


def test_import_layout_only_writes_nothing(tmp_path, capsys):
    cli = _cli()
    root, path = _rendered(cli, tmp_path)
    mmd = path.parent / "of.business.mmd"
    before = _snapshot(root)
    capsys.readouterr()
    assert cli.main(["import", str(mmd), "--apply", "--root", str(root)]) == 0
    assert "layout only" in capsys.readouterr().out
    assert _snapshot(root) == before


def test_import_infers_target_and_view(tmp_path, capsys):
    cli = _cli()
    root, path = _rendered(cli, tmp_path)
    mmd = _edited_mmd(path, "tech")
    assert cli.main(["import", str(mmd), "--apply", "--by", "analyst", "--root", str(root)]) == 0
    text = path.read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if "Orders DB" in line and line.startswith("|"))
    assert "tech" in row  # a tech file adds a tech-audience element
    assert "| analyst |" in (root / "knowledge" / "diagrams" / "edits.md").read_text(encoding="utf-8")


def test_import_other_name_needs_into(tmp_path, capsys):
    cli = _cli()
    root, path = _rendered(cli, tmp_path)
    other = tmp_path / "copy.mmd"
    other.write_text(_edited_mmd(path).read_text(encoding="utf-8"), encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["diff", str(other), "--root", str(root)]) == 2
    assert "--into" in capsys.readouterr().out
    assert cli.main(["import", str(other), "--apply", "--into", str(path), "--view", "business",
                     "--root", str(root)]) == 0
    assert "Orders DB" in path.read_text(encoding="utf-8")
    missing = root / "knowledge" / "diagrams" / "nope.business.mmd"
    missing.write_text(other.read_text(encoding="utf-8"), encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["diff", str(missing), "--root", str(root)]) == 2
    assert "diagram.file" in capsys.readouterr().out


def test_import_refuses_bpmn(tmp_path, capsys):
    cli = _cli()
    root, path = _rendered(cli, tmp_path)
    bpmn = path.parent / "of.business.bpmn"
    bpmn.write_text("<definitions/>", encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["import", str(bpmn), "--apply", "--root", str(root)]) == 2
    assert "BPMN import comes in a later stage" in capsys.readouterr().out


def test_import_unreadable_file_fails(tmp_path, capsys):
    cli = _cli()
    root, path = _rendered(cli, tmp_path)
    bad = path.parent / "of.business.drawio"
    bad.write_text("not xml at all", encoding="utf-8")
    assert cli.main(["import", str(bad), "--apply", "--root", str(root)]) == 1
    assert "diagram.import" in capsys.readouterr().out


def test_sketch_import_mmd(tmp_path, capsys):
    cli = _cli()
    root = _project(tmp_path)
    assert cli.main(["sketch", "--slug", "idea", "--root", str(root)]) == 0
    sk = root / "knowledge" / "diagrams" / "sketches" / "idea.md"
    sk.write_text(sk.read_text(encoding="utf-8").replace("```mermaid\n```", "```mermaid\nflowchart LR\n  a[A] --> b[B]\n```"),
                  encoding="utf-8")
    new = tmp_path / "new.mmd"
    new.write_text("%% generated by diagram.py\nflowchart LR\n  a[A] --> b[B]\n  b --> c[C]\n", encoding="utf-8")
    assert cli.main(["import", str(new), "--apply", "--into", str(sk), "--view", "business", "--root", str(root)]) == 0
    text = sk.read_text(encoding="utf-8")
    assert "b --> c[C]" in text and "%% generated" not in text and text.count("```mermaid") == 1
    capsys.readouterr()
    drawio = tmp_path / "x.drawio"
    drawio.write_text("<mxfile/>", encoding="utf-8")
    assert cli.main(["import", str(drawio), "--apply", "--into", str(sk), "--view", "business", "--root", str(root)]) == 1
    bad = tmp_path / "bad.mmd"
    bad.write_text("sequenceDiagram\n  a->>b: hi\n", encoding="utf-8")
    before = sk.read_bytes()
    assert cli.main(["import", str(bad), "--apply", "--into", str(sk), "--view", "business", "--root", str(root)]) == 1
    assert sk.read_bytes() == before


def test_promote_cli(tmp_path, capsys):
    cli = _cli()
    root = _project(tmp_path)
    cli.main(["sketch", "--slug", "idea", "--root", str(root)])
    sk = root / "knowledge" / "diagrams" / "sketches" / "idea.md"
    sk.write_text(sk.read_text(encoding="utf-8").replace("```mermaid\n```", "```mermaid\nflowchart LR\n  a[A] --> b[B]\n```"),
                  encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["promote", str(sk), "--type", "data-flow", "--slug", "Idea flow", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "diagram.promote" in out
    text = (root / "knowledge" / "diagrams" / "idea-flow.md").read_text(encoding="utf-8")
    assert "SKETCH:knowledge/diagrams/sketches/idea.md" in text
    assert cli.main(["promote", "knowledge/diagrams/sketches/idea.md", "--type", "data-flow", "--slug", "Idea flow",
                     "--root", str(root)]) == 1


def test_import_drops_a_byte_order_mark(tmp_path, capsys):
    cli = _cli()
    root, path = _rendered(cli, tmp_path)
    mmd = _edited_mmd(path)
    mmd.write_bytes(b"\xef\xbb\xbf" + mmd.read_bytes())
    assert cli.main(["diff", str(mmd), "--root", str(root)]) == 0
    assert "Orders DB" in capsys.readouterr().out
    assert cli.main(["import", str(mmd), "--apply", "--root", str(root)]) == 0
    assert "Orders DB" in path.read_text(encoding="utf-8")
    # the same for a .drawio
    root2, path2 = _rendered(cli, tmp_path / "two")
    drawio = path2.parent / "of.tech.drawio"
    drawio.write_text(drawio.read_text(encoding="utf-8").replace('label="Shop app"', 'label="Shop application"'),
                      encoding="utf-8")
    drawio.write_bytes(b"\xef\xbb\xbf" + drawio.read_bytes())
    assert cli.main(["import", str(drawio), "--apply", "--root", str(root2)]) == 0
    assert "Shop application" in path2.read_text(encoding="utf-8")


def test_sketch_diff_validates_the_mermaid_file(tmp_path, capsys):
    cli = _cli()
    root = _project(tmp_path)
    cli.main(["sketch", "--slug", "idea", "--root", str(root)])
    sk = root / "knowledge" / "diagrams" / "sketches" / "idea.md"
    bad = tmp_path / "bad.mmd"
    bad.write_text("sequenceDiagram\n  a->>b: hi\n", encoding="utf-8")
    good = tmp_path / "good.mmd"
    good.write_text("flowchart LR\n  a[A] --> b[B]\n", encoding="utf-8")
    args = ["--into", str(sk), "--view", "business", "--root", str(root)]
    capsys.readouterr()
    assert cli.main(["diff", str(bad), *args]) == 1
    out = capsys.readouterr().out
    assert "cannot be read" in out and "would be replaced" not in out
    assert cli.main(["diff", str(good), *args]) == 0
    assert "would be replaced" in capsys.readouterr().out


def test_import_from_outside_the_project_records_only_the_file_name(tmp_path, capsys):
    cli = _cli()
    root, path = _rendered(cli, tmp_path)
    outside = tmp_path / "elsewhere" / "copy.mmd"
    outside.parent.mkdir()
    outside.write_text(_edited_mmd(path).read_text(encoding="utf-8"), encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["import", str(outside), "--apply", "--into", str(path), "--view", "business",
                     "--root", str(root)]) == 0
    assert "outside the project" in capsys.readouterr().out
    edits = (root / "knowledge" / "diagrams" / "edits.md").read_text(encoding="utf-8")
    row = next(line for line in edits.splitlines() if line.startswith("| EDIT-001"))
    assert "| copy.mmd |" in row and str(tmp_path) not in edits and "elsewhere" not in edits
