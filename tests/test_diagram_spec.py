import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from zavisha_core.artifact import parse_artifact
from zavisha_core.diagram_model import parse_diagram
from zavisha_core.diagram_spec import check_diagram_artifact, create_diagram, create_sketch, promote_sketch, render
from zavisha_core.results import CheckResult, CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "diagram" / "templates" / "diagram"
TODAY = date(2026, 12, 10)

NODES = ["| user | actor | Customer |  |  | ASSUMPTION |",
         "| app | process | Shop app | shop |  | ASSUMPTION |",
         "| db | store | Orders | shop | tech | ASSUMPTION |"]
EDGES = ["| user | app | orders | order details | personal |  | ASSUMPTION |",
         "| app | db | stores | order | personal | tech | ASSUMPTION |"]
GROUPS = ["| shop | Shop | boundary |  | ASSUMPTION |"]


@dataclass
class FakeRenderer:
    name: str = "drawio"
    fail: bool = False
    calls: list = field(default_factory=list)

    def export(self, src: Path, out: Path) -> CheckResult:
        self.calls.append((src.name, out.name))
        if self.fail:
            return CheckResult("picture.export", CheckStatus.FAILED, f"cannot export {out.name}", str(out))
        out.write_text("picture", encoding="utf-8")
        return CheckResult("picture.export", CheckStatus.PASSED, f"wrote {out.name}", str(out))


def _project(tmp_path):
    root = tmp_path / "p"
    (root / "knowledge").mkdir(parents=True)
    (root / "knowledge" / "index.md").write_text(
        "# Knowledge index\n\n| File | Layer | What it holds | Owner |\n|------|-------|---------------|-------|\n",
        encoding="utf-8")
    return root


def _status(results, check_id):
    return [r.status for r in results if r.check_id == check_id]


def _diagram(tmp_path, nodes=NODES, edges=EDGES, groups=GROUPS):
    root = _project(tmp_path)
    path, _ = create_diagram(root, "data-flow", "Order flow", TEMPLATES, TODAY)
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"(?m)^\| <id> \| process .*$", "\n".join(nodes), text)
    text = re.sub(r"(?m)^\| <from> .*$", "\n".join(edges), text)
    text = re.sub(r"(?m)^\| <id> \| <name> \| boundary .*$", "\n".join(groups), text)
    path.write_bytes(text.encode("utf-8"))
    return root, path


def _generated(path):
    return {s: path.parent / f"{path.stem}.{s}" for s in ("business.mmd", "tech.mmd", "business.drawio", "tech.drawio")}


def test_create_diagram_listed_in_index(tmp_path):
    root = _project(tmp_path)
    path, results = create_diagram(root, "data-flow", "Order flow", TEMPLATES, TODAY)
    assert path == root / "knowledge" / "diagrams" / "order-flow.md"
    assert CheckStatus.PASSED in _status(results, "diagram.create")
    art = parse_artifact(path)
    assert art.meta["artifact"] == "diagram" and art.meta["diagram_type"] == "data-flow"
    assert art.meta["status"] == "draft" and art.meta["ai_generated"] is True
    assert str(art.meta["date"]) == "2026-12-10" and str(art.meta["review_by"]) == "2027-06-08"
    assert "| diagrams/order-flow.md | domain |" in (root / "knowledge" / "index.md").read_text(encoding="utf-8")
    ctx, _ = create_diagram(root, "context", "ctx", TEMPLATES, TODAY)
    assert parse_artifact(ctx).meta["diagram_type"] == "context"
    sketch, results = create_sketch(root, "Idea", "tech", TEMPLATES, TODAY)
    assert sketch == root / "knowledge" / "diagrams" / "sketches" / "idea.md"
    meta = parse_artifact(sketch).meta
    assert meta["artifact"] == "diagram-sketch" and meta["kind"] == "sketch" and meta["audience"] == "tech"
    assert "| diagrams/sketches/idea.md | domain |" in (root / "knowledge" / "index.md").read_text(encoding="utf-8")


