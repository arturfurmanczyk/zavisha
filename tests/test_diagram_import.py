import base64
import urllib.parse
import xml.etree.ElementTree as ET
import zlib

import pytest

from test_diagram_drawio import sample
from zavisha_core.diagram_drawio import edge_geometry, to_drawio
from zavisha_core.diagram_import import key, read_drawio
from zavisha_core.diagram_mermaid import view

_HINT = {"actor": "round", "person": "round", "store": "cylinder", "external": "external"}


def _mx(cells: str) -> str:
    return ('<mxfile><diagram name="x"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
            f"{cells}</root></mxGraphModel></diagram></mxfile>")


def _vertex(cid, label, style, box, parent="1", zid=None):
    x, y, w, h = box
    extra = f' zavisha_id="{zid}"' if zid else ""
    return (f'<object id="{cid}" label="{label}"{extra}><mxCell style="{style}" vertex="1" parent="{parent}">'
            f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell></object>')


@pytest.mark.parametrize("audience", ["tech", "business"])
def test_round_trip_of_written_file(audience):
    d = sample()
    v = view(d, audience)
    got = read_drawio(to_drawio(d, audience))
    assert got.has_ids is True
    assert got.source_format == "drawio"
    nodes = {n.zid: n for n in got.nodes}
    assert set(nodes) == {n.id for n in v.nodes}
    for n in v.nodes:
        assert nodes[n.id].label == (n.name or n.id)
        assert nodes[n.id].kind_hint == _HINT.get(n.kind, "rect")
        assert nodes[n.id].group == (n.group or None)
        assert nodes[n.id].box is not None
    groups = {g.zid: g for g in got.groups}
    assert set(groups) == {g.id for g in v.groups}
    for g in v.groups:
        assert groups[g.id].label == (g.name or g.id)
        assert groups[g.id].dashed == (g.kind == "boundary")
        assert groups[g.id].parent == (g.parent or None)
        assert groups[g.id].box is not None
    edges = got.edges
    assert [e.zid for e in edges] == [e.zid for e in edge_geometry(d, audience)]
    assert {(e.src, e.dst) for e in edges} == {(e.src, e.dst) for e in v.edges}
    assert all(isinstance(e.points, tuple) for e in edges)
    by_zid = {e.zid: e for e in edges}
    if audience == "business":
        assert by_zid["c->x"].label == "out: pseudonymised data"
    assert by_zid["a->b"].label == ("send" if audience == "business" else "send \u00b7 text")


def test_reads_compressed_and_html_labels():
    inner = ('<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
             '<UserObject id="n-web" label="Web&amp;nbsp;shop&lt;br&gt;EU" zavisha_id="web">'
             '<mxCell style="rounded=1;html=1;" vertex="1" parent="1">'
             '<mxGeometry x="10" y="20" width="160" height="60" as="geometry"/></mxCell></UserObject>'
             "</root></mxGraphModel>")
    raw = zlib.compressobj(wbits=-15)
    packed = raw.compress(urllib.parse.quote(inner, safe="").encode()) + raw.flush()
    text = f'<mxfile><diagram name="x">{base64.b64encode(packed).decode()}</diagram></mxfile>'
    got = read_drawio(text)
    assert got.source_format == "drawio-compressed"
    assert [(n.zid, n.label, n.box) for n in got.nodes] == [("web", "Web shop EU", (10.0, 20.0, 160.0, 60.0))]


def test_parent_container_membership():
    xml = _mx(_vertex("g-boundary", "Zone", "container=1;dashed=1;fillColor=none;", (100, 50, 400, 300), zid="boundary")
              + _vertex("n-a", "A", "rounded=1;", (20, 30, 160, 60), parent="g-boundary", zid="a"))
    got = read_drawio(xml)
    (n,) = got.nodes
    assert n.group == "boundary" and n.box == (120.0, 80.0, 160.0, 60.0)
    (g,) = got.groups
    assert g.zid == "boundary" and g.dashed is True and g.parent is None and g.box == (100.0, 50.0, 400.0, 300.0)


def test_hand_drawn_group_rules():
    xml = _mx(
        _vertex("c1", "Box", "container=1;", (0, 0, 300, 200))
        + _vertex("inside", "In", "rounded=1;", (20, 40, 100, 40))
        + _vertex("d1", "Zone", "dashed=1;fillColor=none;", (400, 0, 300, 200))
        + _vertex("inside2", "In2", "rounded=1;", (420, 40, 100, 40))
        + _vertex("lonely", "Lonely", "dashed=1;fillColor=none;", (0, 400, 100, 40))
        + _vertex("far", "Far", "rounded=1;", (800, 800, 100, 40)))
    got = read_drawio(xml)
    assert got.has_ids is False
    groups = {g.label: g for g in got.groups}
    assert set(groups) == {"Box", "Zone"}
    assert groups["Box"].dashed is False and groups["Zone"].dashed is True
    assert groups["Box"].zid is None
    nodes = {n.label: n for n in got.nodes}
    assert set(nodes) == {"In", "In2", "Lonely", "Far"}
    assert nodes["In"].group == "cell:c1" and nodes["In2"].group == "cell:d1" and nodes["Far"].group is None
    assert nodes["Lonely"].group is None


def test_nested_groups_and_edge_keys():
    xml = _mx(
        _vertex("o", "Outer", "container=1;", (0, 0, 600, 400))
        + _vertex("i", "Inner", "container=1;", (50, 50, 300, 200))
        + _vertex("a", "A", "rounded=1;", (60, 70, 100, 40))
        + _vertex("b", "B", "shape=cylinder3;", (700, 70, 100, 40))
        + '<mxCell id="e1" value="x" style="html=1;" edge="1" parent="1" source="a" target="b">'
          '<mxGeometry relative="1" as="geometry"><Array as="points"><mxPoint x="5" y="6"/></Array></mxGeometry>'
          "</mxCell>")
    got = read_drawio(xml)
    groups = {g.label: g for g in got.groups}
    assert groups["Inner"].parent == "cell:o" and groups["Outer"].parent is None
    nodes = {n.label: n for n in got.nodes}
    assert nodes["A"].group == "cell:i" and nodes["B"].group is None and nodes["B"].kind_hint == "cylinder"
    (e,) = got.edges
    assert (e.src, e.dst, e.label, e.points, e.zid) == ("cell:a", "cell:b", "x", ((5.0, 6.0),), None)


@pytest.mark.parametrize("text", ["not xml at all", "<html/>", "<mxfile></mxfile>",
                                  '<mxfile><diagram>@@@@</diagram></mxfile>'])
def test_not_an_mxfile(text):
    with pytest.raises(ValueError):
        read_drawio(text)


def test_duplicate_zavisha_id_reads_as_new():
    xml = _mx(
        _vertex("n-a", "A", "rounded=1;", (0, 0, 100, 40), zid="a")
        + _vertex("n-b", "B", "rounded=1;", (200, 0, 100, 40), zid="b")
        + _vertex("copy", "A copy", "rounded=1;", (0, 100, 100, 40), zid="a")
        + '<object id="e-1" label="x" zavisha_id="a-&gt;b"><mxCell edge="1" parent="1" source="n-a" target="n-b">'
          '<mxGeometry relative="1" as="geometry"/></mxCell></object>'
        + '<object id="e-2" label="y" zavisha_id="a-&gt;b"><mxCell edge="1" parent="1" source="copy" target="n-b">'
          '<mxGeometry relative="1" as="geometry"/></mxCell></object>')
    got = read_drawio(xml)
    assert got.has_ids is True
    assert [(n.zid, key(n)) for n in got.nodes] == [("a", "a"), ("b", "b"), (None, "cell:copy")]
    assert [(e.zid, e.src, e.dst) for e in got.edges] == [("a->b", "a", "b"), (None, "cell:copy", "b")]


# --- Mermaid reader ---------------------------------------------------------------------------------

from test_diagram_drawio import d as _d, e as _e, g as _g, n as _n  # noqa: E402
from zavisha_core.diagram_import import read_mermaid  # noqa: E402
from zavisha_core.diagram_mermaid import to_mermaid  # noqa: E402


@pytest.mark.parametrize("audience", ["tech", "business"])
def test_mermaid_round_trip(audience):
    d = sample()
    v = view(d, audience)
    got = read_mermaid(to_mermaid(d, audience))
    assert got.has_ids is True and got.source_format == "mmd"
    nodes = {n.zid: n for n in got.nodes}
    assert set(nodes) == {n.id for n in v.nodes}
    for n in v.nodes:
        assert nodes[n.id].label == (n.name or n.id)
        assert nodes[n.id].kind_hint == _HINT.get(n.kind, "rect")
        assert nodes[n.id].group == (n.group or None)
        assert nodes[n.id].box is None
    groups = {g.zid: g for g in got.groups}
    assert set(groups) == {g.id for g in v.groups}
    for g in v.groups:
        assert groups[g.id].label == (g.name or g.id)
        assert groups[g.id].dashed == (g.kind == "boundary")
        assert groups[g.id].parent == (g.parent or None)
    assert [e.zid for e in got.edges] == [e.zid for e in edge_geometry(d, audience)]
    assert all(e.points == () for e in got.edges)
    by_zid = {e.zid: e for e in got.edges}
    if audience == "business":
        assert by_zid["c->x"].label == "out: pseudonymised data"
    assert by_zid["a->b"].label == ("send" if audience == "business" else "send \u00b7 text")
    assert by_zid["b->c"].label == "" and by_zid["b->c#2"].label == "again"


def test_mermaid_round_trip_escapes_and_reserved_ids():
    d = _d([_n("end", "process", name='Say "hi" <b> | #35; & more'), _n("style", "store")], [_e("end", "style")], [])
    got = read_mermaid(to_mermaid(d, "tech"))
    assert [n.zid for n in got.nodes] == ["end", "style"]
    assert got.nodes[0].label == 'Say "hi" <b> | #35; & more'
    assert got.edges[0].zid == "end->style" and (got.edges[0].src, got.edges[0].dst) == ("end", "style")


def test_mermaid_flowchart_basics():
    text = """%% a comment
flowchart TD
  A --> B
  A -- text --> C
  A -.-> D
  A ==> E
  B -->|"quoted"| F
  C -->|bare| G[Seven]
  classDef k stroke-width:1px
  class A,B k
  style A fill:#fff
  linkStyle 0 stroke:red
  subgraph S [Sub]
    direction LR
    H(["Round"])
  end
  H --> I[("Db")]
"""
    got = read_mermaid(text)
    assert got.has_ids is False and got.source_format == "mmd"
    assert [n.zid for n in got.nodes] == ["A", "B", "C", "D", "E", "F", "G", "H", "I"]
    by = {n.zid: n for n in got.nodes}
    assert by["A"].label == "A" and by["G"].label == "Seven"
    assert by["H"].kind_hint == "round" and by["I"].kind_hint == "cylinder" and by["H"].group == "S"
    assert by["I"].group is None
    assert [(g.zid, g.label, g.dashed) for g in got.groups] == [("S", "Sub", False)]
    assert [(e.src, e.dst, e.label) for e in got.edges] == [
        ("A", "B", ""), ("A", "C", "text"), ("A", "D", ""), ("A", "E", ""), ("B", "F", "quoted"),
        ("C", "G", "bare"), ("H", "I", "")]
    assert [e.zid for e in got.edges][:2] == ["A->B", "A->C"]


def test_mermaid_chain_and_repeated_edges():
    got = read_mermaid("graph LR\n  a --> b --> c\n  a --> b\n")
    assert [e.zid for e in got.edges] == ["a->b", "b->c", "a->b#2"]


def test_mermaid_dashed_nested_subgraphs():
    text = "flowchart LR\n  subgraph o[\"Out\"]\n    subgraph i[\"In\"]\n      x\n    end\n  end\n  style o stroke-dasharray: 5 5\n"
    got = read_mermaid(text)
    groups = {g.zid: g for g in got.groups}
    assert groups["o"].dashed and not groups["i"].dashed and groups["i"].parent == "o"
    assert got.nodes[0].group == "i"


@pytest.mark.parametrize("text, needle", [("flowchart LR\n  A -->\n", "line 2"),
                                          ("flowchart LR\n  A --> B\n  ???\n", "line 3"),
                                          ("flowchart LR\n  end\n", "line 2"),
                                          ("flowchart LR\n  subgraph s\n  A\n", "subgraph")])
def test_mermaid_unreadable_line(text, needle):
    with pytest.raises(ValueError, match=needle):
        read_mermaid(text)


def test_mermaid_only_flowchart():
    with pytest.raises(ValueError, match="only flowchart is read"):
        read_mermaid("sequenceDiagram\n  A->>B: hi\n")


def test_mermaid_hyphenated_ids():
    d = _d([_n("api-gw", "process"), _n("db-1", "store", group="s-1")], [_e("api-gw", "db-1")], [_g("s-1")])
    got = read_mermaid(to_mermaid(d, "tech"))
    assert [n.zid for n in got.nodes] == ["api-gw", "db-1"] and got.nodes[1].group == "s-1"
    assert got.edges[0].zid == "api-gw->db-1"
    hand = read_mermaid("flowchart LR\n  a-b --> c\n  A-->B\n  X --- Y\n")
    assert [(e.src, e.dst) for e in hand.edges] == [("a-b", "c"), ("A", "B"), ("X", "Y")]
