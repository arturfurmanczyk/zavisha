"""diagram_host: the shared host-diagram core and the process-model adapter (PROC-NNN.mmd / PROC-NNN.drawio)."""
from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import pytest

from zavisha_core import diagram_host as dh
from zavisha_core.analysis_spec import create_artifact
from zavisha_core.artifact import parse_artifact
from zavisha_core.diagram_import import read_drawio, read_mermaid
from zavisha_core.results import CheckResult, CheckStatus

REPO = Path(__file__).resolve().parents[1]
TEMPLATES = REPO / "plugins" / "analyst" / "templates" / "analysis"
NOW = date(2026, 3, 1)
MARKER = "%% zavisha-host: knowledge/analysis/processes/PROC-001-model.md#process"

XOR = [
    "| S1 | start | Start | Support | S2 | ASSUMPTION |",
    "| S2 | task | Review | Support | S3 | ASSUMPTION |",
    "| S3 | gateway-xor | Approved? | ROLE-001 | S4 (approved), S2 (rework) | ASSUMPTION |",
    "| S4 | end | End | ROLE-001 |  | ASSUMPTION |",
]


@pytest.fixture(autouse=True)
def _no_pictures(monkeypatch):
    """No test starts a real draw.io or mermaid-cli found on this computer."""
    monkeypatch.setattr(dh, "_renderer", lambda root: None)


def _config(root: Path, sections: str | None) -> None:
    cfg = root / ".zavisha" / "config.yml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    body = "language: en\n"
    if sections is not None:
        body += f'diagrams:\n  sections: "{sections}"\n'
    cfg.write_text(body, encoding="utf-8")


def _model(root: Path, rows: list[str] | None = XOR) -> Path:
    path, results = create_artifact(root, "process-model", TEMPLATES, NOW, proc_id="PROC-001")
    assert not [r for r in results if r.status is CheckStatus.FAILED], results
    if rows is not None:
        lines = path.read_text(encoding="utf-8").split("\n")
        i = next(n for n, line in enumerate(lines) if line.startswith("| S1 |"))
        lines[i:i + 1] = rows
        path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    return path


def _failed(results: list[CheckResult]) -> list[CheckResult]:
    return [r for r in results if r.status is CheckStatus.FAILED]


def _files(path: Path) -> tuple[Path, Path]:
    return path.parent / "PROC-001.mmd", path.parent / "PROC-001.drawio"


def _section_current(path: Path, root: Path) -> list[CheckResult]:
    return dh.section_current(parse_artifact(path), root)


def test_process_writes_mmd_and_drawio(tmp_path):
    path = _model(tmp_path)
    before = path.read_bytes()
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    mmd, drawio = _files(path)
    assert mmd.is_file() and drawio.is_file()
    text = mmd.read_text(encoding="utf-8")
    assert text.split("\n")[0] == MARKER
    assert "\r" not in text and "flowchart LR" in text
    assert '-->|"approved"|' in text and '-->|"rework"|' in text  # gateway conditions are edge labels
    root = ET.fromstring(drawio.read_bytes())
    assert root.get("zavisha-host") == "knowledge/analysis/processes/PROC-001-model.md#process"
    assert 'zavisha-host="knowledge/analysis/processes/PROC-001-model.md#process"' in drawio.read_text(encoding="utf-8")
    view = read_drawio(drawio.read_text(encoding="utf-8"))  # the readers accept the marker
    assert sorted(n.zid for n in view.nodes) == ["S1", "S2", "S3", "S4"]
    assert len(view.groups) == 2  # one group per lane
    assert sorted(n.zid for n in read_mermaid(text).nodes) == ["S1", "S2", "S3", "S4"]
    assert path.read_bytes() == before  # the process host has no section of its own: the model file is untouched
    assert not (path.parent / "PROC-001.bpmn").exists()  # the BPMN stays with bpmn.render


def test_render_twice_is_identical(tmp_path):
    path = _model(tmp_path)
    assert not _failed(dh.render_host(path, tmp_path))
    mmd, drawio = _files(path)
    first = (mmd.read_bytes(), drawio.read_bytes(), path.read_bytes())
    assert not _failed(dh.render_host(path, tmp_path))
    assert (mmd.read_bytes(), drawio.read_bytes(), path.read_bytes()) == first