def test_create_refuses_overwrite_and_missing_index(tmp_path):
    root = _project(tmp_path)
    path, _ = create_diagram(root, "data-flow", "x", TEMPLATES, TODAY)
    path.write_text("mine", encoding="utf-8")
    _, results = create_diagram(root, "data-flow", "x", TEMPLATES, TODAY)
    assert _status(results, "diagram.create") == [CheckStatus.FAILED]
    assert path.read_text(encoding="utf-8") == "mine"
    _, results = create_diagram(root, "flowchart", "y", TEMPLATES, TODAY)  # not a diagram type
    assert _status(results, "diagram.create") == [CheckStatus.FAILED]
    _, results = create_sketch(root, "z", "everyone", TEMPLATES, TODAY)
    assert _status(results, "diagram.create") == [CheckStatus.FAILED]
    bare = tmp_path / "bare"
    (bare / "knowledge").mkdir(parents=True)
    for _, results in (create_diagram(bare, "data-flow", "x", TEMPLATES, TODAY),
                       create_sketch(bare, "x", "business", TEMPLATES, TODAY)):
        assert _status(results, "diagram.create") == [CheckStatus.FAILED]
        assert "run /zavisha:init first" in results[0].message
    assert not (bare / "knowledge" / "diagrams").exists()


def test_render_writes_four_files_and_section(tmp_path):
    root, path = _diagram(tmp_path)
    results = render(path, root, None)
    assert CheckStatus.PASSED in _status(results, "diagram.render")
    files = _generated(path)
    assert all(f.is_file() for f in files.values())
    business = files["business.mmd"].read_text(encoding="utf-8")
    tech = files["tech.mmd"].read_text(encoding="utf-8")
    assert "db" not in re.findall(r"\b\w+\b", business) and "db" in tech
    assert files["tech.drawio"].read_text(encoding="utf-8").lstrip().startswith("<")
    section = parse_artifact(path).sections["diagram"]
    assert "### Business view" in section and "### Technical view" in section
    assert f"```mermaid\n{business}```" in section and f"```mermaid\n{tech}```" in section
    assert section.index("### Business view") < section.index("### Technical view")
    assert "order-flow.business.drawio" in section
    assert not [r for r in check_diagram_artifact(parse_artifact(path), root) if r.status is CheckStatus.FAILED]


def test_render_nothing_on_failed_check(tmp_path):
    root, path = _diagram(tmp_path, edges=EDGES + ["| app | ghost | x |  | none |  | ASSUMPTION |"])
    before = path.read_bytes()
    results = render(path, root, FakeRenderer())
    assert CheckStatus.FAILED in _status(results, "diagram.edge-endpoints")
    assert not _status(results, "diagram.render")
    assert path.read_bytes() == before
    assert not any(f.exists() for f in _generated(path).values())


def test_render_idempotent(tmp_path):
    root, path = _diagram(tmp_path)
    render(path, root, None)
    first = {p.name: p.read_bytes() for p in path.parent.iterdir()}
    render(path, root, None)
    assert {p.name: p.read_bytes() for p in path.parent.iterdir()} == first
    assert b"\r\n" not in first["order-flow.business.drawio"]


def test_hand_edit_fails_rendered_then_render_restores(tmp_path):
    root, path = _diagram(tmp_path)
    render(path, root, None)
    tech = _generated(path)["tech.mmd"]
    tech.write_text(tech.read_text(encoding="utf-8") + "  x --> y\n", encoding="utf-8")
    res = [r for r in check_diagram_artifact(parse_artifact(path), root) if r.check_id == "diagram.rendered"]
    assert [r.status for r in res] == [CheckStatus.FAILED] and "run diagram.py render" in res[0].message
    render(path, root, None)
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.rendered") == [CheckStatus.PASSED]
    path.write_text(path.read_text(encoding="utf-8").replace("### Technical view", "### Tech"), encoding="utf-8")
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.rendered") == [CheckStatus.FAILED]
    _generated(path)["business.drawio"].unlink()
    render(path, root, None)
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.rendered") == [CheckStatus.PASSED]


def test_picture_skipped_without_renderer(tmp_path):
    root, path = _diagram(tmp_path)
    res = [r for r in render(path, root, None) if r.check_id == "diagram.picture"]
    assert [r.status for r in res] == [CheckStatus.SKIPPED]
    assert "run /diagram:setup to turn pictures on" in res[0].message


