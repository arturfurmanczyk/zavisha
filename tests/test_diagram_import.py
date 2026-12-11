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


# --- The difference ---------------------------------------------------------------------------------

from zavisha_core.diagram_checks import _ID  # noqa: E402
from zavisha_core.diagram_import import Change, describe, diff_view, parse_edge_label  # noqa: E402
from zavisha_core.diagram_model import Diagram, Edge, Group, Node  # noqa: E402


def shop(extra_nodes=()):
    """user (outside) -> app (core, inside the zone boundary) -> db (zone); a tech job t -> db."""
    return _d([_n("user", "actor", name="User"), _n("app", "process", name="Shop app", group="core"),
               _n("db", "store", name="Orders DB", group="zone"), _n("t", "process", name="Tech job", group="core",
                                                                       audience="tech"), *extra_nodes],
              [_e("user", "app", "send", "text", "none"), _e("app", "db", "save"), _e("t", "db", "sync", audience="tech")],
              [_g("zone", "boundary", name="Zone"), _g("core", "group", "zone", name="Core")])


class _File:
    """A written `.drawio` edited the way draw.io would: labels, boxes, deleted and hand-drawn cells."""

    def __init__(self, d, audience):
        self.top = ET.fromstring(to_drawio(d, audience))
        self.root = self.top.find("diagram/mxGraphModel/root")

    def obj(self, zid):
        return next(el for el in self.root if el.get("zavisha_id") == zid)

    def label(self, zid, text):
        self.obj(zid).set("label", text)

    def box(self, zid):
        gm = self.obj(zid).find("mxCell/mxGeometry")
        return tuple(float(gm.get(k)) for k in ("x", "y", "width", "height"))

    def move_to_centre_of(self, zid, group_zid):
        gx, gy, gw, gh = self.box(group_zid)
        gm = self.obj(zid).find("mxCell/mxGeometry")
        w, h = float(gm.get("width")), float(gm.get("height"))
        gm.set("x", str(gx + gw / 2 - w / 2))
        gm.set("y", str(gy + gh / 2 - h / 2))

    def shift_all(self, dx):
        for gm in self.root.iter("mxGeometry"):
            if gm.get("x") is not None:
                gm.set("x", str(float(gm.get("x")) + dx))

    def delete(self, zid):
        self.root.remove(self.obj(zid))

    def target(self, zid, cell):
        self.obj(zid).find("mxCell").set("target", cell)

    def vertex(self, cid, label, style, box):
        self.root.append(ET.fromstring(_vertex(cid, label, style, box)))

    def edge(self, cid, src, dst, label=""):
        self.root.append(ET.fromstring(f'<mxCell id="{cid}" value="{label}" edge="1" parent="1" source="{src}" '
                                       f'target="{dst}"><mxGeometry relative="1" as="geometry"/></mxCell>'))

    def read(self):
        return read_drawio(ET.tostring(self.top, encoding="unicode"))


def by(diff, action, element):
    return [c for c in diff.changes if c.action == action and c.element == element]


@pytest.mark.parametrize("audience", ["tech", "business"])
def test_no_change_is_layout_only(audience):
    d = shop()
    f = _File(d, audience)
    f.shift_all(37)
    diff = diff_view(d, audience, f.read())
    assert diff == diff_view(d, audience, f.read())
    assert (diff.audience, diff.matching, diff.changes, diff.layout_only) == (audience, "ids", (), True)
    assert describe(diff) == ["layout only: no change to the tables"]
    mm = diff_view(d, audience, read_mermaid(to_mermaid(d, audience)))
    assert mm.layout_only and mm.matching == "ids"


def test_rename_move_add_remove():
    d = shop()
    f = _File(d, "tech")
    f.label("app", "Web app")
    f.move_to_centre_of("db", "core")
    f.vertex("hand1", "Web shop", "rounded=0;fillColor=#f5f5f5;", (2000, 2000, 120, 60))
    f.delete("app->db")
    diff = diff_view(d, "tech", f.read())
    assert diff.matching == "ids" and diff.layout_only is False
    (rename,) = by(diff, "rename", "node")
    assert rename.key == "app" and rename.row.name == "Web app" and rename.row.group == "core"
    (move,) = by(diff, "move", "node")
    assert move.key == "db" and move.row.group == "core" and move.row.name == "Orders DB"
    (add,) = by(diff, "add", "node")
    assert add.key == "web-shop"
    assert add.row == Node("web-shop", "external", "Web shop", "", "tech", "", 0)
    assert "kind guessed" not in add.detail
    (remove,) = by(diff, "remove", "edge")
    assert remove.key == "app->db" and remove.row is None
    assert len(diff.changes) == 4
    lines = describe(diff)
    assert lines[0] == "4 change(s) (matched by ids)"
    assert 'rename node app: "Shop app" \u2192 "Web app"' in lines
    assert "move node db: zone \u2192 core" in lines
    assert 'add node web-shop "Web shop" (external)' in lines
    assert "remove edge app->db" in lines
    assert lines[1:] == [c.detail for c in diff.changes]


