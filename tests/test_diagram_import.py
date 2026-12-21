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


# --- Applying a difference ---------------------------------------------------------------------------

from datetime import date as _date  # noqa: E402
from pathlib import Path as _Path  # noqa: E402

from zavisha_core import diagram_apply as di  # noqa: E402  (the writer: apply_difference and what it calls)
from zavisha_core.diagram_import import (EDITS_FILE, Difference, apply_difference, reopen_note,  # noqa: E402
                                         write_tables)
from zavisha_core.diagram_model import parse_diagram  # noqa: E402
from zavisha_core.results import CheckStatus  # noqa: E402

TEMPLATES = _Path(__file__).resolve().parents[1] / "plugins" / "diagram" / "templates" / "diagram"
DAY = _date(2026, 12, 11)
EDITS_FRONT = ('---\nlayer: domain\nversion: "0.1"\ndate: {date}\nowner: TBD\nreview_by: {review}\nstatus: draft\n'
               "ai_generated: true\nsources: []\nartifact: diagram-edits\ninputs: []\n---\n\n")
EDITS_HEAD = ("# Diagram edits\n\nChanges made by hand in diagram files and applied with /diagram:import; By is a "
              "role, never a person's name.\n\n| Id | Date | File | Change | By |\n|----|------|------|--------|----|\n")

OWNER_MD = """---
layer: domain
version: {version}
date: 2026-12-01
owner: Analyst
review_by: 2027-06-01
status: {status}
ai_generated: true
sources: []
artifact: diagram
diagram_type: data-flow
inputs: []
verified_by: "Reviewer/2026-12-02"
---

# Pipeline

Prose stays as it is. | not a table

<!-- section: nodes -->
## Nodes

| Id | Kind | Name | Group | Audience | Source |
|----|------|------|-------|----------|--------|
| SRC | store | Źródła: dysk, poczta, notatki | B1 |  | INT-001 |
|CONV|process|  Konwersja do tekstu  |B1|   |`INT-001`|
| DET | process | Wykrywanie | G1 |  | ASSUMPTION |
| RISK | process | Ocena ryzyka pliku | G1 |  | ASSUMPTION |
| PSE | process | Zamiana na pseudonimy | G1 |  | ASSUMPTION |
| QUAR | actor | Kwarantanna | B1 |  | ASSUMPTION |
| MAP | store | Mapa pseudonimów | B1 |  | ASSUMPTION |
| KB | store | Mapa wiedzy | B1 |  | ASSUMPTION |
| ANS | process | Odpowiedź | B1 |  | ASSUMPTION |
| LLM | external | Model językowy |  |  | ASSUMPTION |

Text between tables.

<!-- section: edges -->
## Edges

| From | To | Label | Data | Personal | Audience | Source |
|------|----|-------|------|----------|----------|--------|
| SRC | CONV | pliki |  |  |  | ASSUMPTION |
| CONV | DET | tekst |  |  |  | ASSUMPTION |
| DET | RISK |  |  |  |  | ASSUMPTION |
| RISK | PSE |  |  |  |  | ASSUMPTION |
| RISK | QUAR | ryzykowne |  |  |  | ASSUMPTION |
| PSE | MAP | pary |  |  |  | ASSUMPTION |
| PSE | LLM | zapytanie | tekst po pseudonimizacji | pseudonymised |  | ASSUMPTION |
| LLM | KB | wynik | karty, wektory | pseudonymised |  | ASSUMPTION |
| KB | ANS |  |  |  |  | ASSUMPTION |
| MAP | ANS | dane do wstawienia |  |  |  | ASSUMPTION |

<!-- section: groups -->
## Groups

| Id | Name | Kind | Parent | Source |
|----|------|------|--------|--------|
| B1 | Serwer | boundary |  | ASSUMPTION |
| G1 | Brama | group | B1 | ASSUMPTION |

<!-- section: diagram -->
## Diagram

_Not rendered yet._

<!-- section: open-questions -->
## Open questions

| ID | Question | Owner | Status |
|----|----------|-------|--------|
"""


def _owner_project(tmp_path, status="draft", version='"0.1"'):
    root = tmp_path / "p"
    (root / "knowledge" / "diagrams").mkdir(parents=True)
    (root / "knowledge" / "index.md").write_bytes(
        b"# Knowledge index\n\n| File | Layer | What it holds | Owner |\n|------|-------|---------------|-------|\n"
        b"| diagrams/pipeline.md | domain | diagram (analysis artifact) | TBD |\n")
    path = root / "knowledge" / "diagrams" / "pipeline.md"
    path.write_bytes(OWNER_MD.format(status=status, version=version).encode("utf-8"))
    return root, path


def _tables(path):
    d, problems = parse_diagram(path, "data-flow")
    assert problems == []
    return d


def _apply(root, path, diff, by="user"):
    return apply_difference(path, root, diff, "diagrams/pipeline.tech.drawio", by, DAY, TEMPLATES)


def _edited_owner(path):
    """Rename CONV, remove edge KB->ANS, add a store and an edge from KB to it."""
    d = _tables(path)
    f = _File(d, "tech")
    f.label("CONV", "Konwersja")
    f.delete("KB->ANS")
    f.vertex("hand1", "Archiwum", "shape=cylinder3;", (3000, 3000, 120, 60))
    f.edge("hand2", f.obj("KB").get("id"), "hand1")
    return diff_view(d, "tech", f.read())


def _want_after_edit(before):
    return (before
            .replace("|CONV|process|  Konwersja do tekstu  |B1|   |`INT-001`|\n",
                     "|CONV|process| Konwersja |B1|   |`INT-001`|\n")
            .replace("| KB | ANS |  |  |  |  | ASSUMPTION |\n", "")
            .replace("| LLM | external | Model językowy |  |  | ASSUMPTION |\n",
                     "| LLM | external | Model językowy |  |  | ASSUMPTION |\n"
                     "| archiwum | store | Archiwum |  | tech | EDIT-001 |\n")
            .replace("| MAP | ANS | dane do wstawienia |  |  |  | ASSUMPTION |\n",
                     "| MAP | ANS | dane do wstawienia |  |  |  | ASSUMPTION |\n"
                     "| KB | archiwum |  |  |  | tech | EDIT-002 |\n"))


def test_apply_writes_rows_and_register(tmp_path):
    root, path = _owner_project(tmp_path)
    before = path.read_bytes().decode("utf-8")
    diff = _edited_owner(path)
    assert [(c.action, c.element) for c in diff.changes] == [("rename", "node"), ("add", "node"),
                                                             ("remove", "edge"), ("add", "edge")]
    results = _apply(root, path, diff)
    assert [(r.check_id, r.status) for r in results] == [("diagram.import", CheckStatus.PASSED)]
    assert results[0].message == "4 change(s) applied"
    want = _want_after_edit(before)
    assert path.read_bytes().decode("utf-8") == want
    edits = (root / EDITS_FILE).read_bytes().decode("utf-8")
    assert edits == EDITS_FRONT.format(date="2026-12-11", review="2027-06-09") + EDITS_HEAD + (
        '| EDIT-001 | 2026-12-11 | diagrams/pipeline.tech.drawio | add node archiwum "Archiwum" (store) | user |\n'
        "| EDIT-002 | 2026-12-11 | diagrams/pipeline.tech.drawio | add edge KB->archiwum | user |\n"
        f"| EDIT-003 | 2026-12-11 | diagrams/pipeline.tech.drawio | {diff.changes[0].detail} | user |\n"
        f"| EDIT-004 | 2026-12-11 | diagrams/pipeline.tech.drawio | {diff.changes[2].detail} | user |\n")
    assert diff.changes[0].detail.startswith("rename node CONV") and diff.changes[2].detail.startswith("remove edge")
    assert "diagrams/edits.md" in (root / "knowledge" / "index.md").read_text(encoding="utf-8")
    d = _tables(path)
    assert {n.id: n for n in d.nodes}["CONV"].source == "INT-001"  # the Source of a renamed row stays
    assert diff_view(d, "tech", read_drawio(to_drawio(d, "tech"))).layout_only


