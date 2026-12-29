import pytest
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
    out = capsys.readouterr().out
    assert "diagram.file" in out and "artifact 'product' is not a diagram" in out


@pytest.mark.parametrize("command", ["check", "render"])
def test_a_plain_knowledge_file_is_told_it_is_no_diagram(tmp_path, capsys, command):
    cli = _cli()
    root = _project(tmp_path)
    other = root / "knowledge" / "domain.md"
    other.write_text("---\nstatus: draft\n---\n# Glossary\n", encoding="utf-8")
    assert cli.main([command, str(other), "--root", str(root)]) != 0
    out = capsys.readouterr().out
    assert "this file is not a diagram" in out and "None" not in out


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
    record = root / ".zavisha" / "diagrams-imported.json"
    assert record.is_file()  # only the record of what was imported (R24)
    assert {p: b for p, b in _snapshot(root).items() if p != record} == before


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


# --- Final review fixes ------------------------------------------------------------------------------

_GROUPED_NODES = ("| user | actor | Customer |  |  | ASSUMPTION |\n| app | process | Shop app | shop |  | ASSUMPTION |\n"
                  "| db | store | Orders DB | shop |  | ASSUMPTION |\n| pay | external | Payment gateway |  | tech | ASSUMPTION |")
_GROUPED_EDGES = ("| user | app | orders | order data | personal |  | ASSUMPTION |\n"
                  "| app | db | save | order data | personal |  | ASSUMPTION |\n"
                  "| app | pay | charge | card token | pseudonymised | tech | ASSUMPTION |")


def _grouped(cli, tmp_path):
    """A rendered data-flow with a boundary, a tech-only node and a tech-only edge (the reviewer's probes)."""
    root = _project(tmp_path)
    cli.main(["new", "--type", "data-flow", "--slug", "of", "--root", str(root)])
    path = root / "knowledge" / "diagrams" / "of.md"
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^\| <id> \| process .*$", _GROUPED_NODES, text)
    text = re.sub(r"(?m)^\| <from> .*$", _GROUPED_EDGES, text)
    text = re.sub(r"(?m)^\| <id> \| <name> \| boundary .*$", "| shop | Shop system | boundary |  | ASSUMPTION |", text)
    path.write_bytes(text.encode("utf-8"))
    assert cli.main(["render", str(path), "--root", str(root)]) == 0
    return root, path