def test_picture_with_fake_renderer(tmp_path):
    root, path = _diagram(tmp_path)
    fake = FakeRenderer()
    results = render(path, root, fake)
    assert fake.calls == [("order-flow.business.drawio", "order-flow.business.png"),
                          ("order-flow.business.drawio", "order-flow.business.svg"),
                          ("order-flow.tech.drawio", "order-flow.tech.png"),
                          ("order-flow.tech.drawio", "order-flow.tech.svg")]
    assert _status(results, "diagram.picture") == [CheckStatus.PASSED]
    mmdc = FakeRenderer(name="mmdc")
    render(path, root, mmdc)
    assert [src for src, _ in mmdc.calls] == ["order-flow.business.mmd"] * 2 + ["order-flow.tech.mmd"] * 2
    # pictures are never compared by diagram.rendered
    (path.parent / "order-flow.tech.png").write_text("changed", encoding="utf-8")
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.rendered") == [CheckStatus.PASSED]


def test_picture_failure_is_unverified(tmp_path):
    root, path = _diagram(tmp_path)
    res = [r for r in render(path, root, FakeRenderer(fail=True)) if r.check_id == "diagram.picture"]
    assert [r.status for r in res] == [CheckStatus.UNVERIFIED]
    assert "cannot export order-flow.business.png" in res[0].message
    assert all(f.is_file() for f in _generated(path).values())


def _sketch(tmp_path, mermaid="flowchart LR\n  a --> b\n"):
    root = _project(tmp_path)
    path, _ = create_sketch(root, "Idea", "business", TEMPLATES, TODAY)
    text = path.read_text(encoding="utf-8").replace("```mermaid\n```", f"```mermaid\n{mermaid}```", 1)
    path.write_bytes(text.encode("utf-8"))
    return root, path


def test_sketch_render_writes_mmd(tmp_path):
    root, path = _sketch(tmp_path)
    results = render(path, root, None)
    mmd = path.parent / "idea.mmd"
    lines = mmd.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("%% generated by diagram.py")
    assert lines[1:] == ["flowchart LR", "  a --> b"]
    assert _status(results, "diagram.sketch-block") == [CheckStatus.PASSED]
    assert _status(results, "diagram.picture") == [CheckStatus.SKIPPED]
    mmdc = FakeRenderer(name="mmdc")
    results = render(path, root, mmdc)
    assert mmdc.calls == [("idea.mmd", "idea.png"), ("idea.mmd", "idea.svg")]
    assert _status(results, "diagram.picture") == [CheckStatus.PASSED]
    root2, empty = _sketch(tmp_path / "e", mermaid="")
    results = render(empty, root2, None)
    assert _status(results, "diagram.sketch-block") == [CheckStatus.FAILED]
    assert not (empty.parent / "idea.mmd").exists()
    assert _status(check_diagram_artifact(parse_artifact(empty), root2), "diagram.sketch-block") == [CheckStatus.FAILED]


def test_sketch_picture_skipped_with_drawio_renderer(tmp_path):
    root, path = _sketch(tmp_path)
    fake = FakeRenderer(name="drawio")
    res = [r for r in render(path, root, fake) if r.check_id == "diagram.picture"]
    assert fake.calls == []
    assert [r.status for r in res] == [CheckStatus.SKIPPED]
    assert "a sketch picture needs mermaid-cli; promote the sketch to get draw.io pictures" in res[0].message


def test_sketch_not_approved_when_status_changed(tmp_path):
    root, path = _sketch(tmp_path)
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.sketch-not-approved") \
        == [CheckStatus.PASSED]
    path.write_text(path.read_text(encoding="utf-8").replace("status: draft", "status: approved", 1),
                    encoding="utf-8")
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.sketch-not-approved") \
        == [CheckStatus.FAILED]


def _hung_renderer(monkeypatch, calls, lock=None):
    """The real draw.io renderer with the subprocess stubbed: every export times out (no real waiting);
    `lock` names a picture whose old file cannot be deleted."""
    import subprocess

    from zavisha_core import diagram_pictures as dp

    def hung(cmd, *, timeout, **kw):
        calls.append(cmd[-1])
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(dp, "run_bounded", hung)
    if lock:
        real_unlink = Path.unlink

        def unlink(self, missing_ok=False):
            if self.name == lock:
                raise PermissionError(13, "The process cannot access the file", str(self))
            return real_unlink(self, missing_ok=missing_ok)

        monkeypatch.setattr(Path, "unlink", unlink)
    return dp.Renderer("drawio", Path("/bin/drawio"))


