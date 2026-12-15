"""Role colours of the owner's example (1.9.5): gate, human decision, external and result, in draw.io and Mermaid.
A colour set by hand still wins, and a writer colour of one kind is never carried to another."""
import re
from pathlib import Path

from test_diagram_drawio import d, e, g, n
from test_diagram_drawio_style import recolour, styles
from zavisha_core import bpmn
from zavisha_core.diagram_drawio import to_drawio, to_sequence_drawio
from zavisha_core.diagram_import import read_drawio
from zavisha_core.diagram_mermaid import to_mermaid
from zavisha_core.diagram_model import Diagram, Edge, Node
from zavisha_core.diagram_read_mermaid import read_mermaid, read_state_mermaid
from zavisha_core.diagram_types import ROLE_COLOURS

BLUE, AMBER, GREEN = ROLE_COLOURS["human"], ROLE_COLOURS["gate"], ROLE_COLOURS["result"]
GREY = ROLE_COLOURS["external"]


def flow():
    return d([n("u", "actor"), n("app"), n("db", "store"), n("llm", "external"), n("p", "process", group="gate")],
             [e("u", "app"), e("app", "p"), e("p", "llm"), e("app", "db")],
             [g("server", "boundary"), g("gate", "group", parent="server")])


def colours(style):
    return style.get("fillColor"), style.get("strokeColor")


def test_drawio_kinds_get_their_role_colours():
    out = styles(to_drawio(flow(), "tech"))
    assert colours(out["u"]) == BLUE and colours(out["llm"]) == GREY and colours(out["gate"]) == AMBER
    assert out["server"]["fillColor"] == "none" and "strokeColor" not in out["server"]  # a trust boundary: no colour
    assert "fillColor" not in out["app"] and "fillColor" not in out["db"]


def test_drawio_other_types():
    ctx = Diagram("context", [n("p", "person"), n("s", "system"), n("x", "external")], [], [], Path("d.md"))
    out = styles(to_drawio(ctx, "tech"))
    assert colours(out["p"]) == BLUE and colours(out["x"]) == GREY and "fillColor" not in out["s"]
    sm = Diagram("state-machine", [n("a", "initial"), n("b", "state"), n("z", "final")], [e("a", "b"), e("b", "z")],
                 [], Path("d.md"))
    out = styles(to_drawio(sm, "tech"))
    assert colours(out["z"]) == GREEN and out["z"]["double"] == "1" and "fillColor" not in out["a"]
    seq = Diagram("sequence", [Node("a", "actor", "A", "", "all", "S", 1), Node("b", "system", "B", "", "all", "S", 2)],
                  [Edge("a", "b", "ask", "", "", "all", "S", 3, order="1")], [], Path("d.md"))
    out = styles(to_sequence_drawio(seq, "tech"))
    assert colours(out["a"]) == BLUE and "fillColor" not in out["b"]


def test_drawio_records_the_kind_each_box_was_drawn_as():
    xml = to_drawio(flow(), "tech")
    assert 'zavisha_id="u" zavisha_kind="actor"' in xml and 'zavisha_id="gate" zavisha_kind="group"' in xml
    view = read_drawio(xml)
    assert {x.zid: x.drawn_as for x in view.nodes}["llm"] == "external"
    assert {x.zid: x.drawn_as for x in view.groups} == {"server": "boundary", "gate": "group"}


def test_hand_colour_from_the_role_palette_is_kept_on_another_kind():
    """draw.io's own palette holds the role colours: a process painted blue by hand stays blue."""
    model = flow()
    edited = recolour(to_drawio(model, "tech"), {"app": {"fillColor": BLUE[0], "strokeColor": BLUE[1]},
                                                 "server": {"fillColor": AMBER[0]}})
    out = styles(to_drawio(model, "tech", read_drawio(edited)))
    assert colours(out["app"]) == BLUE and out["server"]["fillColor"] == AMBER[0]


def test_role_colour_of_an_old_kind_is_not_carried_to_a_new_one():
    model = flow()
    edited = recolour(to_drawio(model, "tech"), {"llm": {"fontColor": "#b85450"}})
    changed = d([n("u", "process"), n("app"), n("db", "store"), n("llm", "process"), n("p", "process", group="gate")],
                model.edges, [g("server", "boundary"), g("gate", "boundary", parent="server")])
    out = styles(to_drawio(changed, "tech", read_drawio(edited)))
    assert "fillColor" not in out["u"] and "strokeColor" not in out["u"]  # was an actor
    assert "strokeColor" not in out["llm"] and "fillColor" not in out["llm"] and out["llm"]["fontColor"] == "#b85450"
    assert out["gate"]["fillColor"] == "none" and "strokeColor" not in out["gate"]  # was a group, now a boundary