def test_apply_continues_edit_numbering(tmp_path):
    root, path = _owner_project(tmp_path)
    old = EDITS_HEAD + "| EDIT-003 | 2026-12-01 | a.drawio | add node a | user |\n" \
                       "| EDIT-007 | 2026-12-02 | b.drawio | add node b | analyst |\n"
    (root / EDITS_FILE).write_bytes(old.encode("utf-8"))
    d = _tables(path)
    f = _File(d, "tech")
    f.vertex("hand1", "Archiwum", "shape=cylinder3;", (3000, 3000, 120, 60))
    results = _apply(root, path, diff_view(d, "tech", f.read()))
    assert results[0].status is CheckStatus.PASSED
    edits = (root / EDITS_FILE).read_bytes().decode("utf-8")
    assert edits == old + ('| EDIT-008 | 2026-12-11 | diagrams/pipeline.tech.drawio | add node archiwum '
                           '"Archiwum" (store) | user |\n')
    assert "| archiwum | store | Archiwum |  | tech | EDIT-008 |\n" in path.read_text(encoding="utf-8")


def test_apply_on_approved_makes_new_draft(tmp_path):
    root, path = _owner_project(tmp_path, status="approved", version='"1.2"')
    from zavisha_core.artifact import parse_artifact
    meta = parse_artifact(path).meta
    note = reopen_note(meta, "pipeline.md")
    assert note == "pipeline.md is approved; applying makes a new draft version 1.3"
    assert reopen_note({**meta, "status": "draft"}) is None
    before = path.read_bytes().decode("utf-8")
    results = _apply(root, path, _edited_owner(path))
    assert results[0].status is CheckStatus.PASSED
    assert results[0].message == "4 change(s) applied; new draft version 1.3"
    text = path.read_bytes().decode("utf-8")
    assert text == _want_after_edit(before).replace('version: "1.2"', 'version: "1.3"').replace(
        "status: approved", "status: draft")
    after = parse_artifact(path).meta
    assert (after["status"], after["version"], after["verified_by"]) == ("draft", "1.3", "Reviewer/2026-12-02")


def test_apply_on_approved_with_no_applicable_change_keeps_it_approved(tmp_path):
    root, path = _owner_project(tmp_path, status="approved", version='"1.2"')
    before = path.read_bytes()
    amb = Change("ambiguous", "node", "Same", 'ambiguous node "Same": not matched, nothing applied', None)
    results = _apply(root, path, Difference("tech", "names", (amb,), False))
    assert results[0].status is CheckStatus.PASSED
    assert results[0].message == "0 change(s) applied; 1 not applied"
    assert path.read_bytes() == before and not (root / EDITS_FILE).exists()


def test_apply_skips_ambiguous(tmp_path):
    root, path = _owner_project(tmp_path)
    d = _tables(path)
    conv = {n.id: n for n in d.nodes}["CONV"]
    rename = Change("rename", "node", "CONV", 'rename node CONV: "Konwersja do tekstu" \u2192 "Tekst"',
                    Node("CONV", "process", "Tekst", "B1", "all", "", conv.line))
    amb = Change("ambiguous", "node", "Same", 'ambiguous node "Same": not matched, nothing applied', None)
    results = _apply(root, path, Difference("tech", "names", (amb, rename), False))
    assert results[0].message == "1 change(s) applied; 1 not applied"
    assert {n.id: n.name for n in _tables(path).nodes}["CONV"] == "Tekst"
    rows = (root / EDITS_FILE).read_text(encoding="utf-8").splitlines()  # a rename is recorded, the ambiguous not
    assert rows[-1] == ('| EDIT-001 | 2026-12-11 | diagrams/pipeline.tech.drawio | rename node CONV: '
                        '"Konwersja do tekstu" \u2192 "Tekst" | user |')
    assert rows[-2].startswith("|----")
    assert _tables(path).nodes[[n.id for n in _tables(path).nodes].index("CONV")].source == conv.source


def test_apply_records_removals_only(tmp_path):
    root, path = _owner_project(tmp_path)
    d = _tables(path)
    f = _File(d, "tech")
    f.delete("KB->ANS")
    diff = diff_view(d, "tech", f.read())
    assert [(c.action, c.element) for c in diff.changes] == [("remove", "edge")]
    assert _apply(root, path, diff)[0].message == "1 change(s) applied"
    edits = (root / EDITS_FILE).read_bytes().decode("utf-8")
    assert edits == EDITS_FRONT.format(date="2026-12-11", review="2027-06-09") + EDITS_HEAD + (
        f"| EDIT-001 | 2026-12-11 | diagrams/pipeline.tech.drawio | {diff.changes[0].detail} | user |\n")
    assert "diagrams/edits.md" in (root / "knowledge" / "index.md").read_text(encoding="utf-8")
    assert "EDIT-" not in path.read_text(encoding="utf-8")  # no table row cites a removal


def test_by_defaults_to_role(tmp_path):
    root, path = _owner_project(tmp_path)
    d = _tables(path)
    f = _File(d, "tech")
    f.vertex("hand1", "Archiwum", "shape=cylinder3;", (3000, 3000, 120, 60))
    _apply(root, path, diff_view(d, "tech", f.read()), by="user")
    rows = (root / EDITS_FILE).read_text(encoding="utf-8").splitlines()
    assert rows[-1].endswith("| user |")
    _apply(root, path, diff_view(_tables(path), "tech", read_mermaid(
        to_mermaid(_tables(path), "tech") + '  NEW["Nowy | węzeł"]\n')), by="data owner")
    rows = (root / EDITS_FILE).read_text(encoding="utf-8").splitlines()
    assert rows[-1] == ('| EDIT-002 | 2026-12-11 | diagrams/pipeline.tech.drawio | add node nowy-wezel '
                        '"Nowy \\| węzeł" (process, kind guessed) | data owner |')
    assert "| nowy-wezel | process | Nowy \\| węzeł |  | tech | EDIT-002 |" in path.read_text(encoding="utf-8")
    assert {n.id: n.name for n in _tables(path).nodes}["nowy-wezel"] == "Nowy | węzeł"


def test_layout_only_writes_nothing(tmp_path):
    root, path = _owner_project(tmp_path)
    before = path.read_bytes()
    results = _apply(root, path, Difference("tech", "ids", (), True))
    assert [(r.status, r.message) for r in results] == [
        (CheckStatus.PASSED, "layout only: no change to the tables; nothing written")]
    assert path.read_bytes() == before and not (root / EDITS_FILE).exists()


def test_relabel_reconnect_and_group_changes_edit_only_their_cells(tmp_path):
    root, path = _owner_project(tmp_path)
    d = _tables(path)
    f = _File(d, "tech")
    f.label("PSE->LLM", "pytanie \u00b7 tekst (none)")
    f.target("RISK->QUAR", f.obj("ANS").get("id"))
    f.label("G1", "Bramka")
    diff = diff_view(d, "tech", f.read())
    assert sorted(c.action for c in diff.changes) == ["reconnect", "relabel", "rename"]
    before = path.read_bytes().decode("utf-8")
    assert _apply(root, path, diff)[0].message == "3 change(s) applied"
    want = (before
            .replace("| PSE | LLM | zapytanie | tekst po pseudonimizacji | pseudonymised |",
                     "| PSE | LLM | pytanie | tekst | none |")
            .replace("| RISK | QUAR | ryzykowne |", "| RISK | ANS | ryzykowne |")
            .replace("| G1 | Brama | group |", "| G1 | Bramka | group |"))
    assert path.read_bytes().decode("utf-8") == want
    rows = (root / EDITS_FILE).read_text(encoding="utf-8").splitlines()[-3:]  # every applied change is recorded
    assert [r.split(" | ")[0] for r in rows] == ["| EDIT-001", "| EDIT-002", "| EDIT-003"]
    assert "EDIT-" not in path.read_text(encoding="utf-8")  # changed rows keep their Source