def test_picture_timeout_stops_after_the_first(tmp_path, monkeypatch):
    root, path = _diagram(tmp_path)
    calls = []
    results = render(path, root, _hung_renderer(monkeypatch, calls))
    assert len(calls) == 1  # worst case one timeout (60 s), not four
    res = [r for r in results if r.check_id == "diagram.picture"]
    assert [r.status for r in res] == [CheckStatus.UNVERIFIED]
    assert "timed out after 60 s on order-flow.business.drawio" in res[0].message
    assert ("not attempted after the timeout: order-flow.business.svg, order-flow.tech.png, order-flow.tech.svg"
            in res[0].message)
    assert _status(results, "diagram.render") == [CheckStatus.PASSED]
    assert all(f.is_file() for f in _generated(path).values())


def test_locked_old_picture_is_unverified_not_an_error(tmp_path, monkeypatch):
    root, path = _diagram(tmp_path)
    calls = []
    renderer = _hung_renderer(monkeypatch, calls, lock="order-flow.business.png")
    from zavisha_core import diagram_pictures as dp

    def writer(cmd, *, timeout, **kw):
        out = Path(cmd[cmd.index("--output") + 1])
        out.write_text("picture", encoding="utf-8")
        calls.append(out.name)
        return dp.subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(dp, "run_bounded", writer)
    results = render(path, root, renderer)
    assert not [r for r in results if r.status is CheckStatus.ERROR]
    res = [r for r in results if r.check_id == "diagram.picture"]
    assert [r.status for r in res] == [CheckStatus.UNVERIFIED]
    assert "1 of 4" in res[0].message and "cannot replace order-flow.business.png" in res[0].message
    assert calls == ["order-flow.business.svg", "order-flow.tech.png", "order-flow.tech.svg"]


def test_renderer_raising_oserror_is_unverified(tmp_path):
    root, path = _diagram(tmp_path)

    class Locked(FakeRenderer):
        def export(self, src, out):
            raise PermissionError(13, "locked", str(out))

    res = [r for r in render(path, root, Locked()) if r.check_id == "diagram.picture"]
    assert [r.status for r in res] == [CheckStatus.UNVERIFIED] and "4 of 4" in res[0].message


def test_rebuilt_warning_in_section_and_rendered_message(tmp_path):
    root, path = _diagram(tmp_path)
    render(path, root, None)
    text = path.read_text(encoding="utf-8")
    assert "positions moved in draw.io are kept, other hand changes come back through /diagram:import" in text
    assert "overwrites hand changes" not in text
    mmd = _generated(path)["tech.mmd"]
    mmd.write_text(mmd.read_text(encoding="utf-8") + "  x --> y\n", encoding="utf-8")
    res = [r for r in check_diagram_artifact(parse_artifact(path), root) if r.check_id == "diagram.rendered"]
    assert [r.status for r in res] == [CheckStatus.FAILED]
    assert "positions moved in draw.io are kept" in res[0].message


def _move(xml, zid, dx, dy):
    root = ET.fromstring(xml)
    for obj in root.iter("object"):
        if obj.get("zavisha_id") == zid:
            gm = obj.find("mxCell/mxGeometry")
            gm.set("x", str(float(gm.get("x")) + dx))
            gm.set("y", str(float(gm.get("y")) + dy))
    return ET.tostring(root, encoding="unicode")


def _boxes(xml):
    out = {}
    for obj in ET.fromstring(xml).iter("object"):
        gm = obj.find("mxCell/mxGeometry")
        if obj.find("mxCell").get("vertex"):
            out[obj.get("zavisha_id")] = tuple(float(gm.get(k)) for k in ("x", "y", "width", "height"))
    return out


