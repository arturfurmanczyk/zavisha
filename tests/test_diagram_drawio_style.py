"""draw.io files edited by hand: colours kept by render, files with several pages (backlog after stage 2)."""
import base64
import urllib.parse
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

from test_diagram_drawio import cells, d, e, g, n, sample
from zavisha_core.diagram_drawio import to_drawio, to_sequence_drawio
from zavisha_core.diagram_import import read_drawio, same_content
from zavisha_core.diagram_model import Diagram, Edge, Node


def styles(xml):
    return {z: dict(p.split("=", 1) for p in c.get("style").split(";") if p) for _, z, _, c in cells(xml) if z}


def recolour(xml, changes):
    """`xml` with style keys set on the cells named by zavisha_id: {zid: {key: value}}."""
    top = ET.fromstring(xml.split("\n", 1)[1])
    for obj in top.iter("object"):
        extra = changes.get(obj.get("zavisha_id"))
        if extra:
            cell = obj.find("mxCell")
            parts = dict(p.split("=", 1) for p in cell.get("style").split(";") if p)
            parts.update(extra)
            cell.set("style", "".join(f"{k}={v};" for k, v in parts.items()))
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(top, encoding="unicode") + "\n"


def test_hand_colours_survive_render():
    model = sample()
    edited = recolour(to_drawio(model, "tech"), {
        "b": {"fillColor": "#dae8fc", "strokeColor": "#6c8ebf", "fontColor": "#000000"},
        "inner": {"fillColor": "#fff2cc"},
        "a->b": {"strokeColor": "#b85450", "fontColor": "#b85450"},
        "x": {"gradientColor": "#ffffff"}})
    out = styles(to_drawio(model, "tech", read_drawio(edited)))
    assert out["b"]["fillColor"] == "#dae8fc" and out["b"]["strokeColor"] == "#6c8ebf"
    assert out["b"]["fontColor"] == "#000000"
    assert out["inner"]["fillColor"] == "#fff2cc"
    assert out["a->b"]["strokeColor"] == "#b85450" and out["a->b"]["fontColor"] == "#b85450"
    assert out["x"]["fillColor"] == "#f5f5f5" and out["x"]["gradientColor"] == "#ffffff"
    assert "fillColor" not in out["c"]  # untouched elements keep the writer's style


def test_render_again_keeps_the_same_bytes():
    model = sample()
    edited = recolour(to_drawio(model, "tech"), {"b": {"fillColor": "#dae8fc"}})
    once = to_drawio(model, "tech", read_drawio(edited))
    assert to_drawio(model, "tech", read_drawio(once)) == once


def test_no_hand_colour_gives_the_plain_file():
    model = sample()
    plain = to_drawio(model, "tech")
    assert to_drawio(model, "tech", read_drawio(plain)) == plain


def test_a_writer_colour_is_not_carried_to_a_new_kind():
    before = d([n("a", "external"), n("b")], [e("a", "b")])
    edited = recolour(to_drawio(before, "tech"), {"b": {"strokeColor": "#82b366"}})
    after = d([n("a", "process"), n("b")], [e("a", "b")])  # the table changed the kind of a
    out = styles(to_drawio(after, "tech", read_drawio(edited)))
    assert "fillColor" not in out["a"]  # the grey of `external` belonged to the old kind
    assert out["b"]["strokeColor"] == "#82b366"


def test_hand_colour_stays_when_the_kind_changes():
    before = d([n("a"), n("b")], [e("a", "b")])
    edited = recolour(to_drawio(before, "tech"), {"a": {"fillColor": "#f8cecc"}})
    after = d([n("a", "store"), n("b")], [e("a", "b")])
    out = styles(to_drawio(after, "tech", read_drawio(edited)))
    assert out["a"]["shape"] == "cylinder3" and out["a"]["fillColor"] == "#f8cecc"


def test_group_filled_by_hand_stays_a_group():
    model = sample()
    edited = recolour(to_drawio(model, "tech"), {"outer": {"fillColor": "#f5f5f5"}, "inner": {"fillColor": "#e1d5e7"}})
    view = read_drawio(edited)
    assert sorted(x.zid for x in view.groups) == ["inner", "outer"]
    out = to_drawio(model, "tech", view)
    assert same_content(read_drawio(out), read_drawio(to_drawio(model, "tech")))
    assert styles(out)["inner"]["fillColor"] == "#e1d5e7"


def test_colours_are_not_content():
    model = sample()
    plain = to_drawio(model, "tech")
    edited = recolour(plain, {"b": {"fillColor": "#dae8fc"}, "a->b": {"strokeColor": "#ff0000"}})
    assert same_content(read_drawio(edited), read_drawio(plain))
    assert read_drawio(edited).nodes == read_drawio(plain).nodes