def test_business_view_remove_keeps_tech_rows(tmp_path):
    root, path = _owner_project(tmp_path)
    text = path.read_text(encoding="utf-8").replace(
        "| LLM | external | Model językowy |  |  | ASSUMPTION |\n",
        "| LLM | external | Model językowy |  |  | ASSUMPTION |\n| AUD | process | Audyt |  | tech | ASSUMPTION |\n")
    path.write_bytes(text.encode("utf-8"))
    d = _tables(path)
    f = _File(d, "business")
    f.delete("KB->ANS")
    f.vertex("hand1", "Raport", "rounded=0;", (3000, 3000, 120, 60))
    diff = diff_view(d, "business", f.read())
    assert _apply(root, path, diff)[0].status is CheckStatus.PASSED
    after = path.read_text(encoding="utf-8")
    assert "| AUD | process | Audyt |  | tech | ASSUMPTION |\n" in after
    assert "| raport | process | Raport |  |  | EDIT-001 |\n" in after
    assert "| KB | ANS |" not in after


def test_wrong_artifact_or_type_fails_and_writes_nothing(tmp_path):
    root, path = _owner_project(tmp_path)
    diff = _edited_owner(path)
    for old, new in (("artifact: diagram", "artifact: diagram-sketch"), ("diagram_type: data-flow",
                                                                         "diagram_type: context")):
        text = OWNER_MD.format(status="draft", version='"0.1"').replace(old, new)
        path.write_bytes(text.encode("utf-8"))
        results = _apply(root, path, diff)
        assert [(r.check_id, r.status) for r in results][-1] == ("diagram.import", CheckStatus.FAILED)
        assert path.read_bytes() == text.encode("utf-8") and not (root / EDITS_FILE).exists()


def test_stale_difference_fails_and_writes_nothing(tmp_path):
    root, path = _owner_project(tmp_path)
    diff = _edited_owner(path)
    text = path.read_text(encoding="utf-8").replace("| SRC | store |", "| SRC0 | store |\n| SRC | store |", 1)
    path.write_bytes(text.encode("utf-8"))  # every row below moved one line down
    results = _apply(root, path, diff)
    assert results[-1].status is CheckStatus.FAILED and "run diff again" in results[-1].message
    assert path.read_bytes() == text.encode("utf-8") and not (root / EDITS_FILE).exists()


def test_failed_artifact_write_restores_the_register(tmp_path, monkeypatch):
    root, path = _owner_project(tmp_path)
    old = EDITS_HEAD + "| EDIT-001 | 2026-12-01 | a.drawio | add node a | user |\n"
    (root / EDITS_FILE).write_bytes(old.encode("utf-8"))
    before = path.read_bytes()
    real = di._atomic_write

    def failing(target, text):
        if _Path(target) == path:
            raise PermissionError("locked")
        real(target, text)
    monkeypatch.setattr(di, "_atomic_write", failing)
    results = _apply(root, path, _edited_owner(path))
    assert results[-1].status is CheckStatus.FAILED and "nothing written" in results[-1].message
    assert path.read_bytes() == before
    assert (root / EDITS_FILE).read_bytes() == old.encode("utf-8")


def test_failed_write_removes_a_new_register(tmp_path, monkeypatch):
    root, path = _owner_project(tmp_path)
    index = (root / "knowledge" / "index.md").read_bytes()
    real = di._atomic_write

    def failing(target, text):
        if _Path(target) == path:
            raise PermissionError("locked")
        real(target, text)
    monkeypatch.setattr(di, "_atomic_write", failing)
    assert _apply(root, path, _edited_owner(path))[-1].status is CheckStatus.FAILED
    assert not (root / EDITS_FILE).exists()
    assert (root / "knowledge" / "index.md").read_bytes() == index


def test_crlf_file_keeps_its_line_endings(tmp_path):
    root, path = _owner_project(tmp_path)
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    diff = _edited_owner(path)
    assert _apply(root, path, diff)[0].status is CheckStatus.PASSED
    raw = path.read_bytes()
    assert b"\n" not in raw.replace(b"\r\n", b"")
    assert b"| archiwum | store | Archiwum |  | tech | EDIT-001 |\r\n" in raw
    assert b"|CONV|process| Konwersja |B1|   |`INT-001`|\r\n" in raw


def test_crlf_approved_file_reopens_with_its_line_endings(tmp_path):
    root, path = _owner_project(tmp_path, status="approved", version='"1.2"')
    before = path.read_bytes()
    path.write_bytes(before.replace(b"\n", b"\r\n"))
    assert _apply(root, path, _edited_owner(path))[0].message == "4 change(s) applied; new draft version 1.3"
    raw = path.read_bytes()
    assert b"\n" not in raw.replace(b"\r\n", b"")
    assert b"\r\nstatus: draft\r\n" in raw and b'\r\nversion: "1.3"\r\n' in raw


def test_write_tables_replaces_body_rows(tmp_path):
    text = (TEMPLATES / "data-flow.md").read_text(encoding="utf-8")
    nodes = [Node("a", "actor", "A | B", "z", "", "SKETCH:knowledge/diagrams/sketches/s.md", 0),
             Node("b", "process", "B", "", "tech", "SKETCH:knowledge/diagrams/sketches/s.md", 0)]
    edges = [Edge("a", "b", "go", "", "", "", "SKETCH:knowledge/diagrams/sketches/s.md", 0)]
    groups = [Group("z", "Zone", "boundary", "", "SKETCH:knowledge/diagrams/sketches/s.md", 0)]
    out = write_tables(text, nodes, edges, groups)
    assert "<id>" not in out and "<from>" not in out
    assert "| a | actor | A \\| B | z |  | SKETCH:knowledge/diagrams/sketches/s.md |\n" in out
    assert "| a | b | go |  |  |  | SKETCH:knowledge/diagrams/sketches/s.md |\n" in out
    assert "| z | Zone | boundary |  | SKETCH:knowledge/diagrams/sketches/s.md |\n" in out
    assert out.replace("| a | actor | A \\| B | z |  | SKETCH:knowledge/diagrams/sketches/s.md |\n"
                       "| b | process | B |  | tech | SKETCH:knowledge/diagrams/sketches/s.md |\n",
                       "| <id> | process | <name> |  |  | ASSUMPTION |\n").replace(
        "| a | b | go |  |  |  | SKETCH:knowledge/diagrams/sketches/s.md |\n",
        "| <from> | <to> | <label> | <data> | none |  | ASSUMPTION |\n").replace(
        "| z | Zone | boundary |  | SKETCH:knowledge/diagrams/sketches/s.md |\n",
        "| <id> | <name> | boundary |  | ASSUMPTION |\n") == text
    p = tmp_path / "x.md"
    p.write_bytes(out.encode("utf-8"))
    d, problems = parse_diagram(p, "data-flow")
    assert problems == [] and [n.name for n in d.nodes] == ["A | B", "B"]
    assert write_tables(text, [], [], []).count("| <id>") == 0


def test_edits_template():
    assert (TEMPLATES / "edits.md").read_bytes().decode("utf-8") == (
        EDITS_FRONT.format(date="2026-01-01", review="2026-07-01") + EDITS_HEAD)


def test_same_content_ignores_geometry_only():
    from test_diagram_drawio import move, set_points
    from zavisha_core.diagram_import import same_content
    xml = to_drawio(sample(), "tech")
    base = read_drawio(xml)
    moved = set_points(move(xml, "x", 900, 900), "c->x", [(1, 2)])
    assert same_content(base, read_drawio(moved))
    assert not same_content(base, read_drawio(xml.replace('label="Outer"', 'label="Outside"')))
    assert not same_content(base, read_drawio(xml.replace('label="send', 'label="post')))
    assert same_content(base, read_drawio(xml.replace("shape=cylinder3;", "")))  # a shape is layout (I3)
    assert not same_content(base, read_drawio(move(xml, "a", 3000, 3000)))  # left its group


def _without_column(path, section, column):
    """Drop `column` from the first table of `section` (header, separator and every row)."""
    out, in_section, idx = [], False, None
    for line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        if line.startswith("<!-- section:"):
            in_section = f"section: {section} " in line
            idx = None
        if in_section and line.startswith("|"):
            cells = line.rstrip("\n").split("|")[1:-1]
            if idx is None:
                idx = [c.strip().lower() for c in cells].index(column.lower())
            del cells[idx]
            line = "|" + "|".join(cells) + "|\n"
        out.append(line)
    path.write_bytes("".join(out).encode("utf-8"))