def test_hand_colour_over_a_role_colour_wins_and_the_rest_of_the_role_stays():
    model = flow()
    edited = recolour(to_drawio(model, "tech"), {"u": {"fillColor": "#f8cecc"}})
    out = styles(to_drawio(model, "tech", read_drawio(edited)))
    assert out["u"]["fillColor"] == "#f8cecc" and out["u"]["strokeColor"] == BLUE[1]
    again = to_drawio(model, "tech", read_drawio(to_drawio(model, "tech", read_drawio(edited))))
    assert again == to_drawio(model, "tech", read_drawio(edited))


def test_file_written_before_1_9_5_keeps_its_hand_colours():
    """No `zavisha_kind` in the file: only the grey of `external` and the `none` of a group were the writer's."""
    model = flow()
    old = re.sub(r' zavisha_kind="[^"]*"', "", to_drawio(model, "tech"))
    old = recolour(old, {"app": {"fillColor": BLUE[0]}, "llm": {"fillColor": "#f5f5f5", "strokeColor": "#000000"}})
    old = old.replace(f"fillColor={AMBER[0]};strokeColor={AMBER[1]};", "fillColor=none;")
    out = styles(to_drawio(model, "tech", read_drawio(old)))
    assert out["app"]["fillColor"] == BLUE[0]  # a hand colour then
    assert out["llm"]["fillColor"] == GREY[0] and out["llm"]["strokeColor"] == "#000000"
    assert colours(out["gate"]) == AMBER  # `none` was the old writer's: the group gets its role colour


def test_mermaid_flowchart_classes_and_group_style():
    text = to_mermaid(flow(), "tech")
    assert f"  classDef actor fill:{BLUE[0]},stroke:{BLUE[1]},stroke-width:1px" in text
    assert f"  classDef external fill:{GREY[0]},stroke:{GREY[1]},stroke-width:1px" in text
    assert "  classDef process stroke-width:1px" in text and "  classDef store stroke-width:1px" in text
    assert f"  style gate fill:{AMBER[0]},stroke:{AMBER[1]}" in text
    assert "  style server stroke-dasharray: 5 5" in text
    back = read_mermaid(text)
    assert sorted(x.zid for x in back.groups) == ["gate", "server"]
    assert {x.zid: x.dashed for x in back.groups} == {"server": True, "gate": False}


def test_mermaid_state_final_is_green_and_reads_back():
    sm = Diagram("state-machine", [n("a", "initial"), n("class", "state"), n("z", "final"), n("y", "final")],
                 [e("a", "class"), e("class", "z"), e("class", "y")], [], Path("d.md"))
    text = to_mermaid(sm, "tech")
    assert text.endswith(f"  classDef result fill:{GREEN[0]},stroke:{GREEN[1]}\n  class z,y result\n")
    back = read_state_mermaid(text)
    assert sorted(x.zid for x in back.nodes) == ["a", "class", "y", "z"]  # the reserved-word `_` is taken off
    assert {x.zid: x.kind_hint for x in back.nodes}["z"] == "double"


def test_mermaid_state_without_final_has_no_classes():
    sm = Diagram("state-machine", [n("a", "initial"), n("b", "state")], [e("a", "b")], [], Path("d.md"))
    assert "classDef" not in to_mermaid(sm, "tech")


def test_process_mermaid_colours_gateways_user_tasks_and_end_events():
    def step(sid, kind, nxt=()):
        return bpmn.Step(sid, kind, sid, "ROLE-001", [(t, None) for t in nxt], 1)

    steps = [step("S1", "start", ["S2"]), step("S2", "task", ["G"]), step("G", "gateway-xor", ["U", "end"]),
             step("U", "user-task", ["P"]), step("P", "gateway-and", ["end"]), step("end", "end")]
    lines = bpmn.to_mermaid(steps).splitlines()
    assert lines[-6:] == [f"  classDef gate fill:{AMBER[0]},stroke:{AMBER[1]}", "  class G,P gate",
                          f"  classDef human fill:{BLUE[0]},stroke:{BLUE[1]}", "  class U human",
                          f"  classDef result fill:{GREEN[0]},stroke:{GREEN[1]}", "  class end_ result"]
    plain = bpmn.to_mermaid([step("S1", "start", ["S2"]), step("S2", "task")])
    assert "classDef" not in plain