def test_render_keeps_hand_layout(tmp_path):
    root, path = _diagram(tmp_path)
    render(path, root, None)
    drawio = _generated(path)["tech.drawio"]
    xml = _move(_move(drawio.read_text(encoding="utf-8"), "user", 2000, 1500), "app", 5, 5)
    root_el = ET.fromstring(xml)
    for obj in root_el.iter("object"):
        if obj.get("zavisha_id") == "user->app":
            arr = ET.SubElement(obj.find("mxCell/mxGeometry"), "Array", {"as": "points"})
            ET.SubElement(arr, "mxPoint", {"x": "1500", "y": "900"})
    xml = ET.tostring(root_el, encoding="unicode")
    drawio.write_text(xml, encoding="utf-8")
    moved = _boxes(xml)
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.rendered") == [CheckStatus.PASSED]
    text = path.read_text(encoding="utf-8")
    path.write_text(text.replace(NODES[2], NODES[2] + "\n| mail | external | Mail service |  | tech | ASSUMPTION |"),
                    encoding="utf-8")
    render(path, root, None)
    first = drawio.read_bytes()
    out = _boxes(first.decode("utf-8"))
    assert out["user"] == moved["user"] and out["app"] == moved["app"]
    new = out["mail"]
    for kept in (out["user"], out["app"], out["db"], out["shop"]):
        assert not (new[0] < kept[0] + kept[2] and kept[0] < new[0] + new[2]
                    and new[1] < kept[1] + kept[3] and kept[1] < new[1] + new[3]), kept
    assert b'x="1500" y="900"' in first
    render(path, root, None)
    assert drawio.read_bytes() == first
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.rendered") == [CheckStatus.PASSED]


def test_label_edit_in_drawio_fails_rendered(tmp_path):
    root, path = _diagram(tmp_path)
    render(path, root, None)
    drawio = _generated(path)["business.drawio"]
    drawio.write_text(drawio.read_text(encoding="utf-8").replace('label="Shop app"', 'label="Web shop"'),
                      encoding="utf-8")
    res = [r for r in check_diagram_artifact(parse_artifact(path), root) if r.check_id == "diagram.rendered"]
    assert [r.status for r in res] == [CheckStatus.FAILED]
    assert "order-flow.business.drawio" in res[0].message and "/diagram:import" in res[0].message
    drawio.write_text("not xml", encoding="utf-8")
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.rendered") == [CheckStatus.FAILED]
    render(path, root, None)  # an unreadable file is replaced
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.rendered") == [CheckStatus.PASSED]


def test_sketch_block_must_parse(tmp_path):
    root, path = _sketch(tmp_path, mermaid="flowchart LR\n  A -->\n")
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.sketch-block") == [CheckStatus.FAILED]
    results = render(path, root, None)
    assert _status(results, "diagram.sketch-block") == [CheckStatus.FAILED]
    assert not (path.parent / "idea.mmd").exists()
    root2, ok = _sketch(tmp_path / "ok")
    assert _status(check_diagram_artifact(parse_artifact(ok), root2), "diagram.sketch-block") == [CheckStatus.PASSED]


def _set_box(xml, zid, x, y):
    root = ET.fromstring(xml)
    for obj in root.iter("object"):
        if obj.get("zavisha_id") == zid:
            gm = obj.find("mxCell/mxGeometry")
            gm.set("x", str(x))
            gm.set("y", str(y))
    return ET.tostring(root, encoding="unicode")


def test_node_dragged_into_a_group_fails_rendered_and_reads_as_move(tmp_path):
    from zavisha_core.diagram_import import diff_view, read_drawio
    from zavisha_core.diagram_model import parse_diagram
    root, path = _diagram(tmp_path)
    render(path, root, None)
    drawio = _generated(path)["tech.drawio"]
    xml = drawio.read_text(encoding="utf-8")
    sx, sy, sw, sh = _boxes(xml)["shop"]
    xml = _set_box(xml, "user", sx + sw / 2 - 80, sy + sh - 65)  # centre inside the shop boundary
    drawio.write_text(xml, encoding="utf-8")
    res = [r for r in check_diagram_artifact(parse_artifact(path), root) if r.check_id == "diagram.rendered"]
    assert [r.status for r in res] == [CheckStatus.FAILED] and "/diagram:import" in res[0].message
    d, _ = parse_diagram(path, "data-flow")
    diff = diff_view(d, "tech", read_drawio(xml))
    assert [(c.action, c.element, c.key) for c in diff.changes] == [("move", "node", "user")]
    refused = render(path, root, None)  # the move was never imported: render keeps the file
    assert _status(refused, "diagram.render-unimported") == [CheckStatus.FAILED]
    assert drawio.read_text(encoding="utf-8") == xml
    render(path, root, None, force=True)  # forced, render writes what the tables say: user leaves the group
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.rendered") == [CheckStatus.PASSED]