def test_rename_and_move_of_one_node_give_two_changes_with_the_final_row():
    d = shop()
    f = _File(d, "tech")
    f.label("db", "Order store")
    f.move_to_centre_of("db", "core")
    diff = diff_view(d, "tech", f.read())
    assert [(c.action, c.key) for c in diff.changes] == [("rename", "db"), ("move", "db")]
    final = Node("db", "store", "Order store", "core", "all", "", d.nodes[2].line)
    assert all(c.row == final for c in diff.changes)


def test_removed_node_and_group():
    d = shop()
    f = _File(d, "tech")
    for zid in ("user->app", "user"):
        f.delete(zid)
    diff = diff_view(d, "tech", f.read())
    assert [(c.action, c.element, c.key) for c in diff.changes] == [("remove", "node", "user"),
                                                                     ("remove", "edge", "user->app")]
    m = read_mermaid(to_mermaid(d, "tech").replace('  subgraph core["Core"]\n', "").replace("    end\n", "", 1))
    got = diff_view(d, "tech", m)
    assert [(c.action, c.element, c.key) for c in got.changes] == [
        ("remove", "group", "core"), ("move", "node", "app"), ("move", "node", "t")]
    assert by(got, "move", "node")[0].row.group == "zone"


@pytest.mark.parametrize("text, audience, crossing, want", [
    ("orders \u00b7 order data (personal)", "tech", False, ("orders", "order data", "personal")),
    ("orders \u00b7 order data", "tech", False, ("orders", "order data", None)),
    ("orders (pseudonymised)", "tech", False, ("orders", None, "pseudonymised")),
    ("send (async)", "tech", False, ("send (async)", None, None)),
    ("orders", "tech", False, ("orders", None, None)),
    ("(personal)", "tech", False, ("", None, "personal")),
    ("  orders   \u00b7  order data ", "tech", False, ("orders", "order data", None)),
    ("orders: order data", "business", True, ("orders", "order data", None)),
    ("orders", "business", True, ("orders", None, None)),
    ("orders: order data", "business", False, ("orders: order data", None, None)),
    ("orders \u00b7 x (personal)", "business", False, ("orders \u00b7 x (personal)", None, None)),
])
def test_parse_edge_label(text, audience, crossing, want):
    assert parse_edge_label(text, audience, crossing) == want


def test_edge_relabel_parsed():
    d = shop()
    f = _File(d, "tech")
    f.label("user->app", "orders \u00b7 order data (personal)")
    diff = diff_view(d, "tech", f.read())
    (c,) = diff.changes
    assert (c.action, c.element, c.key) == ("relabel", "edge", "user->app")
    assert c.row == Edge("user", "app", "orders", "order data", "personal", "all", "", d.edges[0].line)
    assert c.detail == 'relabel edge user->app: "send \u00b7 text (none)" \u2192 "orders \u00b7 order data (personal)"'
    f = _File(d, "business")
    assert f.obj("user->app").get("label") == "send: text"  # crossing the zone boundary
    f.label("user->app", "orders: order data")
    (c,) = diff_view(d, "business", f.read()).changes
    assert c.row == Edge("user", "app", "orders", "order data", "none", "all", "", d.edges[0].line)
    f = _File(d, "business")
    f.label("user->app", "orders")  # the data part left out keeps the Data column
    (c,) = diff_view(d, "business", f.read()).changes
    assert (c.row.label, c.row.data, c.row.personal) == ("orders", "text", "none")


def test_reconnected_edge():
    d = shop()
    f = _File(d, "tech")
    f.target("app->db", "n-user")
    diff = diff_view(d, "tech", f.read())
    (c,) = diff.changes
    assert (c.action, c.element, c.key) == ("reconnect", "edge", "app->db")
    assert c.row == Edge("app", "user", "save", "", "", "all", "", d.edges[1].line)
    assert c.detail == "reconnect edge app->db \u2192 app->user"


def test_business_import_keeps_tech_rows():
    d = shop()
    f = _File(d, "business")
    assert "t" not in {n.zid for n in f.read().nodes}
    assert diff_view(d, "business", f.read()).layout_only
    f.label("app", "Web app")
    f.vertex("hand1", "Web shop", "fillColor=#f5f5f5;", (2000, 2000, 120, 60))
    f.edge("hand2", "hand1", "n-app", "browse")
    diff = diff_view(d, "business", f.read())
    assert [(c.action, c.element, c.key) for c in diff.changes] == [
        ("rename", "node", "app"), ("add", "node", "web-shop"), ("add", "edge", "web-shop->app")]
    assert diff.changes[1].row.audience == "" and diff.changes[2].row.audience == ""
    assert diff.changes[2].row == Edge("web-shop", "app", "browse", "", "", "", "", 0)