def test_removed_element_loses_its_colour():
    model = sample()
    edited = recolour(to_drawio(model, "tech"), {"t": {"fillColor": "#dae8fc"}})
    smaller = d([x for x in model.nodes if x.id != "t"], [x for x in model.edges if x.src != "t"], model.groups)
    out = to_drawio(smaller, "tech", read_drawio(edited))
    assert "#dae8fc" not in out


def seq():
    nodes = [Node("a", "actor", "A", "", "all", "S", 1), Node("b", "system", "B", "", "all", "S", 2)]
    edges = [Edge("a", "b", "ask", "", "", "all", "S", 3, order="1")]
    return Diagram("sequence", nodes, edges, [], Path("d.md"))


def test_sequence_keeps_hand_colours():
    model = seq()
    edited = recolour(to_sequence_drawio(model, "tech"), {"b": {"fillColor": "#d5e8d4"},
                                                          "a->b": {"strokeColor": "#9673a6"}})
    out = styles(to_drawio(model, "tech", read_drawio(edited)))
    assert out["b"]["fillColor"] == "#d5e8d4" and out["a->b"]["strokeColor"] == "#9673a6"
    assert to_drawio(model, "tech", read_drawio(to_sequence_drawio(model, "tech"))) == to_sequence_drawio(model, "tech")


# --- pages ---------------------------------------------------------------------------------------------

def _pack(model_xml: str) -> str:
    raw = urllib.parse.quote(model_xml, safe="~()*!.'")
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return base64.b64encode(c.compress(raw.encode()) + c.flush()).decode()


NOTES_PAGE = ('<diagram id="notes" name="Notes"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
              '<mxCell id="2" value="free text" style="text;" vertex="1" parent="1">'
              '<mxGeometry x="10" y="10" width="80" height="20" as="geometry"/></mxCell></root></mxGraphModel></diagram>')


def with_pages(xml, before=(), after=()):
    """`xml` (one page) with raw `<diagram>` pages put before and after its own page."""
    head, _, rest = xml.partition("<diagram ")
    body, _, tail = rest.rpartition("</diagram>")
    return head + "".join(before) + "<diagram " + body + "</diagram>" + "".join(after) + tail


def page_names(xml):
    return [p.get("name") for p in ET.fromstring(xml.split("\n", 1)[1]).findall("diagram")]


def test_the_page_with_ids_is_read_when_it_is_not_first():
    model = sample()
    plain = to_drawio(model, "tech")
    file = with_pages(plain, before=[NOTES_PAGE])
    view = read_drawio(file)
    assert same_content(view, read_drawio(plain))
    assert view.other_pages == ("Notes",)


def test_no_ids_anywhere_reads_the_first_page():
    first = ('<diagram name="A"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>'
             '<mxCell id="2" value="Shop" style="rounded=1;" vertex="1" parent="1">'
             '<mxGeometry x="0" y="0" width="80" height="40" as="geometry"/></mxCell></root></mxGraphModel></diagram>')
    view = read_drawio('<mxfile>' + first + NOTES_PAGE + '</mxfile>')
    assert [x.label for x in view.nodes] == ["Shop"] and view.other_pages == ("Notes",)


def test_two_pages_with_ids_read_the_first():
    model = sample()
    plain = to_drawio(model, "tech")
    copy = plain.split("<diagram ", 1)[1].rsplit("</diagram>", 1)[0].replace('name="tech ', 'name="copy ', 1)
    view = read_drawio(with_pages(plain, after=["<diagram " + copy + "</diagram>"]))
    assert same_content(view, read_drawio(plain))
    assert len(view.other_pages) == 1 and view.other_pages[0].startswith("copy ")


def test_render_keeps_other_pages_in_their_places():
    model = sample()
    plain = to_drawio(model, "tech")
    packed = f'<diagram id="z" name="Packed">{_pack("<mxGraphModel><root/></mxGraphModel>")}</diagram>'
    file = with_pages(plain, before=[NOTES_PAGE], after=[packed])
    out = to_drawio(model, "tech", read_drawio(file))
    assert page_names(out)[0] == "Notes" and page_names(out)[2] == "Packed"
    assert page_names(out)[1].startswith("tech ")
    assert NOTES_PAGE.replace("/>", " />") in out or "free text" in out
    assert packed in out  # a compressed page is copied as it was
    assert same_content(read_drawio(out), read_drawio(plain))
    assert to_drawio(model, "tech", read_drawio(out)) == out


def test_one_page_has_no_other_pages():
    assert read_drawio(to_drawio(sample(), "tech")).other_pages == ()