def test_new_member_of_a_group_with_nodes_below_it_still_passes(tmp_path):
    root, path = _diagram(tmp_path)
    render(path, root, None)
    kept = {}
    for name in ("business.drawio", "tech.drawio"):
        drawio = _generated(path)[name]
        xml = drawio.read_text(encoding="utf-8")
        sx, sy, sw, sh = _boxes(xml)["shop"]
        xml = _set_box(xml, "user", sx, sy + sh + 40)  # under the group, inside its width
        drawio.write_text(xml, encoding="utf-8")
        kept[name] = _boxes(xml)["user"]
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.rendered") == [CheckStatus.PASSED]
    path.write_text(path.read_text(encoding="utf-8").replace(
        NODES[2], NODES[2] + "\n| pay | process | Payments | shop |  | ASSUMPTION |"), encoding="utf-8")
    render(path, root, None)
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.rendered") == [CheckStatus.PASSED]
    for name in ("business.drawio", "tech.drawio"):
        boxes = _boxes(_generated(path)[name].read_text(encoding="utf-8"))
        assert boxes["user"] == kept[name], name  # the hand layout survived, not the plain fallback
        assert "pay" in boxes


def _write_edits(root, ids):
    rows = "".join(f"| {i} | 2026-12-10 | a.drawio | added | user |\n" for i in ids)
    d = root / "knowledge" / "diagrams"
    d.mkdir(parents=True, exist_ok=True)
    (d / "edits.md").write_text("# Edits\n\n| Id | Date | File | Change | By |\n|---|---|---|---|---|\n" + rows,
                                encoding="utf-8")


def _checked(tmp_path, nodes, ids=()):
    root, path = _diagram(tmp_path, nodes=nodes)
    if ids:
        _write_edits(root, ids)
    return check_diagram_artifact(parse_artifact(path), root)


def test_edit_ref_must_exist(tmp_path):
    nodes = [NODES[0], "| app | process | Shop app | shop |  | ROLE-003; EDIT-002 |",
             "| db | store | Orders | shop | tech | EDIT-009 |"]
    results = _checked(tmp_path, nodes, ids=["EDIT-002"])
    failed = [r for r in results if r.check_id == "diagram.edit-ref"]
    assert [r.status for r in failed] == [CheckStatus.FAILED]
    assert "EDIT-009" in failed[0].message and "EDIT-002" not in failed[0].message
    results = _checked(tmp_path / "x", nodes)  # no edits.md: every id unknown
    assert "EDIT-002" in [r for r in results if r.check_id == "diagram.edit-ref"][0].message
    results = _checked(tmp_path / "y", nodes, ids=["EDIT-002", "EDIT-009"])
    assert _status(results, "diagram.edit-ref") == [CheckStatus.PASSED]


def test_edit_source_listed_unverified(tmp_path):
    nodes = [NODES[0], "| app | process | Shop app | shop |  | ROLE-003, EDIT-001 |", NODES[2]]
    results = _checked(tmp_path, nodes, ids=["EDIT-001"])
    r = [r for r in results if r.check_id == "diagram.edit-source"]
    assert [x.status for x in r] == [CheckStatus.UNVERIFIED] and "app" in r[0].message
    assert _status(_checked(tmp_path / "n", NODES), "diagram.edit-source") == [CheckStatus.PASSED]


def test_sketch_source_listed_unverified(tmp_path):
    nodes = [f"| n{i} | process | N{i} | shop |  | SKETCH:diagrams/s.md |" for i in range(12)]
    results = _checked(tmp_path, nodes)
    r = [r for r in results if r.check_id == "diagram.sketch-source"]
    assert [x.status for x in r] == [CheckStatus.UNVERIFIED]
    assert "n0" in r[0].message and "and 2 more" in r[0].message and "n11" not in r[0].message
    assert "EDIT-NNN" in r[0].message
    assert _status(_checked(tmp_path / "n", NODES), "diagram.sketch-source") == [CheckStatus.PASSED]


PROMOTE = ('flowchart LR\n  customer(["Customer"])\n  subgraph shop ["Shop"]\n    web["Web shop"]\n    db[("Orders DB")]\n'
           '  end\n  subgraph ext ["Partner"]\n    pay[["Payments"]]\n  end\n  customer -->|order| web\n  web --> db\n'
           '  web -->|charge| pay\n')