def test_missing_column_for_a_change_fails_naming_it(tmp_path):
    root, path = _owner_project(tmp_path)
    d = _tables(path)
    f = _File(d, "tech")
    f.label("PSE->LLM", "zapytanie · dane (personal)")
    diff = diff_view(d, "tech", f.read())
    assert [c.element for c in diff.changes] == ["edge"]
    _without_column(path, "edges", "Personal")
    before = path.read_bytes()
    results = _apply(root, path, diff)
    assert results[-1].check_id == "diagram.import" and results[-1].status is CheckStatus.FAILED
    assert "Personal" in results[-1].message and "nothing written" in results[-1].message
    assert path.read_bytes() == before and not (root / EDITS_FILE).exists()


def test_added_row_needs_a_source_column(tmp_path):
    root, path = _owner_project(tmp_path)
    diff = _edited_owner(path)
    _without_column(path, "nodes", "Source")
    before = path.read_bytes()
    results = _apply(root, path, diff)
    assert results[-1].check_id == "diagram.import" and results[-1].status is CheckStatus.FAILED
    assert "Source" in results[-1].message and "nothing written" in results[-1].message
    assert path.read_bytes() == before and not (root / EDITS_FILE).exists()


def test_edit_tables_guards_a_missing_column_itself(tmp_path):
    _, path = _owner_project(tmp_path)
    d = _tables(path)
    text = path.read_text(encoding="utf-8")
    diff = _edited_owner(path)
    no_source = text.replace("| Id | Kind | Name | Group | Audience | Source |", "| Id | Kind | Name | Group | Audience |")
    sources = {id(c): "EDIT-001" for c in diff.changes if c.action == "add"}
    with pytest.raises(di._NotApplied, match="Source"):
        di._edit_tables(no_source, d, "tech", list(diff.changes), sources)
    no_personal = text.replace("| From | To | Label | Data | Personal |", "| From | To | Label | Data |")
    f = _File(d, "tech")
    f.label("PSE->LLM", "zapytanie · dane (personal)")
    relabel = diff_view(d, "tech", f.read())
    with pytest.raises(di._NotApplied, match="Personal"):
        di._edit_tables(no_personal, d, "tech", list(relabel.changes), {})


# --- Final review fixes ------------------------------------------------------------------------------

def test_comment_markers_are_removed_from_imported_labels():  # I2
    d = shop()
    f = _File(d, "tech")
    f.label("user", "Customer <!-- section: diagram -->")
    f.label("user->app", "send --> on")
    f.vertex("hand1", "New &lt;!--box--&gt;", "rounded=1;", (3000, 3000, 120, 60))
    diff = diff_view(d, "tech", f.read())
    rename = by(diff, "rename", "node")[0]
    assert rename.row.name == "Customer section: diagram"
    assert "comment markers removed" in rename.detail
    add = by(diff, "add", "node")[0]
    assert add.row.name == "New box" and "comment markers removed" in add.detail
    relabel = by(diff, "relabel", "edge")[0]
    assert relabel.row.label == "send on" and "comment markers removed" in relabel.detail
    for c in diff.changes:
        assert "<!--" not in str(c.row) and "-->" not in str(c.row)
    nested = _File(d, "tech")
    nested.label("user", "A <!<!---->-- B")  # removing one marker must not leave another
    (c,) = diff_view(d, "tech", nested.read()).changes
    assert "<!--" not in c.row.name and "-->" not in c.row.name


def test_tables_from_view_removes_comment_markers():  # I2 (promote)
    from zavisha_core.diagram_import import tables_from_view
    v = read_mermaid('flowchart LR\n  a["Customer <!-- section: diagram -->"] -->|"go <!-- x"| b["B"]\n'
                     '  subgraph z ["Zone -->"]\n    b\n  end\n')
    nodes, edges, groups = tables_from_view(v, "data-flow", "SKETCH:s.md")
    assert nodes[0].name == "Customer section: diagram" and edges[0].label == "go x" and groups[0].name == "Zone"


def test_same_content_counts_shape_fill_and_dash_as_layout():  # I3
    from zavisha_core.diagram_import import same_content
    xml = to_drawio(sample(), "tech")
    base = read_drawio(xml)
    assert same_content(base, read_drawio(xml.replace("shape=cylinder3;", "")))
    assert same_content(base, read_drawio(xml.replace("rounded=1;whiteSpace=wrap;\"", "rounded=1;whiteSpace=wrap;fillColor=#f5f5f5;\"")))
    assert same_content(base, read_drawio(xml.replace("dashed=1;", "")))


def _packed(inner: str) -> str:
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return base64.b64encode(c.compress(inner.encode()) + c.flush()).decode()


def test_compressed_diagram_has_a_size_cap():  # I4
    import time
    from zavisha_core.diagram_import import MAX_DIAGRAM_BYTES
    assert MAX_DIAGRAM_BYTES == 20_000_000
    inner = ('<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/><mxCell id="a" value="'
             + "x" * (MAX_DIAGRAM_BYTES + 1000) + '" vertex="1" parent="1"><mxGeometry width="1" height="1" '
             'as="geometry"/></mxCell></root></mxGraphModel>')
    bomb = f"<mxfile><diagram>{_packed(inner)}</diagram></mxfile>"
    assert len(bomb) < 100_000
    start = time.perf_counter()
    with pytest.raises(ValueError, match="the diagram is too large to read"):
        read_drawio(bomb)
    assert time.perf_counter() - start < 5
    small = _mx(_vertex("n-a", "A", "rounded=1;", (0, 0, 10, 10), zid="a"))
    packed = small.split('<diagram name="x">')[1].split("</diagram>")[0]
    assert read_drawio(f"<mxfile><diagram>{_packed(packed)}</diagram></mxfile>").nodes[0].label == "A"


@pytest.mark.parametrize("doctype", ['<!DOCTYPE mxfile [<!ENTITY a "aaaa">]>', "<!doctype mxfile>"])
def test_doctype_is_refused(doctype):  # M8
    xml = '<?xml version="1.0"?>' + doctype + _mx(_vertex("n-a", "A", "rounded=1;", (0, 0, 10, 10)))
    with pytest.raises(ValueError, match="a draw.io file never has a DOCTYPE"):
        read_drawio(xml)
    inner = doctype + '<mxGraphModel><root><mxCell id="0"/></root></mxGraphModel>'
    with pytest.raises(ValueError, match="a draw.io file never has a DOCTYPE"):
        read_drawio(f"<mxfile><diagram>{_packed(inner)}</diagram></mxfile>")


def test_deep_parent_chain_is_read_without_recursion():  # M1
    n = 3000
    cells = "".join(_vertex(f"c{i}", f"v{i}", "rounded=1;", (1, 1, 10, 10), parent=f"c{i - 1}" if i else "1")
                    for i in range(n))
    got = read_drawio(_mx(cells))
    assert len(got.nodes) == n
    assert {x.cell: x.box for x in got.nodes}[f"c{n - 1}"] == (float(n), float(n), 10.0, 10.0)
    loop = _mx(_vertex("p", "P", "rounded=1;", (5, 5, 10, 10), parent="q")
               + _vertex("q", "Q", "rounded=1;", (7, 7, 10, 10), parent="p"))
    boxes = {x.cell: x.box for x in read_drawio(loop).nodes}  # a parent cycle is cut, never followed forever
    assert set(boxes) == {"p", "q"} and boxes == {x.cell: x.box for x in read_drawio(loop).nodes}


