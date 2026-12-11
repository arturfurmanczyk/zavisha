import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from zavisha_core.artifact import parse_artifact
from zavisha_core.diagram_spec import check_diagram_artifact, create_diagram, create_sketch, render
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
    _, results = create_diagram(root, "sequence", "y", TEMPLATES, TODAY)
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
    assert "render rebuilds these files and overwrites hand changes" in text and "Save as" in text
    drawio = _generated(path)["tech.drawio"]
    drawio.write_text(drawio.read_text(encoding="utf-8").replace('x="', 'x="1', 1), encoding="utf-8")
    res = [r for r in check_diagram_artifact(parse_artifact(path), root) if r.check_id == "diagram.rendered"]
    assert [r.status for r in res] == [CheckStatus.FAILED]
    assert "overwrites hand changes" in res[0].message and "Save as" in res[0].message


def test_sketch_block_must_parse(tmp_path):
    root, path = _sketch(tmp_path, mermaid="flowchart LR\n  A -->\n")
    assert _status(check_diagram_artifact(parse_artifact(path), root), "diagram.sketch-block") == [CheckStatus.FAILED]
    results = render(path, root, None)
    assert _status(results, "diagram.sketch-block") == [CheckStatus.FAILED]
    assert not (path.parent / "idea.mmd").exists()
    root2, ok = _sketch(tmp_path / "ok")
    assert _status(check_diagram_artifact(parse_artifact(ok), root2), "diagram.sketch-block") == [CheckStatus.PASSED]
