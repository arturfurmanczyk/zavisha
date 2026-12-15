"""1.10.0: a shape changed in draw.io that clearly names a kind (round, cylinder, thick or double border, plain
rectangle) is a `change kind` line of `diff`, applied after the click like any other change. A colour alone never
changes the kind of an existing box, an unclear shape stays layout, and a file not rendered again after a kind was
changed in the table never takes that change back."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from test_diagram_drawio import d, e, n
from test_diagram_import import _apply, _File, _owner_project, _tables
from zavisha_core.diagram_drawio import to_drawio
from zavisha_core.diagram_import import EDITS_FILE, describe, diff_view, read_drawio, same_content
from zavisha_core.diagram_model import Diagram, Node
from zavisha_core.diagram_read_drawio import shape_kind, shape_of
from zavisha_core.results import CheckStatus

ARROW = "→"


def restyle(xml, changes, drop_kind=False):
    """`xml` with the whole style of the cells named by zavisha_id replaced: {zid: style}; `drop_kind` removes every
    `zavisha_kind` (a file written before 1.9.5)."""
    top = ET.fromstring(xml.split("\n", 1)[1] if xml.startswith("<?xml") else xml)
    for obj in top.iter("object"):
        if obj.get("zavisha_id") in changes:
            obj.find("mxCell").set("style", changes[obj.get("zavisha_id")])
        if drop_kind and "zavisha_kind" in obj.attrib:
            del obj.attrib["zavisha_kind"]
    return ET.tostring(top, encoding="unicode")


def kinds(diff):
    return [c.detail for c in diff.changes if c.action == "kind"]


@pytest.mark.parametrize("style, shape", [
    ("rounded=1;arcSize=50;whiteSpace=wrap;", "round"),
    ("shape=cylinder3;whiteSpace=wrap;html=1;boundedLbl=1;backgroundOutline=1;size=15;", "cylinder"),
    ("rounded=1;whiteSpace=wrap;strokeWidth=3;", "thick"),
    ("rounded=1;whiteSpace=wrap;double=1;fillColor=#d5e8d4;", "double"),
    ("rounded=1;whiteSpace=wrap;html=1;", "rect"),
    ("rounded=0;whiteSpace=wrap;dashed=0;fillColor=#f5f5f5;strokeColor=#666666;", "rect"),  # colour is not a shape
    ("whiteSpace=wrap;html=1;shape=rectangle;", "rect"),
    ("", "rect"),
    ("ellipse;whiteSpace=wrap;html=1;", ""),  # another draw.io shape: names no kind
    ("shape=hexagon;whiteSpace=wrap;", ""),
    ("rounded=1;arcSize=50;double=1;", ""),  # two markers: unclear
    ("shape=cylinder3;strokeWidth=3;", ""),
])
def test_shape_of_reads_the_shape_without_the_colour(style, shape):
    assert shape_of(style) == shape


def test_reader_gives_every_box_its_shape():
    model = d([n("u", "actor"), n("p"), n("db", "store"), n("x", "external")])
    shapes = {x.zid: x.shape for x in read_drawio(to_drawio(model, "tech")).nodes}
    assert shapes == {"u": "round", "p": "rect", "db": "cylinder", "x": "rect"}


def test_shape_kind():
    assert shape_kind("data-flow", "cylinder", "process") == "store"
    assert shape_kind("data-flow", "rect", "store") == "process"
    assert shape_kind("data-flow", "rect", "external") is None  # the external box is drawn as a rectangle
    assert shape_kind("data-flow", "round", "actor") is None  # the shape it was drawn with
    assert shape_kind("data-flow", "thick", "process") is None  # names no kind of a data-flow
    assert shape_kind("data-flow", "", "process") is None
    assert shape_kind("context", "cylinder", "system") is None
    assert shape_kind("state-machine", "double", "state") == "final"
    assert shape_kind("domain-model", "round", "concept") is None
    assert shape_kind("sequence", "round", "system") is None
    assert shape_kind("no-such-type", "cylinder", "process") is None


def all_types():
    p = Path("d.md")
    return [
        d([n("u", "actor"), n("p"), n("db", "store"), n("x", "external")], [e("u", "p"), e("p", "db"), e("p", "x")]),
        Diagram("context", [n("u", "person"), n("s", "system"), n("x", "external")], [e("u", "s"), e("s", "x")], [], p),
        Diagram("c4-container", [n("u", "person"), n("app", "container"), n("db", "database"), n("x", "external")],
                [e("u", "app"), e("app", "db"), e("app", "x")], [], p),
        Diagram("state-machine", [n("a", "initial"), n("b", "state"), n("z", "final")], [e("a", "b"), e("b", "z")],
                [], p),
        Diagram("domain-model", [n("a", "concept"), n("b", "concept")], [e("a", "b")], [], p),
    ]


@pytest.mark.parametrize("model", all_types(), ids=lambda m: m.type)
def test_a_written_file_is_layout_only(model):
    for audience in ("tech", "business"):
        assert diff_view(model, audience, read_drawio(to_drawio(model, audience))).layout_only


def flow():
    return d([n("u", "actor"), n("p"), n("db", "store"), n("x", "external")],
             [e("u", "p"), e("p", "db"), e("p", "x")])


def test_process_drawn_as_cylinder_becomes_a_store():
    model = flow()
    edited = restyle(to_drawio(model, "tech"), {"p": "shape=cylinder3;whiteSpace=wrap;boundedLbl=1;"})
    diff = diff_view(model, "tech", read_drawio(edited))
    assert kinds(diff) == [f"change kind node p: process {ARROW} store"]
    change = next(c for c in diff.changes if c.action == "kind")
    assert (change.element, change.key, change.row.kind) == ("node", "p", "store")
    assert describe(diff) == ["1 change(s) (matched by ids)", f"change kind node p: process {ARROW} store"]


def test_store_drawn_as_plain_rectangle_becomes_the_default_kind():
    model = flow()
    edited = restyle(to_drawio(model, "tech"), {"db": "rounded=0;whiteSpace=wrap;html=1;"})
    assert kinds(diff_view(model, "tech", read_drawio(edited))) == [f"change kind node db: store {ARROW} process"]


def test_actor_and_external_change_by_their_shape():
    model = flow()
    edited = restyle(to_drawio(model, "tech"), {"u": "rounded=1;whiteSpace=wrap;fillColor=#dae8fc;",
                                                "x": "rounded=1;arcSize=50;whiteSpace=wrap;fillColor=#f5f5f5;"})
    assert kinds(diff_view(model, "tech", read_drawio(edited))) == [f"change kind node u: actor {ARROW} process",
                                                                    f"change kind node x: external {ARROW} actor"]


@pytest.mark.parametrize("zid, style", [
    ("p", "rounded=1;whiteSpace=wrap;fillColor=#f5f5f5;strokeColor=#666666;"),  # grey like an external box
    ("x", "rounded=0;whiteSpace=wrap;dashed=0;fillColor=#ffffff;"),  # an external box painted white
    ("p", "rounded=1;whiteSpace=wrap;fillColor=#dae8fc;strokeColor=#6c8ebf;"),  # blue like an actor
    ("p", "ellipse;whiteSpace=wrap;html=1;"),  # a shape that names no kind
    ("p", "rounded=1;whiteSpace=wrap;strokeWidth=3;"),  # thick names no kind of a data-flow
    ("u", "rounded=1;arcSize=50;whiteSpace=wrap;fillColor=#ffffff;strokeColor=#000000;"),  # recoloured, same shape
])
def test_colour_or_an_unclear_shape_is_layout(zid, style):
    model = flow()
    assert diff_view(model, "tech", read_drawio(restyle(to_drawio(model, "tech"), {zid: style}))).layout_only


def test_a_file_not_rendered_after_a_kind_change_in_the_table_takes_nothing_back():
    old = flow()
    xml = to_drawio(old, "tech")  # db drawn as a store
    changed = d([n("u", "actor"), n("p"), n("db", "process"), n("x", "external")], old.edges)
    assert diff_view(changed, "tech", read_drawio(xml)).layout_only
    # the same box redrawn as a plain rectangle agrees with the table: still nothing to change
    assert diff_view(changed, "tech", read_drawio(restyle(xml, {"db": "rounded=1;whiteSpace=wrap;"}))).layout_only
    # redrawn as a round box: a kind the table does not have yet
    round_ = restyle(xml, {"db": "rounded=1;arcSize=50;whiteSpace=wrap;"})
    assert kinds(diff_view(changed, "tech", read_drawio(round_))) == [f"change kind node db: process {ARROW} actor"]


def test_a_file_without_zavisha_kind_is_compared_with_the_table():
    model = flow()
    legacy = restyle(to_drawio(model, "tech"), {"p": "shape=cylinder3;whiteSpace=wrap;"}, drop_kind=True)
    assert kinds(diff_view(model, "tech", read_drawio(legacy))) == [f"change kind node p: process {ARROW} store"]
    assert diff_view(model, "tech", read_drawio(restyle(to_drawio(model, "tech"), {}, drop_kind=True))).layout_only


def test_state_machine_borders():
    model = all_types()[3]
    xml = to_drawio(model, "tech")
    edited = restyle(xml, {"b": "rounded=1;whiteSpace=wrap;double=1;", "z": "rounded=1;whiteSpace=wrap;"})
    assert kinds(diff_view(model, "tech", read_drawio(edited))) == [f"change kind node b: state {ARROW} final",
                                                                    f"change kind node z: final {ARROW} state"]


def test_c4_container_shapes():
    model = all_types()[2]
    edited = restyle(to_drawio(model, "tech"), {"app": "shape=cylinder3;whiteSpace=wrap;",
                                                "x": "rounded=1;arcSize=50;whiteSpace=wrap;"})
    assert kinds(diff_view(model, "tech", read_drawio(edited))) == [f"change kind node app: container {ARROW} database",
                                                                    f"change kind node x: external {ARROW} person"]


def test_domain_model_has_one_kind():
    model = all_types()[4]
    edited = restyle(to_drawio(model, "tech"), {"a": "shape=cylinder3;", "b": "rounded=1;arcSize=50;"})
    assert diff_view(model, "tech", read_drawio(edited)).layout_only


def test_mermaid_shapes_stay_layout():
    from zavisha_core.diagram_mermaid import to_mermaid
    model = flow()
    text = to_mermaid(model, "tech").replace('p["p"]', 'p[("p")]')
    assert 'p[("p")]' in text
    from zavisha_core.diagram_read_mermaid import read_mermaid
    assert diff_view(model, "tech", read_mermaid(text)).layout_only


def test_rename_and_kind_of_one_box_share_its_row():
    model = flow()
    xml = restyle(to_drawio(model, "tech"), {"p": "shape=cylinder3;whiteSpace=wrap;"}).replace(
        'label="p"', 'label="Orders"', 1)
    diff = diff_view(model, "tech", read_drawio(xml))
    assert [c.action for c in diff.changes] == ["rename", "kind"]
    assert {c.row for c in diff.changes} == {Node("p", "store", "Orders", "", "all", "", 1)}


def test_applied_kind_change_edits_the_kind_cell_and_is_recorded(tmp_path):
    root, path = _owner_project(tmp_path)
    tables = _tables(path)
    f = _File(tables, "tech")
    cell = f.obj("ANS").find("mxCell")
    cell.set("style", "shape=cylinder3;whiteSpace=wrap;boundedLbl=1;")
    f.label("CONV", "Konwersja")
    f.obj("CONV").find("mxCell").set("style", "rounded=1;arcSize=50;whiteSpace=wrap;")
    diff = diff_view(tables, "tech", f.read())
    assert kinds(diff) == [f"change kind node CONV: process {ARROW} actor", f"change kind node ANS: process {ARROW} store"]
    before = path.read_bytes().decode("utf-8")
    results = _apply(root, path, diff)
    assert (results[0].status, results[0].message) == (CheckStatus.PASSED, "3 change(s) applied")
    after = path.read_bytes().decode("utf-8")
    assert after == (before.replace("|CONV|process|  Konwersja do tekstu  |", "|CONV| actor | Konwersja |")
                     .replace("| ANS | process | Odpowiedź |", "| ANS | store | Odpowiedź |"))
    edits = (root / EDITS_FILE).read_text(encoding="utf-8")
    assert f"| change kind node CONV: process {ARROW} actor |" in edits
    assert f"| change kind node ANS: process {ARROW} store |" in edits
    assert "EDIT-" not in after  # a changed row keeps its Source


def test_same_content_with_a_type_counts_a_kind_change():
    model = flow()
    xml = to_drawio(model, "tech")
    base = read_drawio(xml)
    cylinder = read_drawio(restyle(xml, {"p": "shape=cylinder3;whiteSpace=wrap;"}))
    assert not same_content(base, cylinder, diagram_type="data-flow")
    assert same_content(base, cylinder)  # without a type: shapes are layout, as before
    grey = read_drawio(restyle(xml, {"p": "rounded=1;whiteSpace=wrap;fillColor=#f5f5f5;"}))
    ellipse = read_drawio(restyle(xml, {"p": "ellipse;whiteSpace=wrap;"}))
    assert same_content(base, grey, diagram_type="data-flow") and same_content(base, ellipse, diagram_type="data-flow")


def test_render_refuses_to_overwrite_a_kind_change(tmp_path):
    from zavisha_core.diagram_spec import render
    root, path = _owner_project(tmp_path)
    assert all(r.status is not CheckStatus.FAILED for r in render(path, root, None))
    drawio = path.with_name("pipeline.tech.drawio")
    xml = drawio.read_text(encoding="utf-8")
    edited = re.sub(r'(zavisha_id="ANS"[^>]*>\s*<mxCell style=")[^"]*', r"\1shape=cylinder3;whiteSpace=wrap;", xml)
    assert edited != xml
    drawio.write_text(edited, encoding="utf-8")
    refused = [r for r in render(path, root, None) if r.check_id == "diagram.render-unimported"]
    assert refused and refused[0].status is CheckStatus.FAILED