def test_group_membership_tie_is_deterministic():  # M2
    import os
    import subprocess
    import sys
    xml = _mx("".join(_vertex(f"g{i}", f"G{i}", "container=1;", (0, 0, 400, 400)) for i in (7, 3, 9, 1, 5))
              + _vertex("n", "N", "rounded=1;", (100, 100, 20, 20)))
    code = ("import sys; from zavisha_core.diagram_import import read_drawio; "
            "print(read_drawio(sys.stdin.read()).nodes[0].group)")
    core = str(_Path(__file__).resolve().parents[1] / "core")
    seen = set()
    for seed in ("0", "1", "2", "3", "4", "5"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": core + os.pathsep + os.environ.get("PYTHONPATH", "")}
        out = subprocess.run([sys.executable, "-c", code], input=xml, capture_output=True, text=True, env=env,
                             check=True).stdout.strip()
        seen.add(out)
    assert seen == {"cell:g1"}  # equal area: the smaller id
    smaller = _mx(_vertex("g1", "G1", "container=1;", (0, 0, 400, 400))
                  + _vertex("g9", "G9", "container=1;", (50, 50, 200, 200))
                  + _vertex("n", "N", "rounded=1;", (100, 100, 20, 20)))
    assert read_drawio(smaller).nodes[0].group == "cell:g9"  # the smaller area first


def _parallel():
    return _d([_n("a", "process", name="A"), _n("b", "store", name="B")],
              [Edge("a", "b", "first", "", "", "all", "INT-001", 2), Edge("a", "b", "second", "", "", "all", "INT-002", 3)],
              [])


def test_mermaid_parallel_edges_keep_their_rows():  # M3
    d = _parallel()
    text = to_mermaid(d, "tech")
    first = next(ln for ln in text.splitlines() if "first" in ln)
    diff = diff_view(d, "tech", read_mermaid(text.replace(first + "\n", "")))
    assert [(c.action, c.element, c.key) for c in diff.changes] == [("remove", "edge", "a->b")]
    swapped = read_mermaid(text.replace(first + "\n", "") + first + "\n")
    assert diff_view(d, "tech", swapped).layout_only
    relabel = read_mermaid(text.replace("|\"second\"|", "|\"later\"|"))
    assert [(c.action, c.key, c.row.label) for c in diff_view(d, "tech", relabel).changes] == [
        ("relabel", "a->b#2", "later")]


def test_mermaid_parallel_edge_removal_applies_to_its_row(tmp_path):  # M3
    root, path = _owner_project(tmp_path)
    text = path.read_text(encoding="utf-8").replace(
        "| KB | ANS |  |  |  |  | ASSUMPTION |\n",
        "| KB | ANS |  |  |  |  | ASSUMPTION |\n| KB | ANS | druga |  |  |  | INT-009 |\n")
    path.write_bytes(text.encode("utf-8"))
    d = _tables(path)
    mmd = to_mermaid(d, "tech")
    (gone,) = [ln for ln in mmd.splitlines() if ln.strip().startswith("KB --> ANS")]
    diff = diff_view(d, "tech", read_mermaid(mmd.replace(gone + "\n", "")))
    assert [(c.action, c.key) for c in diff.changes] == [("remove", "KB->ANS")]
    assert _apply(root, path, diff)[-1].status is CheckStatus.PASSED
    after = path.read_text(encoding="utf-8")
    assert "| KB | ANS |  |  |  |  | ASSUMPTION |\n" not in after
    assert "| KB | ANS | druga |  |  |  | INT-009 |\n" in after


def test_business_crossing_label_with_colon_in_the_old_label():  # M4
    assert parse_edge_label("pay: now: card", "business", True, "pay: now") == ("pay: now", "card", None)
    assert parse_edge_label("pay: later", "business", True, "pay: now") == ("pay: later", None, None)
    assert parse_edge_label("orders: data", "business", True, "orders") == ("orders", "data", None)
    d = _d([_n("u", "actor", name="U"), _n("s", "process", name="S", group="z")],
           [_e("u", "s", "pay: now", "card", "personal")], [_g("z", "boundary", name="Z")])
    f = _File(d, "business")
    assert f.obj("u->s").get("label") == "pay: now: card"
    f.label("u->s", "pay: today")
    (c,) = diff_view(d, "business", f.read()).changes
    assert (c.row.label, c.row.data, c.row.personal) == ("pay: today", "card", "personal")


def test_label_empty_after_cleaning_keeps_the_old_name():  # R24.5
    from zavisha_core.diagram_import import clean_label
    assert clean_label("a --!> b") == ("a b", True)
    d = shop()
    f = _File(d, "tech")
    f.label("user", "<!---->")
    f.label("app", "--!>")
    f.vertex("hand1", "&lt;!--", "rounded=1;", (3000, 3000, 120, 60))
    diff = diff_view(d, "tech", f.read())
    assert [(c.action, c.element) for c in diff.changes] == [("ambiguous", "node")] * 3
    assert all(c.detail.endswith("label is empty after removing comment markers; not applied") for c in diff.changes)
    assert all(c.row is None for c in diff.changes)


# --- diff_view split: describe output pinned (Task 1 of stage 3) ---------------------------------------


def _pin_scenarios():
    """name -> describe(diff_view(...)) for the stage 2 situations the four diff steps handle."""
    out = {}
    d = shop()
    f = _File(d, "tech")
    f.label("app", "Web app")
    f.move_to_centre_of("db", "core")
    f.vertex("hand1", "Web shop", "rounded=0;fillColor=#f5f5f5;", (2000, 2000, 120, 60))
    f.delete("app->db")
    out["rename_move_add_remove"] = describe(diff_view(d, "tech", f.read()))
    f = _File(d, "tech")
    f.label("user->app", "orders \u00b7 order data (personal)")
    f.target("app->db", "n-user")
    out["relabel_reconnect"] = describe(diff_view(d, "tech", f.read()))
    f = _File(d, "business")
    f.label("app", "Web app")
    f.vertex("hand1", "Web shop", "fillColor=#f5f5f5;", (2000, 2000, 120, 60))
    f.edge("hand2", "hand1", "n-app", "browse")
    f.delete("db")
    out["business_keeps_tech_rows"] = describe(diff_view(d, "business", f.read()))
    f = _File(d, "tech")
    f.vertex("pay", "Payments", "container=1;", (3000, 0, 400, 300))
    f.vertex("gw", "Gateway", "rounded=0;", (3050, 50, 100, 40))
    f.vertex("vault", "Vault", "shape=cylinder3;", (3050, 150, 100, 40))
    f.edge("pe", "n-app", "gw", "pay \u00b7 card data (personal)")
    f.edge("x1", "n-user", "g-zone", "into")
    out["new_group_with_members"] = describe(diff_view(d, "tech", f.read()))
    f = _File(d, "tech")
    f.label("user", "<!---->")
    f.vertex("hand1", "&lt;!--", "rounded=1;", (3000, 3000, 120, 60))
    out["emptied_labels"] = describe(diff_view(d, "tech", f.read()))
    dn = _d([_n("user", "actor", name="User"), _n("app", name="Same"), _n("db", "store", name="Same"),
             _n("old", name="Old")],
            [_e("user", "app", "go"), _e("app", "db"), _e("user", "old", "x")])
    hand = read_mermaid('flowchart LR\n  x(["User"]) --> y["Same"]\n  z["Same"]\n  x -->|"new"| w["New one"]\n')
    out["names_ambiguous"] = describe(diff_view(dn, "tech", hand))
    d1 = _d([_n("a", name="A", group="g"), _n("b", name="B"), _n("t", name="T", audience="tech")],
            [_e("a", "b"), _e("t", "a", audience="tech")], [_g("g", name="G")])
    f = _File(d1, "business")
    for zid in ("a->b", "a", "g"):
        f.delete(zid)
    out["held_group_by_node"] = describe(diff_view(d1, "business", f.read()))
    d2 = _d([_n("x", name="Same", group="inner"), _n("y", name="Same"), _n("z", name="Z", group="outer")],
            [_e("x", "y"), _e("z", "y")], [_g("outer", name="Outer"), _g("inner", parent="outer", name="Inner")])
    out["held_groups_up_the_chain"] = describe(diff_view(d2, "tech", read_mermaid('flowchart LR\n  p["Same"] --> q["Same"]\n')))
    dp = _parallel()
    text = to_mermaid(dp, "tech")
    first = next(ln for ln in text.splitlines() if "first" in ln)
    out["mermaid_parallel_removed"] = describe(diff_view(dp, "tech", read_mermaid(text.replace(first + "\n", ""))))
    out["mermaid_parallel_relabel"] = describe(diff_view(dp, "tech", read_mermaid(text.replace('|"second"|', '|"later"|'))))
    out["mermaid_new_edge"] = describe(diff_view(
        d, "tech", read_mermaid(to_mermaid(d, "tech").replace('app["Shop app"]', 'app["Web app"]') + '  db -->|"report"| user\n')))
    return out


PINNED = {
    'rename_move_add_remove': [
        '4 change(s) (matched by ids)',
        'rename node app: "Shop app" \u2192 "Web app"',
        'move node db: zone \u2192 core',
        'add node web-shop "Web shop" (external)',
        'remove edge app->db',
    ],
    'relabel_reconnect': [
        '2 change(s) (matched by ids)',
        'relabel edge user->app: "send \xb7 text (none)" \u2192 "orders \xb7 order data (personal)"',
        'reconnect edge app->db \u2192 app->user',
    ],
    'business_keeps_tech_rows': [
        '4 change(s) (matched by ids); 1 not applied',
        'rename node app: "Shop app" \u2192 "Web app"',
        'not removed: node db still has edges of the tech view; edit the tech view',
        'add node web-shop "Web shop" (external)',
        'remove edge app->db',
        'add edge web-shop->app "browse"',
    ],
    'new_group_with_members': [
        '4 change(s) (matched by ids); 1 not applied',
        'add group payments "Payments" (group)',
        'add node gateway "Gateway" (process, kind guessed) in payments',
        'add node vault "Vault" (store) in payments',
        'add edge app->gateway "pay \xb7 card data (personal)"',
        'ambiguous edge "User" -> "Zone": an end is not a node that stays; nothing applied',
    ],
    'emptied_labels': [
        '0 change(s) (matched by ids); 2 not applied',
        'rename node user: label is empty after removing comment markers; not applied',
        'new node cell:hand1: label is empty after removing comment markers; not applied',
    ],
    'names_ambiguous': [
        '4 change(s) (matched by names); 1 not applied',
        'remove node old',
        'add node new-one "New one" (process, kind guessed)',
        'ambiguous node "Same": 2 in the tables, 2 in the file; not matched, nothing applied',
        'remove edge user->old',
        'add edge user->new-one "new"',
    ],
    'held_group_by_node': [
        '1 change(s) (matched by ids); 2 not applied',
        'not removed: group g still holds node a, which is kept',
        'not removed: node a still has edges of the tech view; edit the tech view',
        'remove edge a->b',
    ],
    'held_groups_up_the_chain': [
        '0 change(s) (matched by names); 4 not applied',
        'not removed: group outer still holds node z, which is kept',
        'not removed: group inner still holds node x, which is kept',
        'not removed: node z still has edge z->y, which is kept',
        'ambiguous node "Same": 2 in the tables, 2 in the file; not matched, nothing applied',
    ],
    'mermaid_parallel_removed': [
        '1 change(s) (matched by ids)',
        'remove edge a->b',
    ],
    'mermaid_parallel_relabel': [
        '1 change(s) (matched by ids)',
        'relabel edge a->b#2: "second" \u2192 "later"',
    ],
    'mermaid_new_edge': [
        '2 change(s) (matched by ids)',
        'rename node app: "Shop app" \u2192 "Web app"',
        'add edge db->user "report"',
    ],
}


def test_describe_is_stable_for_fixtures():
    got = _pin_scenarios()
    assert got.keys() == PINNED.keys()
    for name, lines in got.items():
        assert lines == PINNED[name], name


# --- stage 3: groups in a type without groups ------------------------------------------------------

def _dropped(dtype, label):
    return (f"group {label}: groups are not part of a {dtype} diagram; its members are kept, "
            "the group is not applied")


def test_groups_dropped_for_types_without_groups(tmp_path):
    from datetime import date
    from pathlib import Path
    from test_diagram_state import _artifact
    from zavisha_core.diagram_import import apply_difference
    from zavisha_core.diagram_model import parse_diagram
    from zavisha_core.results import CheckStatus
    root, path = _artifact(tmp_path)
    d, _ = parse_diagram(path, "state-machine")
    f = _File(d, "tech")
    boxes = [f.box("paid"), f.box("shipped")]
    x0 = min(b[0] for b in boxes) - 20
    y0 = min(b[1] for b in boxes) - 20
    x1 = max(b[0] + b[2] for b in boxes) + 20
    y1 = max(b[1] + b[3] for b in boxes) + 20
    f.vertex("box", "Fulfilment", "rounded=0;dashed=1;fillColor=none;", (x0, y0, x1 - x0, y1 - y0))
    imported = f.read()
    assert [g.label for g in imported.groups] == ["Fulfilment"]  # the reader still sees the box
    diff = diff_view(d, "tech", imported)
    assert [(c.action, c.element, c.row) for c in diff.changes] == [("ambiguous", "group", None)]
    assert diff.changes[0].detail == _dropped("state-machine", "Fulfilment")
    assert diff.layout_only is False
    assert describe(diff) == ["0 change(s) (matched by ids); 1 not applied", _dropped("state-machine", "Fulfilment")]
    before = path.read_bytes()
    templates = Path(__file__).resolve().parents[1] / "plugins" / "diagram" / "templates" / "diagram"
    results = apply_difference(path, root, diff, "diagrams/order.tech.drawio", "user", date(2026, 12, 13), templates)
    assert [(r.status, r.message) for r in results] == [(CheckStatus.PASSED, "0 change(s) applied; 1 not applied")]
    assert path.read_bytes() == before
    assert not (root / "knowledge" / "diagrams" / "edits.md").exists()


def test_groups_dropped_keep_other_changes_and_members(tmp_path):
    from test_diagram_state import _artifact
    from zavisha_core.diagram_import import read_state_mermaid
    from zavisha_core.diagram_mermaid import to_state_mermaid
    from zavisha_core.diagram_model import parse_diagram
    _, path = _artifact(tmp_path)
    d, _ = parse_diagram(path, "state-machine")
    mmd = to_state_mermaid(d, "tech").replace(
        '  state "Paid" as paid\n',
        '  state "Paying" as billing {\n    state "Paid" as paid\n    state "Refunded" as refunded\n  }\n')
    diff = diff_view(d, "tech", read_state_mermaid(mmd))
    assert describe(diff) == ["1 change(s) (matched by ids); 1 not applied",
                              _dropped("state-machine", "Paying"),
                              'add node refunded "Refunded" (state, kind guessed)']
    assert [c.row.group for c in diff.changes if c.row is not None] == [""]


def test_groups_dropped_for_domain_model_namespace(tmp_path):
    from zavisha_core.diagram_import import read_class_mermaid
    from zavisha_core.diagram_model import Diagram, Edge, Node
    d = Diagram("domain-model", [Node("order", "concept", "Order", "", "all", "ASSUMPTION", 1),
                                 Node("line", "concept", "Order line", "", "all", "ASSUMPTION", 2)],
                [Edge("order", "line", "contains", "", "", "all", "ASSUMPTION", 3)], [], None)
    text = ('classDiagram\n  namespace Sales {\n    class order["Order"]\n    namespace Inner {\n'
            '      class line["Order line"]\n    }\n  }\n  order --> line : contains\n')
    diff = diff_view(d, "tech", read_class_mermaid(text))
    assert describe(diff) == ["0 change(s) (matched by names); 2 not applied",
                              _dropped("domain-model", "Sales"), _dropped("domain-model", "Inner")]


def test_apply_refuses_group_changes_for_a_type_without_groups(tmp_path):
    from datetime import date
    from pathlib import Path
    from test_diagram_state import _artifact
    from zavisha_core.diagram_import import Change, Difference, apply_difference
    from zavisha_core.diagram_model import Group
    from zavisha_core.results import CheckStatus
    root, path = _artifact(tmp_path)
    before = path.read_bytes()
    templates = Path(__file__).resolve().parents[1] / "plugins" / "diagram" / "templates" / "diagram"
    add = Change("add", "group", "zone", 'add group zone "Zone" (group)', Group("zone", "Zone", "group", "", "", 0))
    results = apply_difference(path, root, Difference("tech", "ids", (add,), False), "x.drawio", "user",
                               date(2026, 12, 13), templates)
    assert [r.status for r in results] == [CheckStatus.FAILED]
    assert "groups are not part of a state-machine diagram" in results[0].message
    assert path.read_bytes() == before


# --- release 1.9.2: backlog fixes and missing tests -------------------------------------------------------

def _state_with_box(tmp_path, label="Fulfilment"):
    """The state-machine fixture drawn in the tech view, with a hand-drawn dashed box around `paid` and `shipped`."""
    from test_diagram_state import _artifact
    from zavisha_core.diagram_model import parse_diagram
    root, path = _artifact(tmp_path)
    d, _ = parse_diagram(path, "state-machine")
    f = _File(d, "tech")
    boxes = [f.box("paid"), f.box("shipped")]
    x0, y0 = min(b[0] for b in boxes) - 20, min(b[1] for b in boxes) - 20
    x1, y1 = max(b[0] + b[2] for b in boxes) + 20, max(b[1] + b[3] for b in boxes) + 20
    f.vertex("box", label, "rounded=0;dashed=1;fillColor=none;", (x0, y0, x1 - x0, y1 - y0))
    return root, path, d, f


def test_edge_to_a_dropped_group_is_not_applied(tmp_path):
    """A box in a type without groups is left out; an edge drawn to the box itself ends at no state, so it is one
    `not applied` line that names the box by its label, and nothing else changes."""
    _, _, d, f = _state_with_box(tmp_path)
    f.edge("hand-edge", "n-placed", "box", "fulfil")
    diff = diff_view(d, "tech", f.read())
    assert describe(diff) == ["0 change(s) (matched by ids); 2 not applied",
                              _dropped("state-machine", "Fulfilment"),
                              'ambiguous edge "Placed" -> "Fulfilment": an end is not a node that stays; '
                              "nothing applied"]
    assert all(c.row is None for c in diff.changes)


def test_same_named_dropped_groups_give_one_line(tmp_path):
    from zavisha_core.diagram_import import read_state_mermaid
    from zavisha_core.diagram_mermaid import to_state_mermaid
    from zavisha_core.diagram_model import parse_diagram
    from test_diagram_state import _artifact
    _, path = _artifact(tmp_path)
    d, _ = parse_diagram(path, "state-machine")
    mmd = to_state_mermaid(d, "tech").replace(
        '  state "Paid" as paid\n',
        '  state "Phase" as one {\n    state "Paid" as paid\n  }\n'
        '  state "Phase" as two {\n    state "Refunded" as refunded\n  }\n')
    lines = describe(diff_view(d, "tech", read_state_mermaid(mmd)))
    assert lines.count(_dropped("state-machine", "Phase")) == 1
    assert lines[0] == "1 change(s) (matched by ids); 1 not applied"


def test_mermaid_lone_semicolon_is_an_empty_statement():
    got = read_mermaid("flowchart LR;\n  a --> b;\n  ;\n  b --> c\n")
    assert [(e.src, e.dst) for e in got.edges] == [("a", "b"), ("b", "c")]


def test_tables_from_view_reslugs_ids_the_type_does_not_accept():
    """Promoting a flowchart sketch into a type whose ids take no hyphen: a hyphenated Mermaid id is slugged from the
    label with `_`; an id that fits is kept."""
    from zavisha_core.diagram_import import tables_from_view
    v = read_mermaid('flowchart LR\n  order-placed["Order placed"] --> paid["Paid"]\n')
    nodes, edges, _ = tables_from_view(v, "state-machine", "SKETCH:s.md")
    assert [n.id for n in nodes] == ["order_placed", "paid"]
    assert [(e.src, e.dst) for e in edges] == [("order_placed", "paid")]
    nodes, _, _ = tables_from_view(v, "data-flow", "SKETCH:s.md")
    assert [n.id for n in nodes] == ["order-placed", "paid"]


def test_describe_is_stable_for_group_changes():
    """Pins for the group step of `diff_view` that the stage 2 pins leave out: rename and move of one group in one
    edit, and two groups of the same name matched by names."""
    d = shop()
    text = to_mermaid(d, "tech")
    moved = text.replace('    subgraph core["Core"]\n      app["Shop app"]\n      t["Tech job"]\n    end\n  end\n',
                         '  end\n  subgraph core["Core services"]\n    app["Shop app"]\n    t["Tech job"]\n  end\n')
    assert moved != text
    assert describe(diff_view(d, "tech", read_mermaid(moved))) == [
        "2 change(s) (matched by ids)",
        'rename group core: "Core" \u2192 "Core services"',
        "move group core: zone \u2192 (no parent)",
    ]
    same = _d([_n("a", name="A", group="one"), _n("b", name="B", group="two")], [_e("a", "b")],
              [_g("one", name="Same"), _g("two", name="Same")])
    hand = read_mermaid('flowchart LR\n  subgraph x ["Same"]\n    a["A"]\n  end\n'
                        '  subgraph y ["Same"]\n    b["B"]\n  end\n  a --> b\n')
    assert describe(diff_view(same, "tech", hand)) == [
        "0 change(s) (matched by names); 1 not applied",
        'ambiguous group "Same": 2 in the tables, 2 in the file; not matched, nothing applied',
    ]


# --- release 1.9.3: backlog after stage 3 -----------------------------------------------------------------

def test_mermaid_composite_state_is_a_group_not_a_state():
    from zavisha_core.diagram_import import read_state_mermaid
    text = ('stateDiagram-v2\n  placed --> billing\n  state "Paying" as billing {\n    state "Paid" as paid\n  }\n'
            '  billing --> shipped : ship\n')
    got = read_state_mermaid(text)
    assert [n.zid for n in got.nodes] == ["placed", "paid", "shipped"]
    assert [(g.zid, g.label) for g in got.groups] == [("billing", "Paying")]
    assert [(e.src, e.dst) for e in got.edges] == [("placed", "billing"), ("billing", "shipped")]


def test_mermaid_transition_to_a_composite_state_is_not_applied(tmp_path):
    """The same rule as for a box in a `.drawio` file: the composite is left out as a group, its members are kept,
    and a transition to it ends at no state, so it is one `not applied` line that names the group."""
    from test_diagram_state import _artifact
    from zavisha_core.diagram_import import read_state_mermaid
    from zavisha_core.diagram_mermaid import to_state_mermaid
    from zavisha_core.diagram_model import parse_diagram
    _, path = _artifact(tmp_path)
    d, _ = parse_diagram(path, "state-machine")
    mmd = to_state_mermaid(d, "tech").replace(
        '  state "Paid" as paid\n', '  state "Paying" as billing {\n    state "Paid" as paid\n  }\n')
    mmd += "  placed --> billing : pay\n"
    diff = diff_view(d, "tech", read_state_mermaid(mmd))
    assert describe(diff) == ["0 change(s) (matched by ids); 2 not applied",
                              _dropped("state-machine", "Paying"),
                              'ambiguous edge "Placed" -> "Paying": an end is not a node that stays; '
                              "nothing applied"]


# Ids that mermaid 12.4 cannot parse (checked with `mmdc`; the writers' output for these ids renders there).
_FLOW_IDS = ["end-user", "graph-db", "class-room", "a--b", "order-line", "x-end", "end", "end_", "style-x_y"]
_SEQUENCE_IDS = ["end-user", "api-xml", "loop-back", "a--b", "pay-", "order-line", "alt", "alt_", "title-x"]


def test_hyphen_escape_round_trip():
    from zavisha_core.diagram_mermaid import hyphen_mid, plain_hyphen_id
    for item_id in ("end-user", "a--b", "pay-", "style-x_y", "a_h-b"):
        assert plain_hyphen_id(hyphen_mid(item_id)) == item_id
    assert hyphen_mid("end-user") == "_end_huser"
    assert plain_hyphen_id("order-line") is None and plain_hyphen_id("_a_b") is None


def test_flowchart_ids_mermaid_cannot_parse_round_trip():
    from zavisha_core.diagram_mermaid import to_mermaid
    from zavisha_core.diagram_model import Diagram, Edge, Group, Node
    nodes = [Node(i, "process", f"N {k}", "zone-a" if k == 1 else "", "all", "ASSUMPTION", k + 1)
             for k, i in enumerate(_FLOW_IDS)]
    edges = [Edge(a, b, "", "", "", "all", "ASSUMPTION", 20 + k)
             for k, (a, b) in enumerate(zip(_FLOW_IDS, _FLOW_IDS[1:]))]
    d = Diagram("data-flow", nodes, edges, [Group("zone-a", "Zone", "group", "", "", 0)], None)
    text = to_mermaid(d, "tech")
    for unsafe in ("end-user", "graph-db", "class-room", "a--b"):
        assert f" {unsafe}" not in text and f"{unsafe} " not in text
    assert "order-line" in text and "x-end" in text  # ids Mermaid reads as they are stay as they are
    got = read_mermaid(text)
    assert [n.zid for n in sorted(got.nodes, key=lambda n: _FLOW_IDS.index(n.zid))] == _FLOW_IDS
    assert [(e.src, e.dst) for e in got.edges] == [(e.src, e.dst) for e in edges]


def test_sequence_ids_mermaid_cannot_parse_round_trip():
    from zavisha_core.diagram_mermaid import to_sequence_mermaid
    from zavisha_core.diagram_model import Diagram, Edge, Node
    from zavisha_core.diagram_read_mermaid import read_sequence_reference
    nodes = [Node(i, "system", f"S {k}", "", "all", "ASSUMPTION", k + 1) for k, i in enumerate(_SEQUENCE_IDS)]
    edges = [Edge(a, b, f"m{k}", "", "", "all", "ASSUMPTION", 20 + k)
             for k, (a, b) in enumerate(zip(_SEQUENCE_IDS, _SEQUENCE_IDS[1:]))]
    text = to_sequence_mermaid(Diagram("sequence", nodes, edges, [], None), "tech")
    assert "participant order-line as" in text and "api-xml" not in text
    got = read_sequence_reference(text)
    assert [n.zid for n in got.nodes] == _SEQUENCE_IDS
    assert [(e.src, e.dst) for e in got.edges] == [(e.src, e.dst) for e in edges]


def test_class_diagram_keyword_id_round_trip():
    from zavisha_core.diagram_import import read_class_mermaid
    from zavisha_core.diagram_mermaid import to_class_mermaid
    from zavisha_core.diagram_model import Diagram, Edge, Node
    d = Diagram("domain-model", [Node("classDiagram", "concept", "Diagram", "", "all", "ASSUMPTION", 1),
                                 Node("order", "concept", "Order", "", "all", "ASSUMPTION", 2)],
                [Edge("order", "classDiagram", "has", "", "", "all", "ASSUMPTION", 3)], [], None)
    text = to_class_mermaid(d, "tech")
    assert "class classDiagram_[" in text
    got = read_class_mermaid(text)
    assert [n.zid for n in got.nodes] == ["classDiagram", "order"]


# --- parallel edges of a Mermaid file are matched by label, then by order (with or without the writers' note) ---

def _abc_edges(labels, tech_only=()):
    return _d([_n("a", "actor"), _n("b", "process")],
              [_e("a", "b", lab) for lab in labels] + [_e("a", "b", lab, audience="tech") for lab in tech_only])


def _mmd_edges(d, audience, labels, with_note):
    """The Mermaid file of `d` with its a->b edges rewritten to `labels` (in that order), with or without the note."""
    lines = to_mermaid(d, audience).splitlines()
    first = next(i for i, ln in enumerate(lines) if "-->" in ln)
    rows = [ln for ln in lines if "-->" in ln]
    new = [f'  a -->|"{lab}"| b' for lab in labels]
    text = "\n".join(lines[:first] + new + lines[first + len(rows):]) + "\n"
    if not with_note:
        text = "\n".join(ln for ln in text.splitlines() if not ln.startswith("%% generated")) + "\n"
    assert ("%% generated" in text) == with_note
    return text


def _changes(diff):
    return [(c.action, c.key) for c in diff.changes]


@pytest.mark.parametrize("with_note", [True, False])
@pytest.mark.parametrize("audience", ["business", "tech"])
def test_parallel_edges_deleted_first(with_note, audience):
    d = _abc_edges(["p", "q", "r"])
    diff = diff_view(d, audience, read_mermaid(_mmd_edges(d, audience, ["q", "r"], with_note)))
    assert _changes(diff) == [("remove", "a->b")]


@pytest.mark.parametrize("with_note", [True, False])
def test_parallel_edges_deleted_middle(with_note):
    d = _abc_edges(["p", "q", "r"])
    diff = diff_view(d, "tech", read_mermaid(_mmd_edges(d, "tech", ["p", "r"], with_note)))
    assert _changes(diff) == [("remove", "a->b#2")]


@pytest.mark.parametrize("with_note", [True, False])
@pytest.mark.parametrize("audience", ["business", "tech"])
def test_parallel_edges_reordered_is_no_change(with_note, audience):
    d = _abc_edges(["p", "q", "r"])
    diff = diff_view(d, audience, read_mermaid(_mmd_edges(d, audience, ["r", "p", "q"], with_note)))
    assert diff.layout_only and diff.changes == ()


@pytest.mark.parametrize("with_note", [True, False])
def test_parallel_edges_with_duplicate_labels(with_note):
    d = _abc_edges(["p", "p", "q"])
    same = diff_view(d, "tech", read_mermaid(_mmd_edges(d, "tech", ["q", "p", "p"], with_note)))
    assert same.layout_only
    one_less = diff_view(d, "tech", read_mermaid(_mmd_edges(d, "tech", ["q", "p"], with_note)))
    assert [a for a, _ in _changes(one_less)] == ["remove"]
    assert one_less.changes[0].key in ("a->b", "a->b#2")  # which of two equal p edges went is not told by the file


@pytest.mark.parametrize("with_note", [True, False])
def test_parallel_edges_business_view_skips_tech_only_edge(with_note):
    d = _abc_edges(["p", "q"], tech_only=["t"])
    diff = diff_view(d, "business", read_mermaid(_mmd_edges(d, "business", ["q"], with_note)))
    assert _changes(diff) == [("remove", "a->b")]
    again = diff_view(d, "business", read_mermaid(_mmd_edges(d, "business", ["q", "p"], with_note)))
    assert again.layout_only


@pytest.mark.parametrize("with_note", [True, False])
def test_parallel_edges_relabel_and_new_one(with_note):
    d = _abc_edges(["p", "q"])
    diff = diff_view(d, "tech", read_mermaid(_mmd_edges(d, "tech", ["q", "p2", "z"], with_note)))
    assert _changes(diff) == [("relabel", "a->b"), ("add", "a->b")]


# --- a difference is stale when a cell of an affected row changed after diff, not only when its line moved ---

@pytest.mark.parametrize("old, new", [
    ("| RISK | QUAR | ryzykowne |  |  |  | ASSUMPTION |", "| RISK | QUAR | inaczej |  |  |  | ASSUMPTION |"),  # edge label
    ("| RISK | QUAR | ryzykowne |  |  |  | ASSUMPTION |", "| RISK | QUAR | ryzykowne |  |  |  | INT-777 |"),  # Source
    ("| DET | process | Wykrywanie | G1 |  | ASSUMPTION |", "| DET | process | Wykrywanie | G1 | tech | ASSUMPTION |"),
])
def test_apply_refuses_a_difference_whose_row_changed_after_diff(tmp_path, old, new):
    root, path = _owner_project(tmp_path)
    d = _tables(path)
    f = _File(d, "tech")
    f.label("DET", "Wykrywanie PII")
    f.label("RISK->QUAR", "ryzykowne!")
    diff = diff_view(d, "tech", f.read())
    assert {c.key for c in diff.changes} == {"DET", "RISK->QUAR"}
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_bytes(text.replace(old, new).encode("utf-8"))  # the same lines, another cell
    changed = path.read_bytes()
    results = _apply(root, path, diff)
    assert [(r.check_id, r.status) for r in results] == [("diagram.import", CheckStatus.FAILED)]
    assert "run diff again" in results[0].message and results[0].message.endswith("nothing written")
    assert path.read_bytes() == changed
    assert not (root / EDITS_FILE).exists()


def test_apply_accepts_an_unchanged_row(tmp_path):
    root, path = _owner_project(tmp_path)
    d = _tables(path)
    f = _File(d, "tech")
    f.label("DET", "Wykrywanie PII")
    results = _apply(root, path, diff_view(d, "tech", f.read()))
    assert results[-1].status is CheckStatus.PASSED