def test_off_writes_nothing(tmp_path):
    _config(tmp_path, "off")
    path = _model(tmp_path)
    assert dh.render_host(path, tmp_path) == []
    assert not any(p.exists() for p in _files(path))
    assert _section_current(path, tmp_path) == []


def test_failed_model_writes_nothing(tmp_path):
    rows = list(XOR)
    rows[2] = "| S3 | gateway-xor | Approved? | ROLE-001 | S4 (approved) | ASSUMPTION |"  # a gateway with one exit
    path = _model(tmp_path, rows)
    results = dh.render_host(path, tmp_path)
    assert [r.check_id for r in _failed(results)] == ["bpmn.gateway-out"]
    assert not any(p.exists() for p in _files(path))
    out, files, text = dh.expected_host_output(parse_artifact(path), tmp_path)
    assert files == {} and text is None and _failed(out)


def test_section_current_stale_is_warning_under_suggested(tmp_path):
    path = _model(tmp_path)
    [missing] = _section_current(path, tmp_path)  # no key: suggested
    assert (missing.check_id, missing.status) == ("diagram.section-current", CheckStatus.UNVERIFIED)
    assert "PROC-001.mmd" in missing.message
    dh.render_host(path, tmp_path)
    [ok] = _section_current(path, tmp_path)
    assert ok.status is CheckStatus.PASSED
    path.write_text(path.read_text(encoding="utf-8").replace("| Review |", "| Review the request |"),
                    encoding="utf-8", newline="\n")
    [stale] = _section_current(path, tmp_path)
    assert stale.status is CheckStatus.UNVERIFIED and "PROC-001.mmd" in stale.message


def test_section_current_stale_fails_under_required(tmp_path):
    _config(tmp_path, "required")
    path = _model(tmp_path)
    dh.render_host(path, tmp_path)
    assert _section_current(path, tmp_path)[0].status is CheckStatus.PASSED
    mmd, drawio = _files(path)
    drawio.unlink()
    [stale] = _section_current(path, tmp_path)
    assert (stale.check_id, stale.status) == ("diagram.section-current", CheckStatus.FAILED)
    assert "PROC-001.drawio" in stale.message and "PROC-001.mmd" not in stale.message
    assert not drawio.exists()  # section_current writes nothing


def test_section_current_needs_the_marker(tmp_path):
    _config(tmp_path, "required")
    path = _model(tmp_path)
    dh.render_host(path, tmp_path)
    _, drawio = _files(path)
    text = drawio.read_text(encoding="utf-8").replace(' zavisha-host="', ' other="')
    drawio.write_text(text.replace('<diagram id="zavisha-host:', '<diagram id="other:'),  # both carriers gone
                      encoding="utf-8", newline="\n")
    [stale] = _section_current(path, tmp_path)
    assert stale.status is CheckStatus.FAILED and "PROC-001.drawio" in stale.message


def test_no_data_yet_passes(tmp_path):
    _config(tmp_path, "required")
    path = _model(tmp_path, rows=None)  # the template's sample row only
    before = path.read_bytes()
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    assert not any(p.exists() for p in _files(path))
    assert path.read_bytes() == before
    [ok] = _section_current(path, tmp_path)
    assert ok.status is CheckStatus.PASSED and "no data yet" in ok.message


def test_refs_point_at_host_rows(tmp_path):
    rows = ["| 1a | start | Start | Support | S2 | ASSUMPTION |", *XOR[1:]]
    rows[2] = "| S3 | gateway-xor | Approved? | ROLE-001 | S4 (approved), 1a (again) | ASSUMPTION |"
    path = _model(tmp_path, rows)
    art = parse_artifact(path)
    adapter = dh.adapter_for(art)
    assert adapter is not None and adapter.host_type == "process-model"
    [hd] = adapter.diagrams(art, tmp_path)
    assert (hd.key, hd.split_audience, hd.section) == ("process", False, "")
    assert hd.files_base == path.parent / "PROC-001"
    start = next(n for n in hd.diagram.nodes if n.name == "Start")
    assert start.id != "1a"  # not a valid diagram id: renamed, the row id is kept in the ref
    assert hd.refs[start.id] == dh.RowRef("flow", "1a", start.line)
    assert hd.refs["edge:S3->S4#1"].row_id == "S3"
    assert hd.refs[f"edge:S3->{start.id}#1"].section == "flow"
    assert not _failed(dh.render_host(path, tmp_path))