def test_business_remove_of_a_row_holding_tech_rows_is_not_applied():
    d = shop()
    f = _File(d, "business")
    f.delete("app->db")
    f.delete("db")  # the tech edge t->db still ends at db
    diff = diff_view(d, "business", f.read())
    assert [(c.action, c.element, c.key) for c in diff.changes] == [("ambiguous", "node", "db"),
                                                                     ("remove", "edge", "app->db")]
    assert diff.changes[0].row is None and "tech" in diff.changes[0].detail
    assert describe(diff)[0] == "1 change(s) (matched by ids); 1 not applied"


def test_name_matching_and_ambiguous():
    d = _d([_n("user", "actor", name="User"), _n("app", name="Same"), _n("db", "store", name="Same"),
            _n("old", name="Old")],
           [_e("user", "app", "go"), _e("app", "db"), _e("user", "old", "x")])
    hand = read_mermaid('flowchart LR\n  x(["User"]) --> y["Same"]\n  z["Same"]\n  x -->|"new"| w["New one"]\n')
    assert hand.has_ids is False
    diff = diff_view(d, "tech", hand)
    assert diff.matching == "names"
    assert [(c.action, c.element, c.key) for c in diff.changes] == [
        ("remove", "node", "old"), ("add", "node", "new-one"), ("ambiguous", "node", "Same"),
        ("remove", "edge", "user->old"), ("add", "edge", "user->new-one")]
    amb = diff.changes[2]
    assert amb.row is None and "not matched" in amb.detail
    assert diff.changes[1].row.kind == "process" and "kind guessed" in diff.changes[1].detail
    assert diff.changes[4].row.label == "new"
    assert describe(diff)[0] == "4 change(s) (matched by names); 1 not applied"


def test_name_matching_drawio_without_ids_moves_and_relabels():
    d = shop()
    xml = _mx(_vertex("a", "User", "arcSize=50;", (0, 0, 80, 40))
              + _vertex("z", "Zone", "container=1;dashed=1;fillColor=none;", (200, 0, 600, 400))
              + _vertex("b", "Shop app", "rounded=1;", (220, 50, 100, 40))
              + _vertex("c", "Orders DB", "shape=cylinder3;", (500, 50, 100, 40))
              + '<mxCell id="e1" value="send: other" edge="1" parent="1" source="a" target="b">'
                '<mxGeometry relative="1" as="geometry"/></mxCell>'
              + '<mxCell id="e2" value="save" edge="1" parent="1" source="b" target="c">'
                '<mxGeometry relative="1" as="geometry"/></mxCell>')
    diff = diff_view(d, "business", read_drawio(xml))
    assert diff.matching == "names"
    assert [(c.action, c.element, c.key) for c in diff.changes] == [
        ("ambiguous", "group", "core"), ("move", "node", "app"), ("relabel", "edge", "user->app")]
    assert by(diff, "move", "node")[0].row.group == "zone"
    assert by(diff, "relabel", "edge")[0].row.data == "other"


def test_new_group_with_members_comes_first():
    d = shop()
    f = _File(d, "tech")
    f.vertex("pay", "Payments", "container=1;", (3000, 0, 400, 300))
    f.vertex("gw", "Gateway", "rounded=0;", (3050, 50, 100, 40))
    f.vertex("vault", "Vault", "shape=cylinder3;", (3050, 150, 100, 40))
    f.edge("pe", "n-app", "gw", "pay \u00b7 card data (personal)")
    diff = diff_view(d, "tech", f.read())
    assert [(c.action, c.element, c.key) for c in diff.changes] == [
        ("add", "group", "payments"), ("add", "node", "gateway"), ("add", "node", "vault"), ("add", "edge", "app->gateway")]
    assert diff.changes[0].row == Group("payments", "Payments", "group", "", "", 0)
    assert diff.changes[1].row == Node("gateway", "process", "Gateway", "payments", "tech", "", 0)
    assert diff.changes[3].row == Edge("app", "gateway", "pay", "card data", "personal", "tech", "", 0)
    assert diff.changes[0].detail == 'add group payments "Payments" (group)'
    assert diff.changes[1].detail == 'add node gateway "Gateway" (process, kind guessed) in payments'
    ctx = Diagram("context", list(d.nodes), list(d.edges), list(d.groups), d.path)
    got = {c.key: c for c in diff_view(ctx, "tech", f.read()).changes}
    assert got["vault"].row.kind == "system" and "kind guessed" in got["vault"].detail