def test_promote_builds_tables_with_sketch_sources(tmp_path):
    root, sketch = _sketch(tmp_path, PROMOTE)
    src = "knowledge/diagrams/sketches/idea.md"
    results = promote_sketch(root, sketch, "data-flow", "Order flow", TEMPLATES, TODAY)
    assert [r.status for r in results if r.check_id == "diagram.promote"] == [CheckStatus.PASSED]
    target = root / "knowledge" / "diagrams" / "order-flow.md"
    assert parse_artifact(target).meta["inputs"] == [src]
    d, _ = parse_diagram(target, "data-flow")
    assert {n.id: (n.kind, n.group) for n in d.nodes} == {
        "customer": ("actor", ""), "web": ("process", "shop"), "db": ("store", "shop"), "pay": ("external", "ext")}
    assert {(e.src, e.dst, e.label) for e in d.edges} == {
        ("customer", "web", "order"), ("web", "db", ""), ("web", "pay", "charge")}
    assert {g.id: g.kind for g in d.groups} == {"shop": "group", "ext": "group"}
    assert all(r.source == f"SKETCH:{src}" for r in (*d.nodes, *d.edges, *d.groups))
    assert all(e.data == "" and e.personal == "" and e.audience == "all" for e in d.edges)
    assert "order-flow.md" in (root / "knowledge" / "index.md").read_text(encoding="utf-8")
    assert CheckStatus.PASSED in _status(render(target, root, None), "diagram.render")
    checked = check_diagram_artifact(parse_artifact(target), root)
    assert CheckStatus.UNVERIFIED in _status(checked, "diagram.sketch-source")


def test_promote_dashed_subgraph_is_boundary_and_ids_are_slugged(tmp_path):
    mm = ('flowchart LR\n  subgraph x ["Inside"]\n    1["Obsługa żądań"]\n  end\n  style x stroke-dasharray: 5\n'
          '  2["Obsługa żądań"]\n  1 --> 2\n')
    root, sketch = _sketch(tmp_path, mm)
    assert CheckStatus.PASSED in _status(
        promote_sketch(root, sketch, "context", "ctx", TEMPLATES, TODAY), "diagram.promote")
    d, _ = parse_diagram(root / "knowledge" / "diagrams" / "ctx.md", "context")
    assert {n.kind for n in d.nodes} == {"system"}
    assert {n.id: n.group for n in d.nodes} == {"obsluga-zadan": "x", "obsluga-zadan-2": ""}
    assert {(g.id, g.kind) for g in d.groups} == {("x", "boundary")}


def test_promote_refuses_existing_target(tmp_path):
    root, sketch = _sketch(tmp_path, PROMOTE)
    assert CheckStatus.PASSED in _status(
        promote_sketch(root, sketch, "data-flow", "d", TEMPLATES, TODAY), "diagram.promote")
    target = root / "knowledge" / "diagrams" / "d.md"
    before = target.read_bytes()
    results = promote_sketch(root, sketch, "data-flow", "d", TEMPLATES, TODAY)
    assert _status(results, "diagram.promote") == [CheckStatus.FAILED]
    assert target.read_bytes() == before


def test_promote_leaves_sketch_unchanged(tmp_path):
    root, sketch = _sketch(tmp_path, PROMOTE)
    before = sketch.read_bytes()
    promote_sketch(root, sketch, "data-flow", "d", TEMPLATES, TODAY)
    assert sketch.read_bytes() == before


def test_promote_refusals_write_nothing(tmp_path):
    root, sketch = _sketch(tmp_path, "flowchart LR\n  a --> b\n")
    diagram, _ = create_diagram(root, "data-flow", "other", TEMPLATES, TODAY)
    empty_root, empty = _sketch(tmp_path / "e", "")
    bad_root, bad = _sketch(tmp_path / "b", "sequenceDiagram\n  A->>B: hi\n")
    cases = [(root, diagram, "data-flow", "x"), (root, sketch, "sequence", "x"),
             (empty_root, empty, "data-flow", "x"), (bad_root, bad, "data-flow", "x"),
             (root, root / "knowledge" / "diagrams" / "missing.md", "data-flow", "x")]
    for r, s, t, slug in cases:
        before = sorted(p.name for p in (r / "knowledge" / "diagrams").rglob("*"))
        results = promote_sketch(r, s, t, slug, TEMPLATES, TODAY)
        assert _status(results, "diagram.promote") == [CheckStatus.FAILED], (s, t)
        assert sorted(p.name for p in (r / "knowledge" / "diagrams").rglob("*")) == before
        assert not (r / "knowledge" / "diagrams" / f"{slug}.md").exists()