def test_not_a_host(tmp_path):
    path, _ = create_artifact(tmp_path, "process-model", TEMPLATES, NOW, proc_id="PROC-002")
    text = path.read_text(encoding="utf-8").replace("artifact: process-model", "artifact: something-else")
    path.write_text(text, encoding="utf-8", newline="\n")
    assert dh.adapter_for(parse_artifact(path)) is None
    assert dh.render_host(path, tmp_path) == []
    assert dh.section_current(parse_artifact(path), tmp_path) == []


class _Fake:
    name = "drawio"

    def __init__(self):
        self.calls: list[tuple[Path, Path]] = []

    def export(self, src: Path, out: Path) -> CheckResult:
        self.calls.append((src, out))
        out.write_bytes(b"png")
        return CheckResult("diagram.picture.export", CheckStatus.PASSED, "ok", str(out))


def test_pictures_only_when_the_files_change(tmp_path, monkeypatch):
    fake = _Fake()
    monkeypatch.setattr(dh, "_renderer", lambda root: fake)
    path = _model(tmp_path)
    results = dh.render_host(path, tmp_path)
    assert [o.name for _, o in fake.calls] == ["PROC-001.png", "PROC-001.svg"]
    assert any(r.check_id == "diagram.picture" and r.status is CheckStatus.PASSED for r in results)
    fake.calls.clear()
    dh.render_host(path, tmp_path)
    assert fake.calls == []  # nothing changed and the pictures exist: no export


def test_register_replaces_by_host_type():
    class Other:
        host_type = "process-model"

        def diagrams(self, art, root):
            return []

    old = dh.adapter_for(_stub("process-model"))
    try:
        dh.register(Other())
        assert isinstance(dh.adapter_for(_stub("process-model")), Other)
    finally:
        dh.register(old)


def _stub(kind: str):
    from zavisha_core.artifact import Artifact
    return Artifact(Path("x.md"), {"artifact": kind}, "", {})


def test_empty_source_is_a_warning_unless_required(tmp_path):
    """An old flow row without Source is still drawn under `suggested`, with one warning naming the row; under
    `required` it fails and stops the drawing."""
    rows = [*XOR[:1], "| S2 | task | Review | Support | S3 |  |", *XOR[2:]]  # a flow row without Source
    path = _model(tmp_path, rows)
    _config(tmp_path, "required")
    results = dh.render_host(path, tmp_path)
    assert {r.check_id for r in _failed(results)} == {"diagram.source"}
    assert not any(p.exists() for p in _files(path))
    assert [r.status for r in dh.section_current(parse_artifact(path), tmp_path)] == [CheckStatus.FAILED]
    _config(tmp_path, None)  # no key: suggested
    results = dh.render_host(path, tmp_path)
    assert not _failed(results), results
    source = [r for r in results if r.check_id == "diagram.source"]
    assert [(r.status, r.message) for r in source] == [
        (CheckStatus.UNVERIFIED, "flow row S2: the Source cell is empty; write a source or ASSUMPTION")]
    assert all(p.is_file() for p in _files(path))
    assert [r.status for r in dh.section_current(parse_artifact(path), tmp_path)] == [CheckStatus.PASSED]


def test_bpmn_failures_stay_failed_under_suggested(tmp_path):
    rows = list(XOR)
    rows[2] = "| S3 | gateway-xor | Approved? | ROLE-001 | S4 (approved) | ASSUMPTION |"
    assert [r.check_id for r in _failed(dh.render_host(_model(tmp_path, rows), tmp_path))] == ["bpmn.gateway-out"]


def test_diagram_id_is_ascii():
    from zavisha_core.diagram_types import SCHEMAS
    for name in ("state-machine", "data-flow"):
        s = SCHEMAS[name]
        out = dh.diagram_id("Księgowość w toku", s, set())
        assert s.id_pattern.match(out) and out.isascii(), out