def _replace(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_bytes(text.replace(old, new).encode("utf-8"))


def test_imported_label_with_comment_markers_keeps_the_sections(tmp_path, capsys):  # I2
    from zavisha_core.diagram_model import parse_diagram
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    tech = path.parent / "of.tech.drawio"
    _replace(tech, 'label="Customer"', 'label="Customer &lt;!-- section: diagram --&gt;"')
    capsys.readouterr()
    assert cli.main(["diff", str(tech), "--root", str(root)]) == 0
    assert "comment markers removed" in capsys.readouterr().out
    assert cli.main(["import", str(tech), "--apply", "--root", str(root)]) == 0
    text = path.read_text(encoding="utf-8")
    assert "Customer section: diagram" in text and text.count("<!-- section: diagram -->") == 1
    d, problems = parse_diagram(path, "data-flow")
    assert problems == [] and {n.id for n in d.nodes} == {"user", "app", "db", "pay"}
    assert cli.main(["render", str(path), "--root", str(root)]) == 0
    assert cli.main(["check", str(path), "--root", str(root)]) == 0


def test_promote_label_with_comment_markers(tmp_path, capsys):  # I2
    from zavisha_core.artifact import parse_artifact
    cli = _cli()
    root = _project(tmp_path)
    cli.main(["sketch", "--slug", "idea", "--root", str(root)])
    sk = root / "knowledge" / "diagrams" / "sketches" / "idea.md"
    _replace(sk, "```mermaid\n```", '```mermaid\nflowchart LR\n  a["Customer <!-- note"] --> b["B"]\n```')
    assert cli.main(["promote", str(sk), "--type", "data-flow", "--slug", "idea flow", "--root", str(root)]) == 0
    target = root / "knowledge" / "diagrams" / "idea-flow.md"
    text = target.read_text(encoding="utf-8")
    assert "Customer note" in text and "<!-- note" not in text
    art = parse_artifact(target)
    assert "Customer note" in art.sections["nodes"]
    assert cli.main(["render", str(target), "--root", str(root)]) != 1


def test_fill_change_is_layout_for_check_and_diff(tmp_path, capsys):  # I3
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    business = path.parent / "of.business.drawio"
    _replace(business, '<mxCell style="rounded=1;whiteSpace=wrap;" vertex="1"',
             '<mxCell style="rounded=1;whiteSpace=wrap;fillColor=#f5f5f5;" vertex="1"')
    capsys.readouterr()
    assert cli.main(["check", str(path), "--root", str(root)]) == 0
    assert re.search(r"\| diagram\.rendered \| passed \|", capsys.readouterr().out)
    assert cli.main(["diff", str(business), "--root", str(root)]) == 0
    assert "layout only" in capsys.readouterr().out


def test_unreadable_diagram_file_never_shows_a_traceback(tmp_path, capsys, monkeypatch):  # M1
    from zavisha_core import diagram_spec
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    tech = path.parent / "of.tech.drawio"

    def boom(text):
        raise RecursionError("maximum recursion depth exceeded")

    monkeypatch.setattr(cli, "read_drawio", boom)
    capsys.readouterr()
    assert cli.main(["diff", str(tech), "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert "cannot read of.tech.drawio" in out and "Traceback" not in out
    monkeypatch.setattr(diagram_spec, "read_drawio", boom)
    assert diagram_spec._read_view(tech) is None


def _approved(path):
    _replace(path, "status: draft", "status: approved")
    _replace(path, 'version: "0.1"', 'version: "1.0"')


def test_diff_prints_the_reopen_sentence_only_when_something_applies(tmp_path, capsys):  # M5
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    _approved(path)
    business = path.parent / "of.business.drawio"
    capsys.readouterr()
    assert cli.main(["diff", str(business), "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "layout only" in out and "applying makes a new draft" not in out
    # only a change that is not applied: matched by names, and "Customer" drawn twice is ambiguous
    text = re.sub(r' zavisha_id="[^"]*"', "", business.read_text(encoding="utf-8"))
    twin = ('<mxCell id="twin" value="Customer" style="rounded=1;" vertex="1" parent="1">'
            '<mxGeometry x="3000" y="3000" width="100" height="40" as="geometry"/></mxCell>')
    business.write_bytes(text.replace("</root>", twin + "</root>").encode("utf-8"))
    assert cli.main(["diff", str(business), "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "not applied" in out and "applying makes a new draft" not in out
    _replace(business, 'label="Shop app"', 'label="Web app"')
    assert cli.main(["diff", str(business), "--root", str(root)]) == 0
    assert "applying makes a new draft version 1.1" in capsys.readouterr().out


def test_import_expect_guards_a_changed_file(tmp_path, capsys):  # M6
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    business = path.parent / "of.business.drawio"
    _replace(business, 'label="Customer"', 'label="Client"')
    _replace(business, 'label="Orders DB"', 'label="Order store"')
    before = _snapshot(root)
    capsys.readouterr()
    assert cli.main(["import", str(business), "--apply", "--expect", "1", "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert "the file changed since diff (1 expected, 2 now); run diff again" in out
    assert _snapshot(root) == before
    assert cli.main(["import", str(business), "--apply", "--expect", "2", "--root", str(root)]) == 0
    assert "Client" in path.read_text(encoding="utf-8")


def test_edits_register_has_frontmatter_for_gate_b1(tmp_path, capsys):  # M7
    import subprocess
    from zavisha_core.artifact import parse_artifact, validate_metadata
    from zavisha_core.gates import run_b1
    from zavisha_core.results import CheckStatus
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    business = path.parent / "of.business.mmd"
    _replace(business, '  app["Shop app"]\n', '  app["Shop app"]\n  web["Web shop"]\n  user --> web\n')
    assert cli.main(["import", str(business), "--apply", "--root", str(root)]) == 0
    edits = root / "knowledge" / "diagrams" / "edits.md"
    art = parse_artifact(edits)
    from zavisha_core.results import CheckResult
    assert not isinstance(art, CheckResult)
    assert all(r.status is CheckStatus.PASSED for r in validate_metadata(art))
    assert art.meta["artifact"] == "diagram-edits" and art.meta["status"] == "draft"
    assert "| EDIT-001 |" in edits.read_text(encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    results = run_b1(root, [edits], None)
    assert not [r for r in results if r.check_id == "artifact.parse"]
    assert not [r for r in results if r.status is CheckStatus.ERROR]


# --- I1: render never drops hand edits that were never imported --------------------------------------------

def test_render_refuses_over_unimported_edits(tmp_path, capsys):  # the reviewer's lost-tech-rename case
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    business, tech = path.parent / "of.business.drawio", path.parent / "of.tech.drawio"
    _replace(business, 'label="Orders DB"', 'label="Order store"')
    _replace(tech, 'label="Payment gateway"', 'label="PSP"')
    tech_mmd = (path.parent / "of.tech.mmd").read_bytes()
    assert cli.main(["import", str(business), "--apply", "--root", str(root)]) == 0
    capsys.readouterr()
    assert cli.main(["render", str(path), "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert "diagram.render-unimported" in out
    assert "of.tech.drawio has edits that are not in the tables yet; bring them back with /diagram:import " \
           "(or render with --force to discard them)" in out
    assert 'label="PSP"' in tech.read_text(encoding="utf-8")  # the tech rename is kept
    assert (path.parent / "of.tech.mmd").read_bytes() == tech_mmd  # nothing written at all (R24: all or nothing)
    assert "Order store" not in (path.parent / "of.business.mmd").read_text(encoding="utf-8")


def test_render_after_import_of_the_edited_view_passes(tmp_path, capsys):
    from zavisha_core.diagram_import import read_drawio, read_mermaid, same_content
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    business, tech = path.parent / "of.business.drawio", path.parent / "of.tech.drawio"
    _replace(business, 'label="Orders DB"', 'label="Order store"')
    old_tech_mmd = (path.parent / "of.tech.mmd").read_text(encoding="utf-8")
    assert same_content(read_drawio(tech.read_text(encoding="utf-8")), read_mermaid(old_tech_mmd))
    assert cli.main(["import", str(business), "--apply", "--root", str(root)]) == 0
    assert cli.main(["render", str(path), "--root", str(root)]) == 0
    for view in ("business", "tech"):
        drawio = read_drawio((path.parent / f"of.{view}.drawio").read_text(encoding="utf-8"))
        assert same_content(drawio, read_mermaid((path.parent / f"of.{view}.mmd").read_text(encoding="utf-8")))
        assert "Order store" in (path.parent / f"of.{view}.drawio").read_text(encoding="utf-8")
    assert cli.main(["check", str(path), "--root", str(root)]) == 0


def test_render_force_overwrites_unimported_edits(tmp_path, capsys):
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    tech = path.parent / "of.tech.drawio"
    _replace(tech, 'label="Payment gateway"', 'label="PSP"')
    assert cli.main(["render", str(path), "--root", str(root)]) == 1
    assert 'label="PSP"' in tech.read_text(encoding="utf-8")
    assert cli.main(["render", str(path), "--force", "--root", str(root)]) == 0
    text = tech.read_text(encoding="utf-8")
    assert 'label="PSP"' not in text and 'label="Payment gateway"' in text


def test_render_accepts_a_drawio_that_matches_the_new_tables(tmp_path, capsys):
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    tech = path.parent / "of.tech.drawio"
    _replace(tech, 'label="Payment gateway"', 'label="PSP"')  # the same change made in the tables by hand
    _replace(path, "| pay | external | Payment gateway |", "| pay | external | PSP |")
    assert cli.main(["render", str(path), "--root", str(root)]) == 0
    assert "PSP" in (path.parent / "of.tech.mmd").read_text(encoding="utf-8")
    assert 'label="PSP"' in tech.read_text(encoding="utf-8")


# --- R24: render accepts imported files; a refusal writes nothing ------------------------------------------

def _hand_drawn(text):
    """A draw.io edit: a moved box, a renamed box, and a hand-drawn box with an arrow to it (draw.io's own ids)."""
    text = text.replace('label="Orders DB"', 'label="Order store"')
    extra = ('<mxCell id="h1" value="Web&amp;nbsp;shop" style="rounded=0;whiteSpace=wrap;html=1;fillColor=#f5f5f5;" '
             'vertex="1" parent="1"><mxGeometry x="60" y="400" width="120" height="60" as="geometry" /></mxCell>'
             '<mxCell id="h2" value="browses" style="edgeStyle=orthogonalEdgeStyle;html=1;" edge="1" parent="1" '
             'source="n-user" target="h1"><mxGeometry relative="1" as="geometry" /></mxCell>')
    return re.sub(r'(zavisha_id="app">\s*<mxCell[^>]*>\s*<mxGeometry x=")([\d.]+)', r"\g<1>381.5", text) \
        .replace("</root>", extra + "</root>")


def _diagram_files(path):
    return {p.name: p.read_bytes() for p in sorted(path.parent.glob(f"{path.stem}.*"))}


@pytest.mark.parametrize("view, approved", [("business", False), ("tech", False), ("business", True)])
def test_import_of_hand_drawn_box_then_render_passes(tmp_path, capsys, view, approved):
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    if approved:
        _approved(path)
    drawio = path.parent / f"of.{view}.drawio"
    drawio.write_bytes(_hand_drawn(drawio.read_text(encoding="utf-8")).encode("utf-8"))
    assert cli.main(["import", str(drawio), "--apply", "--root", str(root)]) == 0
    capsys.readouterr()
    assert cli.main(["render", str(path), "--root", str(root)]) == 0, capsys.readouterr().out
    once = _diagram_files(path)
    assert cli.main(["render", str(path), "--root", str(root)]) == 0
    assert _diagram_files(path) == once
    capsys.readouterr()
    cli.main(["check", str(path), "--root", str(root)])
    rows = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("| ") and "| passed |" not in ln
            and not ln.startswith("| check |") and not ln.startswith("| ---")]
    assert len(rows) == 1 and rows[0].startswith("| diagram.edit-source | unverified |"), rows
    text = path.read_text(encoding="utf-8")
    assert "Web shop" in text and "Order store" in text and "browses" in text


def test_import_of_an_edge_between_existing_nodes_then_render_passes(tmp_path, capsys):
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    business = path.parent / "of.business.drawio"
    _replace(business, "</root>", '<mxCell id="e9" value="audit" style="html=1;" edge="1" parent="1" source="n-db" '
                                  'target="n-app"><mxGeometry relative="1" as="geometry" /></mxCell></root>')
    assert cli.main(["import", str(business), "--apply", "--root", str(root)]) == 0
    assert "| db | app | audit |" in path.read_text(encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["render", str(path), "--root", str(root)]) == 0, capsys.readouterr().out


def test_refused_render_leaves_every_file_as_it_was(tmp_path, capsys):
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    business, tech = path.parent / "of.business.drawio", path.parent / "of.tech.drawio"
    _replace(business, 'label="Orders DB"', 'label="Order store"')
    _replace(tech, 'label="Payment gateway"', 'label="PSP"')
    assert cli.main(["import", str(business), "--apply", "--root", str(root)]) == 0
    before = _snapshot(root)
    capsys.readouterr()
    assert cli.main(["render", str(path), "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert "diagram.render-unimported" in out and "of.tech.drawio" in out
    assert _snapshot(root) == before  # no section, no other view, nothing


def test_import_records_the_digest_of_the_imported_file(tmp_path, capsys):
    import hashlib
    import json
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    record = root / ".zavisha" / "diagrams-imported.json"
    business = path.parent / "of.business.drawio"
    _replace(business, 'label="Customer"', 'label="Client"')
    assert cli.main(["import", str(business), "--apply", "--expect", "5", "--root", str(root)]) == 1
    assert not record.exists()  # an --expect mismatch records nothing
    tech = path.parent / "of.tech.drawio"
    _replace(tech, "<mxGeometry x=", '<mxGeometry x="7" old=')  # layout only: a moved box
    assert cli.main(["import", str(tech), "--apply", "--root", str(root)]) == 0
    want = {"knowledge/diagrams/of.tech.drawio": hashlib.sha256(tech.read_bytes()).hexdigest()}
    assert json.loads(record.read_text(encoding="utf-8")) == want
    bad = path.parent / "of.tech.mmd"
    bad.write_text("not mermaid", encoding="utf-8")
    assert cli.main(["import", str(bad), "--apply", "--root", str(root)]) == 1
    assert json.loads(record.read_text(encoding="utf-8")) == want  # a failed import records nothing


# --- R27: every applied import is recorded, held changes included -------------------------------------------

def test_held_import_then_render_passes(tmp_path, capsys):
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    business = path.parent / "of.business.drawio"
    _replace(business, 'label="Orders DB"', 'label="&lt;!----&gt;"')  # held: empty after removing markers
    _replace(business, "</root>", '<mxCell id="h1" value="Web shop" style="rounded=0;html=1;" vertex="1" parent="1">'
                                  '<mxGeometry x="60" y="400" width="120" height="60" as="geometry" /></mxCell>'
                                  '<mxCell id="h2" value="browses" style="html=1;" edge="1" parent="1" source="n-user" '
                                  'target="h1"><mxGeometry relative="1" as="geometry" /></mxCell></root>')
    capsys.readouterr()
    assert cli.main(["import", str(business), "--apply", "--root", str(root)]) == 0
    assert "not applied" in capsys.readouterr().out
    assert cli.main(["render", str(path), "--root", str(root)]) == 0, capsys.readouterr().out
    once = _diagram_files(path)
    assert cli.main(["render", str(path), "--root", str(root)]) == 0
    assert _diagram_files(path) == once
    text = path.read_text(encoding="utf-8")
    assert "| web-shop |" in text and "web-shop-2" not in text and "Orders DB" in text


def test_unreadable_import_record_is_started_again_with_a_note(tmp_path, capsys):
    import json
    cli = _cli()
    root, path = _grouped(cli, tmp_path)
    record = root / ".zavisha" / "diagrams-imported.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("{not json", encoding="utf-8")
    business = path.parent / "of.business.drawio"
    _replace(business, 'label="Customer"', 'label="Client"')
    capsys.readouterr()
    assert cli.main(["import", str(business), "--apply", "--root", str(root)]) == 2
    out = capsys.readouterr().out
    assert "| diagram.import | unverified | the import record was unreadable and was started again" in out
    assert list(json.loads(record.read_text(encoding="utf-8"))) == ["knowledge/diagrams/of.business.drawio"]


# --- stage 3: the six types through the CLI --------------------------------------------------------

_ROWS = {  # one valid row set per type: placeholder line pattern -> rows
    "data-flow": None,  # `_fill`
    "context": [
        (r"(?m)^\| <id> \| system .*$",
         "| user | person | Customer |  |  | ASSUMPTION |\n| app | system | Shop app |  |  | ASSUMPTION |"),
        (r"(?m)^\| <from> .*$", "| user | app | orders | order | none |  | ASSUMPTION |"),
        (r"(?m)^\| <id> \| <name> \| boundary .*\n", "")],
    "c4-container": [
        (r"(?m)^\| <id> \| container .*$",
         "| user | person | Customer |  |  |  | ASSUMPTION |\n| app | container | Shop app |  | Python |  | ASSUMPTION |"),
        (r"(?m)^\| <from> .*$", "| user | app | orders | order | none | HTTPS |  | ASSUMPTION |"),
        (r"(?m)^\| <id> \| <name> \| boundary .*\n", "")],
    "state-machine": [
        (r"(?m)^\| <id> \| initial .*$", "| placed | initial | Placed |  | ASSUMPTION |"),
        (r"(?m)^\| <id> \| state .*$", "| paid | state | Paid |  | ASSUMPTION |"),
        (r"(?m)^\| <id> \| final .*$", "| shipped | final | Shipped |  | ASSUMPTION |"),
        (r"(?m)^\| <from> .*$", "| placed | paid | payment received |  |  | ASSUMPTION |\n"
                                "| paid | shipped | dispatched |  |  | ASSUMPTION |")],
    "domain-model": [
        (r"(?m)^\| <id> \| <TERM-NNN> .*\n\| <id> \| <TERM-NNN> .*$",
         "| order | TERM-001 | Order |  | ASSUMPTION |\n| line | TERM-002 | Order line |  | ASSUMPTION |"),
        (r"(?m)^\| <from> .*$", "| order | line | contains | 1 : 1..* |  | ASSUMPTION |")],
    "sequence": [
        (r"(?m)^\| <id> \| actor .*$", "| customer | actor | Customer |  | ASSUMPTION |"),
        (r"(?m)^\| <id> \| system .*$", "| shop | system | Shop |  | ASSUMPTION |"),
        (r"(?m)^\| <n> .*$", "| 1 | customer | shop | place order | order |  | ASSUMPTION |")],
}

_GLOSSARY = """---
layer: domain
version: "0.1"
date: 2026-12-01
owner: Analyst
review_by: 2027-06-01
status: draft
ai_generated: true
sources: []
---

# Domain

<!-- section: glossary -->
## Glossary

| ID | Term | Definition | Source |
|----|------|------------|--------|
| TERM-001 | Order | A customer's request to buy. | ASSUMPTION |
| TERM-002 | Order line | One product in an order. | ASSUMPTION |
"""


def _fill_type(path, diagram_type):
    if _ROWS[diagram_type] is None:
        return _fill(path)
    text = path.read_text(encoding="utf-8")
    for pattern, rows in _ROWS[diagram_type]:
        text, n = re.subn(pattern, rows, text)
        assert n == 1, (diagram_type, pattern)
    path.write_bytes(text.encode("utf-8"))


@pytest.mark.parametrize("diagram_type", list(_ROWS))
def test_new_accepts_all_types(tmp_path, capsys, diagram_type):
    cli = _cli()
    root = _project(tmp_path)
    (root / "knowledge" / "domain.md").write_text(_GLOSSARY, encoding="utf-8")
    assert cli.main(["new", "--type", diagram_type, "--slug", "x", "--root", str(root)]) == 0
    path = root / "knowledge" / "diagrams" / "x.md"
    template = (REPO / "plugins" / "diagram" / "templates" / "diagram" / f"{diagram_type}.md").read_text(
        encoding="utf-8")
    assert path.read_text(encoding="utf-8").split("\n# ", 1)[1] == template.split("\n# ", 1)[1]
    _fill_type(path, diagram_type)
    capsys.readouterr()
    assert cli.main(["render", str(path), "--root", str(root)]) == 0, capsys.readouterr().out
    assert (path.parent / "x.tech.mmd").is_file() and (path.parent / "x.business.drawio").is_file()


def _rendered_type(cli, tmp_path, diagram_type):
    root = _project(tmp_path)
    (root / "knowledge" / "domain.md").write_text(_GLOSSARY, encoding="utf-8")
    cli.main(["new", "--type", diagram_type, "--slug", "x", "--root", str(root)])
    path = root / "knowledge" / "diagrams" / "x.md"
    _fill_type(path, diagram_type)
    assert cli.main(["render", str(path), "--root", str(root)]) == 0
    return root, path


SEQUENCE_REFUSAL = "import of sequence diagrams comes in a later stage; change the messages table and render"


@pytest.mark.parametrize("ext", [".drawio", ".mmd"])
def test_import_refuses_sequence(tmp_path, capsys, ext):
    cli = _cli()
    root, path = _rendered_type(cli, tmp_path, "sequence")
    file = path.parent / f"x.tech{ext}"
    file.write_text(file.read_text(encoding="utf-8").replace("place order", "order goods"), encoding="utf-8")
    before = _snapshot(root)
    capsys.readouterr()
    assert cli.main(["diff", str(file), "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert "diagram.diff" in out and SEQUENCE_REFUSAL in out
    assert cli.main(["import", str(file), "--apply", "--root", str(root)]) == 1
    out = capsys.readouterr().out
    assert "diagram.import" in out and SEQUENCE_REFUSAL in out
    assert _snapshot(root) == before


def test_import_mmd_uses_type_reader(tmp_path, capsys):
    cli = _cli()
    root, path = _rendered_type(cli, tmp_path, "state-machine")
    mmd = path.parent / "x.tech.mmd"
    text = mmd.read_text(encoding="utf-8")
    assert "stateDiagram-v2" in text
    mmd.write_text(text.replace("dispatched", "handed to carrier"), encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["diff", str(mmd), "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert 'relabel edge paid->shipped: "dispatched" \u2192 "handed to carrier"' in out
    assert cli.main(["import", str(mmd), "--apply", "--root", str(root)]) == 0
    assert "| paid | shipped | handed to carrier |" in path.read_text(encoding="utf-8")
    assert cli.main(["render", str(path), "--root", str(root)]) == 0


# --- domain-model from a `.mmd` through the CLI (release 1.9.2) --------------------------------------------

def test_import_domain_model_mmd(tmp_path, capsys):
    """diff and import --apply of a hand-edited class diagram: the `.mmd` reader is chosen from the diagram's type."""
    from test_diagram_domain import _artifact as domain_artifact
    cli = _cli()
    root, path = domain_artifact(tmp_path)
    (root / "knowledge" / "index.md").write_text(_project(tmp_path / "x").joinpath("knowledge", "index.md")
                                                 .read_text(encoding="utf-8"), encoding="utf-8")
    assert cli.main(["render", str(path), "--root", str(root)]) == 0
    mmd = path.parent / "shop.tech.mmd"
    mmd.write_text(mmd.read_text(encoding="utf-8")
                   + '  class invoice["Invoice"]\n  order "1" --> "0..*" invoice : owns\n', encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["diff", str(mmd), "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert 'add node invoice "Invoice" (concept)' in out and 'add edge order->invoice "owns (1 : 0..*)"' in out
    assert cli.main(["import", str(mmd), "--apply", "--root", str(root)]) == 0
    text = path.read_text(encoding="utf-8")
    assert "| invoice |  | Invoice | tech | EDIT-001 |" in text
    assert "| order | invoice | owns | 1 : 0..* | tech | EDIT-002 |" in text
    assert cli.main(["render", str(path), "--root", str(root)]) == 0
    assert 'order "1" --> "0..*" invoice : owns' in mmd.read_text(encoding="utf-8")


def test_diff_names_pages_not_read_and_render_keeps_them(tmp_path, capsys):
    cli = _cli()
    root, path = _rendered(cli, tmp_path)
    drawio = path.parent / f"{path.stem}.business.drawio"
    page = ('<diagram id="notes" name="Notes"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
            '</root></mxGraphModel></diagram>')
    text = drawio.read_text(encoding="utf-8")
    drawio.write_text(text.replace("</mxfile>", page + "</mxfile>"), encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["diff", str(drawio), "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert "layout only: no change to the tables" in out
    assert 'page "Notes" not read (only the diagram\'s page is; render keeps it unchanged)' in out
    assert cli.main(["render", str(path), "--root", str(root)]) == 0
    assert 'name="Notes"' in drawio.read_text(encoding="utf-8")