def test_edit_and_sketch_tokens_need_word_boundaries(tmp_path):
    nodes = [NODES[0], "| app | process | Shop app | shop |  | XEDIT-001 |",
             "| db | store | Orders | shop | tech | XSKETCH:diagrams/s.md |"]
    results = _checked(tmp_path, nodes)
    assert _status(results, "diagram.edit-ref") == [CheckStatus.PASSED]
    assert _status(results, "diagram.edit-source") == [CheckStatus.PASSED]
    assert _status(results, "diagram.sketch-source") == [CheckStatus.PASSED]


def test_unreadable_sketch_block_message_says_how_to_fix_it(tmp_path):
    root, path = _sketch(tmp_path, mermaid="flowchart LR\n  A -->\n")
    r = [x for x in check_diagram_artifact(parse_artifact(path), root) if x.check_id == "diagram.sketch-block"][0]
    assert "fix it in the ```mermaid block" in r.message and "flowchart nodes, edges and subgraphs only" in r.message


# --- stage 3: promote to the new types ---------------------------------------------------------------

PROMOTE_FLOW = ('flowchart LR\n  placed-order["Order placed"]\n  subgraph done ["Done"]\n    paid-order["Order paid"]\n'
                '    shipped-order["Order shipped"]\n  end\n  placed-order -->|payment received| paid-order\n'
                '  paid-order -->|dispatched| shipped-order\n')


def _promoted(tmp_path, diagram_type):
    root, sketch = _sketch(tmp_path, PROMOTE_FLOW)
    results = promote_sketch(root, sketch, diagram_type, "Order", TEMPLATES, TODAY)
    (promoted,) = [r for r in results if r.check_id == "diagram.promote"]
    target = root / "knowledge" / "diagrams" / "order.md"
    return root, promoted, target


def test_promote_to_new_types(tmp_path):
    src = "SKETCH:knowledge/diagrams/sketches/idea.md"
    root, res, target = _promoted(tmp_path / "s", "state-machine")
    assert res.status is CheckStatus.PASSED and res.message.endswith("; 1 group(s) left out"), res.message
    d, problems = parse_diagram(target, "state-machine")
    assert problems == []
    assert [(n.id, n.kind, n.name) for n in d.nodes] == [
        ("order_placed", "initial", "Order placed"), ("order_paid", "state", "Order paid"),
        ("order_shipped", "state", "Order shipped")]
    assert [(e.src, e.dst, e.label) for e in d.edges] == [("order_placed", "order_paid", "payment received"),
                                                          ("order_paid", "order_shipped", "dispatched")]
    assert d.groups == []
    assert all(r.source == src for r in (*d.nodes, *d.edges))

    root, res, target = _promoted(tmp_path / "d", "domain-model")
    assert res.status is CheckStatus.PASSED and res.message.endswith("; 1 group(s) left out"), res.message
    d, problems = parse_diagram(target, "domain-model")
    assert problems == []
    assert {(n.id, n.kind, n.term) for n in d.nodes} == {
        ("order_placed", "concept", ""), ("order_paid", "concept", ""), ("order_shipped", "concept", "")}
    assert [e.label for e in d.edges] == ["payment received", "dispatched"]
    assert "| order_placed |  | Order placed |" in target.read_text(encoding="utf-8")

    root, res, target = _promoted(tmp_path / "c", "c4-container")
    assert res.status is CheckStatus.PASSED and "left out" not in res.message, res.message
    d, problems = parse_diagram(target, "c4-container")
    assert problems == []
    assert {n.kind for n in d.nodes} == {"container"}
    assert [(g.id, g.name) for g in d.groups] == [("done", "Done")]
    assert {n.id: n.group for n in d.nodes} == {"placed-order": "", "paid-order": "done", "shipped-order": "done"}

    root, sketch = _sketch(tmp_path / "q", PROMOTE_FLOW)
    before = sorted(p.name for p in (root / "knowledge").rglob("*"))
    results = promote_sketch(root, sketch, "sequence", "Order", TEMPLATES, TODAY)
    assert _status(results, "diagram.promote") == [CheckStatus.FAILED]
    assert sorted(p.name for p in (root / "knowledge").rglob("*")) == before