def test_polish_step_and_lane_render(tmp_path):
    rows = ["| Przyjęcie | start | Przyjęcie wniosku | Księgowość | S2 | ASSUMPTION |",
            "| S2 | task | Sprawdzenie | Księgowość | S3 | ASSUMPTION |",
            "| S3 | gateway-xor | Zgoda? | Dział obsługi | S4 (tak), Przyjęcie (ponownie) | ASSUMPTION |",
            "| S4 | end | Koniec | Dział obsługi |  | ASSUMPTION |"]
    path = _model(tmp_path, rows)
    art = parse_artifact(path)
    [hd] = dh.adapter_for(art).diagrams(art, tmp_path)
    start = next(n for n in hd.diagram.nodes if n.name == "Przyjęcie wniosku")
    assert start.id.isascii() and hd.refs[start.id] == dh.RowRef("flow", "Przyjęcie", start.line)
    assert all(g.id.isascii() for g in hd.diagram.groups)
    assert sorted(g.name for g in hd.diagram.groups) == ["Dział obsługi", "Księgowość"]
    assert not _failed(dh.render_host(path, tmp_path))
    mmd, drawio = _files(path)
    assert '"Księgowość"' in mmd.read_text(encoding="utf-8")
    assert {g.label for g in read_drawio(drawio.read_text(encoding="utf-8")).groups} == {"Dział obsługi", "Księgowość"}


def test_shape_only_edit_of_export_only_drawio_is_stale(tmp_path):
    """A task box of the export-only `PROC-NNN.drawio` redrawn as a cylinder (a shape that names another kind) is
    content: the check reports the file stale (`section_current` passes the diagram type), and the next render draws
    it again from the flow table (an export-only file is not protected)."""
    path = _model(tmp_path)
    assert not _failed(dh.render_host(path, tmp_path))
    _, drawio = _files(path)
    text = drawio.read_text(encoding="utf-8")
    assert text.count('style="rounded=1;whiteSpace=wrap;"') == 1  # the one task box
    drawio.write_text(text.replace('style="rounded=1;whiteSpace=wrap;"', 'style="shape=cylinder3;whiteSpace=wrap;"'),
                      encoding="utf-8", newline="\n")
    [stale] = _section_current(path, tmp_path)
    assert stale.status is CheckStatus.UNVERIFIED and "PROC-001.drawio" in stale.message
    assert not _failed(dh.render_host(path, tmp_path))
    assert drawio.read_text(encoding="utf-8") == text
    assert [r.status for r in _section_current(path, tmp_path)] == [CheckStatus.PASSED]


def test_approved_current_host_exports_no_missing_pictures(tmp_path, monkeypatch):
    """An approved host whose generated files already match its tables gets no new pictures either: nothing of an
    approved host is written until a new draft version (`diagram.picture` is skipped and says why)."""
    path = _model(tmp_path)
    assert not _failed(dh.render_host(path, tmp_path))
    path.write_text(path.read_text(encoding="utf-8").replace("status: draft", "status: approved", 1),
                    encoding="utf-8", newline="\n")
    fake = _Fake()
    monkeypatch.setattr(dh, "_renderer", lambda root: fake)
    results = dh.render_host(path, tmp_path)
    assert fake.calls == []
    [picture] = [r for r in results if r.check_id == "diagram.picture"]
    assert picture.status is CheckStatus.SKIPPED and "approved" in picture.message
    assert [r.status for r in results if r.check_id == "diagram.render"] == [CheckStatus.PASSED]


@pytest.mark.parametrize("page, expected", [
    ('<diagram name="business (generated from the tables: x)">',
     '<diagram id="zavisha-host:a.md#k" name="business (generated from the tables: x)">'),
    ('<diagram foo="1" name="business (generated from the tables: x)">',
     '<diagram id="zavisha-host:a.md#k" foo="1" name="business (generated from the tables: x)">'),
    ('<diagram id="old" name="business (generated from the tables: x)">',
     '<diagram id="zavisha-host:a.md#k" name="business (generated from the tables: x)">'),
    ('<diagram name="business (generated from the tables: x)" id="old">',
     '<diagram id="zavisha-host:a.md#k" name="business (generated from the tables: x)">'),
])
def test_mark_drawio_does_not_depend_on_attribute_order(page, expected):
    """The page marker lands on the writer's own page whatever order its attributes come in, replacing an id it
    already had; a page of the user's (another name) keeps its own."""
    user = '<diagram id="mine" name="notes">'
    text = f"<mxfile>{user}{page}</diagram></mxfile>"
    marked = dh._mark_drawio(text, "a.md#k", "business")
    assert marked == f'<mxfile zavisha-host="a.md#k">{user}{expected}</diagram></mxfile>'