def test_new_ids_unique_and_valid():
    d = shop(extra_nodes=[_n("web-shop", name="Web shop")])
    f = _File(d, "tech")
    for i, label in enumerate(["\u0179r\u00f3d\u0142a", "2nd store", "Web shop", "\u0141\u00f3d\u017a", "!!!"]):
        f.vertex(f"h{i}", label, "rounded=1;", (3000, 100 * i, 100, 40))
    f.vertex("zz", "1st zone", "container=1;dashed=1;fillColor=none;", (5000, 0, 400, 300))
    diff = diff_view(d, "tech", f.read())
    ids = [c.key for c in diff.changes if c.action == "add"]
    assert ids == ["g-1st-zone", "zrodla", "n-2nd-store", "web-shop-2", "lodz", "node"]
    assert diff.changes[0].row.kind == "boundary"
    assert all(_ID.match(i) for i in ids)


def test_mermaid_with_ids_rename_and_new_edge():
    d = shop()
    text = to_mermaid(d, "tech").replace('app["Shop app"]', 'app["Web app"]') + "  db -->|\"report\"| user\n"
    diff = diff_view(d, "tech", read_mermaid(text))
    assert [(c.action, c.element, c.key) for c in diff.changes] == [("rename", "node", "app"),
                                                                     ("add", "edge", "db->user")]
    assert diff.changes[1].row == Edge("db", "user", "report", "", "", "tech", "", 0)


def test_edge_left_after_its_node_was_deleted_is_removed():
    d = shop()
    f = _File(d, "tech")
    f.delete("user")  # draw.io may keep the arrow, now loose at one end
    diff = diff_view(d, "tech", f.read())
    assert [(c.action, c.element, c.key) for c in diff.changes] == [("remove", "node", "user"),
                                                                     ("remove", "edge", "user->app")]


def test_new_edge_to_a_group_is_not_applied():
    d = shop()
    f = _File(d, "tech")
    f.edge("x1", "n-user", "g-zone", "into")
    diff = diff_view(d, "tech", f.read())
    (c,) = diff.changes
    assert (c.action, c.element, c.row) == ("ambiguous", "edge", None)
    assert describe(diff)[0] == "0 change(s) (matched by ids); 1 not applied"


def test_group_kept_while_a_held_node_still_refers_to_it():
    d = _d([_n("a", name="A", group="g"), _n("b", name="B"), _n("t", name="T", audience="tech")],
           [_e("a", "b"), _e("t", "a", audience="tech")], [_g("g", name="G")])
    f = _File(d, "business")
    for zid in ("a->b", "a", "g"):
        f.delete(zid)
    diff = diff_view(d, "business", f.read())
    assert [(c.action, c.element, c.key) for c in diff.changes] == [
        ("ambiguous", "group", "g"), ("ambiguous", "node", "a"), ("remove", "edge", "a->b")]
    assert diff.changes[0].detail == "not removed: group g still holds node a, which is kept"


def test_group_kept_up_the_chain_for_an_ambiguous_node():
    d = _d([_n("x", name="Same", group="inner"), _n("y", name="Same"), _n("z", name="Z", group="outer")],
           [_e("x", "y"), _e("z", "y")], [_g("outer", name="Outer"), _g("inner", parent="outer", name="Inner")])
    hand = read_mermaid('flowchart LR\n  p["Same"] --> q["Same"]\n')
    diff = diff_view(d, "tech", hand)
    assert diff.matching == "names"
    assert [(c.action, c.element, c.key) for c in diff.changes] == [
        ("ambiguous", "group", "outer"), ("ambiguous", "group", "inner"), ("ambiguous", "node", "z"),
        ("ambiguous", "node", "Same")]
    assert diff.changes[1].detail == "not removed: group inner still holds node x, which is kept"
    assert diff.changes[2].detail == "not removed: node z still has edge z->y, which is kept"
    assert diff.changes[0].detail == "not removed: group outer still holds node z, which is kept"
    d2 = _d([_n("x", name="Same", group="inner"), _n("y", name="Same")], [_e("x", "y")],
            [_g("outer", name="Outer"), _g("inner", parent="outer", name="Inner")])
    (c,) = [c for c in diff_view(d2, "tech", hand).changes if c.key == "outer"]
    assert c.detail == "not removed: group outer still holds group inner, which is kept"


def test_view_edge_rows_skip_tech_only_parallel_edge():
    from zavisha_core.diagram_import import view_edge_rows
    tech = Edge("a", "b", "secret", "", "", "tech", "S", 11)
    shown = Edge("a", "b", "public", "", "", "all", "S", 12)
    d = _d([_n("a"), _n("b")], [tech, shown])
    assert view_edge_rows(d, "business") == {"a->b": shown}
    assert view_edge_rows(d, "tech") == {"a->b": tech, "a->b#2": shown}
    assert view_edge_rows(d, "business")["a->b"].line == 12
